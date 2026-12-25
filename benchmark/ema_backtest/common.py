"""Shared configuration and helpers for the EMA cross backtest benchmark."""

import gc
import hashlib
import json
import os
import sys
import threading
import time
from pathlib import Path

BENCH_DIR = Path(__file__).resolve().parent
REPO_ROOT = BENCH_DIR.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Unified strategy parameters shared by every engine.
EMA_FAST = 12
EMA_SLOW = 26
LOT_SIZE = 100  # A-share minimum trading unit: 1 lot = 100 shares


def min_trade_unit(stock):
    """Board-wise minimum trading unit: STAR market (688/689) 200 shares, others 100.

    Mirrors the hikyuu Stock.min_trade_number property so every engine applies the same
    per-board lot rule.
    """
    minimum = int(round(float(stock.min_trade_number)))
    lots = max(1, (minimum + LOT_SIZE - 1) // LOT_SIZE)
    return lots * LOT_SIZE


def max_order_shares(stock):
    """Single-order share cap from hikyuu Stock.max_trade_number (A-share: 1,000,000)."""
    return int(round(float(stock.max_trade_number)))


def all_in_percent(cost):
    """MM_FixedPercent p matching the all-in sizing of the other engines.

    number = floor(cash * p / price / lot) * lot; p = 1 / (1 + commission) keeps
    price * number * (1 + commission) <= cash, identical to vectorbt's all-in buy sizing.
    """
    return 1.0 / (1.0 + COMMISSION_RATE) if cost else 1.0


def execution_prices(open_px, high_px, low_px, cost):
    """T+1 open execution price arrays: proportional slippage, 0.01 tick, [low, high] clamp."""
    import numpy as np

    rate = SLIPPAGE_RATE if cost else 0.0

    def _price(raw):
        rounded = np.floor(raw * 100.0 + 0.5 + 1e-9) / 100.0
        return np.minimum(np.maximum(rounded, low_px), high_px)

    return _price(open_px * (1.0 + rate)), _price(open_px * (1.0 - rate))


def stock_weight_events(hk, stock, start=None, end=None):
    """Nonzero ex-rights/ex-dividend events of one stock in the test window.

    Returns tuples (date_text, bonus, gift_plus_increasement, suogu), matching the fields
    hikyuu's TradeManager::updateWithWeight consumes. Zero-only events are skipped like hikyuu.
    """
    start = START_DATE if start is None else start
    end = END_DATE if end is None else end
    events = []
    for weight in stock.get_weight(hk.Datetime(start), hk.Datetime(end)):
        bonus = float(weight.bonus)
        gift = float(weight.count_as_gift) + float(weight.increasement)
        suogu = float(weight.suogu)
        if bonus == 0.0 and gift == 0.0 and suogu == 0.0:
            continue
        events.append((str(weight.datetime), bonus, gift, suogu))
    events.sort(key=lambda item: item[0])
    return events


def load_dividend_events(hk, stocks, enabled):
    """Per-stock ex-rights/ex-dividend event lists with datetime.date keys.

    Returns None when emulation is disabled (raw bars), otherwise one event list per stock.
    """
    import datetime

    if not enabled:
        return None
    result = []
    for stock in stocks:
        events = []
        for date_text, bonus, gift, suogu in stock_weight_events(hk, stock):
            event_date = datetime.date.fromisoformat(str(date_text)[:10])
            events.append((event_date, bonus, gift, suogu))
        result.append(events)
    return result


def round_ex(value, ndigits=2):
    """Round half away from zero like hikyuu roundEx (default account precision 2)."""
    import math

    factor = 10.0 ** ndigits
    scaled = value * factor
    if ndigits < 0:
        eps = min(abs(scaled) * 2.220446049250313e-16 * 4.0, 0.25)
    else:
        eps = min(1e-10 * factor, 1e-6)
    if scaled >= 0.0:
        return math.floor(scaled + 0.5 + eps) / factor
    return math.ceil(scaled - 0.5 - eps) / factor


def new_dividend_state():
    return {"ptr": 0, "entry_date": None}


def apply_dividend_events(cash, qty, state, events, today):
    """Apply hikyuu TradeManager::updateWithWeight events in (entry_date, today].

    The event frontier advances every bar (flat periods included) so events dated on or
    before the entry date are skipped; events dated on the entry day itself never apply
    to a new position bought at that day's open, while an event dated on the sell day is
    applied to the old position before the all-out sale (hikyuu updates before selling).
    """
    import math

    if not events or state is None:
        return cash, qty
    i = state["ptr"]
    n = len(events)
    entry_date = state.get("entry_date")
    while i < n and events[i][0] <= today:
        event_date, bonus, gift, suogu = events[i]
        i += 1
        if entry_date is None or event_date <= entry_date or qty <= 0.0:
            continue
        if bonus != 0.0:
            amount = round_ex(qty * bonus * 0.1, 2)
            if amount != 0.0:
                cash = round_ex(cash + amount, 2)
        if gift != 0.0:
            qty += (qty / 10.0) * gift
        if suogu > 0.0:
            old_qty = qty
            scaled = old_qty * suogu
            if scaled < old_qty:
                qty = float(math.ceil(scaled))
            elif scaled > old_qty:
                qty = float(math.floor(scaled))
    state["ptr"] = i
    return cash, qty


def dividend_entry(state, today):
    if state is not None:
        state["entry_date"] = today


def dividend_exit(state):
    if state is not None:
        state["entry_date"] = None


def ledger_buy_cash(cash, price, qty, cost):
    """Hikyuu TradeManager buy cash update: 0.01 money/fee/cash rounding."""
    money = round_ex(price * qty, 2)
    fee = round_ex(price * qty * COMMISSION_RATE, 2) if cost else 0.0
    return round_ex(cash - money - fee, 2)


def ledger_buy(cash, price, pct, min_lot, max_shares, cost):
    """Hikyuu TradeManager buy sizing/cash ledger: lot floor, 0.01 cash/money/fee rounding."""
    qty = int(cash * pct / price / min_lot) * min_lot
    if max_shares:
        qty = min(qty, max_shares)
    if qty <= 0:
        return cash, 0
    return ledger_buy_cash(cash, price, qty, cost), qty


def ledger_sell(cash, qty, price, cost):
    """Hikyuu TradeManager sell cash ledger with 0.01 money/fee/cash rounding."""
    money = round_ex(price * qty, 2)
    fee = round_ex(price * qty * COMMISSION_RATE, 2) if cost else 0.0
    cash = round_ex(cash + money - fee, 2)
    return cash


def ledger_equity(cash, qty, last_close):
    return round_ex(cash + qty * last_close, 2)


INIT_CASH = 1_000_000.0
# Cost scenario: commission 0.03% on both sides of turnover; slippage 0.02% per side
# (buy price = planned price * (1 + rate), sell price = planned price * (1 - rate)).
COMMISSION_RATE = 0.0003
SLIPPAGE_RATE = 0.0002
START_DATE = 20150101
END_DATE = 20241231
FREQ = "1D"

# Stock types: A share, ChiNext, STAR, BSE.
STOCK_TYPES = (1, 8, 9, 11)

DEFAULT_STOCKS = 100
DEFAULT_SIZES = (100, 500, 1000, 3000, 5000)
DEFAULT_REPEATS = 3
DEFAULT_RUNTIME_DIR = BENCH_DIR / ".runtime"
DEFAULT_RESULTS_FILE = BENCH_DIR / "results" / "results.json"
DEFAULT_REPORT_DIR = BENCH_DIR

RESULT_PREFIX = "RESULT_JSON:"


def system_config_path():
    return Path.home() / ".hikyuu" / "hikyuu.ini"


def init_hikyuu():
    """Import hikyuu.interactive with the system config and wait for preload completion."""
    import hikyuu.interactive as hk

    sm = hk.sm
    sm.wait_data_ready()
    if not sm.data_ready:
        raise RuntimeError("hikyuu system data preload is not ready")
    return hk


def manifest_path():
    return DEFAULT_RUNTIME_DIR / f"universe_{START_DATE}_{END_DATE}.json"


def _manifest_source():
    """Identify the system hikyuu config/data source used to build the manifest."""
    config_path = system_config_path()
    try:
        digest = hashlib.sha256(config_path.read_bytes()).hexdigest()[:16]
    except OSError as exc:
        raise RuntimeError(
            f"Cannot read system hikyuu config: {config_path} (run hikyuu.interactive first)"
        ) from exc
    return f"system-hikyuu.interactive:{config_path.resolve()}:{digest}"


def _balanced_order(stocks_sorted):
    """Interleave markets so every prefix contains a balanced market mix."""
    by_market = {}
    for stock in stocks_sorted:
        by_market.setdefault(stock.market, []).append(stock)
    lists = [by_market[m] for m in sorted(by_market)]
    result = []
    idx = [0] * len(lists)
    while True:
        progressed = False
        for i, items in enumerate(lists):
            if idx[i] < len(items):
                result.append(items[idx[i]])
                idx[i] += 1
                progressed = True
        if not progressed:
            break
    return result


def _build_manifest(hk, sm, stocks_sorted, query, calendar):
    """List every valid stock with at least one bar in the window (relaxed coverage)."""
    full = []
    for stock in stocks_sorted:
        kd = stock.get_kdata(query)
        if len(kd) > 0:
            full.append(stock)
    ordered = _balanced_order(full)
    codes = [f"{s.market}{s.code}" for s in ordered]
    data = {
        "start_date": START_DATE,
        "end_date": END_DATE,
        "source": _manifest_source(),
        "calendar_bars": len(calendar),
        "first_date": calendar[0][:10],
        "last_date": calendar[-1][:10],
        "codes": codes,
    }
    path = manifest_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return codes


def _read_manifest():
    path = manifest_path()
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if (
        data.get("start_date") != START_DATE
        or data.get("end_date") != END_DATE
        or data.get("source") != _manifest_source()
        or data.get("calendar_bars") is None
        or not isinstance(data.get("codes"), list)
        or not data.get("codes")
    ):
        return None
    return data["codes"]


def load_universe(max_stocks):
    """Load the deterministic benchmark universe from hikyuu.

    Relaxed coverage: every valid A-share stock with at least one daily bar in the
    window is eligible, and each stock uses its own bars inside the window (stocks
    listed after the window start simply have a shorter history). Selection is
    sorted by (market, code) then interleaved across markets; the ordered list is
    cached in a local manifest and sizes are its prefixes.
    """
    hk = init_hikyuu()
    sm = hk.sm
    query = hk.Query(hk.Datetime(START_DATE), hk.Datetime(END_DATE), hk.Query.DAY)

    index_stock = None
    for stock in sm:
        if stock.market == "SH" and stock.code == "000001" and stock.type == 2:
            index_stock = stock
            break
    if index_stock is None:
        raise RuntimeError("Cannot locate SH000001 index stock")

    index_kdata = index_stock.get_kdata(query)
    calendar_bars = len(index_kdata)
    if calendar_bars == 0:
        raise RuntimeError("SH000001 has no daily bars in the test window")
    calendar = [str(k.datetime) for k in index_kdata]
    first_date = calendar[0][:10]
    last_date = calendar[-1][:10]

    stocks = sorted(
        (s for s in sm if s.type in STOCK_TYPES and s.valid),
        key=lambda s: (s.market, s.code),
    )

    codes = _read_manifest()
    selected = []
    if codes is not None:
        by_code = {f"{s.market}{s.code}": s for s in stocks}
        candidate_codes = codes[:max_stocks]
        selected = [by_code[c] for c in candidate_codes if c in by_code]
        if len(selected) < min(max_stocks, len(codes)):
            selected = []

    if not selected:
        codes = _build_manifest(hk, sm, stocks, query, calendar)
        by_code = {f"{s.market}{s.code}": s for s in stocks}
        selected = [by_code[c] for c in codes[:max_stocks]]

    kdata_list = [s.get_kdata(query) for s in selected]
    if not all(len(kd) > 0 for kd in kdata_list):
        raise RuntimeError("Cached universe manifest is inconsistent with current data")

    if not selected:
        raise RuntimeError("No stable A-share stocks found in the dataset")

    bars = [len(kd) for kd in kdata_list]
    meta = {
        "stock_count": len(selected),
        "calendar_bars": calendar_bars,
        "bars_min": min(bars),
        "bars_max": max(bars),
        "total_bars": sum(bars),
        "first_date": first_date,
        "last_date": last_date,
        "codes": [f"{s.market}{s.code}" for s in selected],
        "names": [s.name for s in selected],
    }
    return hk, selected, kdata_list, calendar, meta


def measure_peak_rss(run_fn):
    """Run run_fn while sampling current process RSS; return (result, baseline, peak)."""
    import psutil

    process = psutil.Process()
    gc.collect()
    baseline = process.memory_info().rss
    peak = baseline
    stop_event = threading.Event()

    def _sampler():
        nonlocal peak
        while not stop_event.is_set():
            try:
                rss = process.memory_info().rss
            except Exception:
                break
            if rss > peak:
                peak = rss
            time.sleep(0.001)

    thread = threading.Thread(target=_sampler, daemon=True)
    thread.start()
    try:
        result = run_fn()
    finally:
        stop_event.set()
        thread.join(timeout=1.0)
    return result, baseline, peak


def emit_result(payload):
    """Print the machine-readable result line consumed by run_benchmark.py."""
    print(RESULT_PREFIX + json.dumps(payload, ensure_ascii=False))


def common_result_fields(
    meta, mode, load_sec, convert_sec, cost=False, curve=False, perf=False
):
    return {
        "mode": mode,
        "cost": bool(cost),
        "curve": bool(curve),
        "perf": bool(perf),
        "stock_count": meta["stock_count"],
        "calendar_bars": meta["calendar_bars"],
        "bars_min": meta["bars_min"],
        "bars_max": meta["bars_max"],
        "total_bars": meta["total_bars"],
        "first_date": meta["first_date"],
        "last_date": meta["last_date"],
        "sample_codes": meta["codes"][:10],
        "load_sec": load_sec,
        "convert_sec": convert_sec,
    }


def parse_engine_args(description):
    import argparse

    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--mode", choices=("speed", "memory"), default="speed")
    parser.add_argument("--stocks", type=int, default=DEFAULT_STOCKS)
    parser.add_argument("--repeats", type=int, default=DEFAULT_REPEATS)
    parser.add_argument("--cost", action="store_true", help="enable commission + slippage")
    parser.add_argument(
        "--curve",
        action="store_true",
        help="build the per-account daily asset curve inside the timed region",
    )
    parser.add_argument(
        "--perf",
        action="store_true",
        help="collect final performance statistics inside the timed region",
    )
    parser.add_argument(
        "--dividends",
        action="store_true",
        help="emulate hikyuu ex-rights/ex-dividend handling in non-hikyuu engines",
    )
    return parser.parse_args()
