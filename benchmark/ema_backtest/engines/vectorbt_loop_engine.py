"""Vectorbt per-stock loop engine: EMA cross with one from_signals call per stock."""

import gc
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common as C  # noqa: E402
import vectorbt_engine as ve  # noqa: E402


FIELDS = ve.FIELDS


def prepare(max_stocks, cost=False, curve=False, perf=False, dividends=False):
    import pandas as pd

    prepared_panel, meta, load_sec, convert_sec = ve.prepare(
        max_stocks, cost=cost, curve=curve, perf=perf, dividends=dividends
    )
    frames = prepared_panel["frames"]
    per_stock = [
        pd.DataFrame({field: frames[field][code] for field in FIELDS})
        for code in meta["codes"]
    ]
    dates_by_code = prepared_panel.get("dates_by_code") or {}
    dates_list = [dates_by_code.get(code) for code in meta["codes"]]
    return {
        "per_stock": per_stock,
        "sizes": prepared_panel["sizes"],
        "max_shares": prepared_panel["max_shares"],
        "dates_list": dates_list,
        "events_by_code": prepared_panel.get("events_by_code"),
        "dividends": bool(dividends),
        "cost": bool(cost),
        "curve": bool(curve),
        "perf": bool(perf),
    }, meta, load_sec, convert_sec


def _portfolio_once(
    vbt,
    df,
    cost=False,
    curve=False,
    min_lot=None,
    max_shares=None,
    dates=None,
    events=None,
    dividends=False,
):
    import numpy as np
    import pandas as pd

    close = df["close"]
    open_ = df["open"]
    high = df["high"]
    low = df["low"]
    fees = C.COMMISSION_RATE if cost else 0.0
    if min_lot is None:
        min_lot = C.LOT_SIZE

    fast = close.ewm(span=C.EMA_FAST, adjust=False).mean()
    slow = close.ewm(span=C.EMA_SLOW, adjust=False).mean()

    # Unified T+1 execution: signal at close T, fill at open T+1; forbid same-bar exit.
    entries = ((fast.shift(1) < slow.shift(1)) & (fast > slow)).shift(1).fillna(False).astype(bool)
    exits = ((fast.shift(1) > slow.shift(1)) & (fast < slow)).shift(1).fillna(False).astype(bool)
    exits &= ~entries

    # Unified A-share 0.01 tick rounding + slippage clamp inside [low, high].
    price = ve._execution_price(open_, high, low, entries, exits, cost)
    close_arg = close
    price_arg = price
    fees_arg = fees
    if dividends and dates is not None and events:
        close_arr = close.to_numpy(dtype=float).copy()
        price_arr = price.to_numpy(dtype=float).copy()
        fees_arr = np.full(close_arr.shape, fees) if cost else None
        ve._adjust_column(
            close_arr,
            price_arr,
            fees_arr,
            entries.to_numpy(dtype=bool),
            exits.to_numpy(dtype=bool),
            dates,
            events,
            cost,
        )
        close_arg = pd.Series(close_arr, index=close.index)
        price_arg = pd.Series(price_arr, index=close.index)
        if fees_arr is not None:
            fees_arg = pd.Series(fees_arr, index=close.index)

    pf = vbt.Portfolio.from_signals(
        close_arg,
        entries,
        exits,
        price=price_arg,
        open=open_,
        high=high,
        low=low,
        size=float("inf"),
        size_granularity=min_lot,
        max_size=max_shares if max_shares is not None else float("inf"),
        init_cash=C.INIT_CASH,
        fees=fees_arg,
        slippage=0.0,
        freq=C.FREQ,
        group_by=True,
        cash_sharing=False,
    )
    if curve:
        curve = pf.value(group_by=False)
        return pf, curve
    return pf, None


def run_once(prepared):
    import vectorbt as vbt

    cost = prepared.get("cost", False)
    curve = prepared.get("curve", False)
    perf = prepared.get("perf", False)
    dates_list = prepared.get("dates_list") or [None] * len(prepared["per_stock"])
    events_list = prepared.get("events_by_code") or [None] * len(prepared["per_stock"])
    dividends = prepared.get("dividends", False)
    out = []
    perf_list = []
    caps = prepared.get("max_shares") or [None] * len(prepared["per_stock"])
    for df, size, cap, dates, events in zip(
        prepared["per_stock"], prepared["sizes"], caps, dates_list, events_list
    ):
        artifact = _portfolio_once(
            vbt,
            df,
            cost,
            curve,
            min_lot=size,
            max_shares=cap,
            dates=dates,
            events=events,
            dividends=dividends,
        )
        if perf:
            # Performance scenario: the full metrics table per stock inside the timed
            # region (vectorbt's native final statistics)
            perf_list.append(artifact[0].stats())
        out.append(artifact)
    if perf:
        prepared["perf_stats"] = perf_list
    return out


def extract_metrics(prepared, portfolios):
    fills = 0
    round_trips = 0
    final_equity = 0.0
    for pf, curve in portfolios:
        fills += int(pf.orders.count())
        round_trips += int((pf.trades.records_readable["Status"] == "Closed").sum())
        if curve is None:
            curve = pf.value(group_by=False)
        # ffill keeps the last valid value for delisted stocks
        final_equity += float(curve.ffill().iloc[-1])
    return {
        "fills": fills,
        "round_trips": round_trips,
        "final_equity": final_equity,
    }


def warmup(prepared):
    import vectorbt as vbt

    per_stock = prepared["per_stock"]
    if not per_stock:
        return
    dates_list = prepared.get("dates_list") or [None] * len(per_stock)
    events_list = prepared.get("events_by_code") or [None] * len(per_stock)
    caps = prepared.get("max_shares") or [None] * len(per_stock)
    _portfolio_once(
        vbt,
        per_stock[0],
        prepared.get("cost", False),
        prepared.get("curve", False),
        min_lot=prepared["sizes"][0],
        max_shares=caps[0],
        dates=dates_list[0],
        events=events_list[0],
        dividends=prepared.get("dividends", False),
    )


def main():
    args = C.parse_engine_args("Vectorbt per-stock loop EMA cross benchmark")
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
    payload["engine"] = "vectorbt_loop"
    import vectorbt as vbt

    payload["vectorbt_version"] = vbt.__version__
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
