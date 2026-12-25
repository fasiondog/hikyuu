"""RQAlpha batch engine: EMA cross on one run_func event loop with all stocks."""

import gc
import statistics
import sys
import time
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import common as C  # noqa: E402
import rqalpha_engine as re_  # noqa: E402

import rqalpha  # noqa: E402
from rqalpha.const import SIDE  # noqa: E402
from rqalpha.core.events import EVENT  # noqa: E402
from rqalpha.interface import AbstractMod  # noqa: E402
from rqalpha.model.instrument import Instrument  # noqa: E402


class MultiMemDataSource(re_.MemDataSource):
    """Multi-stock in-memory daily bars sharing the union trading calendar."""

    def __init__(self, instruments, bars_by_oid, calendar, dividends_by_oid=None, splits_by_oid=None):
        import pandas as pd

        self._instruments = instruments
        self._by_oid = {ins.order_book_id: ins for ins in instruments}
        self._by_symbol = {ins.symbol: ins for ins in instruments}
        self._bounds = bars_by_oid
        self._dividends_by_oid = dividends_by_oid or {}
        self._splits_by_oid = splits_by_oid or {}
        self._calendar = pd.DatetimeIndex(pd.to_datetime(calendar))
        self._start = calendar[0]
        self._end = calendar[-1]

    def get_instruments(self, id_or_syms=None, types=None):
        if id_or_syms is not None:
            for x in id_or_syms:
                ins = self._by_oid.get(x) or self._by_symbol.get(x)
                if ins is not None:
                    yield ins
            return
        for ins in self._instruments:
            if types is None or ins.type in types:
                yield ins

    def get_dividend(self, instrument):
        return self._dividends_by_oid.get(instrument.order_book_id)

    def get_split(self, instrument):
        return self._splits_by_oid.get(instrument.order_book_id)


def _install_trade_mod():
    """Register a mod that mirrors fills into the per-stock virtual cash ledgers."""
    if "bench_trade_mod" in sys.modules:
        return
    mod = types.ModuleType("bench_trade_mod")
    mod.__config__ = {"enabled": True, "priority": 20}

    class TradeMod(AbstractMod):
        def start_up(self, env, cfg):
            def on_trade(ev):
                st = re_._RUN.get("state")
                if st is None:
                    return
                t = ev.trade
                i = st["idx"].get(t.order_book_id)
                if i is None:
                    return
                qty = int(t.last_quantity)
                val = float(t.last_price) * qty
                fee = float(t.commission) + float(t.tax)
                if t.side == SIDE.BUY:
                    st["cash"][i] -= val + fee
                    st["qty"][i] += qty
                else:
                    st["cash"][i] += val - fee
                    st["qty"][i] -= qty

            env.event_bus.add_listener(EVENT.TRADE, on_trade)

        def tear_down(self, code, exception=None):
            pass

    mod.load_mod = lambda: TradeMod()
    sys.modules["bench_trade_mod"] = mod


def _make_state(n):
    return {
        "fast": [None] * n,
        "slow": [None] * n,
        "prev_fast": [None] * n,
        "prev_slow": [None] * n,
        "pending": [None] * n,
        "cash": [C.INIT_CASH] * n,
        "qty": [0] * n,
        "dividend_state": [C.new_dividend_state() for _ in range(n)],
    }


def _build_multi(items):
    instruments = []
    bars_by_oid = {}
    buy_px_by_oid = {}
    close_by_oid = {}
    lots = []
    caps = []
    oids = []
    day_events = {}
    dividend_by_oid = {}
    split_by_oid = {}
    events_by_oid = {}
    all_dates = set()
    for i, item in enumerate(items):
        oid = item["oid"]
        instruments.append(item["instrument"])
        bars_by_oid[oid] = item["bars"]
        buy_px_by_oid[oid] = item["buy_px"]
        close_by_oid[oid] = item["bars"]["close"]
        lots.append(item["min_lot"])
        caps.append(item["max_shares"])
        oids.append(oid)
        dividend_by_oid[oid] = item.get("dividend_data")
        split_by_oid[oid] = item.get("split_data")
        events_by_oid[oid] = item.get("events") or []
        for j, d in enumerate(item["dates"]):
            day_events.setdefault(d, []).append((i, j))
        all_dates.update(item["dates"])
    if items:
        calendar = sorted(all_dates)
    else:
        import datetime as dt

        calendar = [dt.date(2000, 1, 1)]
    return {
        "instruments": instruments,
        "bars_by_oid": bars_by_oid,
        "buy_px_by_oid": buy_px_by_oid,
        "close_by_oid": close_by_oid,
        "lots": lots,
        "caps": caps,
        "oids": oids,
        "idx": {oid: i for i, oid in enumerate(oids)},
        "day_events": day_events,
        "events_by_oid": events_by_oid,
        "calendar": calendar,
        "ds": MultiMemDataSource(
            instruments, bars_by_oid, calendar, dividend_by_oid, split_by_oid
        ),
    }


def prepare(max_stocks, cost=False, curve=False, perf=False, dividends=False):
    re_._install_mods()
    _install_trade_mod()
    t0 = time.perf_counter()
    hk, stocks, kdata_list, _calendar, meta = C.load_universe(max_stocks)
    load_sec = time.perf_counter() - t0

    t1 = time.perf_counter()
    items = []
    events_by_stock = C.load_dividend_events(hk, stocks, dividends)
    for j, (stock, kd) in enumerate(zip(stocks, kdata_list)):
        bars, dates, buy_px = re_._build_bars(kd, cost)
        min_lot = C.min_trade_unit(stock)
        spec = re_._instrument_spec(stock, min_lot)
        events = events_by_stock[j] if events_by_stock is not None else None
        dividend_data, split_data = re_._event_arrays(events)
        items.append(
            {
                "oid": spec["order_book_id"],
                "instrument": Instrument(spec),
                "bars": bars,
                "dates": dates,
                "buy_px": buy_px,
                "min_lot": min_lot,
                "max_shares": C.max_order_shares(stock),
                "events": events,
                "dividend_data": dividend_data,
                "split_data": split_data,
            }
        )
    multi = _build_multi(items)
    convert_sec = time.perf_counter() - t1
    return {
        "items": items,
        "multi": multi,
        "dividends": bool(dividends),
        "cost": bool(cost),
        "curve": bool(curve),
        "perf": bool(perf),
    }, meta, load_sec, convert_sec


def _run_batch(prepared, multi, items, cost, curve, perf):
    n = len(items)
    state = _make_state(n)
    state["idx"] = multi["idx"]
    day_events = multi["day_events"]
    buy_px_by_oid = multi["buy_px_by_oid"]
    close_by_oid = multi["close_by_oid"]
    oids = multi["oids"]
    lots = multi["lots"]
    caps = multi["caps"]
    calendar = multi["calendar"]
    pct = C.all_in_percent(cost)
    dividends = bool(prepared.get("dividends", False))
    events_by_oid = multi.get("events_by_oid") or {}

    re_._RUN["ds"] = multi["ds"]
    re_._RUN["trades"] = []
    re_._RUN["state"] = state

    def init(context):
        context.s = state

    def open_auction(context, bar_dict):
        st = context.s
        today = context.now.date()
        evs = day_events.get(today)
        if not evs:
            return
        for i, j in evs:
            if dividends:
                ev = events_by_oid.get(oids[i])
                if ev:
                    st["cash"][i], st["qty"][i] = re_.apply_dividend_events(
                        st["cash"][i],
                        st["qty"][i],
                        st["dividend_state"][i],
                        ev,
                        today,
                    )
            side = st["pending"][i]
            if side is None:
                continue
            st["pending"][i] = None
            if side == "buy":
                if st["qty"][i] == 0:
                    price = buy_px_by_oid[oids[i]][j]
                    qty = int(st["cash"][i] * pct / price / lots[i]) * lots[i]
                    if caps[i]:
                        qty = min(qty, caps[i])
                    if qty > 0:
                        rqalpha.api.order_shares(oids[i], qty)
                        if dividends:
                            st["dividend_state"][i]["entry_date"] = today
            elif side == "sell":
                if st["qty"][i] > 0:
                    rqalpha.api.order_shares(oids[i], -int(st["qty"][i]))
                    if dividends:
                        st["dividend_state"][i]["entry_date"] = None

    def handle_bar(context, bar_dict):
        st = context.s
        evs = day_events.get(context.now.date())
        if not evs:
            return
        a12, a26 = 2.0 / (C.EMA_FAST + 1.0), 2.0 / (C.EMA_SLOW + 1.0)
        for i, j in evs:
            c = float(close_by_oid[oids[i]][j])
            if st["fast"][i] is None:
                st["fast"][i] = st["slow"][i] = c
                st["prev_fast"][i] = st["prev_slow"][i] = c
            else:
                st["prev_fast"][i], st["prev_slow"][i] = st["fast"][i], st["slow"][i]
                st["fast"][i] += a12 * (c - st["fast"][i])
                st["slow"][i] += a26 * (c - st["slow"][i])
            if st["qty"][i] == 0:
                if st["prev_fast"][i] < st["prev_slow"][i] and st["fast"][i] > st["slow"][i]:
                    st["pending"][i] = "buy"
            elif st["prev_fast"][i] > st["prev_slow"][i] and st["fast"][i] < st["slow"][i]:
                st["pending"][i] = "sell"

    # RQAlpha's sys_analyser with record=True builds the native daily portfolio curve
    # and performance summary inside rqalpha.run_func.
    analyser_cfg = {"record": True, "output_file": None} if (perf or curve) else {"record": False}
    config = {
        "base": {
            "start_date": calendar[0],
            "end_date": calendar[-1],
            "frequency": "1d",
            "accounts": {"stock": C.INIT_CASH * n},
            "market": "CN",
            "data_bundle_path": ".",
            "round_price": True,
            "capital_gain_tax_rate": 0,
        },
        "extra": {"log_level": "error"},
        "mod": {
            "bench_ds_mod": {"enabled": True, "lib": "bench_ds_mod", "priority": 10},
            "bench_trade_mod": {"enabled": True, "lib": "bench_trade_mod", "priority": 20},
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
    result = rqalpha.run_func(
        config=config, init=init, handle_bar=handle_bar, open_auction=open_auction
    )
    trades = re_._RUN["trades"]
    fills = len(trades)
    round_trips = sum(1 for side in trades if side == SIDE.SELL)
    analyser = (
        result.get("sys_analyser", {})
        if (perf or curve) and isinstance(result, dict)
        else {}
    )
    summary = dict(analyser.get("summary", {})) if analyser else {}
    perf_result = {"summary": summary} if perf else None
    curves = []
    if curve:
        portfolio = analyser.get("portfolio") if analyser else None
        if portfolio is not None and "total_value" in portfolio.columns:
            curves = [float(v) for v in portfolio["total_value"].tolist()]
    if summary.get("total_value") is not None:
        final_equity = float(summary["total_value"])
    elif curves:
        final_equity = float(curves[-1])
    elif dividends:
        final_equity = sum(
            C.round_ex(
                state["cash"][i]
                + state["qty"][i] * float(close_by_oid[oids[i]][-1]),
                2,
            )
            for i in range(n)
        )
        final_equity = C.round_ex(final_equity, 2)
    else:
        final_equity = sum(
            state["cash"][i] + state["qty"][i] * float(close_by_oid[oids[i]][-1])
            for i in range(n)
        )
    return {
        "fills": fills,
        "round_trips": round_trips,
        "final_equity": final_equity,
        "curves": curves,
        "perf": perf_result,
    }


def run_once(prepared):
    artifacts = _run_batch(
        prepared,
        prepared["multi"],
        prepared["items"],
        prepared.get("cost", False),
        prepared.get("curve", False),
        prepared.get("perf", False),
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
            "multi": _build_multi([item]),
            "curve": False,
            "perf": False,
        }
    )
    _run_batch(
        subset,
        subset["multi"],
        subset["items"],
        subset.get("cost", False),
        False,
        False,
    )


def main():
    args = C.parse_engine_args("RQAlpha batch EMA cross benchmark")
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
    payload["engine"] = "rqalpha_batch"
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
