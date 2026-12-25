"""RQAlpha engine: per-stock EMA cross via rqalpha.run_func with an in-memory data feed."""

import datetime
import gc
import math
import statistics
import sys
import time
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import common as C  # noqa: E402

import rqalpha  # noqa: E402
from rqalpha.const import INSTRUMENT_TYPE, SIDE, TRADING_CALENDAR_TYPE  # noqa: E402
from rqalpha.interface import AbstractDataSource, AbstractMod, ExchangeRate  # noqa: E402
from rqalpha.model.instrument import Instrument  # noqa: E402

_RUN = {"ds": None, "trades": []}


DIVIDEND_DTYPE = None
SPLIT_DTYPE = None


def _event_arrays(events):
    """Convert hikyuu weight events to RQAlpha dividend/split structured arrays."""
    import numpy as np

    global DIVIDEND_DTYPE, SPLIT_DTYPE
    if DIVIDEND_DTYPE is None:
        DIVIDEND_DTYPE = np.dtype(
            [
                ("book_closure_date", np.int64),
                ("announcement_date", np.int64),
                ("dividend_cash_before_tax", np.float64),
                ("ex_dividend_date", np.int64),
                ("payable_date", np.int64),
                ("round_lot", np.float64),
            ]
        )
        SPLIT_DTYPE = np.dtype(
            [("ex_date", np.int64), ("split_factor", np.float64)]
        )
    if not events:
        return None, None
    div_rows = []
    split_rows = []
    for event_date, bonus, gift, suogu in events:
        date_int = event_date.year * 10000 + event_date.month * 100 + event_date.day
        if bonus != 0.0:
            div_rows.append((date_int, date_int, float(bonus), date_int, date_int, 10.0))
        if gift != 0.0 or suogu > 0.0:
            factor = (1.0 + gift / 10.0) * (suogu if suogu > 0.0 else 1.0)
            split_rows.append((date_int * 1000000, float(factor)))
    div = np.array(div_rows, dtype=DIVIDEND_DTYPE) if div_rows else None
    split = np.array(split_rows, dtype=SPLIT_DTYPE) if split_rows else None
    return div, split


def apply_dividend_events(cash, qty, state, events, today):
    """Apply ex-rights/ex-dividend events to the batch virtual ledger like RQAlpha's
    native stock position handling: unrounded cash dividend, share count rounded
    half-up to whole shares from the cumulated split ratio."""
    from decimal import Decimal, ROUND_HALF_UP

    if not events or state is None:
        return cash, qty
    i = state["ptr"]
    n = len(events)
    entry_date = state.get("entry_date")
    while i < n and events[i][0] <= today:
        event_date, bonus, gift, suogu = events[i]
        i += 1
        if entry_date is None or event_date <= entry_date or qty <= 0:
            continue
        if bonus != 0.0:
            cash += qty * bonus * 0.1
        if gift != 0.0 or suogu > 0.0:
            factor = (1.0 + gift / 10.0) * (suogu if suogu > 0.0 else 1.0)
            ratio = Decimal(float(factor))
            qty = float(
                int(
                    (Decimal(int(qty)) * ratio).quantize(
                        Decimal("1"), rounding=ROUND_HALF_UP
                    )
                )
            )
    state["ptr"] = i
    return cash, qty


class MemDataSource(AbstractDataSource):
    """Single-stock in-memory daily bars using the stock's own bar dates as calendar."""

    def __init__(self, instrument, bars, dates, dividends=None, splits=None):
        import pandas as pd

        self._instrument = instrument
        self._bounds = {instrument.order_book_id: bars}
        self._dividends = dividends
        self._splits = splits
        self._calendar = pd.DatetimeIndex(pd.to_datetime(dates))
        self._start = dates[0]
        self._end = dates[-1]

    def get_instruments(self, id_or_syms=None, types=None):
        ins = self._instrument
        if id_or_syms is not None:
            for x in id_or_syms:
                if ins.order_book_id == x or ins.symbol == x:
                    yield ins
        elif types is None or ins.type in types:
            yield ins

    def get_trading_calendars(self):
        return {TRADING_CALENDAR_TYPE.CN_STOCK: self._calendar}

    def get_bar(self, instrument, dt, frequency):
        import numpy as np
        import pandas as pd

        if frequency != "1d":
            raise NotImplementedError
        ts = pd.Timestamp(dt)
        dt_int = np.uint64(ts.year * 10000000000 + ts.month * 100000000 + ts.day * 1000000)
        bars = self._bounds[instrument.order_book_id]
        pos = bars["datetime"].searchsorted(dt_int)
        if pos >= len(bars) or bars["datetime"][pos] != dt_int:
            return None
        return bars[pos]

    def get_open_auction_bar(self, instrument, dt):
        import numpy as np

        b = self.get_bar(instrument, dt, "1d")
        fields = ["datetime", "open", "limit_up", "limit_down", "volume", "total_turnover"]
        if b is None:
            d = dict.fromkeys(fields, np.nan)
        else:
            d = {k: b[k] for k in fields}
        d["last"] = d["open"]
        return d

    def get_open_auction_volume(self, instrument, dt):
        b = self.get_bar(instrument, dt, "1d")
        return b["volume"] if b is not None else 0.0

    def history_bars(
        self,
        instrument,
        bar_count,
        frequency,
        fields,
        dt,
        skip_suspended=True,
        include_now=False,
        adjust_type="pre",
        adjust_orig=None,
    ):
        import numpy as np
        import pandas as pd

        if frequency not in ("1d", "1w"):
            raise NotImplementedError
        bars = self._bounds[instrument.order_book_id]
        ts = pd.Timestamp(dt)
        dt_int = np.uint64(ts.year * 10000000000 + ts.month * 100000000 + ts.day * 1000000)
        i = bars["datetime"].searchsorted(dt_int, side="right")
        left = 0 if bar_count is None else max(0, i - bar_count)
        out = bars[left:i]
        if fields is None or out.dtype.names is None:
            return out
        return out[fields]

    def available_data_range(self, frequency):
        return self._start, self._end

    def get_dividend(self, instrument):
        return self._dividends

    def get_split(self, instrument):
        return self._splits

    def get_yield_curve(self, start_date, end_date, tenor=None):
        return None

    def is_suspended(self, order_book_id, dates):
        return [False] * len(dates)

    def is_st_stock(self, order_book_id, dates):
        return [False] * len(dates)

    def get_trading_minutes_for(self, instrument, trading_dt):
        return []

    def get_share_transformation(self, order_book_id):
        return None

    def get_merge_ticks(self, *a, **k):
        raise NotImplementedError

    def history_ticks(self, *a, **k):
        raise NotImplementedError

    def current_snapshot(self, *a, **k):
        raise NotImplementedError

    def get_algo_bar(self, *a, **k):
        raise NotImplementedError

    def get_futures_trading_parameters(self, *a, **k):
        raise NotImplementedError

    def get_settle_price(self, *a, **k):
        return float("nan")

    def get_exchange_rate(self, date, local, settlement=None):
        return ExchangeRate(1.0, 1.0, 1.0, 1.0, 1.0, 1.0)


def _install_mods():
    """Register the in-memory data-source mod and the T+1 open matching mod."""
    if "bench_ds_mod" in sys.modules:
        return
    from rqalpha.core.events import EVENT

    data_mod = types.ModuleType("bench_ds_mod")
    data_mod.__config__ = {"enabled": True, "priority": 10}

    class DsMod(AbstractMod):
        def start_up(self, env, cfg):
            env.set_data_source(_RUN["ds"])

            def on_trade(ev):
                _RUN["trades"].append(ev.trade.side)

            env.event_bus.add_listener(EVENT.TRADE, on_trade)

        def tear_down(self, code, exception=None):
            pass

    data_mod.load_mod = lambda: DsMod()
    sys.modules["bench_ds_mod"] = data_mod

    sim_mod = types.ModuleType("bench_sim_mod")
    sim_mod.__config__ = {
        "signal": False,
        "matching_type": None,
        "price_limit": False,
        "liquidity_limit": False,
        "volume_limit": False,
        "volume_percent": 0.25,
        "slippage_model": "PriceRatioSlippage",
        "slippage": 0,
        "inactive_limit": False,
        "management_fee": [],
    }
    from rqalpha.mod.rqalpha_mod_sys_simulation.matcher.bar_matcher import (
        DefaultBarMatcher,
    )
    from rqalpha.mod.rqalpha_mod_sys_simulation.mod import SimulationMod

    class BenchBarMatcher(DefaultBarMatcher):
        def __init__(self, env, mod_config, partial_fill_on_insufficient_cash=False):
            super().__init__(env, mod_config, partial_fill_on_insufficient_cash)
            self._bench_rate = float(mod_config.slippage)

        def _get_execution_price(self, order, deal_price, open_auction):
            bar = self._env.get_bar(order.order_book_id)
            raw = deal_price * (1.0 + self._bench_rate) if order.side == SIDE.BUY else (
                deal_price * (1.0 - self._bench_rate)
            )
            price = math.floor(raw * 100.0 + 0.5 + 1e-9) / 100.0
            try:
                hi = float(bar.high)
                lo = float(bar.low)
                if hi == hi and lo == lo:
                    price = min(max(price, lo), hi)
            except Exception:
                pass
            return price

    class BenchSimMod(SimulationMod):
        def start_up(self, env, mod_config):
            super().start_up(env, mod_config)
            env.broker.register_matcher(
                INSTRUMENT_TYPE.CS, BenchBarMatcher(env, mod_config)
            )

    sim_mod.load_mod = lambda: BenchSimMod()
    sys.modules["bench_sim_mod"] = sim_mod


def _instrument_spec(stock, min_lot):
    code = stock.code
    market = stock.market
    if market == "SH":
        exchange = "XSHG"
        board_type = "KSH" if code.startswith(("688", "689")) else "MainBoard"
    elif market == "SZ":
        exchange = "XSHE"
        board_type = "GEM" if code.startswith(("300", "301")) else "MainBoard"
    else:
        exchange = "BJSE"
        board_type = "BJS"
    return {
        "order_book_id": f"{code}.{exchange}",
        "symbol": code,
        "type": "CS",
        "exchange": exchange,
        "board_type": board_type,
        "round_lot": min_lot,
        "listed_date": datetime.datetime(1991, 1, 1),
        "de_listed_date": datetime.datetime(2999, 12, 31),
        "special_type": "Normal",
        "status": "Active",
        "market_tplus": 1,
    }


def _build_bars(kd, cost):
    import numpy as np
    import pandas as pd

    df = kd.to_df()
    n = len(df)
    dt = pd.to_datetime(df["datetime"])
    dt_int = np.array(
        [
            int(d.year) * 10000000000 + int(d.month) * 100000000 + int(d.day) * 1000000
            for d in dt
        ],
        dtype=np.uint64,
    )
    dtype = np.dtype(
        [
            ("datetime", np.uint64),
            ("open", np.float64),
            ("high", np.float64),
            ("low", np.float64),
            ("close", np.float64),
            ("volume", np.float64),
            ("total_turnover", np.float64),
            ("limit_up", np.float64),
            ("limit_down", np.float64),
        ]
    )
    bars = np.zeros(n, dtype=dtype)
    open_ = df["open"].to_numpy(dtype=float)
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    volume = df["volume"].to_numpy(dtype=float)
    bars["datetime"] = dt_int
    bars["open"] = open_
    bars["high"] = high
    bars["low"] = low
    bars["close"] = close
    bars["volume"] = volume
    if "amount" in df.columns:
        bars["total_turnover"] = df["amount"].to_numpy(dtype=float)
    else:
        bars["total_turnover"] = close * volume
    bars["limit_up"] = high * 1.1
    bars["limit_down"] = low * 0.9
    buy_px = C.execution_prices(open_, high, low, cost)[0]
    dates = [d.date() for d in dt]
    return bars, dates, buy_px.tolist()


def prepare(max_stocks, cost=False, curve=False, perf=False, dividends=False):
    _install_mods()
    t0 = time.perf_counter()
    hk, stocks, kdata_list, _calendar, meta = C.load_universe(max_stocks)
    load_sec = time.perf_counter() - t0

    t1 = time.perf_counter()
    items = []
    events_by_stock = C.load_dividend_events(hk, stocks, dividends)
    for j, (stock, kd) in enumerate(zip(stocks, kdata_list)):
        bars, dates, buy_px = _build_bars(kd, cost)
        min_lot = C.min_trade_unit(stock)
        spec = _instrument_spec(stock, min_lot)
        events = events_by_stock[j] if events_by_stock is not None else None
        dividend_data, split_data = _event_arrays(events)
        items.append(
            {
                "oid": spec["order_book_id"],
                "instrument": Instrument(spec),
                "bars": bars,
                "dates": dates,
                "day_index": {d: i for i, d in enumerate(dates)},
                "buy_px": buy_px,
                "min_lot": min_lot,
                "max_shares": C.max_order_shares(stock),
                "events": events,
                "dividend_data": dividend_data,
                "split_data": split_data,
            }
        )
    convert_sec = time.perf_counter() - t1
    return {
        "items": items,
        "dividends": bool(dividends),
        "cost": bool(cost),
        "curve": bool(curve),
        "perf": bool(perf),
    }, meta, load_sec, convert_sec


def _run_item(item, cost, curve, perf):
    oid = item["oid"]
    day_index = item["day_index"]
    buy_px = item["buy_px"]
    min_lot = item["min_lot"]
    max_shares = item["max_shares"]
    pct = C.all_in_percent(cost)
    last_value = [0.0]
    use_analyser = bool(curve or perf)
    _RUN["ds"] = MemDataSource(
        item["instrument"],
        item["bars"],
        item["dates"],
        item.get("dividend_data"),
        item.get("split_data"),
    )
    _RUN["trades"] = []

    def init(context):
        context.s = {"fast": None, "slow": None, "prev_fast": None, "prev_slow": None, "pending": None}

    def open_auction(context, bar_dict):
        st = context.s
        if st["pending"] is None:
            return
        side = st["pending"]
        st["pending"] = None
        i = day_index[context.now.date()]
        pos = context.portfolio.positions.get(oid)
        qty_now = pos.quantity if pos is not None else 0
        if side == "buy":
            if qty_now == 0:
                price = buy_px[i]
                qty = int(context.portfolio.cash * pct / price / min_lot) * min_lot
                if max_shares:
                    qty = min(qty, max_shares)
                if qty > 0:
                    rqalpha.api.order_shares(oid, qty)
        elif qty_now > 0:
            rqalpha.api.order_shares(oid, -int(qty_now))

    def handle_bar(context, bar_dict):
        st = context.s
        c = float(bar_dict[oid].close)
        a12, a26 = 2.0 / (C.EMA_FAST + 1.0), 2.0 / (C.EMA_SLOW + 1.0)
        if st["fast"] is None:
            st["fast"] = st["slow"] = c
            st["prev_fast"] = st["prev_slow"] = c
        else:
            st["prev_fast"], st["prev_slow"] = st["fast"], st["slow"]
            st["fast"] += a12 * (c - st["fast"])
            st["slow"] += a26 * (c - st["slow"])
        if not use_analyser:
            last_value[0] = context.portfolio.total_value
        pos = context.portfolio.positions.get(oid)
        qty = pos.quantity if pos is not None else 0
        if qty == 0:
            if st["prev_fast"] < st["prev_slow"] and st["fast"] > st["slow"]:
                st["pending"] = "buy"
        elif st["prev_fast"] > st["prev_slow"] and st["fast"] < st["slow"]:
            st["pending"] = "sell"

    # RQAlpha's sys_analyser with record=True builds the native daily portfolio curve
    # (including total_value) and performance summary inside rqalpha.run_func.
    analyser_cfg = {"record": True, "output_file": None} if use_analyser else {"record": False}
    config = {
        "base": {
            "start_date": item["dates"][0],
            "end_date": item["dates"][-1],
            "frequency": "1d",
            "accounts": {"stock": C.INIT_CASH},
            "market": "CN",
            "data_bundle_path": ".",
            "round_price": True,
            "capital_gain_tax_rate": 0,
        },
        "extra": {"log_level": "error"},
        "mod": {
            "bench_ds_mod": {"enabled": True, "lib": "bench_ds_mod", "priority": 10},
            "sys_analyser": analyser_cfg,
            "sys_simulation": {
                "lib": "bench_sim_mod",
                "matching_type": "current_bar",
                "slippage": C.SLIPPAGE_RATE if cost else 0.0,
                "price_limit": False,
                "volume_limit": False,
                "inactive_limit": False,
            },
            "sys_transaction_cost": {
                "stock_commission_multiplier": (C.COMMISSION_RATE / 0.0008) if cost else 0.0,
                "stock_min_commission": 0,
                "tax_multiplier": 0,
            },
        },
    }
    result = rqalpha.run_func(config=config, init=init, handle_bar=handle_bar, open_auction=open_auction)
    trades = _RUN["trades"]
    fills = len(trades)
    round_trips = sum(1 for side in trades if side == SIDE.SELL)
    analyser = result.get("sys_analyser", {}) if use_analyser and isinstance(result, dict) else {}
    summary = dict(analyser.get("summary", {})) if analyser else {}
    perf_result = {"summary": summary} if perf else None
    curve_values = None
    if curve:
        portfolio = analyser.get("portfolio") if analyser else None
        if portfolio is not None and "total_value" in portfolio.columns:
            curve_values = [float(v) for v in portfolio["total_value"].tolist()]
        else:
            curve_values = []
    if summary.get("total_value") is not None:
        final_equity = float(summary["total_value"])
    elif curve_values:
        final_equity = float(curve_values[-1])
    else:
        final_equity = last_value[0]
    if item.get("dividend_data") is not None or item.get("split_data") is not None:
        final_equity = C.round_ex(final_equity, 2)
    return {
        "fills": fills,
        "round_trips": round_trips,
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
        metrics = _run_item(item, cost, curve, perf)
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
    args = C.parse_engine_args("RQAlpha per-stock EMA cross benchmark")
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
    payload["engine"] = "rqalpha"
    import importlib.metadata

    payload["rqalpha_version"] = importlib.metadata.version("rqalpha")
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
