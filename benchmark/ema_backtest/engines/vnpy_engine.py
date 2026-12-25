"""vnpy engine: per-stock EMA cross on a CtaStrategy BacktestingEngine subclass."""

import gc
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import common as C  # noqa: E402

from vnpy.trader.constant import Direction, Exchange, Interval, Status  # noqa: E402
from vnpy.trader.object import BarData, TradeData  # noqa: E402
from vnpy_ctastrategy.backtesting import BacktestingEngine  # noqa: E402
from vnpy_ctastrategy.base import BacktestingMode  # noqa: E402
from vnpy_ctastrategy.template import CtaTemplate  # noqa: E402


class BenchEngine(BacktestingEngine):
    """BacktestingEngine with T+1 open sizing/matching at precomputed execution prices."""

    def __init__(self):
        super().__init__()
        self._bar_idx = -1
        self._buy_px = []
        self._sell_px = []
        self._error = None

    def output(self, msg):
        text = str(msg)
        if "Traceback" in text:
            self._error = text

    def run_backtesting(self):
        super().run_backtesting()
        if self._error:
            raise RuntimeError(self._error)

    def new_bar(self, bar):
        self._bar_idx += 1
        self.bar = bar
        self.datetime = bar.datetime
        # T+1 open: size the pending order with today's execution price, then match it.
        self.strategy.on_open_bar(self._bar_idx)
        self.cross_limit_order()
        self.cross_stop_order()
        self.strategy.on_bar(bar)
        self.update_daily_close(bar.close_price)

    def cross_limit_order(self):
        i = self._bar_idx
        for order in list(self.active_limit_orders.values()):
            if order.status == Status.SUBMITTING:
                order.status = Status.NOTTRADED
                self.strategy.on_order(order)
            is_long = order.direction == Direction.LONG
            price = self._buy_px[i] if is_long else self._sell_px[i]
            order.traded = order.volume
            order.status = Status.ALLTRADED
            self.strategy.on_order(order)
            self.active_limit_orders.pop(order.vt_orderid, None)
            self.trade_count += 1
            trade = TradeData(
                symbol=order.symbol,
                exchange=order.exchange,
                orderid=order.orderid,
                tradeid=str(self.trade_count),
                direction=order.direction,
                offset=order.offset,
                price=price,
                volume=order.volume,
                datetime=self.datetime,
                gateway_name=self.gateway_name,
            )
            self.strategy.pos += order.volume if is_long else -order.volume
            self.strategy.on_trade(trade)
            self.trades[trade.vt_tradeid] = trade


class EmaStrategy(CtaTemplate):
    parameters = ["cost", "min_lot", "max_shares", "dividends"]
    variables = []

    def __init__(self, cta_engine, strategy_name, vt_symbol, setting):
        super().__init__(cta_engine, strategy_name, vt_symbol, setting)
        self.fills = 0
        self.round_trips = 0
        self.cash = 0.0
        self.qty = 0
        self.pending = None
        self.ema_fast = None
        self.ema_slow = None
        self.prev_fast = None
        self.prev_slow = None
        self.dates = None
        self.events = None
        self.div_state = None

    def on_init(self):
        self.cash = float(self.cta_engine.capital)

    def on_open_bar(self, idx):
        if self.dividends and self.div_state is not None:
            self.cash, self.qty = C.apply_dividend_events(
                self.cash, self.qty, self.div_state, self.events, self.dates[idx]
            )
        if self.pending is None:
            return
        side = self.pending
        self.pending = None
        engine = self.cta_engine
        if side == "buy":
            if self.qty == 0:
                price = engine._buy_px[idx]
                pct = C.all_in_percent(bool(self.cost))
                lot = int(self.min_lot)
                if self.dividends:
                    _, qty = C.ledger_buy(
                        self.cash,
                        price,
                        pct,
                        lot,
                        int(self.max_shares) if self.max_shares else 0,
                        bool(self.cost),
                    )
                    if qty > 0:
                        C.dividend_entry(self.div_state, self.dates[idx])
                        self.buy(price, qty)
                else:
                    qty = int(self.cash * pct / price / lot) * lot
                    if self.max_shares:
                        qty = min(qty, int(self.max_shares))
                    if qty > 0:
                        self.buy(price, qty)
        elif self.qty > 0:
            if self.dividends:
                C.dividend_exit(self.div_state)
            self.sell(engine._sell_px[idx], self.qty)

    def on_bar(self, bar):
        c = float(bar.close_price)
        a12, a26 = 2.0 / (C.EMA_FAST + 1.0), 2.0 / (C.EMA_SLOW + 1.0)
        if self.ema_fast is None:
            self.ema_fast = self.ema_slow = c
            self.prev_fast = self.prev_slow = c
        else:
            self.prev_fast, self.prev_slow = self.ema_fast, self.ema_slow
            self.ema_fast += a12 * (c - self.ema_fast)
            self.ema_slow += a26 * (c - self.ema_slow)
        if self.qty == 0:
            if self.prev_fast < self.prev_slow and self.ema_fast > self.ema_slow:
                self.pending = "buy"
        elif self.prev_fast > self.prev_slow and self.ema_fast < self.ema_slow:
            self.pending = "sell"

    def on_trade(self, trade):
        self.fills += 1
        rate = C.COMMISSION_RATE if self.cost else 0.0
        vol = float(trade.volume)
        price = float(trade.price)
        if self.dividends:
            if trade.direction == Direction.LONG:
                self.qty += vol
                self.cash = C.ledger_buy_cash(self.cash, price, vol, bool(self.cost))
            else:
                sold = self.qty
                self.cash = C.ledger_sell(self.cash, sold, price, bool(self.cost))
                self.qty -= vol
                if abs(self.qty) < 1e-9:
                    self.qty = 0
                self.round_trips += 1
        elif trade.direction == Direction.LONG:
            self.qty += int(round(vol))
            self.cash -= vol * price * (1.0 + rate)
        else:
            self.qty -= int(round(vol))
            self.cash += vol * price * (1.0 - rate)
            self.round_trips += 1


def _exchange_code(market):
    if market == "SH":
        return "SSE"
    if market == "SZ":
        return "SZSE"
    return "BSE"


def _build_inputs(kd, stock, cost):
    import pandas as pd

    df = kd.to_df()
    dt = pd.to_datetime(df["datetime"])
    open_ = df["open"].to_numpy(dtype=float)
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    volume = df["volume"].to_numpy(dtype=float)
    buy_px, sell_px = C.execution_prices(open_, high, low, cost)
    exchange_name = _exchange_code(stock.market)
    exchange = Exchange(exchange_name)
    symbol = stock.code
    bars = [
        BarData(
            symbol=symbol,
            exchange=exchange,
            datetime=dt.iloc[i].to_pydatetime(),
            interval=Interval.DAILY,
            volume=float(volume[i]),
            open_price=float(open_[i]),
            high_price=float(high[i]),
            low_price=float(low[i]),
            close_price=float(close[i]),
            gateway_name="",
        )
        for i in range(len(open_))
    ]
    return {
        "vt_symbol": f"{symbol}.{exchange_name}",
        "start": dt.iloc[0].to_pydatetime(),
        "end": dt.iloc[-1].to_pydatetime(),
        "bars": bars,
        "buy_px": buy_px.tolist(),
        "sell_px": sell_px.tolist(),
        "dates": dt.dt.date.tolist(),
        "last_close": float(close[-1]),
    }


def prepare(max_stocks, cost=False, curve=False, perf=False, dividends=False):
    t0 = time.perf_counter()
    hk, stocks, kdata_list, _calendar, meta = C.load_universe(max_stocks)
    load_sec = time.perf_counter() - t0

    t1 = time.perf_counter()
    items = []
    events_by_stock = C.load_dividend_events(hk, stocks, dividends)
    for j, (stock, kd) in enumerate(zip(stocks, kdata_list)):
        item = _build_inputs(kd, stock, cost)
        item["min_lot"] = C.min_trade_unit(stock)
        item["max_shares"] = C.max_order_shares(stock)
        item["events"] = events_by_stock[j] if events_by_stock is not None else None
        item["dividends"] = bool(dividends)
        items.append(item)
    convert_sec = time.perf_counter() - t1
    return {
        "items": items,
        "dividends": bool(dividends),
        "cost": bool(cost),
        "curve": bool(curve),
        "perf": bool(perf),
    }, meta, load_sec, convert_sec


def _run_stock(item, cost, curve, perf):
    engine = BenchEngine()
    engine.set_parameters(
        vt_symbol=item["vt_symbol"],
        interval=Interval.DAILY,
        start=item["start"],
        end=item["end"],
        rate=C.COMMISSION_RATE if cost else 0.0,
        slippage=0.0,
        size=1,
        pricetick=0.01,
        capital=int(C.INIT_CASH),
        mode=BacktestingMode.BAR,
    )
    engine._buy_px = item["buy_px"]
    engine._sell_px = item["sell_px"]
    engine.history_data = item["bars"]
    engine.add_strategy(
        EmaStrategy,
        {
            "cost": bool(cost),
            "min_lot": item["min_lot"],
            "max_shares": item["max_shares"],
            "dividends": bool(item.get("dividends", False)),
        },
    )
    strat = engine.strategy
    strat.dates = item.get("dates")
    strat.events = item.get("events")
    if item.get("dividends", False):
        strat.div_state = C.new_dividend_state()
    engine.run_backtesting()
    df = None
    stats = None
    if curve or perf:
        # Native vnpy results: calculate_result() builds the daily PnL frame and
        # calculate_statistics() materializes the balance curve and performance metrics.
        df = engine.calculate_result()
        stats = engine.calculate_statistics(df, output=False)
    perf_result = {"summary": dict(stats) if stats else {}} if perf else None
    curve_values = None
    if curve:
        if df is not None and not df.empty and "balance" in df.columns:
            curve_values = [float(v) for v in df["balance"].tolist()]
        else:
            curve_values = []
    strat = engine.strategy
    if df is not None and not df.empty and "balance" in df.columns:
        final_equity = float(df["balance"].iloc[-1])
    elif item.get("dividends", False):
        final_equity = C.ledger_equity(strat.cash, strat.qty, item["last_close"])
    else:
        final_equity = strat.cash + strat.qty * item["last_close"]
    return {
        "fills": strat.fills,
        "round_trips": strat.round_trips,
        "final_equity": final_equity,
        "curve": curve_values,
        "perf": perf_result,
    }


def _run_items(prepared, items):
    cost = prepared.get("cost", False)
    curve = prepared.get("curve", False)
    perf = prepared.get("perf", False)
    fills = 0
    round_trips = 0
    final_equity = 0.0
    curves = []
    perf_list = []
    for item in items:
        metrics = _run_stock(item, cost, curve, perf)
        fills += metrics["fills"]
        round_trips += metrics["round_trips"]
        final_equity += metrics["final_equity"]
        if curve:
            curves.append(metrics["curve"])
        if perf:
            perf_list.append(metrics["perf"])
    if perf:
        prepared["perf_stats"] = perf_list
    return {
        "fills": fills,
        "round_trips": round_trips,
        "final_equity": final_equity,
        "curves": curves,
    }


def run_once(prepared):
    return _run_items(prepared, prepared["items"])


def extract_metrics(prepared, artifacts):
    return {
        "fills": artifacts["fills"],
        "round_trips": artifacts["round_trips"],
        "final_equity": artifacts["final_equity"],
    }


def warmup(prepared):
    if prepared["items"]:
        _run_items(prepared, prepared["items"][:1])


def main():
    args = C.parse_engine_args("vnpy per-stock EMA cross benchmark")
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
    payload["engine"] = "vnpy"
    import importlib.metadata

    payload["vnpy_version"] = importlib.metadata.version("vnpy")
    payload["vnpy_ctastrategy_version"] = importlib.metadata.version("vnpy_ctastrategy")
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
