"""vnpy batch engine: serial BacktestingEngine per stock (vnpy CTA has no multi-instrument engine)."""

import gc
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import common as C  # noqa: E402
import vnpy_engine as ve  # noqa: E402


def prepare(max_stocks, cost=False, curve=False, perf=False, dividends=False):
    return ve.prepare(max_stocks, cost=cost, curve=curve, perf=perf, dividends=dividends)


def run_once(prepared):
    return ve.run_once(prepared)


def extract_metrics(prepared, artifacts):
    return ve.extract_metrics(prepared, artifacts)


def warmup(prepared):
    return ve.warmup(prepared)


def main():
    args = C.parse_engine_args("vnpy batch EMA cross benchmark")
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
    payload["engine"] = "vnpy_batch"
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
