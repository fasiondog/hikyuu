---
layout: post
title: "Six Backtesting Engines Benchmarked Head-to-Head: Hikyuu vs VectorBT, Backtrader, NautilusTrader, RQAlpha, vnpy"
date: 2026-12-30
lang: en
tags: [Backtesting, Performance]
summary: One A-share daily dataset, one EMA(12/26) T+1 rule, six engines on the same basis. Hikyuu is fastest in both per-stock and batch runs; 6,000 stocks finish in about 1.4 s at roughly 6.39 million bars/s. Environment, timing scope, memory, and corporate-action consistency included.
---

> This article is organized from the four benchmark reports in the hikyuu repository at `benchmark/ema_backtest` (per-stock / batch × raw K-lines / all corporate actions applied). Every number can be reproduced with the script in that directory.
> It measures the runtime and memory overhead of the backtesting engines themselves — not strategy returns.

## 1. What Is Being Tested: One Rule, Six Engines

The easiest way for a head-to-head benchmark to go wrong is letting every engine run a different strategy written in a different data convention, so the comparison secretly measures "who wrote the faster code." Here we try to reduce the variables to the engine itself:

- **Strategy**: buy when EMA(12) crosses above EMA(26), sell when it crosses below; the signal is generated at the close of day T and fills at the open of day T+1; every buy goes all-in with available cash, and a sell closes the whole position; each stock trades in its own account starting with 1,000,000 cash.
- **A-share details**: order quantities are rounded down to each market's minimum lot (100 shares for the main board / ChiNext / BSE, 200 shares for the STAR Market); a single order never exceeds `stock.max_trade_number` (1,000,000 shares); execution prices are rounded to the 0.01 tick.
- **Why EMA instead of MA**: an MA can be computed with sliding windows or prefix sums as a shortcut; an EMA has recursive dependencies that cannot be bypassed that way, so it better reflects the cost of indicator calculation itself.
- **Cost scenarios**: `zero` (zero commission and slippage) and `cost` (0.03% two-sided commission plus 0.02% two-sided slippage); no minimum commission and no separate stamp duty / transfer fee.
- **Data**: 2015-01-05 ~ 2024-12-30 (about 10 years, 2,430 daily bars), nested-prefix stock pools spanning A-shares / ChiNext / STAR Market / BSE; stocks listed or delisted mid-window participate with their actual bars, and full-window coverage is not required.

| Group | Engines | What is measured |
| --- | --- | --- |
| Per-stock backtest (N = 1, 10) | hikyuu (per-stock `System.run`), vectorbt_loop (per-stock loop), backtrader, NautilusTrader (`BacktestEngine`), RQAlpha (`run_func`), vnpy (`BacktestingEngine`) | Run one stock to completion and obtain curves / performance |
| Batch / parallel backtest (N = 100, 1000, 3000, 6000) | hikyuu_parallel (`parallel_run_sys_np`), hikyuu_multi (`inner_analysis_sys_list`), vectorbt (vectorized panel) | Run the whole pool in one pass |

Environment: macOS 27.3 (arm64), Apple M4 (10 threads), 16 GB RAM, Python 3.13.12, hikyuu 3.0.5, vectorbt 1.2.2, backtrader 1.9.78.123, NautilusTrader 1.231.0, RQAlpha 6.5.1, vnpy 4.6.0 / vnpy_ctastrategy 1.5.1, numpy 2.5.5 / pandas 3.0.5.

The timing scope must be stated up front: the reported elapsed time covers **only the timed `run_once()` call** — executing the backtest and constructing the scenario's native outputs. It excludes hikyuu import (8.96 s) and preload waiting (8.94 s), data reading, input conversion, warm-up, post-run metric extraction, and subprocess startup. N = 1 / 10 / 100 take the median of repeated runs; N = 1000 / 3000 / 6000 are single timed runs.

## 2. Per-Stock Backtest: N = 1 and N = 10

In per-stock mode (N = 1 has 998 bars; N = 10 has 16,404 bars in total), how long does each engine take to run the stocks one by one and return results? The table below is the zero-cost scenario, in seconds:

| Engine | N=1 Curves | N=1 Perf | N=10 Curves | N=10 Perf |
| --- | ---: | ---: | ---: | ---: |
| hikyuu (per-stock System.run) | 0.00129 | 0.00043 | 0.0110 | 0.00446 |
| vnpy (BacktestingEngine) | 0.00465 | 0.00449 | 0.0528 | 0.0540 |
| vectorbt_loop (per-stock loop) | 0.00339 | 0.0210 | 0.0294 | 0.2032 |
| NautilusTrader (BacktestEngine) | 0.0207 | 0.0599 | 0.3293 | 0.7455 |
| backtrader | 0.0479 | 0.0616 | 0.7941 | 1.004 |
| RQAlpha (run_func) | 0.1992 | 0.2058 | 3.333 | 3.361 |

![Per-stock backtest zero-cost elapsed time](images/per_stock_speed.png)

The upper panel uses the full linear scale; the lower panel zooms into engines within 10x of the fastest per group. In the N = 10 zero-cost curve scenario, hikyuu takes 0.0110 s, vectorbt_loop 0.0294 s, vnpy 0.0528 s, NautilusTrader 0.3293 s, backtrader 0.7941 s, and RQAlpha 3.333 s — a gap of roughly 300x between fastest and slowest. The performance scenario shows an even wider spread: hikyuu 0.00446 s, vnpy 0.0540 s, vectorbt_loop 0.2032 s, NautilusTrader 0.7455 s, backtrader 1.004 s, RQAlpha 3.361 s.

Observations:

- **"Getting curves" and "getting performance" are different jobs.** vectorbt_loop's curves take only 0.0294 s, but `pf.stats()` takes 0.2032 s — nearly 7x more; hikyuu's `System.run` and `Performance.statistics()` take 0.0110 s and 0.00446 s respectively. If you only need final performance, do not pay for full equity curves.
- **Adding costs proportionally barely changes the ranking.** In the `cost` scenario at N = 10: hikyuu curves 0.0111 s / performance 0.00490 s; vectorbt_loop curves 0.0385 s; backtrader 0.8004 s; NautilusTrader 0.3341 s; RQAlpha 3.350 s; vnpy 0.0542 s. Cost computation adds only a small increment.
- **At N = 1, startup / framework dispatch weighs more heavily.** Scaling from 1 to 10 stocks, hikyuu's curve time grows about 8.5x, while throughput rises from 774k bars/s (N = 1) to 1.488 million bars/s (N = 10), showing that fixed per-call overhead is not yet amortized in the smallest sample.

## 3. Batch / Parallel Backtest: From 100 to 6,000 Stocks

Full-market A-share backtests are the common need. The batch report tests N = 100 (176,045 bars), N = 1000 (1,960,449 bars), N = 3000 (6,008,900 bars), and N = 6000 (9,041,391 bars). hikyuu splits the work into two entries: `hikyuu_parallel` outputs asset curves, while `hikyuu_multi` outputs final performance statistics; vectorbt covers both outputs with a vectorized panel.

| N | Engine | Curves zero (s) | Curves cost (s) | Perf zero (s) | Perf cost (s) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 100 | hikyuu_parallel | 0.0279 | 0.0276 |  |  |
| 100 | hikyuu_multi |  |  | 0.0314 | 0.0293 |
| 100 | vectorbt (panel) | 0.0318 | 0.0375 | 0.0532 | 0.0573 |
| 1000 | hikyuu_parallel | 0.3162 | 0.3199 |  |  |
| 1000 | hikyuu_multi |  |  | 0.3048 | 0.2971 |
| 1000 | vectorbt (panel) | 0.3134 | 0.3465 | 1.174 | 1.206 |
| 3000 | hikyuu_parallel | 0.9574 | 0.9584 |  |  |
| 3000 | hikyuu_multi |  |  | 0.9114 | 0.9206 |
| 3000 | vectorbt (panel) | 0.9699 | 1.079 | 1.964 | 2.036 |
| 6000 | hikyuu_parallel | 1.415 | 1.419 |  |  |
| 6000 | hikyuu_multi |  |  | 1.334 | 1.334 |
| 6000 | vectorbt (panel) | 1.845 | 2.042 | 3.035 | 3.124 |

![Batch/parallel backtest zero-cost elapsed time](images/batch_speed.png)

Two contrasts stand out in this table:

1. **For curves, the vectorized panel stays very close.** At N = 1000, vectorbt takes 0.3134 s — even slightly faster than hikyuu_parallel's 0.3162 s; but at 6,000 stocks vectorbt rises to 1.845 s versus hikyuu_parallel's 1.415 s, about 30% slower.
2. **For performance, panel statistics are noticeably more expensive.** At N = 1000, vectorbt's `pf.stats()` takes 1.174 s versus hikyuu_multi's 0.3048 s; at N = 6000 it is 3.035 s versus 1.334 s, about 2.3x. In other words, within the timed scope, performance-statistics output such as `pf.stats()` is visibly costly; the report does not break the bottleneck down between indicator computation and result aggregation, so we do not speculate further.

In throughput terms (total pool bars / elapsed time, unit 10k bars/s, zero cost):

| N | hikyuu_parallel curves | hikyuu_multi perf | vectorbt curves | vectorbt perf |
| ---: | ---: | ---: | ---: | ---: |
| 100 | 631.6 | 560.8 | 552.8 | 330.8 |
| 1000 | 620.1 | 643.1 | 625.6 | 167.1 |
| 3000 | 627.6 | 659.3 | 619.5 | 306.0 |
| 6000 | 639.2 | 677.8 | 490.1 | 297.9 |

hikyuu's two paths hold roughly flat throughput from 100 to 6,000 stocks (on the order of 6.2–6.8 million bars/s), and N = 6000 finishes in about 1.4 s. vectorbt's performance throughput drops to 1.671 million bars/s at N = 1000 and recovers afterward; single-run timing variance and changes in pool composition can both move such points, so individual dips should not be read as trends.

## 4. Memory: Compare the Delta, Not Total RSS

Memory is measured differently from time: in a separate subprocess, preloading, data preparation, and warm-up finish first and a baseline RSS is recorded; then process RSS is sampled every 1 ms during a single `run_once()`, and peak minus baseline gives the **backtest-phase memory delta**. Because every engine already holds its own input structures at baseline (hikyuu's preloaded data, vectorbt's panel arrays), **total RSS is not directly comparable across engines**; the delta reflects allocations made during the backtest itself.

![Per-stock backtest memory delta](images/per_stock_memory.png)

Per-stock N = 10 deltas under zero cost (MB):

| Engine | Curve delta | Perf delta |
| --- | ---: | ---: |
| hikyuu | 4.05 | 1.09 |
| vectorbt_loop | 0.03 | 32.30 |
| vnpy | 8.28 | 8.31 |
| backtrader | 7.67 | 19.14 |
| NautilusTrader | 10.97 | 16.66 |
| RQAlpha | 33.92 | 29.89 |

(For reference, total peak RSS is 295.2 MB for hikyuu and 611.3 MB for vectorbt_loop, but most of the latter comes from preloaded and panel data structures rather than the backtest delta.)

![Batch/parallel backtest memory delta](images/batch_memory.png)

Batch N = 6000 deltas under zero cost (MB):

| Engine | Curve delta | Perf delta | Total peak RSS (curves / perf, MB) |
| --- | ---: | ---: | ---: |
| hikyuu_parallel / hikyuu_multi | 659.27 | 234.81 | 1773.7 / 1078.0 |
| vectorbt (panel) | 75.89 | 187.16 | 4175.8 / 4229.2 |

A point easy to misread: vectorbt's **delta** is much smaller than hikyuu_parallel's, but its **total peak RSS** in the curve scenario is about 2.4x as large (4175.8 MB vs 1773.7 MB; in the performance scenario 4229.2 MB vs 1078.0 MB). The reason is that hikyuu_parallel builds a daily asset-curve numpy array for every account inside the timed call, growing with N (158.70 MB at N = 1000, 444.86 MB at N = 3000), whereas vectorbt's panel data already resides in the baseline after `prepare()` and the backtest phase only performs incremental work. Claiming "one engine uses less memory" from deltas alone would reverse the conclusion. A fair memory comparison must put data preparation and the backtest on the same footing.

## 5. Corporate Actions and Consistency: Trades Match — Why Does Equity Still Differ?

For cross-engine reconciliation, the report checks **trade counts** and **closed buy/sell round trips**, both identical across every size and scenario; ending equity splits into two conventions:

- **Default reports**: hikyuu's `TradeManager` always processes bonus shares / capitalization issues / cash dividends with no switch; comparison engines by default run on raw K-lines without corporate-action handling. Trades are therefore identical, while ending equity differs by 11.8% ~ 23.5% (per-stock N = 1 / 10: 19.1001% / 11.8392%; batch N = 100 / 1000 / 3000 / 6000: 16.0667% / 19.4288% / 23.4873% / 22.8777%).
- **With `--dividends` emulation enabled**: the three batch engines (hikyuu_parallel, hikyuu_multi, vectorbt) show a maximum ending-equity difference of **0.0000%**, and the speed ranking is unchanged (N = 6000 curves: hikyuu_parallel 1.401 s vs vectorbt 2.024 s; performance: 1.318 s vs 3.167 s). For the six per-stock engines, trade counts and closed round trips still match, but ending equity still differs (N = 1 max 24.0094%, N = 10 max 12.2866%); the report attributes this to differences in each engine's native account / analyzer bookkeeping and in the timing of corporate-action emulation.

This is the most valuable part of the benchmark: **beyond speed, it shows the engines are not running different things**. The batch trio's equity difference converges to zero, demonstrating that fills, rounding, costs, and corporate-action handling align under a unified convention; the per-stock discrepancies are preserved honestly rather than smoothed away to make the table look consistent.

## 6. How to Read These Numbers: Scope and Limitations

- **Only `run_once()` is timed**: data loading, format conversion, warm-up, and process startup are excluded. This answers "how long does the backtest itself take once data is in place?" If you care about end-to-end time (including reading 9 million bars and converting them into each engine's structures), add the `prepare()` stage's `load_sec` and `convert_sec`; full values live in `results.json`.
- **Native recommended APIs are used**: hikyuu uses `parallel_run_sys_np` / `inner_analysis_sys_list`, vectorbt uses `pf.value()` / `pf.stats()`; the report does not force identical performance-metric definitions across engines. It compares each engine's fastest native path to results, not the numerical precision of one shared metric definition.
- **Panel alignment changes results**: the vectorbt panel left-aligns each stock's bar sequence by position instead of aligning by calendar (calendar alignment leaves NaN on suspension days, so orders after a suspended bar could not fill, which would diverge from hikyuu's per-stock trading-day semantics).
- **Repetition and error**: large samples of N = 1000 and above are single timed runs with no error bars; gaps within 1%, such as 0.3134 vs 0.3162 at N = 1000, should not be over-interpreted.
- **Environment-specific**: the numbers come from an Apple M4 (10 threads), 16 GB RAM, Python 3.13, and the library versions listed above; changing the machine or versions changes the figures, though orders of magnitude and relative ordering usually remain informative.

## 7. Reproduce

```bash
python3 -m pip install backtrader vectorbt nautilus_trader rqalpha vnpy vnpy_ctastrategy
python3 benchmark/ema_backtest/run_benchmark.py \
  --per-stock-sizes 1,10 --batch-sizes 100,1000,3000,6000 \
  --repeats 3 --output-scenarios curve,performance
# Cost scenarios: --cost-scenarios zero,cost (both run by default)
# All corporate actions: add --dividends; results go to separate files and never overwrite the default report
```

- Script and full reports: <https://github.com/fasiondog/hikyuu/tree/master/benchmark/ema_backtest>
- Data: loaded directly through `hikyuu.interactive` using `~/.hikyuu/hikyuu.ini`, with `sm.wait_data_ready()` before timing to wait for preload completion (preload time is excluded from every reported elapsed time).

## Conclusion

**In one sentence**: under this article's conventions, hikyuu is fastest overall in both the per-stock and batch groups — per-stock N = 10 takes 0.0110 s for curves and 0.00446 s for performance; batch 6,000 stocks take 1.415 s for asset curves and 1.334 s for all performance statistics, at roughly 6.39–6.78 million bars/s. The vectorbt panel stays close on curves (at N = 1000 it is even ~1% faster, within single-run timing variance), but its performance summaries are 1.7–3.8x slower; backtrader, NautilusTrader, and RQAlpha run roughly 30–300x slower than hikyuu in the per-stock scenarios (about 1.5–2.5 orders of magnitude, depending on size and output scenario).

**How to use this table**

- For full-market batch backtests or parameter sweeps, focus on curve-scenario throughput and memory deltas; the batch paths are worth evaluating first.
- If you only need final performance, do not treat `pf.stats()` as free — select the performance and curve paths separately.
- In cross-engine reconciliation, align trade counts and round trips first, then corporate-action conventions; otherwise ending equity can differ by more than 20% — a convention gap, not an engine bug.

**Boundaries**: this is a performance test, not a return test; it covers daily-bar backtests on a single CPU machine under Python 3.13 and cannot be extrapolated directly to intraday-minute, tick-level, or distributed scenarios.

*This article is for quantitative strategy research and educational exchange only and does not constitute investment advice. Investing involves risk; investors should judge independently based on their own circumstances and bear the corresponding risks.*

**Hikyuu Quant Framework is an open-source quantitative trading research framework based on C++/Python**, providing high-performance infrastructure for quant enthusiasts and professionals. Project repositories:

- <https://github.com/fasiondog/hikyuu.git>
- <https://gitee.com/fasiondog/hikyuu.git>
- <https://gitcode.com/hikyuu/hikyuu.git>
