# Hikyuu / VectorBT Backtest Performance Comparison Report — Batch/parallel backtest (all engines with ex-rights/ex-dividends)

> Generated at: 2026-12-25 18:31:20 | Generator script: `benchmark/ema_backtest/run_benchmark.py`

This report covers: Part 2: Batch/parallel backtest (hikyuu_parallel / hikyuu_multi / vectorbt panel), test sizes N = 100, 1000, 3000, 6000. All output scenarios (return asset curves / backtest + final performance) are shown in the same side-by-side comparison tables; all engines apply ex-rights/ex-dividend events: hikyuu natively and every comparison engine through its `--dividends` emulation.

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

- Data source: system config `/Users/fasiondog/.hikyuu/hikyuu.ini`, loaded uniformly through `hikyuu.interactive` (importing it runs `load_hikyuu()`) followed by `sm.wait_data_ready()` to wait for preload completion (import 9.11s, preload wait 8.80s; process setup only); all engines read the same preloaded hikyuu daily bars.
- Timing scope: each engine/scenario is measured sequentially in its own forked child process (no two engine measurements run concurrently). The reported elapsed time covers **only the timed `run_once()` call** that runs the backtest and builds the scenario's native output (median of repeated timed runs for N = 100; single timed run for N = 1000, 3000, 6000 after one unmeasured warmup pass; `gc.collect()` between repeats is outside the timer). **Data loading is not counted**: hikyuu import/preload (above), per-engine universe/data retrieval (`load_universe()` / `get_kdata()`), input conversion and ex-rights/ex-dividend preparation in `prepare()`, warmup, post-run metric extraction (`extract_metrics()`), and child-process startup are all outside the timed region; per-engine `load_sec` and `convert_sec` are stored in `results.json` for reference only and are never included in elapsed time or throughput.
- Engine size limits: none.
- Benchmark group: Part 2: Batch/parallel backtest (hikyuu_parallel / hikyuu_multi / vectorbt panel), sizes N=100, 1000, 3000, 6000.
- Backtest range: `2015-01-05 ~ 2024-12-30` (~10 years, 2430 calendar bars). **Coverage is relaxed**: not every stock is required to cover the full window; each stock uses its own actual daily bars within the window (stocks that list mid-window have shorter history, stocks delisted mid-window are only valid before their delisting date); the actual bars per stock are 3 ~ 2430.
- Universe: stock types are limited to A-share/ChiNext/STAR Market/Beijing Stock Exchange, sorted by `(market, code)` and interleaved round-robin across markets; test sizes are nested prefixes of it: N=100 (176,045 bars), N=1000 (1,960,449 bars), N=3000 (6,008,900 bars), N=6000 (9,041,391 bars).
- Universe sample (N=100): `BJ920000, SH600000, SZ000001, BJ920001, SH600004, SZ000002, BJ920002, SH600006, SZ000006, BJ920006` (full data in `results/results_dividends.json` and `.runtime/universe_*.json`).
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

![Batch/parallel backtest zero elapsed time](results/figures_dividends/overview_speed_batch.png)

> Figure: median elapsed time per output scenario (Batch/parallel backtest, zero cost; upper: full scale, lower: zoom within 10x of fastest).

![Batch/parallel backtest cost elapsed time](results/figures_dividends/overview_cost_speed_batch.png)

> Figure: median elapsed time per output scenario (Batch/parallel backtest, cost; upper: full scale, lower: zoom within 10x of fastest).

| Size N | Engine | Curves zero (s) | Curves cost (s) | Perf zero (s) | Perf cost (s) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 100 | hikyuu_parallel (batch parallel) | 0.0284 | 0.0286 |  |  |
| 100 | hikyuu_multi (inner_analysis_sys_list) |  |  | 0.0305 | 0.0293 |
| 100 | vectorbt (panel vectorized) | 0.0356 | 0.0423 | 0.0593 | 0.0660 |
| 1000 | hikyuu_parallel (batch parallel) | 0.3131 | 0.3131 |  |  |
| 1000 | hikyuu_multi (inner_analysis_sys_list) |  |  | 0.3000 | 0.2986 |
| 1000 | vectorbt (panel vectorized) | 0.3747 | 0.4181 | 1.228 | 1.280 |
| 3000 | hikyuu_parallel (batch parallel) | 0.9483 | 0.9484 |  |  |
| 3000 | hikyuu_multi (inner_analysis_sys_list) |  |  | 0.8973 | 0.8918 |
| 3000 | vectorbt (panel vectorized) | 1.152 | 1.353 | 2.239 | 2.329 |
| 6000 | hikyuu_parallel (batch parallel) | 1.401 | 1.404 |  |  |
| 6000 | hikyuu_multi (inner_analysis_sys_list) |  |  | 1.318 | 1.306 |
| 6000 | vectorbt (panel vectorized) | 2.024 | 2.234 | 3.167 | 3.371 |

### Throughput

Throughput = total bars processed across all stocks in the test universe (sum of each stock's own bars in the window) / `run_once()` elapsed time, in units of 10k bars/s; for a fixed size this is proportional to the reciprocal of elapsed time.

![Batch/parallel backtest zero throughput](results/figures_dividends/overview_throughput_batch.png)

> Figure: throughput per output scenario (Batch/parallel backtest, zero cost; upper: full scale, lower: zoom within 10x of fastest).

![Batch/parallel backtest cost throughput](results/figures_dividends/overview_cost_throughput_batch.png)

> Figure: throughput per output scenario (Batch/parallel backtest, cost; upper: full scale, lower: zoom within 10x of fastest).

| Size N | Engine | Curves zero (10k bars/s) | Curves cost (10k bars/s) | Perf zero (10k bars/s) | Perf cost (10k bars/s) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 100 | hikyuu_parallel (batch parallel) | 619.8 | 614.5 |  |  |
| 100 | hikyuu_multi (inner_analysis_sys_list) |  |  | 577.3 | 600.4 |
| 100 | vectorbt (panel vectorized) | 493.9 | 416.5 | 296.7 | 266.8 |
| 1000 | hikyuu_parallel (batch parallel) | 626.2 | 626.1 |  |  |
| 1000 | hikyuu_multi (inner_analysis_sys_list) |  |  | 653.5 | 656.5 |
| 1000 | vectorbt (panel vectorized) | 523.2 | 468.8 | 159.6 | 153.1 |
| 3000 | hikyuu_parallel (batch parallel) | 633.7 | 633.6 |  |  |
| 3000 | hikyuu_multi (inner_analysis_sys_list) |  |  | 669.7 | 673.8 |
| 3000 | vectorbt (panel vectorized) | 521.5 | 444.0 | 268.4 | 258.0 |
| 6000 | hikyuu_parallel (batch parallel) | 645.3 | 644.2 |  |  |
| 6000 | hikyuu_multi (inner_analysis_sys_list) |  |  | 686.0 | 692.3 |
| 6000 | vectorbt (panel vectorized) | 446.6 | 404.7 | 285.5 | 268.2 |

### Consistency check

Fills and closed round trips are compared across engines; all engines apply the same ex-rights/ex-dividend events (hikyuu natively, the comparison engines through `--dividends` emulation), and final equity can differ where each engine's native account/analyser accounting or dividend-emulation timing differs.

- N=100: fills identical, closed round trips identical; final equity within the same dividend convention: applying ex-rights/ex-dividends (native or emulated): 3 engines, max 0.0000% (overall vs hikyuu_parallel (batch parallel): 0.0000%).
- N=1000: fills identical, closed round trips identical; final equity within the same dividend convention: applying ex-rights/ex-dividends (native or emulated): 3 engines, max 0.0000% (overall vs hikyuu_parallel (batch parallel): 0.0000%).
- N=3000: fills identical, closed round trips identical; final equity within the same dividend convention: applying ex-rights/ex-dividends (native or emulated): 3 engines, max 0.0000% (overall vs hikyuu_parallel (batch parallel): 0.0000%).
- N=6000: fills identical, closed round trips identical; final equity within the same dividend convention: applying ex-rights/ex-dividends (native or emulated): 3 engines, max 0.0000% (overall vs hikyuu_parallel (batch parallel): 0.0000%).

### Memory usage (zero cost)

Measured in a separate child process: baseline RSS is recorded after preload, data preparation/conversion, and warmup, then the process RSS is sampled every 1 ms during a single `run_once()` call to obtain the peak. Preloaded data and per-engine prepared inputs are already resident at baseline, so the reported backtest delta (peak - baseline) covers only the backtest phase, not data loading; engines use different memory representations and the measuring child inherits the preload state, so **total RSS is not directly comparable across engines** — compare mainly the backtest delta (peak - baseline).

![Batch/parallel backtest memory delta](results/figures_dividends/overview_memory_delta_batch.png)

> Figure: backtest-phase peak RSS delta versus baseline per output scenario (Batch/parallel backtest, MB; upper: full scale, lower: zoom within 10x of lowest).

| Size N | Engine | Curves peak RSS (MB) | Curves delta (MB) | Perf peak RSS (MB) | Perf delta (MB) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 100 | hikyuu_parallel (batch parallel) | 304.0 | 25.84 |  |  |
| 100 | hikyuu_multi (inner_analysis_sys_list) |  |  | 338.2 | 10.30 |
| 100 | vectorbt (panel vectorized) | 655.9 | 16.75 | 694.5 | 34.48 |
| 1000 | hikyuu_parallel (batch parallel) | 643.0 | 149.28 |  |  |
| 1000 | hikyuu_multi (inner_analysis_sys_list) |  |  | 495.2 | 64.92 |
| 1000 | vectorbt (panel vectorized) | 1333.1 | 9.45 | 1374.0 | 30.36 |
| 3000 | hikyuu_parallel (batch parallel) | 1294.3 | 445.59 |  |  |
| 3000 | hikyuu_multi (inner_analysis_sys_list) |  |  | 832.9 | 171.09 |
| 3000 | vectorbt (panel vectorized) | 2983.0 | 45.27 | 3010.6 | 87.25 |
| 6000 | hikyuu_parallel (batch parallel) | 1787.4 | 669.75 |  |  |
| 6000 | hikyuu_multi (inner_analysis_sys_list) |  |  | 1099.6 | 246.66 |
| 6000 | vectorbt (panel vectorized) | 4381.0 | 201.73 | 4412.3 | 374.36 |

## Reproduction

```bash
python3 -m pip install vectorbt   # if not installed yet
python3 benchmark/ema_backtest/run_benchmark.py --per-stock-sizes 1,10 --batch-sizes 100,1000,3000,6000 --repeats 3 --output-scenarios curve,performance --dividends
# Use --output-scenarios curve,performance and --cost-scenarios zero,cost to control scenarios
# Default: hikyuu always applies ex-rights/ex-dividends; comparison engines run on raw bars;
# add --dividends to run every comparison engine with emulated ex-rights/ex-dividends; it writes
# results/results_dividends.json, results/figures_dividends/, REPORT_per_stock_dividends.md /
# REPORT_batch_dividends.md without overwriting the default results/figures/reports;
# Results accumulate into the existing results file by default (use --reset-results to discard old results)
# Default runs write REPORT_per_stock.md / REPORT_batch.md; --dividends writes
# REPORT_per_stock_dividends.md / REPORT_batch_dividends.md (per-stock and batch are always separate).
```

- Output: `benchmark/ema_backtest/results/results_dividends.json` (full data), figures under `benchmark/ema_backtest/results/figures_dividends/`, and reports `REPORT_per_stock_dividends.md`, `REPORT_batch_dividends.md`.
- Data: uses the system config `~/.hikyuu/hikyuu.ini` via `hikyuu.interactive` directly, and waits for `sm.wait_data_ready()` preload completion before measuring; that preload/setup time is excluded from every reported elapsed time (see Timing scope), and the script no longer generates isolated configs or loads local data separately.
