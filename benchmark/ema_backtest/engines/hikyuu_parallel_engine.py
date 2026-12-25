"""Hikyuu parallel engine: parallel_run_sys_np batch benchmark."""

import gc
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import common as C  # noqa: E402


def _build_proto(hk, cost):
    if cost:
        tc = hk.TC_Fixed(
            commission=C.COMMISSION_RATE,
            lowest_commission=0.0,
            stamptax=0.0,
            per_lot=0.0,
            others=0.0,
        )
        sp = hk.SP_FixedPercent(C.SLIPPAGE_RATE)
    else:
        tc = hk.TC_Zero()
        sp = None
    tm = hk.crtTM(hk.Datetime(C.START_DATE), C.INIT_CASH, tc, "bench")
    kwargs = {
        "tm": tm,
        "sg": hk.SG_Cross(
            hk.EMA(hk.CLOSE(), C.EMA_FAST),
            hk.EMA(hk.CLOSE(), C.EMA_SLOW),
        ),
        "mm": hk.MM_FixedPercent(C.all_in_percent(bool(cost))),
    }
    if sp is not None:
        kwargs["sp"] = sp
    proto = hk.SYS_Simple(**kwargs)
    # Unified T+1 execution and A-share rules, same as the other hikyuu engines
    proto.set_param("buy_delay", True)
    proto.set_param("sell_delay", True)
    proto.set_param("can_trade_when_high_eq_low", True)
    return proto


def prepare(max_stocks, cost=False, curve=False, perf=False, dividends=False):
    # hikyuu's TradeManager always applies ex-rights/ex-dividend events; the flag only
    # controls the comparison engines.
    t0 = time.perf_counter()
    hk, stocks, kdata_list, calendar, meta = C.load_universe(max_stocks)
    load_sec = time.perf_counter() - t0

    # Systems are built once and reused across repeats via reset=True: the parallel run
    # APIs take a pre-built list and their timed region is the pure parallel execution
    proto = _build_proto(hk, bool(cost))
    sys_list = [proto.clone() for _ in stocks]
    for s, kd in zip(sys_list, kdata_list):
        s.to = kd

    query = hk.Query(hk.Datetime(C.START_DATE), hk.Datetime(C.END_DATE), hk.Query.DAY)
    # Unified performance-statistics cutoff (same as the hikyuu serial engine /
    # analysis_sys_list_multi calendar-last semantics)
    last_datetime = hk.Datetime(calendar[-1]) if calendar else None
    return {
        "hk": hk,
        "sys_list": sys_list,
        "kdata_list": kdata_list,
        "query": query,
        "cost": bool(cost),
        "curve": bool(curve),
        "perf": bool(perf),
        "last_datetime": last_datetime,
    }, meta, load_sec, 0.0


def run_once(prepared):
    hk = prepared["hk"]
    # Native curve output: parallel_run_sys_np directly returns the per-account daily
    # total-assets curve as a structured numpy ndarray (datetime, total_assets,
    # system_index), built inside the timed call without FundsRecord objects.
    curves = hk.parallel_run_sys_np(
        prepared["sys_list"],
        prepared["query"],
        reset=True,
        reset_all=False,
    )
    if prepared.get("curve", False):
        prepared["curve_stats"] = curves
    if prepared.get("perf", False):
        # Performance scenario: per-account full-key Performance statistics inside the
        # timed region, mirroring the hikyuu serial engine's statistics loop
        perf_list = []
        for s in prepared["sys_list"]:
            per = hk.Performance()
            per.statistics(s.tm, prepared["last_datetime"])
            perf_list.append(per)
        prepared["perf_stats"] = perf_list
    return prepared["sys_list"]


def extract_metrics(prepared, sys_list):
    hk = prepared["hk"]
    fills = 0
    round_trips = 0
    equity = 0.0
    for s, kd in zip(sys_list, prepared["kdata_list"]):
        tm = s.tm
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
        hk = prepared["hk"]
        hk.parallel_run_sys_np(
            prepared["sys_list"][:1],
            prepared["query"],
            reset=True,
            reset_all=False,
        )


def main():
    args = C.parse_engine_args("Hikyuu parallel_run_sys_np EMA cross benchmark")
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
    payload["engine"] = "hikyuu_parallel"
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
