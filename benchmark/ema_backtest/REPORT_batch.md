# Hikyuu / VectorBT / Backtrader Backtest Performance Comparison Report — Batch/parallel backtest

> Generated at: 2026-12-23 19:59:14 | Generator script: `benchmark/ema_backtest/run_benchmark.py`

This report covers: Part 2: Batch/parallel backtest (hikyuu_parallel / hikyuu_multi / vectorbt panel), test sizes N = 1000, 3000, 6000. All output scenarios (return asset curves / backtest + final performance) are merged into a single side-by-side comparison table; dividends and splits follow hikyuu's default handling convention in all engines.

## Environment

| Item | Value |
| --- | --- |
| OS | macOS-27.3-arm64-arm-64bit-Mach-O |
| CPU | Apple M4 (10 threads) |
| Memory | 16.0 GB |
| Python | 3.13.12 |
| hikyuu | 3.0.3 |
| vectorbt | 1.2.2 |
| backtrader | 1.9.78.123 |
| numpy / pandas | 2.5.5 / 3.0.5 |

## Dataset and unified conventions

- Data source: system config `/Users/fasiondog/.hikyuu/hikyuu.ini`, loaded uniformly through `hikyuu.interactive` (`load_hikyuu()`) with `sm.wait_data_ready()` waiting for preload completion (import 7.91s, preload wait 11.73s); all engines use the same preloaded daily data.
- Engine size limits: none.
- Benchmark group: Part 2: Batch/parallel backtest (hikyuu_parallel / hikyuu_multi / vectorbt panel), sizes N=1000, 3000, 6000.
- Backtest range: `2015-01-05 ~ 2024-12-30` (~10 years, 2430 calendar bars). **Coverage is relaxed**: not every stock is required to cover the full window; each stock uses its own actual daily bars within the window (stocks listed mid-window have shorter history, stocks delisted mid-window are only valid before their delisting date); the actual bars per stock are 998 ~ 998.
- Universe: stock types are limited to A-share/ChiNext/STAR Market/Beijing Stock Exchange, sorted by `(market, code)` and interleaved round-robin across markets; test sizes are nested prefixes of it: N=1000 (1,960,449 bars), N=3000 (6,008,900 bars), N=6000 (9,041,391 bars).
- Universe sample (N=1000): `BJ920000, SH600000, SZ000001, BJ920001, SH600004, SZ000002, BJ920002, SH600006, SZ000006, BJ920006` (full data in `results/results.json` and `.runtime/universe_*.json`).
- Strategy and unified T+1 convention: buy when EMA(12) crosses above EMA(26), sell when it crosses below; signals are generated at the close of day T and **executed at the open of day T+1**; **all-in trading**: each buy uses all available cash, rounded down to the market's minimum trading unit (main board/ChiNext/BSE 100 shares, STAR Market (688/689) 200 shares), and the single buy quantity does not exceed `stock.maxTradeNumber` (1,000,000 shares, applied uniformly across engines), while sells close the entire position; when costs are enabled, the buy quantity is rounded down after pre-deducting commission from `available cash / (1 + commission rate)`; each stock has an independent account with initial capital 1,000,000. All engines execute under the same T+1 rule: hikyuu explicitly sets `buy_delay=True` / `sell_delay=True`, backtrader uses market orders executed at next-day open, and vectorbt shifts entry/exit signals by `shift(1)` to the next trading day; buying and selling on the same execution day is not allowed (vectorbt additionally masks same-execution-bar exits; hikyuu engines disable the limit-locked delay `can_trade_when_high_eq_low=True` and add no further price-limit delay rules).
- Dividends and splits convention: hikyuu's `TradeManager` handles ex-rights/ex-dividend events (stock dividends/capitalization/ cash dividends) by default with no separate switch; all engines reproduce this convention (backtrader applies occurred events before matching in `next_open()`; vectorbt builds the equivalent price `G x raw price + D` per holding segment and adjusts the sell-bar commission rate) so that positions, cash, and final equity align.
- Asset curve output convention: `hikyuu_parallel` uses `parallel_run_sys_np` to directly return a structured `numpy.ndarray` of each account's daily total assets curve (fields `datetime`, `total_assets`), without constructing per-record `FundsRecord` Python objects; `vectorbt` uses `pf.value(group_by=False)` to return a numeric matrix.
- vectorbt panel uses **positional alignment**: each column is the stock's own bar series (left-aligned, no calendar alignment), so signal generation and T+1 execution timing match hikyuu's per-stock series semantics (calendar alignment would leave NaN on suspended days, so an order on the day after a signal falling on a suspension would not fill, inconsistent with hikyuu/backtrader per-stock trading-day semantics; measured to cause fill count differences).
- Commission and slippage convention (the zero / cost cost scenarios are tested separately for all scenarios): **zero (no cost)** commission 0, slippage 0; **cost** commission 0.03% of turnover on both sides, slippage 0.02% proportionally on both sides (buy fill price = planned open x (1 + 0.0002), sell fill price = planned open x (1 - 0.0002)). All engines use a linear proportional convention: hikyuu `TC_Fixed(commission=..., lowest_commission=0, stamptax=0, per_lot=0, others=0)` + `SP_FixedPercent(...)`; backtrader `setcommission(commission=...)` + `set_slippage_perc(..., slip_open=True, slip_limit=True, slip_match=True, slip_out=True)` (Broker execution layer then rounds/clamps to 0.01); vectorbt uses `fees=...` and explicitly computes the execution price matrix including slippage, 0.01 rounding, and high/low clamping inside the timed region (native `slippage` disabled); no minimum commission, no separate stamp duty/transfer fee.
- All engines use EMA (recursive exponential moving average, which cannot use prefix sums/rolling windows like MA) with the same mathematical convention: seeded with the first close, recursively computed with `alpha = 2 / (n + 1)` (hikyuu `EMA` / backtrader custom `bt.Indicator` / vectorbt `pandas ewm(adjust=False)`), and crossovers are strictly above/below (previous bar `fast < slow` and current `fast > slow` buys, otherwise sells).
- A-share rounding and trading units: order quantity is rounded to A-share 1 lot = 100 shares; minimum trading units follow actual market rules: main board/ChiNext/BSE 100 shares, STAR Market (688/689) 200 shares (hikyuu validates and rounds automatically via `Stock.min_trade_number`, backtrader computes all-in shares with the same value, vectorbt sets each stock's minimum trading unit via an isomorphic `size_granularity` panel); all engines round fill prices to the 0.01 CNY minimum tick; with costs, buy/sell prices are first derived from the slippage ratio (buy x (1 + slippage), sell x (1 - slippage)), then rounded to 0.01 and clamped to the day's `[low, high]` range, consistent with hikyuu's `fixupSlippagePrice` (backtrader rounds/clamps in the Broker execution layer, vectorbt via the explicit execution price matrix with native slippage disabled). Commission is proportional to turnover, with no minimum commission and no separate stamp duty/transfer fee.

## Part 2: Batch/parallel backtest (hikyuu_parallel / hikyuu_multi / vectorbt panel)

Test sizes: N = 1000, 3000, 6000. All output scenarios are merged into a single side-by-side table; the table shows the median backtest time (s) per scenario, `zero` = no commission/slippage, `cost` = commission 0.03% + slippage 0.02%; a blank cell means the engine does not participate in that scenario/size.

### Elapsed time

![Batch/parallel backtest zero elapsed time](results/figures/overview_speed_batch.png)

> Figure: median elapsed time per output scenario (Batch/parallel backtest, zero cost, log scale).

![Batch/parallel backtest cost elapsed time](results/figures/overview_cost_speed_batch.png)

> Figure: median elapsed time per output scenario (Batch/parallel backtest, cost, log scale).

| Size N | Engine | Curves zero (s) | Curves cost (s) | Perf zero (s) | Perf cost (s) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1000 | hikyuu_parallel (batch parallel) | 0.2894 | 0.2917 |  |  |
| 1000 | hikyuu_multi (analysis_sys_list_multi) |  |  | 0.2933 | 0.2898 |
| 1000 | vectorbt (panel vectorized) | 0.3124 | 0.3492 | 0.3790 | 0.4198 |
| 3000 | hikyuu_parallel (batch parallel) | 0.9236 | 0.9178 |  |  |
| 3000 | hikyuu_multi (analysis_sys_list_multi) |  |  | 0.8787 | 0.8733 |
| 3000 | vectorbt (panel vectorized) | 0.9951 | 1.083 | 1.867 | 2.009 |
| 6000 | hikyuu_parallel (batch parallel) | 1.372 | 1.369 |  |  |
| 6000 | hikyuu_multi (analysis_sys_list_multi) |  |  | 1.286 | 1.283 |
| 6000 | vectorbt (panel vectorized) | 1.966 | 2.069 | 2.909 | 3.143 |

### Throughput

Throughput = total bars in the backtest range / median elapsed time, in units of 10k bars/s; within one size it is the reciprocal of elapsed time.

![Batch/parallel backtest zero throughput](results/figures/overview_throughput_batch.png)

> Figure: throughput per output scenario (Batch/parallel backtest, zero cost, log scale).

![Batch/parallel backtest cost throughput](results/figures/overview_cost_throughput_batch.png)

> Figure: throughput per output scenario (Batch/parallel backtest, cost, log scale).

| Size N | Engine | Curves zero (10k bars/s) | Curves cost (10k bars/s) | Perf zero (10k bars/s) | Perf cost (10k bars/s) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1000 | hikyuu_parallel (batch parallel) | 677.4 | 672.0 |  |  |
| 1000 | hikyuu_multi (analysis_sys_list_multi) |  |  | 668.3 | 676.5 |
| 1000 | vectorbt (panel vectorized) | 627.6 | 561.4 | 517.3 | 467.0 |
| 3000 | hikyuu_parallel (batch parallel) | 650.6 | 654.7 |  |  |
| 3000 | hikyuu_multi (analysis_sys_list_multi) |  |  | 683.8 | 688.1 |
| 3000 | vectorbt (panel vectorized) | 603.8 | 554.9 | 321.8 | 299.2 |
| 6000 | hikyuu_parallel (batch parallel) | 659.1 | 660.3 |  |  |
| 6000 | hikyuu_multi (analysis_sys_list_multi) |  |  | 703.0 | 704.7 |
| 6000 | vectorbt (panel vectorized) | 459.9 | 437.0 | 310.8 | 287.7 |

### Consistency check

- N=1000: fills identical, closed round trips identical, max relative difference in final equity (vs hikyuu_parallel (batch parallel)) 0.0002%.
- N=3000: fills identical, closed round trips identical, max relative difference in final equity (vs hikyuu_parallel (batch parallel)) 0.0002%.
- N=6000: fills identical, closed round trips identical, max relative difference in final equity (vs hikyuu_parallel (batch parallel)) 0.0001%.

### Memory usage (zero cost)

Measured in a separate child process: baseline RSS is recorded after data preparation/conversion and warmup, then the process RSS is sampled every 1 ms during the backtest to obtain the peak; engines use different memory representations and the measuring child inherits the preload state, so **total RSS is not directly comparable across engines**; refer mainly to the backtest delta (peak - baseline).

![Batch/parallel backtest memory delta](results/figures/overview_memory_delta_batch.png)

> Figure: backtest-phase peak RSS delta versus baseline per output scenario (Batch/parallel backtest, MB, log scale).

| Size N | Engine | Curves peak RSS (MB) | Curves delta (MB) | Perf peak RSS (MB) | Perf delta (MB) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1000 | hikyuu_parallel (batch parallel) | 617.0 | 163.91 |  |  |
| 1000 | hikyuu_multi (analysis_sys_list_multi) |  |  | 455.5 | 66.42 |
| 1000 | vectorbt (panel vectorized) | 1323.0 | 12.45 | 1355.2 | 39.34 |
| 3000 | hikyuu_parallel (batch parallel) | 1257.6 | 450.48 |  |  |
| 3000 | hikyuu_multi (analysis_sys_list_multi) |  |  | 796.7 | 168.11 |
| 3000 | vectorbt (panel vectorized) | 2915.5 | 56.03 | 2998.2 | 99.14 |
| 6000 | hikyuu_parallel (batch parallel) | 1727.1 | 649.61 |  |  |
| 6000 | hikyuu_multi (analysis_sys_list_multi) |  |  | 1041.7 | 240.45 |
| 6000 | vectorbt (panel vectorized) | 4360.2 | 164.58 | 4303.3 | 337.33 |

## Reproduction

```bash
python3 -m pip install backtrader vectorbt   # if not installed yet
python3 benchmark/ema_backtest/run_benchmark.py --per-stock-sizes 1,10 --batch-sizes 1000,3000,6000 --repeats 3 --output-scenarios curve,performance
# Use --output-scenarios curve,performance and --cost-scenarios zero,cost to control scenarios
# By default results accumulate and merge into the existing results.json (use --reset-results to discard old results)
# Separate reports are generated for per-stock and batch/parallel: REPORT_per_stock.md / REPORT_batch.md
```

- Output: `benchmark/ema_backtest/results/results.json` (full data) and reports `REPORT_per_stock.md`, `REPORT_batch.md`.
- Data: uses the system config `~/.hikyuu/hikyuu.ini` via `hikyuu.interactive` directly, and waits for `sm.wait_data_ready()` preload completion before measuring; the script no longer generates isolated configs or loads local data separately.
