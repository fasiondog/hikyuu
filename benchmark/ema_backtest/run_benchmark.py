"""EMA cross backtest benchmark: output scenarios with explicit dividend conventions.

hikyuu's TradeManager always applies ex-rights/ex-dividend events (no toggle). The
comparison engines default to raw bars (no ex-rights/ex-dividend handling) so their
timed paths are not slowed by emulation; pass --dividends to enable ex-rights/
ex-dividend emulation in every comparison engine, writing the separate all-dividends
outputs (results_dividends.json, figures_dividends/, REPORT_*_dividends.md).
"""

import argparse
import datetime as dt
import gc
import importlib
import json
import os
import platform
import statistics
import subprocess
import sys
import time
import warnings
from pathlib import Path

BENCH_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BENCH_DIR))

import common as C  # noqa: E402

ENGINES_DIR = BENCH_DIR / "engines"

# Output scenarios: what each engine must produce inside its timed region. hikyuu always
# applies ex-rights/ex-dividend handling; the other engines skip it by default and can
# emulate it with --dividends in separate all-dividends report outputs.
OUTPUT_SCENARIOS = (
    "curve",
    "performance",
)
SCENARIO_TITLES = {
    "curve": "Scenario: return asset curves",
    "performance": "Scenario: backtest + final performance",
}
SCENARIO_SHORT_TITLES = {
    "curve": "Curves",
    "performance": "Perf",
}

# The benchmark is split into two independent parts, each with its own engine group and sizes:
#   1) per-stock: hikyuu per-stock, vectorbt per-stock loop, backtrader, NautilusTrader, RQAlpha, vnpy;
#   2) batch/parallel: hikyuu parallel, hikyuu multi, vectorbt panel.
# hikyuu_multi's analysis_sys_list_multi runs the systems and builds the Performance statistics
# inside its C++ parallel loop (no curves, no run-only mode), so its native timing scope only
# matches the performance scenario.
BENCHMARK_PARTS = (
    {
        "key": "per_stock",
        "title": (
            "Part 1: Per-stock backtest (hikyuu / vectorbt_loop / backtrader / "
            "NautilusTrader / RQAlpha / vnpy)"
        ),
        "engines": (
            "hikyuu",
            "vectorbt_loop",
            "backtrader",
            "nautilus",
            "rqalpha",
            "vnpy",
        ),
    },
    {
        "key": "batch",
        "title": (
            "Part 2: Batch/parallel backtest (hikyuu_parallel / hikyuu_multi / vectorbt panel)"
        ),
        "engines": (
            "hikyuu_parallel",
            "hikyuu_multi",
            "vectorbt",
        ),
    },
)
PART_CHART_TITLES = {
    "per_stock": "Per-stock backtest",
    "batch": "Batch/parallel backtest",
}
REPORT_FILES = {
    "per_stock": "REPORT_per_stock.md",
    "batch": "REPORT_batch.md",
}
DIVIDEND_REPORT_FILES = {
    "per_stock": "REPORT_per_stock_dividends.md",
    "batch": "REPORT_batch_dividends.md",
}
DIVIDEND_RESULTS_FILE = "results_dividends.json"
DIVIDEND_FIGURES_DIR = "figures_dividends"


def _dividends_enabled(results):
    return bool(results.get("config", {}).get("dividends", False))


def _report_files(dividends):
    return DIVIDEND_REPORT_FILES if dividends else REPORT_FILES


def _figures_rel(dividends):
    if dividends:
        return f"results/{DIVIDEND_FIGURES_DIR}"
    return "results/figures"


def _results_rel(dividends):
    if dividends:
        return f"results/{DIVIDEND_RESULTS_FILE}"
    return "results/results.json"


def _part_scenario_engines(part, scenario):
    engines = list(part["engines"])
    if part["key"] == "batch":
        if scenario == "performance":
            engines = [e for e in engines if e != "hikyuu_parallel"]
        else:
            engines = [e for e in engines if e != "hikyuu_multi"]
    return engines


def _scenario_engines(scenario):
    return [
        e
        for part in BENCHMARK_PARTS
        for e in _part_scenario_engines(part, scenario)
    ]


ENGINE_LABELS = {
    "hikyuu": "hikyuu (per-stock System.run)",
    "hikyuu_multi": "hikyuu_multi (inner_analysis_sys_list)",
    "hikyuu_parallel": "hikyuu_parallel (batch parallel)",
    "backtrader": "backtrader",
    "vectorbt": "vectorbt (panel vectorized)",
    "vectorbt_loop": "vectorbt_loop (per-stock loop)",
    "nautilus": "NautilusTrader (per-stock BacktestEngine)",
    "nautilus_batch": "NautilusTrader batch (single BacktestEngine, multi-instrument)",
    "rqalpha": "RQAlpha (per-stock run_func)",
    "rqalpha_batch": "RQAlpha batch (single run_func, multi-stock)",
    "vnpy": "vnpy (per-stock BacktestingEngine)",
    "vnpy_batch": "vnpy batch (serial BacktestingEngine per stock)",
}
CHART_LABELS = {
    "hikyuu": "hikyuu",
    "hikyuu_multi": "hikyuu_multi",
    "hikyuu_parallel": "hikyuu_parallel",
    "backtrader": "backtrader",
    "vectorbt": "vectorbt (panel)",
    "vectorbt_loop": "vectorbt_loop (per-stock)",
    "nautilus": "NautilusTrader",
    "nautilus_batch": "NautilusTrader (batch)",
    "rqalpha": "RQAlpha",
    "rqalpha_batch": "RQAlpha (batch)",
    "vnpy": "vnpy",
    "vnpy_batch": "vnpy (batch)",
}
CHART_COLORS = {
    "hikyuu": "#d62728",
    "hikyuu_multi": "#ff7f0e",
    "hikyuu_parallel": "#e377c2",
    "backtrader": "#9467bd",
    "vectorbt": "#1f77b4",
    "vectorbt_loop": "#17becf",
    "nautilus": "#2ca02c",
    "nautilus_batch": "#98df8a",
    "rqalpha": "#ff7f0e",
    "rqalpha_batch": "#ffbb78",
    "vnpy": "#8c564b",
    "vnpy_batch": "#c49c94",
}
LARGE_SIZE_SINGLE_RUN = 1000


def _version(package):
    try:
        return importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return "not installed"


def collect_env():
    import psutil

    cpu_name = ""
    if platform.system() == "Darwin":
        try:
            out = subprocess.check_output(
                ["sysctl", "-n", "machdep.cpu.brand_string"], text=True, timeout=5
            )
            cpu_name = out.strip()
        except Exception:
            cpu_name = ""
    if not cpu_name:
        cpu_name = platform.processor() or platform.machine()
    memory_gb = psutil.virtual_memory().total / (1024 ** 3)
    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu": cpu_name,
        "cpu_count": os.cpu_count(),
        "memory_gb": round(memory_gb, 1),
        "python": platform.python_version(),
        "numpy": _version("numpy"),
        "pandas": _version("pandas"),
        "psutil": _version("psutil"),
        "vectorbt": _version("vectorbt"),
        "backtrader": _version("backtrader"),
        "nautilus_trader": _version("nautilus_trader"),
        "rqalpha": _version("rqalpha"),
        "vnpy": _version("vnpy"),
        "vnpy_ctastrategy": _version("vnpy_ctastrategy"),
    }


def preload_system_hikyuu():
    """Import hikyuu.interactive (system config) and wait for its preload to finish."""
    t0 = time.perf_counter()
    import hikyuu.interactive as hk

    import_sec = time.perf_counter() - t0
    sm = hk.sm
    t1 = time.perf_counter()
    sm.wait_data_ready()
    wait_sec = time.perf_counter() - t1
    if not sm.data_ready:
        raise RuntimeError("hikyuu system data preload is not ready")
    return hk, import_sec, wait_sec


def prime_universe(max_stocks):
    """Build/validate the deterministic stock universe manifest in the parent process."""
    _hk, selected, kdata_list, _calendar, meta = C.load_universe(max_stocks)
    print(
        f"Universe ready: max={max_stocks}, calendar_bars={meta['calendar_bars']}, "
        f"bars {meta['bars_min']}~{meta['bars_max']}, {meta['first_date']} ~ {meta['last_date']}",
        flush=True,
    )
    del selected, kdata_list
    gc.collect()
    return meta


def _execute_engine_job(
    engine, mode, stocks, repeats, cost=False, curve=False, perf=False, dividends=False
):
    """Run one engine measurement in a forked child that inherits the preloaded hikyuu state."""
    if str(ENGINES_DIR) not in sys.path:
        sys.path.insert(0, str(ENGINES_DIR))
    mod = importlib.import_module(f"{engine}_engine")
    prepared, meta, load_sec, convert_sec = mod.prepare(
        stocks, cost=cost, curve=curve, perf=perf, dividends=dividends
    )
    payload = C.common_result_fields(
        meta,
        mode,
        load_sec,
        convert_sec,
        cost=cost,
        curve=curve,
        perf=perf,
    )
    payload["engine"] = engine

    if engine in ("hikyuu", "hikyuu_multi", "hikyuu_parallel"):
        import hikyuu

        payload["hikyuu_version"] = hikyuu.__version__
    elif engine == "backtrader":
        import backtrader as bt

        payload["backtrader_version"] = bt.__version__
    elif engine in ("nautilus", "nautilus_batch"):
        payload["nautilus_version"] = _version("nautilus_trader")
    elif engine in ("rqalpha", "rqalpha_batch"):
        payload["rqalpha_version"] = _version("rqalpha")
    elif engine in ("vnpy", "vnpy_batch"):
        payload["vnpy_version"] = _version("vnpy")
        payload["vnpy_ctastrategy_version"] = _version("vnpy_ctastrategy")
    else:
        import vectorbt as vbt

        payload["vectorbt_version"] = vbt.__version__
    if engine in ("hikyuu", "hikyuu_multi", "hikyuu_parallel"):
        payload["engine_dividends"] = True
    else:
        payload["engine_dividends"] = bool(dividends)

    if mode == "speed":
        mod.warmup(prepared)
        gc.collect()
        times = []
        artifacts = None
        for _ in range(repeats):
            t0 = time.perf_counter()
            artifacts = mod.run_once(prepared)
            times.append(time.perf_counter() - t0)
            gc.collect()
        payload.update(mod.extract_metrics(prepared, artifacts))
        payload["times"] = times
        payload["median_sec"] = statistics.median(times)
        payload["min_sec"] = min(times)
        payload["max_sec"] = max(times)
    else:
        mod.warmup(prepared)
        artifacts, baseline, peak = C.measure_peak_rss(lambda: mod.run_once(prepared))
        payload.update(mod.extract_metrics(prepared, artifacts))
        payload["baseline_rss_mb"] = baseline / (1024 * 1024)
        payload["peak_rss_mb"] = peak / (1024 * 1024)
        payload["delta_rss_mb"] = (peak - baseline) / (1024 * 1024)
    return payload


# Engines whose native extensions must be initialized before fork: pyarrow/Rust imports
# performed only in the forked child can segfault on macOS, so preload them in the parent.
FORK_PRELOAD_ENGINES = ("nautilus", "nautilus_batch")


def _preload_engine_for_fork(engine):
    if engine not in FORK_PRELOAD_ENGINES:
        return
    if str(ENGINES_DIR) not in sys.path:
        sys.path.insert(0, str(ENGINES_DIR))
    importlib.import_module(f"{engine}_engine")


def _fork_child(
    engine, mode, stocks, repeats, cost=False, curve=False, perf=False, dividends=False
):
    _preload_engine_for_fork(engine)
    read_fd, write_fd = os.pipe()
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore", message=".*multi-threaded.*fork.*", category=DeprecationWarning
        )
        pid = os.fork()
    if pid == 0:
        os.close(read_fd)
        try:
            result = _execute_engine_job(
                engine,
                mode,
                stocks,
                repeats,
                cost=cost,
                curve=curve,
                perf=perf,
                dividends=dividends,
            )
            data = json.dumps({"ok": True, "result": result}, ensure_ascii=False).encode("utf-8")
        except BaseException:
            import traceback

            data = json.dumps(
                {"ok": False, "error": traceback.format_exc()}, ensure_ascii=False
            ).encode("utf-8")
        try:
            view = memoryview(data)
            while view:
                written = os.write(write_fd, view)
                view = view[written:]
        finally:
            os.close(write_fd)
            os._exit(0)

    os.close(write_fd)
    chunks = []
    while True:
        chunk = os.read(read_fd, 65536)
        if not chunk:
            break
        chunks.append(chunk)
    os.close(read_fd)
    _, status = os.waitpid(pid, 0)
    raw = b"".join(chunks).decode("utf-8", errors="replace")
    if not raw:
        raise RuntimeError(f"{engine} {mode} N={stocks} child exited without result (status={status})")
    payload = json.loads(raw)
    if not payload.get("ok"):
        raise RuntimeError(
            f"{engine} {mode} N={stocks} failed:\n{payload.get('error', 'unknown error')}"
        )
    if status != 0:
        raise RuntimeError(f"{engine} {mode} N={stocks} child bad status={status}")
    return payload["result"]


def _subprocess_child(
    engine, mode, stocks, repeats, cost=False, curve=False, perf=False, dividends=False
):
    """Fallback for platforms without fork (each process initializes system hikyuu)."""
    script = ENGINES_DIR / f"{engine}_engine.py"
    cmd = [
        sys.executable,
        str(script),
        "--mode",
        mode,
        "--stocks",
        str(stocks),
        "--repeats",
        str(repeats),
    ]
    if cost:
        cmd.append("--cost")
    if curve:
        cmd.append("--curve")
    if perf:
        cmd.append("--perf")
    if dividends:
        cmd.append("--dividends")
    proc = subprocess.run(
        cmd,
        cwd=str(C.REPO_ROOT),
        env=os.environ.copy(),
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"{engine} {mode} N={stocks} failed (rc={proc.returncode})\n"
            f"--- stdout ---\n{proc.stdout[-4000:]}\n"
            f"--- stderr ---\n{proc.stderr[-4000:]}"
        )
    for line in reversed(proc.stdout.splitlines()):
        if line.startswith(C.RESULT_PREFIX):
            return json.loads(line[len(C.RESULT_PREFIX):])
    raise RuntimeError(
        f"No RESULT_JSON from {engine} {mode} N={stocks}\n"
        f"--- stdout ---\n{proc.stdout[-4000:]}\n"
        f"--- stderr ---\n{proc.stderr[-4000:]}"
    )


def run_child(
    engine, mode, stocks, repeats, cost=False, curve=False, perf=False, dividends=False
):
    if hasattr(os, "fork"):
        return _fork_child(
            engine,
            mode,
            stocks,
            repeats,
            cost=cost,
            curve=curve,
            perf=perf,
            dividends=dividends,
        )
    return _subprocess_child(
        engine,
        mode,
        stocks,
        repeats,
        cost=cost,
        curve=curve,
        perf=perf,
        dividends=dividends,
    )


def _fmt_time(sec):
    if sec < 0.01:
        return f"{sec:.5f}"
    if sec < 1.0:
        return f"{sec:.4f}"
    return f"{sec:.3f}"


def _fmt_int(value):
    return f"{int(round(value)):,}"


def _fmt_throughput(total_bars, sec):
    """Total bars per second in units of 10k bars/s."""
    return f"{total_bars / sec / 10000.0:,.1f}"


def _effective_repeats(size, requested):
    if size >= LARGE_SIZE_SINGLE_RUN and requested > 1:
        return 1
    return requested


def _scenario_view(results, scenario):
    sc = results["scenarios"][scenario]
    return {
        "speed": sc["speed"],
        "memory": sc.get("memory", {}),
        "cost": sc.get("cost") or {},
    }


def _part_sizes(config, part):
    sizes = config.get(f"{part['key']}_sizes")
    if sizes is None:
        return [int(s) for s in config.get("sizes", [])]
    return [int(s) for s in sizes]


def _merge_existing_results(results, existing):
    """Merge prior per-size results into the new run so sizes accumulate."""
    if not existing or not existing.get("scenarios"):
        return results
    cfg = results["config"]
    old_cfg = existing.get("config", {})
    for key in ("per_stock_sizes", "batch_sizes"):
        merged = sorted(
            set(int(x) for x in cfg.get(key, []))
            | set(int(x) for x in old_cfg.get(key, []))
        )
        cfg[key] = merged
    cfg["sizes"] = sorted(set(cfg["per_stock_sizes"]) | set(cfg["batch_sizes"]))
    repeats_by_size = dict(old_cfg.get("repeats_by_size") or {})
    repeats_by_size.update(cfg.get("repeats_by_size") or {})
    cfg["repeats_by_size"] = {
        str(n): repeats_by_size[str(n)]
        for n in cfg["sizes"]
        if str(n) in repeats_by_size
    }

    old_ds = existing.get("dataset") or {}
    ds = results.get("dataset")
    if ds is not None:
        merged_ds_sizes = dict(old_ds.get("sizes") or {})
        merged_ds_sizes.update(ds.get("sizes") or {})
        ds["sizes"] = {
            str(n): merged_ds_sizes[str(n)]
            for n in sorted(int(k) for k in merged_ds_sizes)
        }

    old_scenarios = existing.get("scenarios") or {}
    for scenario, sc_data in results["scenarios"].items():
        old_sc = old_scenarios.get(scenario)
        if not old_sc:
            continue
        allowed = set(_scenario_engines(scenario))

        def _keep_allowed(rows_map):
            return {
                sn: {e: r for e, r in (engines or {}).items() if e in allowed}
                for sn, engines in (rows_map or {}).items()
            }

        for field in ("speed", "memory"):
            merged = _keep_allowed(old_sc.get(field))
            for sn, engines in (sc_data.get(field) or {}).items():
                merged.setdefault(sn, {}).update(engines)
            sc_data[field] = merged
        old_cost = old_sc.get("cost") or {}
        new_cost = sc_data.get("cost") or {}
        merged_cost_speed = _keep_allowed(old_cost.get("speed"))
        for sn, engines in (new_cost.get("speed") or {}).items():
            merged_cost_speed.setdefault(sn, {}).update(engines)
        new_cost["speed"] = merged_cost_speed
    for scenario, old_sc in old_scenarios.items():
        if scenario not in results["scenarios"] and old_sc:
            results["scenarios"][scenario] = old_sc
    return results


def _render_part(results, part, sizes):
    """Per-part single-table comparison across scenarios plus memory/charts."""
    cfg = results["config"]
    scenarios = [sc for sc in OUTPUT_SCENARIOS if sc in results["scenarios"]]
    commission = cfg.get("commission_rate", C.COMMISSION_RATE)
    slippage = cfg.get("slippage_rate", C.SLIPPAGE_RATE)
    part_engines = list(part["engines"])
    if not scenarios or not sizes:
        return []
    sizes_text = ", ".join(str(n) for n in sizes)
    repeats_note = _repeats_note(cfg, sizes)
    key = part["key"]
    chart_title = PART_CHART_TITLES.get(key, key)
    dividends = _dividends_enabled(results)
    figures_rel = _figures_rel(dividends)
    has_memory = any(
        bool(_scenario_view(results, sc)["memory"].get(str(n)))
        for sc in scenarios
        for n in sizes
    )
    has_cost = any(
        bool((_scenario_view(results, sc).get("cost") or {}).get("speed"))
        for sc in scenarios
    )
    timing_scope_note = (
        "Setup/preload, data loading and conversion, warmup, metric extraction and process startup are "
        "excluded from the timer (see Timing scope above)."
    )
    lines = [
        f"## {part['title']}",
        "",
        f"Test sizes: N = {sizes_text}. All output scenarios are shown side by side in the tables below; "
        f"the table shows the per-scenario `run_once()` elapsed time (s): {repeats_note}. "
        f"{timing_scope_note} "
        f"`zero` = no commission/slippage, `cost` = commission {commission:.2%} + slippage {slippage:.2%}; "
        "a blank cell means the engine does not participate in that scenario/size.",
        "",
        "### Elapsed time",
        "",
        f"![{chart_title} zero elapsed time]({figures_rel}/overview_speed_{key}.png)",
        "",
        f"> Figure: median elapsed time per output scenario ({chart_title}, zero cost; "
        "upper: full scale, lower: zoom within 10x of fastest).",
    ]
    if has_cost:
        lines += [
            "",
            f"![{chart_title} cost elapsed time]({figures_rel}/overview_cost_speed_{key}.png)",
            "",
            f"> Figure: median elapsed time per output scenario ({chart_title}, cost; "
            "upper: full scale, lower: zoom within 10x of fastest).",
        ]
    lines.append("")
    header = ["Size N", "Engine"]
    for sc in scenarios:
        title = SCENARIO_SHORT_TITLES[sc]
        header.extend([f"{title} zero (s)", f"{title} cost (s)"])
    lines.append("| " + " | ".join(header) + " |")
    lines.append("| ---: | --- |" + " ---: |" * (len(header) - 2))

    for n in sizes:
        sn = str(n)
        for engine in part_engines:
            row = [str(n), ENGINE_LABELS.get(engine, engine)]
            for sc in scenarios:
                if engine not in _part_scenario_engines(part, sc):
                    row.extend(["", ""])
                    continue
                view = _scenario_view(results, sc)
                zero_r = view["speed"].get(sn, {}).get(engine)
                cost_r = (view.get("cost") or {}).get("speed", {}).get(sn, {}).get(engine)
                row.append(_fmt_time(zero_r["median_sec"]) if zero_r else "")
                row.append(_fmt_time(cost_r["median_sec"]) if cost_r else "")
            lines.append("| " + " | ".join(row) + " |")

    lines += [
        "",
        "### Throughput",
        "",
        "Throughput = total bars processed across all stocks in the test universe (sum of each stock's own bars "
        "in the window) / `run_once()` elapsed time, in units of 10k bars/s; for a fixed size this is "
        "proportional to the reciprocal of elapsed time.",
        "",
        f"![{chart_title} zero throughput]({figures_rel}/overview_throughput_{key}.png)",
        "",
        f"> Figure: throughput per output scenario ({chart_title}, zero cost; "
        "upper: full scale, lower: zoom within 10x of fastest).",
    ]
    if has_cost:
        lines += [
            "",
            f"![{chart_title} cost throughput]({figures_rel}/overview_cost_throughput_{key}.png)",
            "",
            f"> Figure: throughput per output scenario ({chart_title}, cost; "
            "upper: full scale, lower: zoom within 10x of fastest).",
        ]
    lines.append("")
    header = ["Size N", "Engine"]
    for sc in scenarios:
        title = SCENARIO_SHORT_TITLES[sc]
        header.extend(
            [f"{title} zero (10k bars/s)", f"{title} cost (10k bars/s)"]
        )
    lines.append("| " + " | ".join(header) + " |")
    lines.append("| ---: | --- |" + " ---: |" * (len(header) - 2))
    for n in sizes:
        sn = str(n)
        total_bars = results["dataset"]["sizes"][sn]["total_bars"]
        for engine in part_engines:
            row = [str(n), ENGINE_LABELS.get(engine, engine)]
            for sc in scenarios:
                if engine not in _part_scenario_engines(part, sc):
                    row.extend(["", ""])
                    continue
                view = _scenario_view(results, sc)
                zero_r = view["speed"].get(sn, {}).get(engine)
                cost_r = (view.get("cost") or {}).get("speed", {}).get(sn, {}).get(engine)
                row.append(
                    _fmt_throughput(total_bars, zero_r["median_sec"]) if zero_r else ""
                )
                row.append(
                    _fmt_throughput(total_bars, cost_r["median_sec"]) if cost_r else ""
                )
            lines.append("| " + " | ".join(row) + " |")

    if dividends:
        consistency_note = (
            "Fills and closed round trips are compared across engines; all engines apply the same "
            "ex-rights/ex-dividend events (hikyuu natively, the comparison engines through "
            "`--dividends` emulation), and final equity can differ where each engine's native "
            "account/analyser accounting or dividend-emulation timing differs."
        )
    else:
        consistency_note = (
            "Fills and closed round trips are compared across engines; final equity can differ because "
            "hikyuu always applies ex-rights/ex-dividend events while the comparison engines default to "
            "raw bars without them."
        )
    lines += [
        "",
        "### Consistency check",
        "",
        consistency_note,
        "",
    ]
    for n in sizes:
        sn = str(n)
        fills_values, rts, engines_data = set(), set(), {}
        for sc in scenarios:
            view = _scenario_view(results, sc)
            for engine in _part_scenario_engines(part, sc):
                r = view["speed"].get(sn, {}).get(engine)
                if r is None:
                    continue
                engines_data[engine] = r
                if r.get("fills") is not None:
                    fills_values.add(r["fills"])
                rts.add(r["round_trips"])
        if not engines_data:
            continue
        eqs = [
            (engine, r["final_equity"], bool(r.get("engine_dividends", False)))
            for engine, r in engines_data.items()
        ]
        base_engine, base_eq, _ = eqs[0]
        max_rel_overall = (
            max(abs(eq - base_eq) / max(abs(base_eq), 1.0) for _, eq, _ in eqs)
            if base_eq
            else 0.0
        )
        group_texts = []
        for flag, label in (
            (False, "raw bars (no ex-rights/ex-dividends)"),
            (True, "applying ex-rights/ex-dividends (native or emulated)"),
        ):
            vals = [(engine, eq) for engine, eq, div in eqs if div == flag]
            if not vals:
                continue
            group_base = vals[0][1]
            max_rel_group = (
                max(abs(eq - group_base) / max(abs(group_base), 1.0) for _, eq in vals)
                if group_base
                else 0.0
            )
            count_text = f"{len(vals)} engine{'s' if len(vals) != 1 else ''}"
            group_texts.append(f"{label}: {count_text}, max {max_rel_group:.4%}")
        lines.append(
            f"- N={n}: fills {'identical' if len(fills_values) <= 1 else 'differ'}"
            f", closed round trips {'identical' if len(rts) <= 1 else 'differ'}"
            f"; final equity within the same dividend convention: "
            + "; ".join(group_texts)
            + f" (overall vs {ENGINE_LABELS.get(base_engine, base_engine)}: {max_rel_overall:.4%})."
        )

    if has_memory:
        lines += [
            "",
            "### Memory usage (zero cost)",
            "",
            "Measured in a separate child process: baseline RSS is recorded after preload, data preparation/conversion, "
            "and warmup, then the process RSS is sampled every 1 ms during a single `run_once()` call to obtain the "
            "peak. Preloaded data and per-engine prepared inputs are already resident at baseline, so the reported "
            "backtest delta (peak - baseline) covers only the backtest phase, not data loading; engines use different "
            "memory representations and the measuring child inherits the preload state, so **total RSS is not directly "
            "comparable across engines** — compare mainly the backtest delta (peak - baseline).",
            "",
            f"![{chart_title} memory delta]({figures_rel}/overview_memory_delta_{key}.png)",
            "",
            f"> Figure: backtest-phase peak RSS delta versus baseline per output scenario "
            f"({chart_title}, MB; upper: full scale, lower: zoom within 10x of lowest).",
            "",
        ]
        mem_header = ["Size N", "Engine"]
        for sc in scenarios:
            title = SCENARIO_SHORT_TITLES[sc]
            mem_header.extend([f"{title} peak RSS (MB)", f"{title} delta (MB)"])
        lines.append("| " + " | ".join(mem_header) + " |")
        lines.append("| ---: | --- |" + " ---: |" * (len(mem_header) - 2))
        for n in sizes:
            sn = str(n)
            for engine in part_engines:
                row = [str(n), ENGINE_LABELS.get(engine, engine)]
                for sc in scenarios:
                    if engine not in _part_scenario_engines(part, sc):
                        row.extend(["", ""])
                        continue
                    m = _scenario_view(results, sc)["memory"].get(sn, {}).get(engine)
                    row.append(f"{m['peak_rss_mb']:.1f}" if m else "")
                    row.append(f"{m['delta_rss_mb']:.2f}" if m else "")
                lines.append("| " + " | ".join(row) + " |")

    lines.append("")
    return lines


REPORT_TITLE_NAMES = {
    "hikyuu": "Hikyuu",
    "hikyuu_multi": "Hikyuu",
    "hikyuu_parallel": "Hikyuu",
    "vectorbt": "VectorBT",
    "vectorbt_loop": "VectorBT",
    "backtrader": "Backtrader",
    "nautilus": "NautilusTrader",
    "nautilus_batch": "NautilusTrader",
    "rqalpha": "RQAlpha",
    "rqalpha_batch": "RQAlpha",
    "vnpy": "vnpy",
    "vnpy_batch": "vnpy",
}


def _report_title_engines(part):
    engines = part["engines"] if part is not None else [
        e for p in BENCHMARK_PARTS for e in p["engines"]
    ]
    names = []
    for engine in engines:
        name = REPORT_TITLE_NAMES.get(engine, engine)
        if name not in names:
            names.append(name)
    return " / ".join(names)


def _has_engine(engines, names):
    return bool(set(engines) & set(names))


def _vectorbt_info(engines):
    names = [e for e in ("vectorbt", "vectorbt_loop") if e in engines]
    return " / ".join(f"`{e}`" for e in names), len(names) <= 1


def _repeats_note(cfg, sizes):
    repeats = cfg.get("repeats_by_size") or {}
    default = cfg.get("repeats", 1)
    single = [n for n in sizes if int(repeats.get(str(n), default)) <= 1]
    multi = [n for n in sizes if n not in single]
    if not single:
        return "median of repeated timed runs"
    if not multi:
        return "single timed run"
    return (
        "median of repeated timed runs for N = "
        + ", ".join(str(n) for n in multi)
        + "; single timed run for N = "
        + ", ".join(str(n) for n in single)
    )


def _render_report_header(results, part=None, sizes=None):
    env = results["env"]
    cfg = results["config"]
    ds = results["dataset"]
    if sizes is None:
        sizes = [int(s) for s in cfg["sizes"]]
    dividends = _dividends_enabled(results)
    suffix = " (all engines with ex-rights/ex-dividends)" if dividends else ""
    if dividends:
        convention_text = (
            "all engines apply ex-rights/ex-dividend events: hikyuu natively and every comparison "
            "engine through its `--dividends` emulation"
        )
    else:
        convention_text = (
            "hikyuu always applies ex-rights/ex-dividend events; the comparison engines run on raw "
            "bars without them (pass `--dividends` to enable emulation in every engine and write the "
            "separate all-dividends reports)"
        )
    hikyuu_version = env.get("hikyuu", "unknown")
    active_engines = (
        set(part["engines"])
        if part is not None
        else {e for p in BENCHMARK_PARTS for e in p["engines"]}
    )
    has_backtrader = "backtrader" in active_engines
    has_vectorbt = _has_engine(active_engines, ("vectorbt", "vectorbt_loop"))
    vectorbt_text, vectorbt_single = _vectorbt_info(active_engines)
    has_event_engines = _has_engine(
        active_engines,
        ("nautilus", "nautilus_batch", "rqalpha", "rqalpha_batch", "vnpy", "vnpy_batch"),
    )
    t1_rule = "hikyuu engines explicitly set `buy_delay=True` / `sell_delay=True`"
    if has_backtrader:
        t1_rule += ", backtrader uses market orders executed at next-day open"
    if has_vectorbt:
        t1_rule += (
            f", and {vectorbt_text} {'shifts' if vectorbt_single else 'shift'} entry/exit "
            "signals by `shift(1)` to the next trading day"
        )
    if has_event_engines:
        t1_rule += (
            "; NautilusTrader / RQAlpha / vnpy execute the pending signal at the next bar open "
            "in their strategy layer"
        )
    emulation_clauses = []
    if has_backtrader:
        emulation_clauses.append(
            "backtrader applies occurred events before matching in `next_open()` (bonus cash "
            "credited to the broker, gift/suogu adjust position size and open trade)"
        )
    if has_vectorbt:
        emulation_clauses.append(
            f"{vectorbt_text} {'builds' if vectorbt_single else 'build'} the equivalent price "
            "`G x raw price + D` per holding segment and "
            f"{'adjusts' if vectorbt_single else 'adjust'} the sell-bar commission rate"
        )
    if has_event_engines:
        emulation_clauses.append(
            "NautilusTrader, RQAlpha and vnpy emulate the events in their strategy/data layer "
            "and report their native account / analyser outputs"
        )
    commission_clauses = [
        "hikyuu `TC_Fixed(commission=..., lowest_commission=0, stamptax=0, per_lot=0, others=0)` + "
        "`SP_FixedPercent(...)`"
    ]
    if has_backtrader:
        commission_clauses.append(
            "backtrader `setcommission(commission=...)` + "
            "`set_slippage_perc(..., slip_open=True, slip_limit=True, slip_match=True, slip_out=True)` "
            "(Broker execution layer then rounds/clamps to 0.01)"
        )
    if has_vectorbt:
        commission_clauses.append(
            f"{vectorbt_text} uses `fees=...` and explicitly computes the execution price matrix "
            "including slippage, 0.01 rounding, and high/low clamping inside the timed region "
            "(native `slippage` disabled)"
        )
    if has_event_engines:
        commission_clauses.append(
            "NautilusTrader, RQAlpha and vnpy apply the same proportional commission/slippage in "
            "their emulated fill/strategy layer with 0.01 price rounding and high/low clamping"
        )
    ema_details = ["hikyuu `EMA`"]
    if has_backtrader:
        ema_details.append("backtrader custom `bt.Indicator`")
    if has_vectorbt:
        ema_details.append(f"{vectorbt_text} `pandas ewm(adjust=False)`")
    if has_event_engines:
        ema_details.append(
            "the equivalent recursion in the NautilusTrader / RQAlpha / vnpy strategy layer"
        )
    ema_details_text = (
        ", ".join(ema_details[:-1]) + ", and " + ema_details[-1]
        if len(ema_details) > 1
        else ema_details[0]
    )
    lot_rule_clauses = [
        "hikyuu validates and rounds automatically via `Stock.min_trade_number`"
    ]
    if has_backtrader:
        lot_rule_clauses.append("backtrader computes all-in shares with the same value")
    if has_vectorbt:
        lot_rule_clauses.append(
            f"{vectorbt_text} sets each stock's minimum trading unit via an isomorphic "
            "`size_granularity` panel"
        )
    rounding_clauses = []
    if has_backtrader:
        rounding_clauses.append("backtrader rounds/clamps in the Broker execution layer")
    if has_vectorbt:
        rounding_clauses.append(
            f"{vectorbt_text} via the explicit execution price matrix with native slippage disabled"
        )
    rounding_details = (
        " (" + "; ".join(rounding_clauses) + ")" if rounding_clauses else ""
    )
    curve_clauses = []
    perf_clauses = []
    if "hikyuu" in active_engines:
        curve_clauses.append("hikyuu (per-stock) `TradeManager.get_funds_list()`")
        perf_clauses.append("hikyuu (per-stock) `Performance.statistics()`")
    if "hikyuu_parallel" in active_engines:
        curve_clauses.append("hikyuu_parallel `parallel_run_sys_np` curve array")
    if "hikyuu_multi" in active_engines:
        perf_clauses.append(
            "hikyuu_multi `inner_analysis_sys_list` (the native core of "
            "`analysis_sys_list_multi`, returning the final Performance statistics)"
        )
    if has_backtrader:
        curve_clauses.append("backtrader's native `Value` observer")
        perf_clauses.append(
            "backtrader's built-in analyzers (`PyFolio`, `TradeAnalyzer`, `DrawDown`, "
            "`SharpeRatio`, `Returns`)"
        )
    if has_vectorbt:
        curve_clauses.append(f"{vectorbt_text} `pf.value(group_by=False)`")
        perf_clauses.append(f"{vectorbt_text} `pf.stats()`")
    if _has_engine(active_engines, ("nautilus", "nautilus_batch")):
        curve_clauses.append("NautilusTrader's `portfolio.equity()` account equity")
        perf_clauses.append("NautilusTrader's `engine.get_result()` summary/stats_pnls")
    if _has_engine(active_engines, ("rqalpha", "rqalpha_batch")):
        curve_clauses.append("RQAlpha's `sys_analyser` recorded `portfolio.total_value`")
        perf_clauses.append("RQAlpha's `sys_analyser` summary")
    if _has_engine(active_engines, ("vnpy", "vnpy_batch")):
        curve_clauses.append("vnpy's `calculate_result()` balance")
        perf_clauses.append("vnpy's `calculate_statistics()` summary")
    output_method_parts = []
    if curve_clauses:
        output_method_parts.append("curve scenarios use " + ", ".join(curve_clauses))
    if perf_clauses:
        output_method_parts.append("performance scenarios use " + ", ".join(perf_clauses))
    output_method_text = "; ".join(output_method_parts)
    limits = {
        e: n for e, n in (cfg.get("engine_size_limits") or {}).items()
        if e in active_engines
    }
    limits_text = (
        ", ".join(f"{ENGINE_LABELS.get(e, e)} tested for N<={n}" for e, n in limits.items())
        if limits
        else "none"
    )
    if part is not None:
        part_title = PART_CHART_TITLES.get(part["key"], part["key"])
        report_title = (
            f"# {_report_title_engines(part)} "
            f"Backtest Performance Comparison Report — {part_title}{suffix}"
        )
        intro = (
            f"This report covers: {part['title']}, "
            f"test sizes N = {', '.join(str(n) for n in sizes)}. "
            "All output scenarios (return asset curves / backtest + final performance) "
            "are shown in the same side-by-side comparison tables; "
            f"{convention_text}."
        )
        grouping_line = (
            f"- Benchmark group: {part['title']}, sizes N="
            f"{', '.join(str(n) for n in sizes)}."
        )
    else:
        parts_text = ", ".join(
            f"{PART_CHART_TITLES[p['key']]} N="
            f"{', '.join(str(n) for n in cfg.get(f'{p['key']}_sizes', []))}"
            for p in BENCHMARK_PARTS
        )
        report_title = (
            f"# {_report_title_engines(None)} "
            "Backtest Performance Comparison Report" + suffix
        )
        intro = (
            "This report consists of two parts: " + parts_text + ". "
            "Within each part, all output scenarios (return asset curves / backtest + final performance) "
            "are shown in the same side-by-side comparison tables; "
            f"{convention_text}."
        )
        grouping_line = (
            "- Benchmark groups: "
            + "; ".join(
                f"{p['title']}, sizes N="
                + ", ".join(str(n) for n in cfg.get(f"{p['key']}_sizes", []))
                for p in BENCHMARK_PARTS
            )
            + "."
        )

    return [
        report_title,
        "",
        f"> Generated at: {results['generated_at']} | Generator script: `benchmark/ema_backtest/run_benchmark.py`",
        "",
        intro,
        "",
        "## Environment",
        "",
        "| Item | Value |",
        "| --- | --- |",
        f"| OS | {env['platform']} |",
        f"| CPU | {env['cpu']} ({env['cpu_count']} threads) |",
        f"| Memory | {env['memory_gb']} GB |",
        f"| Python | {env['python']} |",
        f"| hikyuu | {hikyuu_version} |",
        *(
            [f"| vectorbt | {env['vectorbt']} |"]
            if has_vectorbt
            else []
        ),
        *(
            [f"| backtrader | {env['backtrader']} |"]
            if has_backtrader
            else []
        ),
        *(
            [
                f"| NautilusTrader | {env.get('nautilus_trader', 'not installed')} |",
                f"| RQAlpha | {env.get('rqalpha', 'not installed')} |",
                f"| vnpy / vnpy_ctastrategy | {env.get('vnpy', 'not installed')} / "
                f"{env.get('vnpy_ctastrategy', 'not installed')} |",
            ]
            if has_event_engines
            else []
        ),
        f"| numpy / pandas | {env['numpy']} / {env['pandas']} |",
        "",
        "## Dataset and unified conventions",
        "",
        f"- Data source: system config `{cfg['hikyuu_config']}`, loaded uniformly through `hikyuu.interactive` "
        f"(importing it runs `load_hikyuu()`) followed by `sm.wait_data_ready()` to wait for preload completion "
        f"(import {cfg['preload_import_sec']:.2f}s, preload wait {cfg['preload_wait_sec']:.2f}s; process setup only); "
        "all engines read the same preloaded hikyuu daily bars.",
        "- Timing scope: each engine/scenario is measured sequentially in its own forked child process "
        "(no two engine measurements run concurrently). The reported elapsed time covers **only the timed `run_once()` call** "
        "that runs the backtest and builds the scenario's native output "
        f"({_repeats_note(cfg, sizes)} after one unmeasured warmup pass; `gc.collect()` between repeats is "
        "outside the timer). **Data loading is not counted**: hikyuu import/preload (above), per-engine "
        "universe/data retrieval (`load_universe()` / `get_kdata()`), input conversion and "
        "ex-rights/ex-dividend preparation in `prepare()`, warmup, post-run metric extraction "
        "(`extract_metrics()`), and child-process startup are all outside the timed region; per-engine "
        "`load_sec` and `convert_sec` are stored in `results.json` for reference only and are never "
        "included in elapsed time or throughput.",
        f"- Engine size limits: {limits_text}.",
        grouping_line,
        f"- Backtest range: `{ds['first_date']} ~ {ds['last_date']}` (~10 years, "
        f"{ds['calendar_bars']} calendar bars). **Coverage is relaxed**: not every stock is required to cover the full window; "
        "each stock uses its own actual daily bars within the window (stocks that list mid-window have shorter history, "
        f"stocks delisted mid-window are only valid before their delisting date); the actual bars per stock are "
        f"{ds['bars_min']} ~ {ds['bars_max']}.",
        "- Universe: stock types are limited to A-share/ChiNext/STAR Market/Beijing Stock Exchange, sorted by "
        "`(market, code)` and interleaved round-robin across markets; test sizes are nested prefixes of it: "
        + ", ".join(
            f"N={n} ({_fmt_int(ds['sizes'][str(n)]['total_bars'])} bars)" for n in sizes
        )
        + ".",
        f"- Universe sample (N={sizes[0]}): `{', '.join(ds['sizes'][str(sizes[0])].get('sample_codes', []))}`"
        f" (full data in `{_results_rel(dividends)}` and `.runtime/universe_*.json`).",
        f"- Strategy and unified T+1 convention: buy when EMA({cfg['fast']}) crosses above EMA({cfg['slow']}), "
        "sell when it crosses below; signals are generated at the close of day T and **executed at the open of day T+1**; "
        "**all-in trading**: each buy uses all available cash, rounded down to the market's minimum trading unit "
        f"(main board/ChiNext/BSE {C.LOT_SIZE} shares, STAR Market (688/689) 200 shares), "
        "and the single buy quantity does not exceed `stock.max_trade_number` (1,000,000 shares, applied uniformly across engines), "
        "while sells close the entire position; when costs are enabled, the buy quantity is rounded down after pre-deducting "
        "commission from `available cash / (1 + commission rate)`; each stock has an independent account with "
        f"initial capital {_fmt_int(cfg['init_cash'])}. "
        "All engines consume the same raw (unadjusted) hikyuu KData daily bars; no separate adjusted-price series is "
        "passed to any engine (engine-specific extraction and bar/array/panel conversion happen in `prepare()`, "
        "outside the timed region). "
        f"All engines execute under the same T+1 rule: {t1_rule}; buying and selling on the same execution day is not allowed "
        f"({vectorbt_text} additionally masks same-execution-bar exits; hikyuu engines disable the limit-locked delay "
        "`can_trade_when_high_eq_low=True` and add no further price-limit delay rules).",
        "- Dividends and splits convention: hikyuu's `TradeManager` always handles ex-rights/ex-dividend "
        "events (stock dividends/capitalization/cash dividends) with no separate switch: on events dated "
        "`(entry date, today]` it credits `roundEx(qty x bonus x 0.1, 2)` cash, adds `qty x gift / 10` shares "
        "(fractional shares retained), scales `suogu` by ceil/floor, and rounds money/fee/cash/equity to 0.01. "
        "By default the comparison engines run on raw bars without ex-rights/ex-dividend handling. "
        "`--dividends` enables emulation in every comparison engine and writes separate outputs "
        "(`results/results_dividends.json`, `results/figures_dividends/`, `REPORT_per_stock_dividends.md`, "
        "`REPORT_batch_dividends.md`) without overwriting the default results/reports: "
        + "; ".join(emulation_clauses)
        + ". With emulation fills and closed round trips match; final equity can differ "
        "where native accounting/rounding differs.",
        *(
            [
                "- Batch output convention: each batch engine uses its own native output API inside the timed run. "
                "`hikyuu_parallel` uses `parallel_run_sys_np`, which directly returns a structured `numpy.ndarray` "
                "of each account's daily total assets curve (fields `datetime`, `total_assets`, `system_index`), "
                "without constructing per-record `FundsRecord` Python objects; `vectorbt` uses "
                "`pf.value(group_by=False)` to return a numeric matrix. `hikyuu_multi` uses "
                "`inner_analysis_sys_list` (the native core behind `analysis_sys_list_multi`), which returns the "
                "final Performance statistics directly and does not produce asset curves. Accordingly "
                "`hikyuu_parallel` participates only in the curve scenario and `hikyuu_multi` only in the "
                "performance scenario."
            ]
            if part is not None and part["key"] == "batch"
            else []
        ),
        *(
            [
                "- vectorbt panel uses **positional alignment**: each column is the stock's own bar series "
                "(left-aligned, no calendar alignment), so signal generation and T+1 execution timing match "
                "hikyuu's per-stock series semantics (calendar alignment would leave NaN on suspended days, so an "
                "order on the day after a signal falling on a suspension would not fill, inconsistent with "
                "hikyuu's per-stock trading-day semantics; measured to cause fill count differences)."
            ]
            if part is not None and part["key"] == "batch"
            else []
        ),
        "- Commission and slippage convention (zero and cost scenarios are tested separately): "
        "**zero (no cost)** commission 0, slippage 0; "
        f"**cost** commission {cfg['commission_rate']:.2%} of turnover on both sides, "
        f"slippage {cfg['slippage_rate']:.2%} proportionally on both sides "
        f"(buy fill price = planned open x (1 + {cfg['slippage_rate']}), "
        f"sell fill price = planned open x (1 - {cfg['slippage_rate']})). "
        "All engines use a linear proportional convention: "
        + "; ".join(commission_clauses)
        + "; no minimum commission, no separate stamp duty/transfer fee.",
        "- Indicator choice and EMA convention: EMA is used instead of MA because MA can be computed with "
        "sliding-window/prefix-sum shortcuts, which would distort the compute-performance comparison; EMA is "
        "recursive and cannot use such shortcuts. All engines share the same mathematical convention: seeded with "
        "the first close, recursively computed with `alpha = 2 / (n + 1)` "
        f"({ema_details_text}), "
        "and crossovers are strictly above/below (previous bar `fast < slow` and current `fast > slow` buys, otherwise sells).",
        f"- A-share rounding and trading units: order quantity is rounded to A-share 1 lot = {C.LOT_SIZE} shares; "
        "minimum trading units follow actual market rules: "
        f"main board/ChiNext/BSE {C.LOT_SIZE} shares, STAR Market (688/689) 200 shares "
        f"({'; '.join(lot_rule_clauses)}); "
        "all engines round fill prices to the 0.01 CNY minimum tick; "
        "with costs, buy/sell prices are first derived from the slippage ratio (buy x (1 + slippage), sell x (1 - slippage)), "
        "then rounded to 0.01 and clamped to the day's `[low, high]` range, consistent with hikyuu's `fixupSlippagePrice`"
        f"{rounding_details}. Commission is proportional to turnover, with no minimum commission and no separate "
        "stamp duty/transfer fee.",
        f"- Output scenario construction: each engine obtains its asset curve or performance data with its own "
        "native/recommended (fastest) API inside the timed run instead of a hand-maintained ledger, and metric "
        f"definitions are not forced to match hikyuu: {output_method_text}. The benchmark measures the runtime "
        "and memory cost of these native output paths, not the numeric metric values.",
        "",
    ]


def _render_report_footer(results, part=None):
    cfg = results["config"]
    dividends = _dividends_enabled(results)
    active_engines = {e for p in BENCHMARK_PARTS for e in p["engines"]}
    limits = {
        e: n for e, n in (cfg.get("engine_size_limits") or {}).items()
        if e in active_engines
    }
    limit_flags = "".join(f" --engine-size-limit {e}:{n}" for e, n in limits.items())
    per_stock_sizes = ",".join(str(n) for n in cfg.get("per_stock_sizes", []))
    batch_sizes = ",".join(str(n) for n in cfg.get("batch_sizes", []))
    scenarios_text = ",".join(
        sc for sc in OUTPUT_SCENARIOS if sc in results["scenarios"]
    )
    dividend_flag = " --dividends" if dividends else ""
    report_files = _report_files(dividends)
    results_rel = _results_rel(dividends)
    figures_rel = _figures_rel(dividends)
    footer_parts = [part] if part is not None else list(BENCHMARK_PARTS)
    footer_engines = {e for p in footer_parts for e in p["engines"]}
    packages = []
    if footer_engines & {"backtrader"}:
        packages.append("backtrader")
    if footer_engines & {"vectorbt", "vectorbt_loop"}:
        packages.append("vectorbt")
    if footer_engines & {"nautilus", "nautilus_batch"}:
        packages.append("nautilus_trader")
    if footer_engines & {"rqalpha", "rqalpha_batch"}:
        packages.append("rqalpha")
    if footer_engines & {"vnpy", "vnpy_batch"}:
        packages.extend(["vnpy", "vnpy_ctastrategy"])
    pip_line = (
        "python3 -m pip install " + " ".join(packages) + "   # if not installed yet"
        if packages
        else "# hikyuu only; no extra pip packages needed"
    )
    return [
        "## Reproduction",
        "",
        "```bash",
        pip_line,
        f"python3 benchmark/ema_backtest/run_benchmark.py --per-stock-sizes {per_stock_sizes} "
        f"--batch-sizes {batch_sizes} --repeats {cfg['repeats']} "
        f"--output-scenarios {scenarios_text}{limit_flags}{dividend_flag}",
        "# Use --output-scenarios curve,performance and --cost-scenarios zero,cost to control scenarios",
        "# Default: hikyuu always applies ex-rights/ex-dividends; comparison engines run on raw bars;",
        "# add --dividends to run every comparison engine with emulated ex-rights/ex-dividends; it writes",
        "# results/results_dividends.json, results/figures_dividends/, REPORT_per_stock_dividends.md /",
        "# REPORT_batch_dividends.md without overwriting the default results/figures/reports;",
        "# Results accumulate into the existing results file by default (use --reset-results to discard old results)",
        "# Default runs write REPORT_per_stock.md / REPORT_batch.md; --dividends writes",
        "# REPORT_per_stock_dividends.md / REPORT_batch_dividends.md (per-stock and batch are always separate).",
        "```",
        "",
        f"- Output: `benchmark/ema_backtest/{results_rel}` (full data), figures under "
        f"`benchmark/ema_backtest/{figures_rel}/`, and reports "
        f"`{report_files['per_stock']}`, `{report_files['batch']}`.",
        "- Data: uses the system config `~/.hikyuu/hikyuu.ini` via `hikyuu.interactive` directly, "
        "and waits for `sm.wait_data_ready()` preload completion before measuring; that preload/setup time is "
        "excluded from every reported elapsed time (see Timing scope), and the script no longer generates "
        "isolated configs or loads local data separately.",
        "",
    ]


def render_part_report(results, part):
    cfg = results["config"]
    sizes = _part_sizes(cfg, part)
    lines = _render_report_header(results, part, sizes)
    lines += _render_part(results, part, sizes)
    lines += _render_report_footer(results, part)
    return "\n".join(lines)


def generate_charts(results, outdir):
    """Generate per-part PNG charts."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    plt.rcParams["font.sans-serif"] = [
        "Arial Unicode MS",
        "Heiti SC",
        "Hiragino Sans GB",
        "DejaVu Sans",
    ]
    plt.rcParams["axes.unicode_minus"] = False

    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    for part in BENCHMARK_PARTS:
        _generate_overview_chart(results, outdir, plt, np, part)


def _generate_overview_chart(results, outdir, plt, np, part):
    from matplotlib.patches import Patch

    sizes = _part_sizes(results["config"], part)
    scenarios = [sc for sc in OUTPUT_SCENARIOS if sc in results["scenarios"]]
    if not scenarios or not sizes:
        return
    all_engines = [
        e for e in part["engines"]
        if any(
            e in _scenario_view(results, sc)["speed"].get(str(n), {})
            for sc in scenarios
            for n in sizes
        )
    ]
    if not all_engines:
        return
    key = part["key"]
    chart_title = PART_CHART_TITLES.get(key, key)
    participating = {
        sc: [e for e in all_engines if e in _part_scenario_engines(part, sc)]
        for sc in scenarios
    }
    max_bars = max((len(v) for v in participating.values()), default=1) or 1
    bar_width = min(0.24, 0.78 / max_bars)
    cluster_width = max_bars * bar_width + 0.08
    scenario_gap = 0.18
    group_gap = 0.75
    short_scenario = {
        "curve": "Curves",
        "performance": "Perf",
    }
    for mode, stem, suptitle, ylabel in (
        (
            "speed",
            f"overview_speed_{key}",
            f"{chart_title} - median elapsed time per scenario (zero cost)",
            "Median elapsed time (s)",
        ),
        (
            "cost",
            f"overview_cost_speed_{key}",
            f"{chart_title} - median elapsed time per scenario (cost)",
            "Median elapsed time (s)",
        ),
        (
            "throughput",
            f"overview_throughput_{key}",
            f"{chart_title} - throughput per scenario (zero cost)",
            "Throughput (10k bars/s)",
        ),
        (
            "cost_throughput",
            f"overview_cost_throughput_{key}",
            f"{chart_title} - throughput per scenario (cost)",
            "Throughput (10k bars/s)",
        ),
        (
            "memory",
            f"overview_memory_delta_{key}",
            f"{chart_title} - backtest memory delta per scenario (zero cost)",
            "Backtest RSS delta (MB)",
        ),
    ):
        fig, (ax, ax_zoom) = plt.subplots(
            2,
            1,
            figsize=(12.5, 8.8),
            dpi=150,
            sharex=True,
            gridspec_kw={"height_ratios": [1.1, 1.0]},
        )
        clusters = []
        tick_positions, tick_labels, separators = [], [], []
        cursor = 0.0
        for g, n in enumerate(sizes):
            sn = str(n)
            total_bars = results["dataset"]["sizes"][sn]["total_bars"]
            for sc in scenarios:
                view = _scenario_view(results, sc)
                entries = []
                for engine in participating[sc]:
                    if mode == "memory":
                        r = view["memory"].get(sn, {}).get(engine)
                    elif mode in ("cost", "cost_throughput"):
                        r = (view.get("cost") or {}).get("speed", {}).get(sn, {}).get(engine)
                    else:
                        r = view["speed"].get(sn, {}).get(engine)
                    if r is None:
                        continue
                    if mode == "memory":
                        value = max(r["delta_rss_mb"], 0.005)
                    elif mode in ("throughput", "cost_throughput"):
                        value = total_bars / r["median_sec"] / 10000.0
                    else:
                        value = r["median_sec"]
                    entries.append((engine, value))
                center = cursor + cluster_width / 2
                clusters.append((center, entries))
                tick_positions.append(center)
                tick_labels.append(f"{n}\n{short_scenario[sc]}")
                cursor += cluster_width + scenario_gap
            group_end = cursor - scenario_gap
            if g < len(sizes) - 1:
                separators.append(group_end + group_gap / 2)
            cursor = group_end + group_gap
        has_data = any(entries for _center, entries in clusters)
        if not has_data:
            plt.close(fig)
            continue

        def _detail_entries(entries):
            if not entries:
                return []
            values = [value for _engine, value in entries]
            if mode in ("throughput", "cost_throughput"):
                cutoff = max(values) / 10.0
                return [(e, v) for e, v in entries if v >= cutoff]
            cutoff = min(values) * 10.0
            return [(e, v) for e, v in entries if v <= cutoff]

        for center, entries in clusters:
            nbars = len(entries)
            if not nbars:
                continue
            positions = [
                center + (j - (nbars - 1) / 2) * bar_width for j in range(nbars)
            ]
            for (engine, value), pos in zip(entries, positions):
                ax.bar(
                    pos, value, bar_width * 0.92,
                    label=CHART_LABELS.get(engine, engine),
                    color=CHART_COLORS.get(engine),
                )
            detail = _detail_entries(entries)
            detail_engines = {engine for engine, _value in detail}
            for (engine, value), pos in zip(entries, positions):
                if engine not in detail_engines:
                    continue
                ax_zoom.bar(
                    pos, value, bar_width * 0.92,
                    label=CHART_LABELS.get(engine, engine),
                    color=CHART_COLORS.get(engine),
                )
                ax_zoom.text(
                    pos,
                    value,
                    f"{value:.4g}",
                    ha="center",
                    va="bottom",
                    fontsize=6,
                    rotation=90,
                    clip_on=False,
                )

        ax.set_xlim(-0.2, cursor - group_gap + 0.2)
        ax.set_title("All engines (full linear scale)", loc="left", fontsize=9)
        ax.tick_params(axis="x", labelbottom=False)
        if mode == "memory":
            zoom_title = "Detail: engines within 10x of the lowest delta per group"
        else:
            zoom_title = "Detail: engines within 10x of the fastest per group"
        ax_zoom.set_title(zoom_title, loc="left", fontsize=9)
        ax_zoom.set_xticks(tick_positions)
        ax_zoom.set_xticklabels(tick_labels, fontsize=8)
        ax_zoom.tick_params(axis="x", pad=4)
        ax_zoom.margins(y=0.22)
        for axis in (ax, ax_zoom):
            for xsep in separators:
                axis.axvline(xsep, color="0.75", linewidth=0.9, linestyle="--")
            axis.set_ylabel(ylabel)
            axis.grid(axis="y", alpha=0.3)
        plotted_engines = [
            e
            for e in all_engines
            if any(e in participating[sc] for sc in scenarios)
        ]
        handles = [
            Patch(facecolor=CHART_COLORS.get(e), label=CHART_LABELS.get(e, e))
            for e in plotted_engines
        ]
        fig.suptitle(suptitle, fontsize=12, y=0.98)
        fig.legend(
            handles=handles, loc="lower center", bbox_to_anchor=(0.5, 0.02),
            ncol=len(handles), fontsize=8, frameon=False
        )
        fig.tight_layout(rect=(0, 0.07, 1, 0.94))
        fig.savefig(outdir / f"{stem}.png", bbox_inches="tight")
        plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description="EMA cross backtest benchmark")
    parser.add_argument(
        "--per-stock-sizes",
        default="1,10",
        help="comma-separated universe sizes for the per-stock part "
        "(hikyuu / vectorbt_loop / backtrader / NautilusTrader / RQAlpha / vnpy), e.g. 1,10",
    )
    parser.add_argument(
        "--batch-sizes",
        default="100",
        help="comma-separated universe sizes for the batch/parallel part "
        "(hikyuu_parallel / hikyuu_multi / vectorbt), e.g. 1000,3000,6000",
    )
    parser.add_argument("--repeats", type=int, default=C.DEFAULT_REPEATS)
    parser.add_argument(
        "--results",
        default=None,
        help="results JSON path (default: results/results.json; "
        "with --dividends: results/results_dividends.json)",
    )
    parser.add_argument(
        "--report-dir",
        default=str(C.DEFAULT_REPORT_DIR),
        help="directory for the generated per-stock/batch reports",
    )
    parser.add_argument(
        "--cost-scenarios",
        default="zero,cost",
        help="comma-separated cost scenarios: zero (no cost), cost (commission+slippage)",
    )
    parser.add_argument(
        "--parts",
        default="per_stock,batch",
        help="comma-separated benchmark parts to run: per_stock, batch "
        "(default: per_stock,batch; other parts' existing results are kept via merge)",
    )
    parser.add_argument(
        "--output-scenarios",
        default=",".join(OUTPUT_SCENARIOS),
        help="comma-separated output scenarios: curve (asset curves), "
        "performance (final performance statistics); hikyuu always applies ex-rights/ex-dividends, "
        "comparison engines skip them unless --dividends is passed",
    )
    parser.add_argument(
        "--dividends",
        action="store_true",
        help="emulate hikyuu ex-rights/ex-dividend handling in every comparison engine "
        "(per-stock and batch); "
        "writes results/results_dividends.json, results/figures_dividends/ and "
        "REPORT_per_stock_dividends.md / REPORT_batch_dividends.md without overwriting "
        "the default results/figures/reports",
    )
    parser.add_argument(
        "--skip-memory",
        action="store_true",
        help="skip zero-scenario memory measurement and reuse existing memory results if present",
    )
    parser.add_argument(
        "--reset-results",
        action="store_true",
        help="discard earlier results instead of merging prior sizes into the new results",
    )
    parser.add_argument(
        "--engine-size-limit",
        action="append",
        default=[],
        metavar="ENGINE:N",
        help="limit an engine to sizes <= N, e.g. backtrader:3000 (repeatable)",
    )
    args = parser.parse_args()

    engine_size_limits = {}
    for item in args.engine_size_limit:
        name, _, lim = item.partition(":")
        if not lim.strip().isdigit():
            parser.error(f"--engine-size-limit expects ENGINE:N, got: {item}")
        engine_size_limits[name.strip()] = int(lim)

    def _engine_runs_at(engine, size):
        return size <= engine_size_limits.get(engine, 10 ** 9)

    parts_arg = [p.strip() for p in args.parts.split(",") if p.strip()]
    valid_part_keys = [p["key"] for p in BENCHMARK_PARTS]
    if not parts_arg or any(p not in valid_part_keys for p in parts_arg):
        parser.error(f"--parts must be a comma-separated subset of: {','.join(valid_part_keys)}")
    active_parts = tuple(p for p in BENCHMARK_PARTS if p["key"] in parts_arg)
    sizes_by_part = {
        "per_stock": sorted({int(x) for x in args.per_stock_sizes.split(",") if x.strip()}),
        "batch": sorted({int(x) for x in args.batch_sizes.split(",") if x.strip()}),
    }
    if not sizes_by_part["per_stock"] or not sizes_by_part["batch"]:
        parser.error("--per-stock-sizes and --batch-sizes must not be empty")
    sizes = sorted(set(sizes_by_part["per_stock"]) | set(sizes_by_part["batch"]))
    active_sizes = sorted(
        {n for part in active_parts for n in sizes_by_part[part["key"]]}
    )
    repeats_by_size = {str(n): _effective_repeats(n, args.repeats) for n in sizes}

    cost_scenarios = [s.strip() for s in args.cost_scenarios.split(",") if s.strip()]
    if not cost_scenarios or any(s not in ("zero", "cost") for s in cost_scenarios):
        parser.error("--cost-scenarios must be a comma-separated subset of: zero, cost")
    cost_scenarios = [s for s in ("zero", "cost") if s in cost_scenarios]

    output_scenarios = [s.strip() for s in args.output_scenarios.split(",") if s.strip()]
    if not output_scenarios or any(s not in OUTPUT_SCENARIOS for s in output_scenarios):
        parser.error(f"--output-scenarios must be a comma-separated subset of: {OUTPUT_SCENARIOS}")
    output_scenarios = [s for s in OUTPUT_SCENARIOS if s in output_scenarios]

    os.environ.setdefault("MPLBACKEND", "Agg")
    config_path = C.system_config_path()
    if not config_path.exists():
        parser.error(f"System hikyuu config not found: {config_path}")
    print(f"System hikyuu config: {config_path}", flush=True)
    print("Loading hikyuu.interactive and waiting for data preload ...", flush=True)
    hk, preload_import_sec, preload_wait_sec = preload_system_hikyuu()
    print(
        f"Preload ready: import {preload_import_sec:.2f}s, wait {preload_wait_sec:.2f}s",
        flush=True,
    )
    print(
        f"Per-stock sizes: {sizes_by_part['per_stock']}, "
        f"Batch sizes: {sizes_by_part['batch']}, repeats: {repeats_by_size}",
        flush=True,
    )
    print("Building/loading universe manifest ...", flush=True)
    universe_meta = prime_universe(max(sizes))

    if args.results:
        results_path = Path(args.results)
    elif args.dividends:
        results_path = C.DEFAULT_RESULTS_FILE.with_name(DIVIDEND_RESULTS_FILE)
    else:
        results_path = C.DEFAULT_RESULTS_FILE
    existing = {}
    if results_path.exists():
        try:
            existing = json.loads(results_path.read_text(encoding="utf-8"))
        except Exception:
            existing = {}
    existing_scenarios = existing.get("scenarios", {})

    results_scenarios = {}
    dataset = None
    for scenario in output_scenarios:
        engines = _scenario_engines(scenario)
        part_engines = {
            part["key"]: [e for e in part["engines"] if e in engines]
            for part in BENCHMARK_PARTS
        }
        curve = scenario == "curve"
        perf = scenario == "performance"
        old = existing_scenarios.get(scenario, {})
        print(f"=== Output scenario: {scenario} ===", flush=True)

        if "zero" in cost_scenarios:
            print("--- zero (no commission/slippage) ---", flush=True)
            speed_results = {str(n): {} for n in active_sizes}
            memory_results = {str(n): {} for n in active_sizes}
            if args.skip_memory:
                memory_results = old.get("memory", {})
                if not memory_results:
                    raise RuntimeError("--skip-memory requires existing memory results")
            for part in active_parts:
                key = part["key"]
                for n in sizes_by_part[key]:
                    sn = str(n)
                    reps = repeats_by_size[sn]
                    for engine in part_engines[key]:
                        if not _engine_runs_at(engine, n):
                            continue
                        print(
                            f"[zero][N={n}][{engine}] speed run (repeats={reps}) ...",
                            flush=True,
                        )
                        speed_results[sn][engine] = run_child(
                            engine,
                            "speed",
                            n,
                            reps,
                            cost=False,
                            curve=curve,
                            perf=perf,
                            dividends=args.dividends,
                        )
                        print(
                            f"[zero][N={n}][{engine}] median "
                            f"{speed_results[sn][engine]['median_sec']:.4f}s",
                            flush=True,
                        )
                        if not args.skip_memory:
                            print(f"[zero][N={n}][{engine}] memory run ...", flush=True)
                            memory_results.setdefault(sn, {})
                            memory_results[sn][engine] = run_child(
                                engine,
                                "memory",
                                n,
                                args.repeats,
                                cost=False,
                                curve=curve,
                                perf=perf,
                                dividends=args.dividends,
                            )
        else:
            if not old.get("speed") or not old.get("memory"):
                raise RuntimeError(
                    f"Cannot skip zero cost scenario for {scenario}: "
                    f"existing zero results not found in {results_path}"
                )
            speed_results = old["speed"]
            memory_results = old["memory"]

        if "cost" in cost_scenarios:
            print(
                f"--- cost (commission={C.COMMISSION_RATE}, slippage={C.SLIPPAGE_RATE}) ---",
                flush=True,
            )
            cost_speed_results = {str(n): {} for n in active_sizes}
            for part in active_parts:
                key = part["key"]
                for n in sizes_by_part[key]:
                    sn = str(n)
                    reps = repeats_by_size[sn]
                    for engine in part_engines[key]:
                        if not _engine_runs_at(engine, n):
                            continue
                        print(
                            f"[cost][N={n}][{engine}] speed run (repeats={reps}) ...",
                            flush=True,
                        )
                        cost_speed_results[sn][engine] = run_child(
                            engine,
                            "speed",
                            n,
                            reps,
                            cost=True,
                            curve=curve,
                            perf=perf,
                            dividends=args.dividends,
                        )
                        print(
                            f"[cost][N={n}][{engine}] median "
                            f"{cost_speed_results[sn][engine]['median_sec']:.4f}s",
                            flush=True,
                        )
        else:
            old_cost = old.get("cost") or {}
            cost_speed_results = old_cost.get("speed", {})

        if dataset is None:
            dataset_sizes = {}
            for n in active_sizes:
                first = next(
                    (speed_results[str(n)][e] for e in engines if e in speed_results[str(n)]),
                    None,
                )
                dataset_sizes[str(n)] = {
                    "stock_count": first["stock_count"],
                    "total_bars": first["total_bars"],
                    "sample_codes": first.get("sample_codes", []),
                }
            first0 = next(
                (
                    speed_results[str(active_sizes[0])][e]
                    for e in engines
                    if e in speed_results[str(active_sizes[0])]
                ),
                None,
            )
            dataset = {
                "first_date": first0["first_date"],
                "last_date": first0["last_date"],
                "calendar_bars": first0["calendar_bars"],
                "bars_min": first0["bars_min"],
                "bars_max": first0["bars_max"],
                "sizes": dataset_sizes,
            }

        results_scenarios[scenario] = {
            "speed": speed_results,
            "memory": memory_results,
            "cost": {
                "commission": C.COMMISSION_RATE,
                "slippage": C.SLIPPAGE_RATE,
                "speed": cost_speed_results,
            },
        }

    results = {
        "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "env": collect_env(),
        "config": {
            "hikyuu_config": str(config_path),
            "preload_import_sec": preload_import_sec,
            "preload_wait_sec": preload_wait_sec,
            "sizes": sizes,
            "per_stock_sizes": sizes_by_part["per_stock"],
            "batch_sizes": sizes_by_part["batch"],
            "repeats": args.repeats,
            "repeats_by_size": repeats_by_size,
            "fast": C.EMA_FAST,
            "slow": C.EMA_SLOW,
            "order_mode": "all_in",
            "lot_size": C.LOT_SIZE,
            "init_cash": C.INIT_CASH,
            "start_date": C.START_DATE,
            "end_date": C.END_DATE,
            "commission_rate": C.COMMISSION_RATE,
            "slippage_rate": C.SLIPPAGE_RATE,
            "cost_scenarios": cost_scenarios,
            "output_scenarios": output_scenarios,
            "engine_size_limits": engine_size_limits,
            "dividends": bool(args.dividends),
        },
        "dataset": dataset,
        "scenarios": results_scenarios,
        "universe_meta": {
            "calendar_bars": universe_meta["calendar_bars"],
            "bars_min": universe_meta["bars_min"],
            "bars_max": universe_meta["bars_max"],
            "total_bars_max": universe_meta["total_bars"],
        },
    }
    hikyuu_version = next(
        (
            row.get("hikyuu_version")
            for sc in output_scenarios
            for size_map in results["scenarios"][sc]["speed"].values()
            for row in size_map.values()
            if row.get("hikyuu_version")
        ),
        "unknown",
    )
    results["env"]["hikyuu"] = hikyuu_version

    if not args.reset_results:
        results = _merge_existing_results(results, existing)
    results_path.parent.mkdir(parents=True, exist_ok=True)
    results_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    figures_dir = results_path.parent / (
        DIVIDEND_FIGURES_DIR if args.dividends else "figures"
    )
    generate_charts(results, figures_dir)
    print(f"Results: {results_path}")
    print(f"Figures: {figures_dir}")

    report_dir = Path(args.report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    report_files = _report_files(args.dividends)
    report_paths = []
    for part in BENCHMARK_PARTS:
        report_path = report_dir / report_files[part["key"]]
        report_path.write_text(render_part_report(results, part), encoding="utf-8")
        report_paths.append(report_path)
    for report_path in report_paths:
        print(f"Report:  {report_path}")


if __name__ == "__main__":
    main()
