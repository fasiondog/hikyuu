"""Hikyuu engine: EMA cross strategy via System/SG_Cross/EMA.

Same timing scope as hikyuu_parallel: systems are pre-built and bound to their KData in
prepare (outside the timed region); the timed region is the pure run loop with reset=True
reuse, so the serial/parallel comparison differs only in dispatch (loop vs thread pool).
"""
import gc
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import common as C  # noqa: E402


def _build_sys(hk, kd, cost=False):
    # All-in: MM_FixedPercent sizes the order from the full account cash (p floors the
    # commission reserve), and the hikyuu lot rule rounds it down to minTradeNumber.
    mm = hk.MM_FixedPercent(C.all_in_percent(cost))
    if cost:
        tc = hk.TC_Fixed(
            commission=C.COMMISSION_RATE,
            lowest_commission=0.0,
            stamptax=0.0,
            per_lot=0.0,
            others=0.0,
        )
        tm = hk.crtTM(hk.Datetime(C.START_DATE), C.INIT_CASH, tc, "bench")
        sys_ = hk.SYS_Simple(
            tm=tm,
            sg=hk.SG_Cross(hk.EMA(kd.close, C.EMA_FAST), hk.EMA(kd.close, C.EMA_SLOW)),
            mm=mm,
            sp=hk.SP_FixedPercent(C.SLIPPAGE_RATE),
        )
    else:
        tm = hk.crtTM(hk.Datetime(C.START_DATE), C.INIT_CASH, hk.TC_Zero(), "bench")
        sys_ = hk.SYS_Simple(
            tm=tm,
            sg=hk.SG_Cross(hk.EMA(kd.close, C.EMA_FAST), hk.EMA(kd.close, C.EMA_SLOW)),
            mm=mm,
        )
    # Unified T+1 execution: signal at close T, fill at T+1 open. Disable hikyuu's extra
    # one-price-board delay so all engines follow the same T+1-only execution rule.
    sys_.set_param("buy_delay", True)
    sys_.set_param("sell_delay", True)
    sys_.set_param("can_trade_when_high_eq_low", True)
    return sys_


def prepare(max_stocks, cost=False, curve=False, perf=False, dividends=False):
    # hikyuu's TradeManager always applies ex-rights/ex-dividend events; the flag only
    # controls the comparison engines.
    t0 = time.perf_counter()
    hk, stocks, kdata_list, calendar, meta = C.load_universe(max_stocks)
    load_sec = time.perf_counter() - t0
    sys_list = [_build_sys(hk, kd, cost) for kd in kdata_list]
    # Bind each system to its own KData so the query-based run overload can resolve the
    # stock (same binding step as the hikyuu_parallel engine's prepare)
    for sys_, kd in zip(sys_list, kdata_list):
        sys_.to = kd
    query = hk.Query(hk.Datetime(C.START_DATE), hk.Datetime(C.END_DATE), hk.Query.DAY)
    # Unified performance-statistics cutoff: the market calendar's last bar, matching
    # analysis_sys_list_multi's calendar-last semantics
    last_datetime = hk.Datetime(calendar[-1]) if calendar else None
    return {
        "hk": hk,
        "stocks": stocks,
        "kdata_list": kdata_list,
        "sys_list": sys_list,
        "query": query,
        "cost": bool(cost),
        "curve": bool(curve),
        "perf": bool(perf),
        "last_datetime": last_datetime,
    }, meta, load_sec, 0.0


def run_once(prepared):
    sys_list = prepared["sys_list"]
    query = prepared["query"]
    for sys_ in sys_list:
        sys_.run(query, True)
    if prepared.get("curve", False):
        # Asset-curve scenario: the per-account daily funds series is built inside the
        # timed region (mirrors what hikyuu batch curve interfaces pay for)
        for sys_, kd in zip(sys_list, prepared["kdata_list"]):
            sys_.tm.get_funds_list(kd.get_datetime_list())
    if prepared.get("perf", False):
        # Performance scenario: full-key Performance statistics per account inside the
        # timed region (same scope as analysis_sys_list_multi's inner C++ loop)
        perf_list = []
        for sys_ in sys_list:
            per = prepared["hk"].Performance()
            per.statistics(sys_.tm, prepared["last_datetime"])
            perf_list.append(per)
        prepared["perf_stats"] = perf_list
    return sys_list


def extract_metrics(prepared, sys_list):
    hk = prepared["hk"]
    fills = 0
    round_trips = 0
    equity = 0.0
    for sys_, kd in zip(sys_list, prepared["kdata_list"]):
        tm = sys_.tm
        for tr in tm.get_trade_list():
            if tr.business == hk.BUSINESS.BUY or tr.business == hk.BUSINESS.SELL:
                fills += 1
                if tr.business == hk.BUSINESS.SELL:
                    round_trips += 1
        per = hk.Performance()
        per.statistics(tm, prepared["last_datetime"])
        equity += float(per["Current Total Assets"])
    return {"fills": fills, "round_trips": round_trips, "final_equity": equity}


def warmup(prepared):
    if prepared["sys_list"]:
        prepared["sys_list"][0].run(prepared["query"], True)


def main():
    args = C.parse_engine_args("Hikyuu EMA cross benchmark")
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
    payload["engine"] = "hikyuu"
    import hikyuu

    payload["hikyuu_version"] = hikyuu.__version__
    payload["engine_dividends"] = True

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
