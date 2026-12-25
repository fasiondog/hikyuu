"""Vectorbt engine: EMA cross strategy on a full OHLCV frame converted from hikyuu KData."""

import bisect
import gc
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import common as C  # noqa: E402


FIELDS = ("open", "high", "low", "close", "volume", "amount")


def _to_vbt_frames(kdata_list, codes, collect_dates=False):
    import pandas as pd

    columns = {field: {} for field in FIELDS}
    dates_by_code = {} if collect_dates else None
    for code, kd in zip(codes, kdata_list):
        df = kd.to_df()
        # Positional alignment: each column holds the stock's own bar sequence, left-aligned
        # on a shared row axis. Calendar alignment would shift signal/execution timing for
        # stocks with suspensions (hikyuu executes T+1 on the stock's next own trading day,
        # a calendar-aligned panel would try the next calendar row and miss the fill).
        for field in FIELDS:
            if field not in df.columns:
                raise RuntimeError(f"KData.to_df missing field: {field}")
            columns[field][code] = df[field].astype(float).reset_index(drop=True)
        if collect_dates:
            import numpy as np

            dt = pd.to_datetime(df["datetime"])
            dates_by_code[code] = dt.to_numpy().astype("datetime64[D]").astype(np.int64)
    frames = {}
    for field in FIELDS:
        frames[field] = pd.DataFrame(columns[field])
    return frames, dates_by_code


def _load_events_by_code(hk, stocks):
    import numpy as np
    import pandas as pd

    result = []
    for stock in stocks:
        events = []
        for date_text, bonus, gift, suogu in C.stock_weight_events(hk, stock):
            day = int(np.datetime64(pd.Timestamp(date_text).date(), "D").astype(np.int64))
            events.append((day, bonus, gift, suogu))
        events.sort(key=lambda item: item[0])
        result.append(events)
    return result


def prepare(max_stocks, cost=False, curve=False, perf=False, dividends=False):
    t0 = time.perf_counter()
    hk, stocks, kdata_list, _calendar, meta = C.load_universe(max_stocks)
    load_sec = time.perf_counter() - t0

    t1 = time.perf_counter()
    frames, dates_by_code = _to_vbt_frames(kdata_list, meta["codes"], collect_dates=True)
    # Per-column minimum trading unit DataFrame (STAR market 200, others 100). vectorbt
    # needs an array_like aligned with close; built here (outside timing).
    import numpy as np
    import pandas as pd

    close = frames["close"]
    sizes = [C.min_trade_unit(st) for st in stocks]
    max_shares = [C.max_order_shares(st) for st in stocks]
    n_rows = close.shape[0]
    size_arr = np.empty((n_rows, len(sizes)), dtype=float)
    max_arr = np.empty((n_rows, len(max_shares)), dtype=float)
    for j, (size, cap) in enumerate(zip(sizes, max_shares)):
        size_arr[:, j] = size
        max_arr[:, j] = cap
    size_panel = pd.DataFrame(size_arr, index=close.index, columns=close.columns)
    max_size_panel = pd.DataFrame(max_arr, index=close.index, columns=close.columns)
    events_by_code = _load_events_by_code(hk, stocks) if dividends else []
    convert_sec = time.perf_counter() - t1
    return {
        "frames": frames,
        "size_panel": size_panel,
        "max_size_panel": max_size_panel,
        "sizes": sizes,
        "max_shares": max_shares,
        "codes": meta["codes"],
        "dates_by_code": dates_by_code,
        "events_by_code": events_by_code,
        "dividends": bool(dividends),
        "cost": bool(cost),
        "curve": bool(curve),
        "perf": bool(perf),
    }, meta, load_sec, convert_sec


def _round_tick(value):
    import numpy as np

    return np.floor(value * 100.0 + 0.5 + 1e-9) / 100.0


def _execution_price(open_, high, low, entries, exits, cost):
    base = _round_tick(open_).clip(lower=low, upper=high)
    if not cost:
        return base
    buy = _round_tick(open_ * (1.0 + C.SLIPPAGE_RATE))
    buy = buy.clip(lower=low, upper=high)
    sell = _round_tick(open_ * (1.0 - C.SLIPPAGE_RATE))
    sell = sell.clip(lower=low, upper=high)
    price = base.where(~exits, sell)
    return price.where(~entries, buy)


def _adjust_column(close_col, price_col, fees_col, entries_col, exits_col, dates, events, cost):
    """Apply the ex-rights/ex-dividend events to one column's close/execution price.

    close_col holds the raw close and is rewritten to the holding-period equivalent
    G * close + D (G: cumulative share factor, D: cumulative cash dividend per original
    share), so the position value matches the hikyuu ledger. On an exit bar the order
    price becomes G * raw_sell_price + D, and the fee cell is scaled to charge commission
    only on the G * raw_sell_price turnover (not on the cash dividend part).
    """
    import numpy as np

    n = len(dates)
    entry_idx = np.flatnonzero(entries_col[:n])
    exit_idx = np.flatnonzero(exits_col[:n])
    if len(entry_idx) == 0:
        return
    ev_days = [ev[0] for ev in events]
    xi = 0
    for a in entry_idx:
        while xi < len(exit_idx) and exit_idx[xi] <= a:
            xi += 1
        if xi < len(exit_idx):
            b = int(exit_idx[xi])
            xi += 1
        else:
            b = n - 1
        start_day = int(dates[a])
        end_day = int(dates[b])
        lo = bisect.bisect_right(ev_days, start_day)
        hi = bisect.bisect_right(ev_days, end_day)
        if lo >= hi:
            continue
        g = 1.0
        d = 0.0
        seg_start = a
        seg_dates = dates[a: b + 1]
        for idx in range(lo, hi):
            ev_day, bonus, gift, suogu = events[idx]
            k = a + int(np.searchsorted(seg_dates, ev_day, side="left"))
            if k > b:
                break
            if seg_start < k and (g != 1.0 or d != 0.0):
                close_col[seg_start:k] = g * close_col[seg_start:k] + d
            if bonus != 0.0:
                d += g * bonus * 0.1
            if gift != 0.0:
                g *= 1.0 + gift / 10.0
            if suogu > 0.0:
                g *= suogu
            seg_start = k
        if seg_start <= b and (g != 1.0 or d != 0.0):
            close_col[seg_start: b + 1] = g * close_col[seg_start: b + 1] + d
        if exits_col[b]:
            raw_sell = price_col[b]
            effective = g * raw_sell + d
            price_col[b] = effective
            if cost and fees_col is not None and effective != 0.0:
                fees_col[b] = C.COMMISSION_RATE * (g * raw_sell) / effective


def _dividend_arrays(prepared, close, price, entries, exits, cost):
    import numpy as np
    import pandas as pd

    close_np = close.to_numpy(dtype=float)
    price_np = price.to_numpy(dtype=float)
    close_adj = close_np.copy()
    price_adj = price_np.copy()
    fees_np = np.full(close_np.shape, C.COMMISSION_RATE) if cost else None
    entries_np = entries.to_numpy(dtype=bool)
    exits_np = exits.to_numpy(dtype=bool)
    dates_by_code = prepared.get("dates_by_code") or {}
    events_by_code = prepared.get("events_by_code") or []
    for j, code in enumerate(prepared["codes"]):
        dates = dates_by_code.get(code)
        if dates is None or j >= len(events_by_code) or not events_by_code[j]:
            continue
        n = len(dates)
        _adjust_column(
            close_adj[:n, j],
            price_adj[:n, j],
            fees_np[:n, j] if fees_np is not None else None,
            entries_np[:n, j],
            exits_np[:n, j],
            dates,
            events_by_code[j],
            cost,
        )
    index, columns = close.index, close.columns
    close_out = pd.DataFrame(close_adj, index=index, columns=columns)
    price_out = pd.DataFrame(price_adj, index=index, columns=columns)
    fees_out = (
        pd.DataFrame(fees_np, index=index, columns=columns)
        if fees_np is not None
        else 0.0
    )
    return close_out, price_out, fees_out


def _portfolio_once(vbt, prepared):
    frames = prepared["frames"]
    close = frames["close"]
    open_ = frames["open"]
    high = frames["high"]
    low = frames["low"]
    cost = prepared.get("cost", False)
    fees = C.COMMISSION_RATE if cost else 0.0

    # Same recursive EMA definition as hikyuu EMA / pandas ewm (seed with first close).
    fast = close.ewm(span=C.EMA_FAST, adjust=False).mean()
    slow = close.ewm(span=C.EMA_SLOW, adjust=False).mean()

    # Unified T+1 execution: cross at close of bar t, fill at open of bar t+1; no exit on the
    # same execution bar as an entry (shares bought at T+1 are sellable from T+2 onward).
    entries = ((fast.shift(1) < slow.shift(1)) & (fast > slow)).shift(1).fillna(False).astype(bool)
    exits = ((fast.shift(1) > slow.shift(1)) & (fast < slow)).shift(1).fillna(False).astype(bool)
    exits &= ~entries

    # A-share tick rounding (0.01) and slippage clamped to [low, high], applied explicitly so
    # vectorbt/native slippage does not bypass the unified tick rule.
    price = _execution_price(open_, high, low, entries, exits, cost)
    if prepared.get("dividends", False):
        close_arg, price_arg, fees_arg = _dividend_arrays(
            prepared, close, price, entries, exits, cost
        )
    else:
        close_arg, price_arg, fees_arg = close, price, fees

    pf = vbt.Portfolio.from_signals(
        close_arg,
        entries,
        exits,
        price=price_arg,
        open=open_,
        high=high,
        low=low,
        size=float("inf"),
        size_granularity=prepared["size_panel"],
        max_size=prepared["max_size_panel"],
        init_cash=C.INIT_CASH,
        fees=fees_arg,
        slippage=0.0,
        freq=C.FREQ,
        group_by=True,
        cash_sharing=False,
    )
    if prepared.get("curve", False):
        # Asset-curve scenario: the per-stock daily equity curve is built inside the timed
        # region, matching the per-account FundsList that hikyuu curve interfaces pay for
        curve = pf.value(group_by=False)
        return pf, curve
    return pf, None


def run_once(prepared):
    import vectorbt as vbt

    artifact = _portfolio_once(vbt, prepared)
    if prepared.get("perf", False):
        # Performance scenario: the full metrics table is computed inside the timed
        # region (vectorbt's native final statistics)
        prepared["perf_stats"] = artifact[0].stats()
    return artifact


def extract_metrics(prepared, artifact):
    pf, curve = artifact
    fills = int(pf.orders.count())
    trades = pf.trades.records_readable
    round_trips = int((trades["Status"] == "Closed").sum())
    if curve is None:
        # Metrics extraction is outside the timed region in both scenarios; ffill keeps the
        # last valid value for delisted stocks (data ends before the calendar does)
        curve = pf.value(group_by=False)
    final_equity = float(curve.ffill().iloc[-1].sum())
    return {
        "fills": fills,
        "round_trips": round_trips,
        "final_equity": final_equity,
    }


def warmup(prepared):
    import vectorbt as vbt

    if prepared["frames"]["close"].shape[1] == 0:
        return
    # Warm up on the full panel so the Numba kernel is compiled for the exact benchmark shape.
    _portfolio_once(vbt, prepared)


def main():
    args = C.parse_engine_args("Vectorbt EMA cross benchmark")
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
    payload["engine"] = "vectorbt"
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
