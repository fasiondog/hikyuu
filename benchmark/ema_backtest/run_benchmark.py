"""EMA cross backtest benchmark: output scenarios with unified dividend handling.

hikyuu's TradeManager always applies ex-rights/ex-dividend events (no toggle), so the
benchmark runs a single dividend-handling convention instead of crossed modes.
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

# Output scenarios: what each engine must produce inside its timed region. All scenarios use
# hikyuu's default ex-rights/ex-dividend handling (the other engines mirror the same ledger).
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
#   1) per-stock: hikyuu per-stock, backtrader, vectorbt per-stock loop;
#   2) batch/parallel: hikyuu parallel, hikyuu multi, vectorbt panel.
# hikyuu_multi's analysis_sys_list_multi runs the systems and builds the Performance statistics
# inside its C++ parallel loop (no curves, no run-only mode), so its native timing scope only
# matches the performance scenario.
BENCHMARK_PARTS = (
    {
        "key": "per_stock",
        "title": "Part 1: Per-stock backtest (hikyuu per-stock / vectorbt per-stock / backtrader)",
        "engines": ("hikyuu", "vectorbt_loop", "backtrader"),
    },
    {
        "key": "batch",
        "title": "Part 2: Batch/parallel backtest (hikyuu_parallel / hikyuu_multi / vectorbt panel)",
        "engines": ("hikyuu_parallel", "hikyuu_multi", "vectorbt"),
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
    "hikyuu_multi": "hikyuu_multi (analysis_sys_list_multi)",
    "hikyuu_parallel": "hikyuu_parallel (batch parallel)",
    "backtrader": "backtrader",
    "vectorbt": "vectorbt (panel vectorized)",
    "vectorbt_loop": "vectorbt_loop (per-stock loop)",
}
CHART_LABELS = {
    "hikyuu": "hikyuu",
    "hikyuu_multi": "hikyuu_multi",
    "hikyuu_parallel": "hikyuu_parallel",
    "backtrader": "backtrader",
    "vectorbt": "vectorbt (panel)",
    "vectorbt_loop": "vectorbt_loop (per-stock)",
}
CHART_COLORS = {
    "hikyuu": "#d62728",
    "hikyuu_multi": "#ff7f0e",
    "hikyuu_parallel": "#e377c2",
    "backtrader": "#9467bd",
    "vectorbt": "#1f77b4",
    "vectorbt_loop": "#17becf",
}
LARGE_SIZE_SINGLE_RUN = 3000

# Baseline engine the slowdown ratios are relative to (per scenario).
BASELINE_ENGINE = "hikyuu"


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
    engine, mode, stocks, repeats, cost=False, curve=False, perf=False
):
    """Run one engine measurement in a forked child that inherits the preloaded hikyuu state."""
    if str(ENGINES_DIR) not in sys.path:
        sys.path.insert(0, str(ENGINES_DIR))
    mod = importlib.import_module(f"{engine}_engine")
    prepared, meta, load_sec, convert_sec = mod.prepare(
        stocks, cost=cost, curve=curve, perf=perf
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
    else:
        import vectorbt as vbt

        payload["vectorbt_version"] = vbt.__version__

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


def _fork_child(
    engine, mode, stocks, repeats, cost=False, curve=False, perf=False
):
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
    engine, mode, stocks, repeats, cost=False, curve=False, perf=False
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
    engine, mode, stocks, repeats, cost=False, curve=False, perf=False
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
        )
    return _subprocess_child(
        engine,
        mode,
        stocks,
        repeats,
        cost=cost,
        curve=curve,
        perf=perf,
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
        for field in ("speed", "memory"):
            merged = dict(old_sc.get(field) or {})
            merged.update(sc_data.get(field) or {})
            sc_data[field] = merged
        old_cost = old_sc.get("cost") or {}
        new_cost = sc_data.get("cost") or {}
        merged_cost_speed = dict(old_cost.get("speed") or {})
        merged_cost_speed.update(new_cost.get("speed") or {})
        new_cost["speed"] = merged_cost_speed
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
    key = part["key"]
    chart_title = PART_CHART_TITLES.get(key, key)
    has_memory = any(
        bool(_scenario_view(results, sc)["memory"].get(str(n)))
        for sc in scenarios
        for n in sizes
    )
    has_cost = any(
        bool((_scenario_view(results, sc).get("cost") or {}).get("speed"))
        for sc in scenarios
    )
    lines = [
        f"## {part['title']}",
        "",
        f"Test sizes: N = {sizes_text}. All output scenarios are merged into a single side-by-side table; "
        "the table shows the median backtest time (s) per scenario, "
        f"`zero` = no commission/slippage, `cost` = commission {commission:.2%} + slippage {slippage:.2%}; "
        "a blank cell means the engine does not participate in that scenario/size.",
        "",
        "### Elapsed time",
        "",
        f"![{chart_title} zero elapsed time](results/figures/overview_speed_{key}.png)",
        "",
        f"> Figure: median elapsed time per output scenario ({chart_title}, zero cost, log scale).",
    ]
    if has_cost:
        lines += [
            "",
            f"![{chart_title} cost elapsed time](results/figures/overview_cost_speed_{key}.png)",
            "",
            f"> Figure: median elapsed time per output scenario ({chart_title}, cost, log scale).",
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
        "Throughput = total bars in the backtest range / median elapsed time, in units of 10k bars/s; "
        "within one size it is the reciprocal of elapsed time.",
        "",
        f"![{chart_title} zero throughput](results/figures/overview_throughput_{key}.png)",
        "",
        f"> Figure: throughput per output scenario ({chart_title}, zero cost, log scale).",
    ]
    if has_cost:
        lines += [
            "",
            f"![{chart_title} cost throughput](results/figures/overview_cost_throughput_{key}.png)",
            "",
            f"> Figure: throughput per output scenario ({chart_title}, cost, log scale).",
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

    lines += ["", "### Consistency check", ""]
    for n in sizes:
        sn = str(n)
        fills_values, rts, eqs = set(), set(), []
        eq_base = None
        base_label = None
        for sc in scenarios:
            view = _scenario_view(results, sc)
            for engine in _part_scenario_engines(part, sc):
                r = view["speed"].get(sn, {}).get(engine)
                if r is None:
                    continue
                if r.get("fills") is not None:
                    fills_values.add(r["fills"])
                rts.add(r["round_trips"])
                eqs.append(r["final_equity"])
                if eq_base is None:
                    eq_base = r["final_equity"]
                    base_label = engine
        if not eqs:
            continue
        max_rel = (
            max(abs(eq - eq_base) / max(abs(eq_base), 1.0) for eq in eqs)
            if eq_base
            else 0.0
        )
        lines.append(
            f"- N={n}: fills {'identical' if len(fills_values) <= 1 else 'differ'}"
            f", closed round trips {'identical' if len(rts) <= 1 else 'differ'}"
            f", max relative difference in final equity (vs {ENGINE_LABELS.get(base_label, base_label)})"
            f" {max_rel:.4%}."
        )

    if has_memory:
        lines += [
            "",
            "### Memory usage (zero cost)",
            "",
            "Measured in a separate child process: baseline RSS is recorded after data preparation/conversion "
            "and warmup, then the process RSS is sampled every 1 ms during the backtest to obtain the peak; "
            "engines use different memory representations and the measuring child inherits the preload state, "
            "so **total RSS is not directly comparable across engines**; refer mainly to the backtest delta "
            "(peak - baseline).",
            "",
            f"![{chart_title} memory delta](results/figures/overview_memory_delta_{key}.png)",
            "",
            f"> Figure: backtest-phase peak RSS delta versus baseline per output scenario ({chart_title}, MB, log scale).",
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


def _render_report_header(results, part=None, sizes=None):
    env = results["env"]
    cfg = results["config"]
    ds = results["dataset"]
    if sizes is None:
        sizes = [int(s) for s in cfg["sizes"]]
    hikyuu_version = env.get("hikyuu", "unknown")
    limits = cfg.get("engine_size_limits") or {}
    limits_text = (
        ", ".join(f"{ENGINE_LABELS.get(e, e)} tested for N<={n}" for e, n in limits.items())
        if limits
        else "none"
    )
    if part is not None:
        part_title = PART_CHART_TITLES.get(part["key"], part["key"])
        report_title = (
            f"# Hikyuu / VectorBT / Backtrader Backtest Performance Comparison Report — {part_title}"
        )
        intro = (
            f"This report covers: {part['title']}, "
            f"test sizes N = {', '.join(str(n) for n in sizes)}. "
            "All output scenarios (return asset curves / backtest + final performance) "
            "are merged into a single side-by-side comparison table; "
            "dividends and splits follow hikyuu's default handling convention in all engines."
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
        report_title = "# Hikyuu / VectorBT / Backtrader Backtest Performance Comparison Report"
        intro = (
            "This report consists of two parts: " + parts_text + ". "
            "Within each part, all output scenarios (return asset curves / backtest + final performance) "
            "are merged into a single side-by-side comparison table; "
            "dividends and splits follow hikyuu's default handling convention in all engines."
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
        f"| vectorbt | {env['vectorbt']} |",
        f"| backtrader | {env['backtrader']} |",
        f"| numpy / pandas | {env['numpy']} / {env['pandas']} |",
        "",
        "## Dataset and unified conventions",
        "",
        f"- Data source: system config `{cfg['hikyuu_config']}`, loaded uniformly through `hikyuu.interactive` "
        f"(`load_hikyuu()`) with `sm.wait_data_ready()` waiting for preload completion "
        f"(import {cfg['preload_import_sec']:.2f}s, preload wait {cfg['preload_wait_sec']:.2f}s); "
        "all engines use the same preloaded daily data.",
        f"- Engine size limits: {limits_text}.",
        grouping_line,
        f"- Backtest range: `{ds['first_date']} ~ {ds['last_date']}` (~10 years, "
        f"{ds['calendar_bars']} calendar bars). **Coverage is relaxed**: not every stock is required to cover the full window; "
        "each stock uses its own actual daily bars within the window (stocks listed mid-window have shorter history, "
        f"stocks delisted mid-window are only valid before their delisting date); the actual bars per stock are "
        f"{ds['bars_min']} ~ {ds['bars_max']}.",
        "- Universe: stock types are limited to A-share/ChiNext/STAR Market/Beijing Stock Exchange, sorted by "
        "`(market, code)` and interleaved round-robin across markets; test sizes are nested prefixes of it: "
        + ", ".join(
            f"N={n} ({_fmt_int(ds['sizes'][str(n)]['total_bars'])} bars)" for n in sizes
        )
        + ".",
        f"- Universe sample (N={sizes[0]}): `{', '.join(ds['sizes'][str(sizes[0])].get('sample_codes', []))}`"
        " (full data in `results/results.json` and `.runtime/universe_*.json`).",
        f"- Strategy and unified T+1 convention: buy when EMA({cfg['fast']}) crosses above EMA({cfg['slow']}), "
        "sell when it crosses below; signals are generated at the close of day T and **executed at the open of day T+1**; "
        "**all-in trading**: each buy uses all available cash, rounded down to the market's minimum trading unit "
        f"(main board/ChiNext/BSE {C.LOT_SIZE} shares, STAR Market (688/689) 200 shares), "
        "and the single buy quantity does not exceed `stock.maxTradeNumber` (1,000,000 shares, applied uniformly across engines), "
        "while sells close the entire position; when costs are enabled, the buy quantity is rounded down after pre-deducting "
        "commission from `available cash / (1 + commission rate)`; each stock has an independent account with "
        f"initial capital {_fmt_int(cfg['init_cash'])}. "
        "All engines execute under the same T+1 rule: hikyuu explicitly sets `buy_delay=True` / `sell_delay=True`, "
        "backtrader uses market orders executed at next-day open, and vectorbt shifts entry/exit signals by `shift(1)` "
        "to the next trading day; buying and selling on the same execution day is not allowed (vectorbt additionally "
        "masks same-execution-bar exits; hikyuu engines disable the limit-locked delay `can_trade_when_high_eq_low=True` "
        "and add no further price-limit delay rules).",
        "- Dividends and splits convention: hikyuu's `TradeManager` handles ex-rights/ex-dividend events (stock dividends/"
        "capitalization/ cash dividends) by default with no separate switch; all engines reproduce this convention "
        "(backtrader applies occurred events before matching in `next_open()`; vectorbt builds the equivalent price "
        "`G x raw price + D` per holding segment and adjusts the sell-bar commission rate) so that positions, cash, "
        "and final equity align.",
        *(
            [
                "- Asset curve output convention: `hikyuu_parallel` uses `parallel_run_sys_np` to directly return "
                "a structured `numpy.ndarray` of each account's daily total assets curve (fields `datetime`, "
                "`total_assets`), without constructing per-record `FundsRecord` Python objects; "
                "`vectorbt` uses `pf.value(group_by=False)` to return a numeric matrix."
            ]
            if part is not None and part["key"] == "batch"
            else []
        ),
        "- vectorbt panel uses **positional alignment**: each column is the stock's own bar series (left-aligned, "
        "no calendar alignment), so signal generation and T+1 execution timing match hikyuu's per-stock series semantics "
        "(calendar alignment would leave NaN on suspended days, so an order on the day after a signal falling on a "
        "suspension would not fill, inconsistent with hikyuu/backtrader per-stock trading-day semantics; measured to "
        "cause fill count differences).",
        f"- Commission and slippage convention (the zero / cost cost scenarios are tested separately for all scenarios): "
        "**zero (no cost)** commission 0, slippage 0; "
        f"**cost** commission {cfg['commission_rate']:.2%} of turnover on both sides, "
        f"slippage {cfg['slippage_rate']:.2%} proportionally on both sides "
        f"(buy fill price = planned open x (1 + {cfg['slippage_rate']}), "
        f"sell fill price = planned open x (1 - {cfg['slippage_rate']})). "
        "All engines use a linear proportional convention: "
        "hikyuu `TC_Fixed(commission=..., lowest_commission=0, stamptax=0, per_lot=0, others=0)` + "
        "`SP_FixedPercent(...)`; backtrader `setcommission(commission=...)` + "
        "`set_slippage_perc(..., slip_open=True, slip_limit=True, slip_match=True, slip_out=True)` "
        "(Broker execution layer then rounds/clamps to 0.01); "
        "vectorbt uses `fees=...` and explicitly computes the execution price matrix including slippage, 0.01 rounding, "
        "and high/low clamping inside the timed region (native `slippage` disabled); no minimum commission, "
        "no separate stamp duty/transfer fee.",
        "- All engines use EMA (recursive exponential moving average, which cannot use prefix sums/rolling windows like MA) "
        "with the same mathematical convention: seeded with the first close, recursively computed with `alpha = 2 / (n + 1)` "
        "(hikyuu `EMA` / backtrader custom `bt.Indicator` / vectorbt `pandas ewm(adjust=False)`), "
        "and crossovers are strictly above/below (previous bar `fast < slow` and current `fast > slow` buys, otherwise sells).",
        f"- A-share rounding and trading units: order quantity is rounded to A-share 1 lot = {C.LOT_SIZE} shares; "
        "minimum trading units follow actual market rules: "
        f"main board/ChiNext/BSE {C.LOT_SIZE} shares, STAR Market (688/689) 200 shares "
        "(hikyuu validates and rounds automatically via `Stock.min_trade_number`, backtrader computes all-in shares "
        "with the same value, vectorbt sets each stock's minimum trading unit via an isomorphic `size_granularity` panel); "
        "all engines round fill prices to the 0.01 CNY minimum tick; "
        "with costs, buy/sell prices are first derived from the slippage ratio (buy x (1 + slippage), sell x (1 - slippage)), "
        "then rounded to 0.01 and clamped to the day's `[low, high]` range, consistent with hikyuu's `fixupSlippagePrice` "
        "(backtrader rounds/clamps in the Broker execution layer, vectorbt via the explicit execution price matrix with "
        "native slippage disabled). Commission is proportional to turnover, with no minimum commission and no separate "
        "stamp duty/transfer fee.",
        "",
    ]


def _render_report_footer(results):
    cfg = results["config"]
    limits = cfg.get("engine_size_limits") or {}
    limit_flags = "".join(f" --engine-size-limit {e}:{n}" for e, n in limits.items())
    per_stock_sizes = ",".join(str(n) for n in cfg.get("per_stock_sizes", []))
    batch_sizes = ",".join(str(n) for n in cfg.get("batch_sizes", []))
    scenarios_text = ",".join(
        sc for sc in OUTPUT_SCENARIOS if sc in results["scenarios"]
    )
    return [
        "## Reproduction",
        "",
        "```bash",
        "python3 -m pip install backtrader vectorbt   # if not installed yet",
        f"python3 benchmark/ema_backtest/run_benchmark.py --per-stock-sizes {per_stock_sizes} "
        f"--batch-sizes {batch_sizes} --repeats {cfg['repeats']} "
        f"--output-scenarios {scenarios_text}{limit_flags}",
        "# Use --output-scenarios curve,performance and --cost-scenarios zero,cost to control scenarios",
        "# By default results accumulate and merge into the existing results.json (use --reset-results to discard old results)",
        "# Separate reports are generated for per-stock and batch/parallel: REPORT_per_stock.md / REPORT_batch.md",
        "```",
        "",
        "- Output: `benchmark/ema_backtest/results/results.json` (full data) and reports "
        "`REPORT_per_stock.md`, `REPORT_batch.md`.",
        "- Data: uses the system config `~/.hikyuu/hikyuu.ini` via `hikyuu.interactive` directly, "
        "and waits for `sm.wait_data_ready()` preload completion before measuring; the script no longer generates "
        "isolated configs or loads local data separately.",
        "",
    ]


def render_part_report(results, part):
    cfg = results["config"]
    sizes = _part_sizes(cfg, part)
    lines = _render_report_header(results, part, sizes)
    lines += _render_part(results, part, sizes)
    lines += _render_report_footer(results)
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
            "Median elapsed time (s, log scale)",
        ),
        (
            "cost",
            f"overview_cost_speed_{key}",
            f"{chart_title} - median elapsed time per scenario (cost)",
            "Median elapsed time (s, log scale)",
        ),
        (
            "throughput",
            f"overview_throughput_{key}",
            f"{chart_title} - throughput per scenario (zero cost)",
            "Throughput (10k bars/s, log scale)",
        ),
        (
            "cost_throughput",
            f"overview_cost_throughput_{key}",
            f"{chart_title} - throughput per scenario (cost)",
            "Throughput (10k bars/s, log scale)",
        ),
        (
            "memory",
            f"overview_memory_delta_{key}",
            f"{chart_title} - backtest memory delta per scenario (zero cost)",
            "Backtest RSS delta (MB, log scale)",
        ),
    ):
        fig, ax = plt.subplots(figsize=(12.5, 5.4), dpi=150)
        has_data = False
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
                nbars = len(entries)
                if nbars:
                    for j, (engine, value) in enumerate(entries):
                        pos = center + (j - (nbars - 1) / 2) * bar_width
                        ax.bar(
                            pos, value, bar_width * 0.92,
                            label=CHART_LABELS.get(engine, engine),
                            color=CHART_COLORS.get(engine),
                        )
                        has_data = True
                tick_positions.append(center)
                tick_labels.append(f"{n}\n{short_scenario[sc]}")
                cursor += cluster_width + scenario_gap
            group_end = cursor - scenario_gap
            if g < len(sizes) - 1:
                separators.append(group_end + group_gap / 2)
            cursor = group_end + group_gap
        if not has_data:
            plt.close(fig)
            continue
        ax.set_yscale("log")
        ax.set_xlim(-0.2, cursor - group_gap + 0.2)
        ax.set_xticks(tick_positions)
        ax.set_xticklabels(tick_labels, fontsize=8)
        ax.tick_params(axis="x", pad=4)
        for xsep in separators:
            ax.axvline(xsep, color="0.75", linewidth=0.9, linestyle="--")
        ax.set_ylabel(ylabel)
        ax.grid(axis="y", alpha=0.3, which="both")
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
        fig.tight_layout(rect=(0, 0.10, 1, 0.94))
        fig.savefig(outdir / f"{stem}.png", bbox_inches="tight")
        plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description="EMA cross backtest benchmark")
    parser.add_argument(
        "--per-stock-sizes",
        default="1,10",
        help="comma-separated universe sizes for the per-stock part "
        "(hikyuu / backtrader / vectorbt_loop), e.g. 1,10",
    )
    parser.add_argument(
        "--batch-sizes",
        default="100",
        help="comma-separated universe sizes for the batch/parallel part "
        "(hikyuu_parallel / hikyuu_multi / vectorbt), e.g. 1000,3000,6000",
    )
    parser.add_argument("--repeats", type=int, default=C.DEFAULT_REPEATS)
    parser.add_argument("--results", default=str(C.DEFAULT_RESULTS_FILE))
    parser.add_argument(
        "--report-dir",
        default=str(C.DEFAULT_REPORT_DIR),
        help="directory for the combined report (REPORT.md)",
    )
    parser.add_argument(
        "--cost-scenarios",
        default="zero,cost",
        help="comma-separated cost scenarios: zero (no cost), cost (commission+slippage)",
    )
    parser.add_argument(
        "--output-scenarios",
        default=",".join(OUTPUT_SCENARIOS),
        help="comma-separated output scenarios: curve (asset curves), "
        "performance (final performance statistics); dividend handling follows hikyuu's "
        "default ledger convention in all scenarios",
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

    sizes_by_part = {
        "per_stock": sorted({int(x) for x in args.per_stock_sizes.split(",") if x.strip()}),
        "batch": sorted({int(x) for x in args.batch_sizes.split(",") if x.strip()}),
    }
    if not sizes_by_part["per_stock"] or not sizes_by_part["batch"]:
        parser.error("--per-stock-sizes and --batch-sizes must not be empty")
    sizes = sorted(set(sizes_by_part["per_stock"]) | set(sizes_by_part["batch"]))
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

    results_path = Path(args.results)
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
            speed_results = {str(n): {} for n in sizes}
            memory_results = {str(n): {} for n in sizes}
            if args.skip_memory:
                memory_results = old.get("memory", {})
                if not memory_results:
                    raise RuntimeError("--skip-memory requires existing memory results")
            for part in BENCHMARK_PARTS:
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
            cost_speed_results = {str(n): {} for n in sizes}
            for part in BENCHMARK_PARTS:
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
            for n in sizes:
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
                (speed_results[str(sizes[0])][e] for e in engines if e in speed_results[str(sizes[0])]),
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
    first_engine = next(
        e for e in _scenario_engines(output_scenarios[0])
        if e in results["scenarios"][output_scenarios[0]]["speed"].get(str(sizes[0]), {})
    )
    results["env"]["hikyuu"] = results["scenarios"][output_scenarios[0]]["speed"][
        str(sizes[0])
    ][first_engine].get("hikyuu_version", "unknown")

    if not args.reset_results:
        results = _merge_existing_results(results, existing)
    results_path.parent.mkdir(parents=True, exist_ok=True)
    results_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    figures_dir = results_path.parent / "figures"
    generate_charts(results, figures_dir)
    print(f"Results: {results_path}")
    print(f"Figures: {figures_dir}")

    report_dir = Path(args.report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    report_paths = []
    for part in BENCHMARK_PARTS:
        report_path = report_dir / REPORT_FILES[part["key"]]
        report_path.write_text(render_part_report(results, part), encoding="utf-8")
        report_paths.append(report_path)
    for report_path in report_paths:
        print(f"Report:  {report_path}")


if __name__ == "__main__":
    main()
