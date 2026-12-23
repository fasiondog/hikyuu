# Hikyuu / VectorBT / Backtrader Backtest Performance Comparison Report — Per-stock backtest

> Generated at: 2026-12-23 19:59:14 | Generator script: `benchmark/ema_backtest/run_benchmark.py`

This report covers: Part 1: Per-stock backtest (hikyuu per-stock / vectorbt per-stock / backtrader), test sizes N = 1, 10. All output scenarios (return asset curves / backtest + final performance) are merged into a single side-by-side comparison table; dividends and splits follow hikyuu's default handling convention in all engines.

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
- Benchmark group: Part 1: Per-stock backtest (hikyuu per-stock / vectorbt per-stock / backtrader), sizes N=1, 10.
- Backtest range: `2015-01-05 ~ 2024-12-30` (~10 years, 2430 calendar bars). **Coverage is relaxed**: not every stock is required to cover the full window; each stock uses its own actual daily bars within the window (stocks listed mid-window have shorter history, stocks delisted mid-window are only valid before their delisting date); the actual bars per stock are 998 ~ 998.
- Universe: stock types are limited to A-share/ChiNext/STAR Market/Beijing Stock Exchange, sorted by `(market, code)` and interleaved round-robin across markets; test sizes are nested prefixes of it: N=1 (998 bars), N=10 (16,404 bars).
- Universe sample (N=1): `BJ920000` (full data in `results/results.json` and `.runtime/universe_*.json`).
- Strategy and unified T+1 convention: buy when EMA(12) crosses above EMA(26), sell when it crosses below; signals are generated at the close of day T and **executed at the open of day T+1**; **all-in trading**: each buy uses all available cash, rounded down to the market's minimum trading unit (main board/ChiNext/BSE 100 shares, STAR Market (688/689) 200 shares), and the single buy quantity does not exceed `stock.maxTradeNumber` (1,000,000 shares, applied uniformly across engines), while sells close the entire position; when costs are enabled, the buy quantity is rounded down after pre-deducting commission from `available cash / (1 + commission rate)`; each stock has an independent account with initial capital 1,000,000. All engines execute under the same T+1 rule: hikyuu explicitly sets `buy_delay=True` / `sell_delay=True`, backtrader uses market orders executed at next-day open, and vectorbt shifts entry/exit signals by `shift(1)` to the next trading day; buying and selling on the same execution day is not allowed (vectorbt additionally masks same-execution-bar exits; hikyuu engines disable the limit-locked delay `can_trade_when_high_eq_low=True` and add no further price-limit delay rules).
- Dividends and splits convention: hikyuu's `TradeManager` handles ex-rights/ex-dividend events (stock dividends/capitalization/ cash dividends) by default with no separate switch; all engines reproduce this convention (backtrader applies occurred events before matching in `next_open()`; vectorbt builds the equivalent price `G x raw price + D` per holding segment and adjusts the sell-bar commission rate) so that positions, cash, and final equity align.
- vectorbt panel uses **positional alignment**: each column is the stock's own bar series (left-aligned, no calendar alignment), so signal generation and T+1 execution timing match hikyuu's per-stock series semantics (calendar alignment would leave NaN on suspended days, so an order on the day after a signal falling on a suspension would not fill, inconsistent with hikyuu/backtrader per-stock trading-day semantics; measured to cause fill count differences).
- Commission and slippage convention (the zero / cost cost scenarios are tested separately for all scenarios): **zero (no cost)** commission 0, slippage 0; **cost** commission 0.03% of turnover on both sides, slippage 0.02% proportionally on both sides (buy fill price = planned open x (1 + 0.0002), sell fill price = planned open x (1 - 0.0002)). All engines use a linear proportional convention: hikyuu `TC_Fixed(commission=..., lowest_commission=0, stamptax=0, per_lot=0, others=0)` + `SP_FixedPercent(...)`; backtrader `setcommission(commission=...)` + `set_slippage_perc(..., slip_open=True, slip_limit=True, slip_match=True, slip_out=True)` (Broker execution layer then rounds/clamps to 0.01); vectorbt uses `fees=...` and explicitly computes the execution price matrix including slippage, 0.01 rounding, and high/low clamping inside the timed region (native `slippage` disabled); no minimum commission, no separate stamp duty/transfer fee.
- All engines use EMA (recursive exponential moving average, which cannot use prefix sums/rolling windows like MA) with the same mathematical convention: seeded with the first close, recursively computed with `alpha = 2 / (n + 1)` (hikyuu `EMA` / backtrader custom `bt.Indicator` / vectorbt `pandas ewm(adjust=False)`), and crossovers are strictly above/below (previous bar `fast < slow` and current `fast > slow` buys, otherwise sells).
- A-share rounding and trading units: order quantity is rounded to A-share 1 lot = 100 shares; minimum trading units follow actual market rules: main board/ChiNext/BSE 100 shares, STAR Market (688/689) 200 shares (hikyuu validates and rounds automatically via `Stock.min_trade_number`, backtrader computes all-in shares with the same value, vectorbt sets each stock's minimum trading unit via an isomorphic `size_granularity` panel); all engines round fill prices to the 0.01 CNY minimum tick; with costs, buy/sell prices are first derived from the slippage ratio (buy x (1 + slippage), sell x (1 - slippage)), then rounded to 0.01 and clamped to the day's `[low, high]` range, consistent with hikyuu's `fixupSlippagePrice` (backtrader rounds/clamps in the Broker execution layer, vectorbt via the explicit execution price matrix with native slippage disabled). Commission is proportional to turnover, with no minimum commission and no separate stamp duty/transfer fee.

## Part 1: Per-stock backtest (hikyuu per-stock / vectorbt per-stock / backtrader)

Test sizes: N = 1, 10. All output scenarios are merged into a single side-by-side table; the table shows the median backtest time (s) per scenario, `zero` = no commission/slippage, `cost` = commission 0.03% + slippage 0.02%; a blank cell means the engine does not participate in that scenario/size.

### Elapsed time

![Per-stock backtest zero elapsed time](results/figures/overview_speed_per_stock.png)

> Figure: median elapsed time per output scenario (Per-stock backtest, zero cost, log scale).

![Per-stock backtest cost elapsed time](results/figures/overview_cost_speed_per_stock.png)

> Figure: median elapsed time per output scenario (Per-stock backtest, cost, log scale).

| Size N | Engine | Curves zero (s) | Curves cost (s) | Perf zero (s) | Perf cost (s) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | hikyuu (per-stock System.run) | 0.00090 | 0.00135 | 0.00049 | 0.00044 |
| 1 | vectorbt_loop (per-stock loop) | 0.00321 | 0.00404 | 0.0196 | 0.0209 |
| 1 | backtrader | 0.0455 | 0.0472 | 0.0491 | 0.0484 |
| 10 | hikyuu (per-stock System.run) | 0.0104 | 0.0116 | 0.00471 | 0.00536 |
| 10 | vectorbt_loop (per-stock loop) | 0.0276 | 0.0362 | 0.1930 | 0.1998 |
| 10 | backtrader | 0.7578 | 0.7770 | 0.7954 | 0.7917 |

### Throughput

Throughput = total bars in the backtest range / median elapsed time, in units of 10k bars/s; within one size it is the reciprocal of elapsed time.

![Per-stock backtest zero throughput](results/figures/overview_throughput_per_stock.png)

> Figure: throughput per output scenario (Per-stock backtest, zero cost, log scale).

![Per-stock backtest cost throughput](results/figures/overview_cost_throughput_per_stock.png)

> Figure: throughput per output scenario (Per-stock backtest, cost, log scale).

| Size N | Engine | Curves zero (10k bars/s) | Curves cost (10k bars/s) | Perf zero (10k bars/s) | Perf cost (10k bars/s) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | hikyuu (per-stock System.run) | 111.2 | 73.8 | 205.6 | 226.1 |
| 1 | vectorbt_loop (per-stock loop) | 31.1 | 24.7 | 5.1 | 4.8 |
| 1 | backtrader | 2.2 | 2.1 | 2.0 | 2.1 |
| 10 | hikyuu (per-stock System.run) | 157.4 | 141.3 | 348.5 | 305.8 |
| 10 | vectorbt_loop (per-stock loop) | 59.4 | 45.3 | 8.5 | 8.2 |
| 10 | backtrader | 2.2 | 2.1 | 2.1 | 2.1 |

### Consistency check

- N=1: fills identical, closed round trips identical, max relative difference in final equity (vs hikyuu (per-stock System.run)) 0.0000%.
- N=10: fills identical, closed round trips identical, max relative difference in final equity (vs hikyuu (per-stock System.run)) 0.0000%.

### Memory usage (zero cost)

Measured in a separate child process: baseline RSS is recorded after data preparation/conversion and warmup, then the process RSS is sampled every 1 ms during the backtest to obtain the peak; engines use different memory representations and the measuring child inherits the preload state, so **total RSS is not directly comparable across engines**; refer mainly to the backtest delta (peak - baseline).

![Per-stock backtest memory delta](results/figures/overview_memory_delta_per_stock.png)

> Figure: backtest-phase peak RSS delta versus baseline per output scenario (Per-stock backtest, MB, log scale).

| Size N | Engine | Curves peak RSS (MB) | Curves delta (MB) | Perf peak RSS (MB) | Perf delta (MB) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | hikyuu (per-stock System.run) | 257.8 | 0.16 | 258.0 | 0.03 |
| 1 | vectorbt_loop (per-stock loop) | 570.7 | 0.03 | 587.7 | 12.91 |
| 1 | backtrader | 296.2 | 0.62 | 287.7 | 1.23 |
| 10 | hikyuu (per-stock System.run) | 269.0 | 3.38 | 267.0 | 7.02 |
| 10 | vectorbt_loop (per-stock loop) | 570.8 | 0.06 | 596.5 | 22.16 |
| 10 | backtrader | 304.0 | 9.33 | 308.5 | 9.12 |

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
