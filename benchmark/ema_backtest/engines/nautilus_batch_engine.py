"""NautilusTrader batch engine: EMA cross on one BacktestEngine with all instruments."""

import gc
import statistics
import sys
import time
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import common as C  # noqa: E402
import nautilus_engine as ne  # noqa: E402

from nautilus_trader.backtest.engine import BacktestEngine  # noqa: E402
from nautilus_trader.backtest.models import FillModel, MakerTakerFeeModel  # noqa: E402
from nautilus_trader.config import (  # noqa: E402
    BacktestEngineConfig,
    ExecEngineConfig,
    LoggingConfig,
    RiskEngineConfig,
    StrategyConfig,
)
from nautilus_trader.model.book import OrderBook  # noqa: E402
from nautilus_trader.model.data import Bar, BarSpecification, BarType, BookOrder  # noqa: E402
from nautilus_trader.model.enums import (  # noqa: E402
    AccountType,
    AggregationSource,
    BarAggregation,
    BookType,
    OmsType,
    OrderSide,
    PriceType,
)
from nautilus_trader.model.identifiers import InstrumentId, Symbol, Venue  # noqa: E402
from nautilus_trader.model.instruments import Equity  # noqa: E402
from nautilus_trader.model.objects import Money, Price, Quantity  # noqa: E402
from nautilus_trader.trading.strategy import Strategy  # noqa: E402

VENUE = Venue("BENCH")


class BatchFillModel(FillModel):
    """Fills market orders at the precomputed T+1 open price for each instrument."""

    def __init__(self, fill_maps):
        super().__init__()
        self._maps = fill_maps

    def get_orderbook_for_fill_simulation(self, instrument, order, best_bid, best_ask):
        buy_px, sell_px, ts_map = self._maps[instrument.id]
        idx = ts_map.get(int(order.ts_init))
        if idx is None:
            return None
        if order.side == OrderSide.BUY:
            ask = Price.from_str(f"{buy_px[idx]:.3f}")
            bid = Price.from_str(f"{sell_px[idx]:.3f}")
        else:
            bid = Price.from_str(f"{sell_px[idx]:.3f}")
            ask = Price.from_str(f"{buy_px[idx]:.3f}")
        book = OrderBook(instrument_id=instrument.id, book_type=BookType.L2_MBP)
        size = Quantity(1_000_000_000, instrument.size_precision)
        book.add(BookOrder(side=OrderSide.BUY, price=bid, size=size, order_id=1), 0, 0)
        book.add(BookOrder(side=OrderSide.SELL, price=ask, size=size, order_id=2), 0, 0)
        return book


class SConfig(StrategyConfig, frozen=True):
    instrument_id: InstrumentId
    bar_type: BarType
    cost: bool = False
    min_lot: int = 100
    max_shares: int = 0
    record_curve: bool = False
    dividends: bool = False


class EmaStrategy(Strategy):
    """Per-instrument daily-bar strategy with a float cash ledger for all-in sizing."""

    def __init__(self, config):
        super().__init__(config)
        self.buy_px = None
        self.sell_px = None
        self.fills = 0
        self.round_trips = 0
        self.rejected = 0
        self.equity_curve = []
        self.bar_count = 0
        self.fast = None
        self.slow = None
        self.prev_fast = None
        self.prev_slow = None
        self.pending = None
        self.cash = float(C.INIT_CASH)
        self.qty = 0
        self.real_qty = 0
        self._pct = C.all_in_percent(bool(config.cost))
        self._rate = C.COMMISSION_RATE if config.cost else 0.0
        self.events = None
        self.dates = None
        self.div_state = None
        self.curve_ts = None

    def on_start(self):
        self.subscribe_bars(self.config.bar_type)

    def _submit(self, side, qty):
        quantity = Quantity.from_int(int(qty))
        order = self.order_factory.market(
            instrument_id=self.config.instrument_id,
            order_side=side,
            quantity=quantity,
        )
        self.submit_order(order)

    def on_bar(self, bar):
        idx = self.bar_count
        self.bar_count += 1
        if self.config.dividends and self.div_state is not None:
            self.cash, self.qty = C.apply_dividend_events(
                self.cash, self.qty, self.div_state, self.events, self.dates[idx]
            )
        if self.pending is not None:
            side = self.pending
            self.pending = None
            if side == "buy" and self.qty == 0:
                price = self.buy_px[idx]
                lot = self.config.min_lot
                if self.config.dividends:
                    self.cash, qty = C.ledger_buy(
                        self.cash,
                        price,
                        self._pct,
                        lot,
                        self.config.max_shares,
                        self.config.cost,
                    )
                    if qty > 0:
                        self.qty = qty
                        self.real_qty = qty
                        C.dividend_entry(self.div_state, self.dates[idx])
                        self._submit(OrderSide.BUY, qty)
                else:
                    qty = int(self.cash * self._pct / price / lot) * lot
                    if self.config.max_shares:
                        qty = min(qty, self.config.max_shares)
                    if qty > 0:
                        self.cash -= qty * price * (1.0 + self._rate)
                        self.qty += qty
                        self._submit(OrderSide.BUY, qty)
            elif side == "sell" and self.qty > 0:
                qty = self.qty
                price = self.sell_px[idx]
                if self.config.dividends:
                    self.cash = C.ledger_sell(
                        self.cash, qty, price, self.config.cost
                    )
                    self.qty = 0
                    order_qty = self.real_qty
                    self.real_qty = 0
                    C.dividend_exit(self.div_state)
                else:
                    self.cash += qty * price * (1.0 - self._rate)
                    self.qty -= qty
                    order_qty = qty
                if order_qty > 0:
                    self._submit(OrderSide.SELL, order_qty)
        c = float(bar.close)
        a12, a26 = 2.0 / (C.EMA_FAST + 1.0), 2.0 / (C.EMA_SLOW + 1.0)
        if self.fast is None:
            self.fast = self.slow = c
            self.prev_fast = self.prev_slow = c
        else:
            self.prev_fast, self.prev_slow = self.fast, self.slow
            self.fast += a12 * (c - self.fast)
            self.slow += a26 * (c - self.slow)
        if self.config.record_curve and self.curve_ts is not None:
            # Native account equity (one shared account across all instruments).
            # All instruments share the account, so sample it once per timestamp
            # (on the instrument whose bar is processed last for that timestamp).
            ts = int(bar.ts_event)
            if ts in self.curve_ts:
                equity = self.portfolio.equity(venue=VENUE).get(ne.CURRENCY)
                value = float(equity.as_double()) if equity is not None else None
                self.equity_curve.append((ts, value))
        if self.qty == 0:
            if self.prev_fast < self.prev_slow and self.fast > self.slow:
                self.pending = "buy"
        elif self.prev_fast > self.prev_slow and self.fast < self.slow:
            self.pending = "sell"

    def on_order_filled(self, event):
        self.fills += 1
        if event.order_side == OrderSide.SELL:
            self.round_trips += 1

    def on_order_rejected(self, event):
        self.rejected += 1

    def on_order_denied(self, event):
        self.rejected += 1


def _bars_from_kdata(kd, cost):
    import numpy as np
    import pandas as pd

    df = kd.to_df()
    open_ = df["open"].to_numpy(dtype=float)
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    volume = df["volume"].to_numpy(dtype=float)
    base_ns = (
        pd.to_datetime(df["datetime"])
        .dt.normalize()
        .to_numpy(dtype="datetime64[ns]")
        .astype(np.int64)
    )
    ts_bar = base_ns + int(15.0 * 3600 * 1e9)
    buy_px, sell_px = C.execution_prices(open_, high, low, cost)
    dates = pd.to_datetime(df["datetime"]).dt.date.tolist()
    return (
        open_.tolist(),
        high.tolist(),
        low.tolist(),
        close.tolist(),
        [max(1, int(v)) if v == v and v > 0 else 1 for v in volume.tolist()],
        ts_bar.tolist(),
        buy_px.tolist(),
        sell_px.tolist(),
        dates,
    )


def prepare(max_stocks, cost=False, curve=False, perf=False, dividends=False):
    t0 = time.perf_counter()
    hk, stocks, kdata_list, _calendar, meta = C.load_universe(max_stocks)
    load_sec = time.perf_counter() - t0

    t1 = time.perf_counter()
    decimal_fee = Decimal(str(C.COMMISSION_RATE)) if cost else Decimal("0")
    items = []
    fill_maps = {}
    all_bars = []
    events_by_stock = C.load_dividend_events(hk, stocks, dividends)
    for j, (stock, kd) in enumerate(zip(stocks, kdata_list)):
        (
            open_,
            high,
            low,
            close,
            volume,
            ts_bar,
            buy_px,
            sell_px,
            dates,
        ) = _bars_from_kdata(kd, cost)
        min_lot = C.min_trade_unit(stock)
        iid = InstrumentId(Symbol(stock.code), VENUE)
        bar_type = BarType(
            iid,
            BarSpecification(1, BarAggregation.DAY, PriceType.LAST),
            AggregationSource.EXTERNAL,
        )
        equity = Equity(
            instrument_id=iid,
            raw_symbol=Symbol(stock.code),
            currency=ne.CURRENCY,
            price_precision=3,
            price_increment=Price.from_str("0.001"),
            lot_size=Quantity.from_int(min_lot),
            maker_fee=Decimal("0"),
            taker_fee=decimal_fee,
            ts_event=int(ts_bar[0]),
            ts_init=int(ts_bar[0]),
        )
        bars = []
        for i in range(len(open_)):
            vol = Quantity.from_int(volume[i])
            po = Price.from_str(f"{open_[i]:.3f}")
            ph = Price.from_str(f"{high[i]:.3f}")
            pl = Price.from_str(f"{low[i]:.3f}")
            pc = Price.from_str(f"{close[i]:.3f}")
            bars.append(Bar(bar_type, po, ph, pl, pc, vol, int(ts_bar[i]), int(ts_bar[i])))
        all_bars.extend(bars)
        ts_map = {int(t): i for i, t in enumerate(ts_bar)}
        fill_maps[iid] = (buy_px, sell_px, ts_map)
        items.append(
            {
                "iid": iid,
                "bar_type": bar_type,
                "equity": equity,
                "bars": bars,
                "buy_px": buy_px,
                "sell_px": sell_px,
                "min_lot": min_lot,
                "max_shares": C.max_order_shares(stock),
                "last_close": close[-1],
                "dates": dates,
                "events": events_by_stock[j] if events_by_stock is not None else None,
                "dividends": bool(dividends),
            }
        )
    all_bars.sort(key=lambda b: b.ts_event)
    if curve:
        last_owner = {}
        for bar in all_bars:
            last_owner[int(bar.ts_event)] = bar.bar_type.instrument_id
        ts_by_owner = {}
        for ts, iid in last_owner.items():
            ts_by_owner.setdefault(iid, set()).add(ts)
        for item in items:
            item["curve_ts"] = ts_by_owner.get(item["iid"], set())
    convert_sec = time.perf_counter() - t1
    return {
        "items": items,
        "all_bars": all_bars,
        "fill_maps": fill_maps,
        "venue": VENUE,
        "dividends": bool(dividends),
        "cost": bool(cost),
        "curve": bool(curve),
        "perf": bool(perf),
    }, meta, load_sec, convert_sec


def _run_items(prepared, items, all_bars, fill_maps):
    cost = prepared.get("cost", False)
    curve = prepared.get("curve", False)
    perf = prepared.get("perf", False)
    engine = BacktestEngine(
        config=BacktestEngineConfig(
            trader_id="BACKTESTER-001",
            logging=LoggingConfig(log_level="ERROR", bypass_logging=True),
            risk_engine=RiskEngineConfig(bypass=True),
            exec_engine=ExecEngineConfig(),
            run_analysis=bool(perf),
        )
    )
    engine.add_venue(
        venue=prepared["venue"],
        oms_type=OmsType.NETTING,
        account_type=AccountType.MARGIN if prepared.get("dividends", False) else AccountType.CASH,
        base_currency=ne.CURRENCY,
        starting_balances=[Money(int(C.INIT_CASH) * len(items), ne.CURRENCY)],
        fill_model=BatchFillModel(fill_maps),
        fee_model=MakerTakerFeeModel(),
        bar_execution=True,
        trade_execution=True,
    )
    strats = []
    for item in items:
        engine.add_instrument(item["equity"])
        strat = EmaStrategy(
            SConfig(
                instrument_id=item["iid"],
                bar_type=item["bar_type"],
                cost=bool(cost),
                min_lot=item["min_lot"],
                max_shares=item["max_shares"],
                record_curve=bool(curve),
                dividends=bool(item.get("dividends", False)),
            )
        )
        strat.buy_px = item["buy_px"]
        strat.sell_px = item["sell_px"]
        strat.dates = item.get("dates")
        strat.events = item.get("events")
        strat.curve_ts = item.get("curve_ts") if bool(curve) else None
        if item.get("dividends", False):
            strat.div_state = C.new_dividend_state()
        engine.add_strategy(strat)
        strats.append(strat)
    engine.add_data(all_bars)
    engine.run()
    fills = sum(s.fills for s in strats)
    round_trips = sum(s.round_trips for s in strats)
    rejected = sum(s.rejected for s in strats)
    equity = engine.portfolio.equity(venue=prepared["venue"]).get(ne.CURRENCY)
    final_equity = float(equity.as_double()) if equity is not None else 0.0
    perf_result = None
    if perf:
        res = engine.get_result()
        perf_result = {"summary": dict(res.summary), "stats_pnls": res.stats_pnls}
    curves = []
    if curve:
        # The batch engine keeps one account for all instruments; merge the per-strategy
        # observations into that single account equity curve, ordered by bar timestamp.
        by_ts = {}
        for s in strats:
            for ts, value in s.equity_curve:
                by_ts[ts] = value
        curves = [by_ts[ts] for ts in sorted(by_ts)]
    engine.dispose()
    if rejected:
        raise RuntimeError(f"NautilusTrader batch rejected/denied {rejected} orders")
    return {
        "fills": fills,
        "round_trips": round_trips,
        "final_equity": final_equity,
        "curves": curves,
        "perf": perf_result,
    }


def run_once(prepared):
    artifacts = _run_items(
        prepared, prepared["items"], prepared["all_bars"], prepared["fill_maps"]
    )
    if prepared.get("perf", False):
        prepared["perf_stats"] = [artifacts["perf"]]
    return artifacts


def extract_metrics(prepared, artifacts):
    return {
        "fills": artifacts["fills"],
        "round_trips": artifacts["round_trips"],
        "final_equity": artifacts["final_equity"],
    }


def warmup(prepared):
    if not prepared["items"]:
        return
    item = prepared["items"][0]
    subset = dict(prepared)
    subset.update(
        {
            "items": [item],
            "all_bars": item["bars"],
            "fill_maps": {item["iid"]: prepared["fill_maps"][item["iid"]]},
            "curve": False,
            "perf": False,
        }
    )
    _run_items(subset, subset["items"], subset["all_bars"], subset["fill_maps"])


def main():
    args = C.parse_engine_args("NautilusTrader batch EMA cross benchmark")
    prepared, meta, load_sec, convert_sec = prepare(
        args.stocks,
        cost=args.cost,
        curve=args.curve,
        perf=args.perf,
        dividends=args.dividends,
    )
    payload = C.common_result_fields(
        meta,
        args.mode,
        load_sec,
        convert_sec,
        cost=args.cost,
        curve=args.curve,
        perf=args.perf,
    )
    payload["engine"] = "nautilus_batch"
    import importlib.metadata

    payload["nautilus_version"] = importlib.metadata.version("nautilus_trader")
    payload["engine_dividends"] = bool(args.dividends)

    if args.mode == "speed":
        warmup(prepared)
        gc.collect()
        times = []
        artifacts = None
        for _ in range(args.repeats):
            t0 = time.perf_counter()
            artifacts = run_once(prepared)
            times.append(time.perf_counter() - t0)
            gc.collect()
        payload.update(extract_metrics(prepared, artifacts))
        payload["times"] = times
        payload["median_sec"] = statistics.median(times)
        payload["min_sec"] = min(times)
        payload["max_sec"] = max(times)
    else:
        warmup(prepared)
        artifacts, baseline, peak = C.measure_peak_rss(lambda: run_once(prepared))
        payload.update(extract_metrics(prepared, artifacts))
        payload["baseline_rss_mb"] = baseline / (1024 * 1024)
        payload["peak_rss_mb"] = peak / (1024 * 1024)
        payload["delta_rss_mb"] = (peak - baseline) / (1024 * 1024)

    C.emit_result(payload)


if __name__ == "__main__":
    main()
