# Hikyuu / VectorBT Backtest Performance Comparison Report — Batch/parallel backtest

> Generated at: 2026-12-25 18:07:35 | Generator script: `benchmark/ema_backtest/run_benchmark.py`

This report covers: Part 2: Batch/parallel backtest (hikyuu_parallel / hikyuu_multi / vectorbt panel), test sizes N = 100, 1000, 3000, 6000. All output scenarios (return asset curves / backtest + final performance) are shown in the same side-by-side comparison tables; hikyuu always applies ex-rights/ex-dividend events; the comparison engines run on raw bars without them (pass `--dividends` to enable emulation in every engine and write the separate all-dividends reports).

## Environment

| Item | Value |
| --- | --- |
| OS | macOS-27.3-arm64-arm-64bit-Mach-O |
| CPU | Apple M4 (10 threads) |
| Memory | 16.0 GB |
| Python | 3.13.12 |
| hikyuu | 3.0.3 |
| vectorbt | 1.2.2 |
| numpy / pandas | 2.5.5 / 3.0.5 |

## Dataset and unified conventions

- Data source: system config `/Users/fasiondog/.hikyuu/hikyuu.ini`, loaded uniformly through `hikyuu.interactive` (importing it runs `load_hikyuu()`) followed by `sm.wait_data_ready()` to wait for preload completion (import 8.96s, preload wait 8.94s; process setup only); all engines read the same preloaded hikyuu daily bars.
- Timing scope: each engine/scenario is measured sequentially in its own forked child process (no two engine measurements run concurrently). The reported elapsed time covers **only the timed `run_once()` call** that runs the backtest and builds the scenario's native output (median of repeated timed runs for N = 100; single timed run for N = 1000, 3000, 6000 after one unmeasured warmup pass; `gc.collect()` between repeats is outside the timer). **Data loading is not counted**: hikyuu import/preload (above), per-engine universe/data retrieval (`load_universe()` / `get_kdata()`), input conversion and ex-rights/ex-dividend preparation in `prepare()`, warmup, post-run metric extraction (`extract_metrics()`), and child-process startup are all outside the timed region; per-engine `load_sec` and `convert_sec` are stored in `results.json` for reference only and are never included in elapsed time or throughput.
- Engine size limits: none.
- Benchmark group: Part 2: Batch/parallel backtest (hikyuu_parallel / hikyuu_multi / vectorbt panel), sizes N=100, 1000, 3000, 6000.
- Backtest range: `2015-01-05 ~ 2024-12-30` (~10 years, 2430 calendar bars). **Coverage is relaxed**: not every stock is required to cover the full window; each stock uses its own actual daily bars within the window (stocks that list mid-window have shorter history, stocks delisted mid-window are only valid before their delisting date); the actual bars per stock are 3 ~ 2430.
- Universe: stock types are limited to A-share/ChiNext/STAR Market/Beijing Stock Exchange, sorted by `(market, code)` and interleaved round-robin across markets; test sizes are nested prefixes of it: N=100 (176,045 bars), N=1000 (1,960,449 bars), N=3000 (6,008,900 bars), N=6000 (9,041,391 bars).
- Universe sample (N=100): `BJ920000, SH600000, SZ000001, BJ920001, SH600004, SZ000002, BJ920002, SH600006, SZ000006, BJ920006` (full data in `results/results.json` and `.runtime/universe_*.json`).
- Strategy and unified T+1 convention: buy when EMA(12) crosses above EMA(26), sell when it crosses below; signals are generated at the close of day T and **executed at the open of day T+1**; **all-in trading**: each buy uses all available cash, rounded down to the market's minimum trading unit (main board/ChiNext/BSE 100 shares, STAR Market (688/689) 200 shares), and the single buy quantity does not exceed `stock.max_trade_number` (1,000,000 shares, applied uniformly across engines), while sells close the entire position; when costs are enabled, the buy quantity is rounded down after pre-deducting commission from `available cash / (1 + commission rate)`; each stock has an independent account with initial capital 1,000,000. All engines consume the same raw (unadjusted) hikyuu KData daily bars; no separate adjusted-price series is passed to any engine (engine-specific extraction and bar/array/panel conversion happen in `prepare()`, outside the timed region). All engines execute under the same T+1 rule: hikyuu engines explicitly set `buy_delay=True` / `sell_delay=True`, and `vectorbt` shifts entry/exit signals by `shift(1)` to the next trading day; buying and selling on the same execution day is not allowed (`vectorbt` additionally masks same-execution-bar exits; hikyuu engines disable the limit-locked delay `can_trade_when_high_eq_low=True` and add no further price-limit delay rules).
- Dividends and splits convention: hikyuu's `TradeManager` always handles ex-rights/ex-dividend events (stock dividends/capitalization/cash dividends) with no separate switch: on events dated `(entry date, today]` it credits `roundEx(qty x bonus x 0.1, 2)` cash, adds `qty x gift / 10` shares (fractional shares retained), scales `suogu` by ceil/floor, and rounds money/fee/cash/equity to 0.01. By default the comparison engines run on raw bars without ex-rights/ex-dividend handling. `--dividends` enables emulation in every comparison engine and writes separate outputs (`results/results_dividends.json`, `results/figures_dividends/`, `REPORT_per_stock_dividends.md`, `REPORT_batch_dividends.md`) without overwriting the default results/reports: `vectorbt` builds the equivalent price `G x raw price + D` per holding segment and adjusts the sell-bar commission rate. With emulation fills and closed round trips match; final equity can differ where native accounting/rounding differs.
- Batch output convention: each batch engine uses its own native output API inside the timed run. `hikyuu_parallel` uses `parallel_run_sys_np`, which directly returns a structured `numpy.ndarray` of each account's daily total assets curve (fields `datetime`, `total_assets`, `system_index`), without constructing per-record `FundsRecord` Python objects; `vectorbt` uses `pf.value(group_by=False)` to return a numeric matrix. `hikyuu_multi` uses `inner_analysis_sys_list` (the native core behind `analysis_sys_list_multi`), which returns the final Performance statistics directly and does not produce asset curves. Accordingly `hikyuu_parallel` participates only in the curve scenario and `hikyuu_multi` only in the performance scenario.
- vectorbt panel uses **positional alignment**: each column is the stock's own bar series (left-aligned, no calendar alignment), so signal generation and T+1 execution timing match hikyuu's per-stock series semantics (calendar alignment would leave NaN on suspended days, so an order on the day after a signal falling on a suspension would not fill, inconsistent with hikyuu's per-stock trading-day semantics; measured to cause fill count differences).
- Commission and slippage convention (zero and cost scenarios are tested separately): **zero (no cost)** commission 0, slippage 0; **cost** commission 0.03% of turnover on both sides, slippage 0.02% proportionally on both sides (buy fill price = planned open x (1 + 0.0002), sell fill price = planned open x (1 - 0.0002)). All engines use a linear proportional convention: hikyuu `TC_Fixed(commission=..., lowest_commission=0, stamptax=0, per_lot=0, others=0)` + `SP_FixedPercent(...)`; `vectorbt` uses `fees=...` and explicitly computes the execution price matrix including slippage, 0.01 rounding, and high/low clamping inside the timed region (native `slippage` disabled); no minimum commission, no separate stamp duty/transfer fee.
- Indicator choice and EMA convention: EMA is used instead of MA because MA can be computed with sliding-window/prefix-sum shortcuts, which would distort the compute-performance comparison; EMA is recursive and cannot use such shortcuts. All engines share the same mathematical convention: seeded with the first close, recursively computed with `alpha = 2 / (n + 1)` (hikyuu `EMA`, and `vectorbt` `pandas ewm(adjust=False)`), and crossovers are strictly above/below (previous bar `fast < slow` and current `fast > slow` buys, otherwise sells).
- A-share rounding and trading units: order quantity is rounded to A-share 1 lot = 100 shares; minimum trading units follow actual market rules: main board/ChiNext/BSE 100 shares, STAR Market (688/689) 200 shares (hikyuu validates and rounds automatically via `Stock.min_trade_number`; `vectorbt` sets each stock's minimum trading unit via an isomorphic `size_granularity` panel); all engines round fill prices to the 0.01 CNY minimum tick; with costs, buy/sell prices are first derived from the slippage ratio (buy x (1 + slippage), sell x (1 - slippage)), then rounded to 0.01 and clamped to the day's `[low, high]` range, consistent with hikyuu's `fixupSlippagePrice` (`vectorbt` via the explicit execution price matrix with native slippage disabled). Commission is proportional to turnover, with no minimum commission and no separate stamp duty/transfer fee.
- Output scenario construction: each engine obtains its asset curve or performance data with its own native/recommended (fastest) API inside the timed run instead of a hand-maintained ledger, and metric definitions are not forced to match hikyuu: curve scenarios use hikyuu_parallel `parallel_run_sys_np` curve array, `vectorbt` `pf.value(group_by=False)`; performance scenarios use hikyuu_multi `inner_analysis_sys_list` (the native core of `analysis_sys_list_multi`, returning the final Performance statistics), `vectorbt` `pf.stats()`. The benchmark measures the runtime and memory cost of these native output paths, not the numeric metric values.

## Part 2: Batch/parallel backtest (hikyuu_parallel / hikyuu_multi / vectorbt panel)

Test sizes: N = 100, 1000, 3000, 6000. All output scenarios are shown side by side in the tables below; the table shows the per-scenario `run_once()` elapsed time (s): median of repeated timed runs for N = 100; single timed run for N = 1000, 3000, 6000. Setup/preload, data loading and conversion, warmup, metric extraction and process startup are excluded from the timer (see Timing scope above). `zero` = no commission/slippage, `cost` = commission 0.03% + slippage 0.02%; a blank cell means the engine does not participate in that scenario/size.

### Elapsed time

![Batch/parallel backtest zero elapsed time](results/figures/overview_speed_batch.png)

> Figure: median elapsed time per output scenario (Batch/parallel backtest, zero cost; upper: full scale, lower: zoom within 10x of fastest).

![Batch/parallel backtest cost elapsed time](results/figures/overview_cost_speed_batch.png)

> Figure: median elapsed time per output scenario (Batch/parallel backtest, cost; upper: full scale, lower: zoom within 10x of fastest).

| Size N | Engine | Curves zero (s) | Curves cost (s) | Perf zero (s) | Perf cost (s) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 100 | hikyuu_parallel (batch parallel) | 0.0279 | 0.0276 |  |  |
| 100 | hikyuu_multi (inner_analysis_sys_list) |  |  | 0.0314 | 0.0293 |
| 100 | vectorbt (panel vectorized) | 0.0318 | 0.0375 | 0.0532 | 0.0573 |
| 1000 | hikyuu_parallel (batch parallel) | 0.3162 | 0.3199 |  |  |
| 1000 | hikyuu_multi (inner_analysis_sys_list) |  |  | 0.3048 | 0.2971 |
| 1000 | vectorbt (panel vectorized) | 0.3134 | 0.3465 | 1.174 | 1.206 |
| 3000 | hikyuu_parallel (batch parallel) | 0.9574 | 0.9584 |  |  |
| 3000 | hikyuu_multi (inner_analysis_sys_list) |  |  | 0.9114 | 0.9206 |
| 3000 | vectorbt (panel vectorized) | 0.9699 | 1.079 | 1.964 | 2.036 |
| 6000 | hikyuu_parallel (batch parallel) | 1.415 | 1.419 |  |  |
| 6000 | hikyuu_multi (inner_analysis_sys_list) |  |  | 1.334 | 1.334 |
| 6000 | vectorbt (panel vectorized) | 1.845 | 2.042 | 3.035 | 3.124 |

### Throughput

Throughput = total bars processed across all stocks in the test universe (sum of each stock's own bars in the window) / `run_once()` elapsed time, in units of 10k bars/s; for a fixed size this is proportional to the reciprocal of elapsed time.

![Batch/parallel backtest zero throughput](results/figures/overview_throughput_batch.png)

> Figure: throughput per output scenario (Batch/parallel backtest, zero cost; upper: full scale, lower: zoom within 10x of fastest).

![Batch/parallel backtest cost throughput](results/figures/overview_cost_throughput_batch.png)

> Figure: throughput per output scenario (Batch/parallel backtest, cost; upper: full scale, lower: zoom within 10x of fastest).

| Size N | Engine | Curves zero (10k bars/s) | Curves cost (10k bars/s) | Perf zero (10k bars/s) | Perf cost (10k bars/s) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 100 | hikyuu_parallel (batch parallel) | 631.6 | 636.8 |  |  |
| 100 | hikyuu_multi (inner_analysis_sys_list) |  |  | 560.8 | 601.6 |
| 100 | vectorbt (panel vectorized) | 552.8 | 469.8 | 330.8 | 307.2 |
| 1000 | hikyuu_parallel (batch parallel) | 620.1 | 612.8 |  |  |
| 1000 | hikyuu_multi (inner_analysis_sys_list) |  |  | 643.1 | 659.9 |
| 1000 | vectorbt (panel vectorized) | 625.6 | 565.8 | 167.1 | 162.6 |
| 3000 | hikyuu_parallel (batch parallel) | 627.6 | 627.0 |  |  |
| 3000 | hikyuu_multi (inner_analysis_sys_list) |  |  | 659.3 | 652.7 |
| 3000 | vectorbt (panel vectorized) | 619.5 | 556.9 | 306.0 | 295.1 |
| 6000 | hikyuu_parallel (batch parallel) | 639.2 | 637.2 |  |  |
| 6000 | hikyuu_multi (inner_analysis_sys_list) |  |  | 677.8 | 677.6 |
| 6000 | vectorbt (panel vectorized) | 490.1 | 442.7 | 297.9 | 289.4 |

### Consistency check

Fills and closed round trips are compared across engines; final equity can differ because hikyuu always applies ex-rights/ex-dividend events while the comparison engines default to raw bars without them.

- N=100: fills identical, closed round trips identical; final equity within the same dividend convention: raw bars (no ex-rights/ex-dividends): 1 engine, max 0.0000%; applying ex-rights/ex-dividends (native or emulated): 2 engines, max 0.0000% (overall vs hikyuu_parallel (batch parallel): 16.0667%).
- N=1000: fills identical, closed round trips identical; final equity within the same dividend convention: raw bars (no ex-rights/ex-dividends): 1 engine, max 0.0000%; applying ex-rights/ex-dividends (native or emulated): 2 engines, max 0.0000% (overall vs hikyuu_parallel (batch parallel): 19.4288%).
- N=3000: fills identical, closed round trips identical; final equity within the same dividend convention: raw bars (no ex-rights/ex-dividends): 1 engine, max 0.0000%; applying ex-rights/ex-dividends (native or emulated): 2 engines, max 0.0000% (overall vs hikyuu_parallel (batch parallel): 23.4873%).
- N=6000: fills identical, closed round trips identical; final equity within the same dividend convention: raw bars (no ex-rights/ex-dividends): 1 engine, max 0.0000%; applying ex-rights/ex-dividends (native or emulated): 2 engines, max 0.0000% (overall vs hikyuu_parallel (batch parallel): 22.8777%).

### Memory usage (zero cost)

Measured in a separate child process: baseline RSS is recorded after preload, data preparation/conversion, and warmup, then the process RSS is sampled every 1 ms during a single `run_once()` call to obtain the peak. Preloaded data and per-engine prepared inputs are already resident at baseline, so the reported backtest delta (peak - baseline) covers only the backtest phase, not data loading; engines use different memory representations and the measuring child inherits the preload state, so **total RSS is not directly comparable across engines** — compare mainly the backtest delta (peak - baseline).

![Batch/parallel backtest memory delta](results/figures/overview_memory_delta_batch.png)

> Figure: backtest-phase peak RSS delta versus baseline per output scenario (Batch/parallel backtest, MB; upper: full scale, lower: zoom within 10x of lowest).

| Size N | Engine | Curves peak RSS (MB) | Curves delta (MB) | Perf peak RSS (MB) | Perf delta (MB) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 100 | hikyuu_parallel (batch parallel) | 311.3 | 24.38 |  |  |
| 100 | hikyuu_multi (inner_analysis_sys_list) |  |  | 328.9 | 13.89 |
| 100 | vectorbt (panel vectorized) | 648.7 | 12.50 | 675.0 | 31.84 |
| 1000 | hikyuu_parallel (batch parallel) | 652.0 | 158.70 |  |  |
| 1000 | hikyuu_multi (inner_analysis_sys_list) |  |  | 493.9 | 61.09 |
| 1000 | vectorbt (panel vectorized) | 1283.0 | 10.52 | 1310.0 | 24.86 |
| 3000 | hikyuu_parallel (batch parallel) | 1291.6 | 444.86 |  |  |
| 3000 | hikyuu_multi (inner_analysis_sys_list) |  |  | 836.2 | 165.31 |
| 3000 | vectorbt (panel vectorized) | 2841.1 | 27.80 | 2872.8 | 113.14 |
| 6000 | hikyuu_parallel (batch parallel) | 1773.7 | 659.27 |  |  |
| 6000 | hikyuu_multi (inner_analysis_sys_list) |  |  | 1078.0 | 234.81 |
| 6000 | vectorbt (panel vectorized) | 4175.8 | 75.89 | 4229.2 | 187.16 |

## Reproduction

```bash
python3 -m pip install vectorbt   # if not installed yet
python3 benchmark/ema_backtest/run_benchmark.py --per-stock-sizes 1,10 --batch-sizes 100,1000,3000,6000 --repeats 3 --output-scenarios curve,performance
# Use --output-scenarios curve,performance and --cost-scenarios zero,cost to control scenarios
# Default: hikyuu always applies ex-rights/ex-dividends; comparison engines run on raw bars;
# add --dividends to run every comparison engine with emulated ex-rights/ex-dividends; it writes
# results/results_dividends.json, results/figures_dividends/, REPORT_per_stock_dividends.md /
# REPORT_batch_dividends.md without overwriting the default results/figures/reports;
# Results accumulate into the existing results file by default (use --reset-results to discard old results)
# Default runs write REPORT_per_stock.md / REPORT_batch.md; --dividends writes
# REPORT_per_stock_dividends.md / REPORT_batch_dividends.md (per-stock and batch are always separate).
```

- Output: `benchmark/ema_backtest/results/results.json` (full data), figures under `benchmark/ema_backtest/results/figures/`, and reports `REPORT_per_stock.md`, `REPORT_batch.md`.
- Data: uses the system config `~/.hikyuu/hikyuu.ini` via `hikyuu.interactive` directly, and waits for `sm.wait_data_ready()` preload completion before measuring; that preload/setup time is excluded from every reported elapsed time (see Timing scope), and the script no longer generates isolated configs or loads local data separately.
