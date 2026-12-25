"""Hikyuu multi-stock engine: analysis_sys_list_multi benchmark."""

import gc
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import common as C  # noqa: E402


METRIC_KEYS = ["Current Total Assets", "Total Closed Trades"]


def _make_proto(hk, cost):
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
    # Unified T+1 execution and A-share tick/lot rules (same as the hikyuu engine).
    proto.set_param("buy_delay", True)
    proto.set_param("sell_delay", True)
    proto.set_param("can_trade_when_high_eq_low", True)
    return proto


def prepare(max_stocks, cost=False, curve=False, perf=False, dividends=False):
    """curve/perf are handled natively: analysis_sys_list_multi runs the systems and
    builds the Performance statistics inside its C++ parallel loop (the perf scenario
    scope), and it never returns curves. The C++ prototype overload clones the prototype
    per stock inside the timed region. hikyuu always applies ex-rights/ex-dividend events;
    the dividends flag only controls the comparison engines."""
    t0 = time.perf_counter()
    hk, stocks, kdata_list, _calendar, meta = C.load_universe(max_stocks)
    load_sec = time.perf_counter() - t0

    proto = _make_proto(hk, bool(cost))
    query = hk.Query(hk.Datetime(C.START_DATE), hk.Datetime(C.END_DATE), hk.Query.DAY)
    return {
        "hk": hk,
        "stocks": stocks,
        "kdata_list": kdata_list,
        "query": query,
        "proto": proto,
        "cost": bool(cost),
        "perf": bool(perf),
    }, meta, load_sec, 0.0


def _run_multi(hk_stocks, query, sys_proto):
    from hikyuu.core import inner_analysis_sys_list
    import pandas as pd

    out = inner_analysis_sys_list(hk_stocks, query, sys_proto)
    names = ["证券代码", "证券名称"] + METRIC_KEYS
    return pd.DataFrame({name: out[name] for name in names})


def run_once(prepared):
    return _run_multi(prepared["stocks"], prepared["query"], prepared["proto"])


def extract_metrics(prepared, df):
    return {
        "fills": None,
        "round_trips": int(df["Total Closed Trades"].sum()),
        "final_equity": float(df["Current Total Assets"].sum()),
    }


def warmup(prepared):
    if prepared["stocks"]:
        _run_multi(
            prepared["stocks"][:1],
            prepared["query"],
            prepared["proto"],
        )


def main():
    args = C.parse_engine_args("Hikyuu analysis_sys_list_multi EMA cross benchmark")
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
        curve=False,
        perf=args.perf,
    )
    payload["engine"] = "hikyuu_multi"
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
