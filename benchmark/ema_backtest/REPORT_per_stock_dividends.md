# Hikyuu / VectorBT / Backtrader / NautilusTrader / RQAlpha / vnpy Backtest Performance Comparison Report — Per-stock backtest (all engines with ex-rights/ex-dividends)

> Generated at: 2026-12-25 18:31:20 | Generator script: `benchmark/ema_backtest/run_benchmark.py`

This report covers: Part 1: Per-stock backtest (hikyuu / vectorbt_loop / backtrader / NautilusTrader / RQAlpha / vnpy), test sizes N = 1, 10. All output scenarios (return asset curves / backtest + final performance) are shown in the same side-by-side comparison tables; all engines apply ex-rights/ex-dividend events: hikyuu natively and every comparison engine through its `--dividends` emulation.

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
| NautilusTrader | 1.231.0 |
| RQAlpha | 6.5.1 |
| vnpy / vnpy_ctastrategy | 4.6.0 / 1.5.1 |
| numpy / pandas | 2.5.5 / 3.0.5 |

## Dataset and unified conventions

- Data source: system config `/Users/fasiondog/.hikyuu/hikyuu.ini`, loaded uniformly through `hikyuu.interactive` (importing it runs `load_hikyuu()`) followed by `sm.wait_data_ready()` to wait for preload completion (import 9.11s, preload wait 8.80s; process setup only); all engines read the same preloaded hikyuu daily bars.
- Timing scope: each engine/scenario is measured sequentially in its own forked child process (no two engine measurements run concurrently). The reported elapsed time covers **only the timed `run_once()` call** that runs the backtest and builds the scenario's native output (median of repeated timed runs after one unmeasured warmup pass; `gc.collect()` between repeats is outside the timer). **Data loading is not counted**: hikyuu import/preload (above), per-engine universe/data retrieval (`load_universe()` / `get_kdata()`), input conversion and ex-rights/ex-dividend preparation in `prepare()`, warmup, post-run metric extraction (`extract_metrics()`), and child-process startup are all outside the timed region; per-engine `load_sec` and `convert_sec` are stored in `results.json` for reference only and are never included in elapsed time or throughput.
- Engine size limits: none.
- Benchmark group: Part 1: Per-stock backtest (hikyuu / vectorbt_loop / backtrader / NautilusTrader / RQAlpha / vnpy), sizes N=1, 10.
- Backtest range: `2015-01-05 ~ 2024-12-30` (~10 years, 2430 calendar bars). **Coverage is relaxed**: not every stock is required to cover the full window; each stock uses its own actual daily bars within the window (stocks that list mid-window have shorter history, stocks delisted mid-window are only valid before their delisting date); the actual bars per stock are 3 ~ 2430.
- Universe: stock types are limited to A-share/ChiNext/STAR Market/Beijing Stock Exchange, sorted by `(market, code)` and interleaved round-robin across markets; test sizes are nested prefixes of it: N=1 (998 bars), N=10 (16,404 bars).
- Universe sample (N=1): `BJ920000` (full data in `results/results_dividends.json` and `.runtime/universe_*.json`).
- Strategy and unified T+1 convention: buy when EMA(12) crosses above EMA(26), sell when it crosses below; signals are generated at the close of day T and **executed at the open of day T+1**; **all-in trading**: each buy uses all available cash, rounded down to the market's minimum trading unit (main board/ChiNext/BSE 100 shares, STAR Market (688/689) 200 shares), and the single buy quantity does not exceed `stock.max_trade_number` (1,000,000 shares, applied uniformly across engines), while sells close the entire position; when costs are enabled, the buy quantity is rounded down after pre-deducting commission from `available cash / (1 + commission rate)`; each stock has an independent account with initial capital 1,000,000. All engines consume the same raw (unadjusted) hikyuu KData daily bars; no separate adjusted-price series is passed to any engine (engine-specific extraction and bar/array/panel conversion happen in `prepare()`, outside the timed region). All engines execute under the same T+1 rule: hikyuu engines explicitly set `buy_delay=True` / `sell_delay=True`, backtrader uses market orders executed at next-day open, and `vectorbt_loop` shifts entry/exit signals by `shift(1)` to the next trading day; NautilusTrader / RQAlpha / vnpy execute the pending signal at the next bar open in their strategy layer; buying and selling on the same execution day is not allowed (`vectorbt_loop` additionally masks same-execution-bar exits; hikyuu engines disable the limit-locked delay `can_trade_when_high_eq_low=True` and add no further price-limit delay rules).
- Dividends and splits convention: hikyuu's `TradeManager` always handles ex-rights/ex-dividend events (stock dividends/capitalization/cash dividends) with no separate switch: on events dated `(entry date, today]` it credits `roundEx(qty x bonus x 0.1, 2)` cash, adds `qty x gift / 10` shares (fractional shares retained), scales `suogu` by ceil/floor, and rounds money/fee/cash/equity to 0.01. By default the comparison engines run on raw bars without ex-rights/ex-dividend handling. `--dividends` enables emulation in every comparison engine and writes separate outputs (`results/results_dividends.json`, `results/figures_dividends/`, `REPORT_per_stock_dividends.md`, `REPORT_batch_dividends.md`) without overwriting the default results/reports: backtrader applies occurred events before matching in `next_open()` (bonus cash credited to the broker, gift/suogu adjust position size and open trade); `vectorbt_loop` builds the equivalent price `G x raw price + D` per holding segment and adjusts the sell-bar commission rate; NautilusTrader, RQAlpha and vnpy emulate the events in their strategy/data layer and report their native account / analyser outputs. With emulation fills and closed round trips match; final equity can differ where native accounting/rounding differs.
- Commission and slippage convention (zero and cost scenarios are tested separately): **zero (no cost)** commission 0, slippage 0; **cost** commission 0.03% of turnover on both sides, slippage 0.02% proportionally on both sides (buy fill price = planned open x (1 + 0.0002), sell fill price = planned open x (1 - 0.0002)). All engines use a linear proportional convention: hikyuu `TC_Fixed(commission=..., lowest_commission=0, stamptax=0, per_lot=0, others=0)` + `SP_FixedPercent(...)`; backtrader `setcommission(commission=...)` + `set_slippage_perc(..., slip_open=True, slip_limit=True, slip_match=True, slip_out=True)` (Broker execution layer then rounds/clamps to 0.01); `vectorbt_loop` uses `fees=...` and explicitly computes the execution price matrix including slippage, 0.01 rounding, and high/low clamping inside the timed region (native `slippage` disabled); NautilusTrader, RQAlpha and vnpy apply the same proportional commission/slippage in their emulated fill/strategy layer with 0.01 price rounding and high/low clamping; no minimum commission, no separate stamp duty/transfer fee.
- Indicator choice and EMA convention: EMA is used instead of MA because MA can be computed with sliding-window/prefix-sum shortcuts, which would distort the compute-performance comparison; EMA is recursive and cannot use such shortcuts. All engines share the same mathematical convention: seeded with the first close, recursively computed with `alpha = 2 / (n + 1)` (hikyuu `EMA`, backtrader custom `bt.Indicator`, `vectorbt_loop` `pandas ewm(adjust=False)`, and the equivalent recursion in the NautilusTrader / RQAlpha / vnpy strategy layer), and crossovers are strictly above/below (previous bar `fast < slow` and current `fast > slow` buys, otherwise sells).
- A-share rounding and trading units: order quantity is rounded to A-share 1 lot = 100 shares; minimum trading units follow actual market rules: main board/ChiNext/BSE 100 shares, STAR Market (688/689) 200 shares (hikyuu validates and rounds automatically via `Stock.min_trade_number`; backtrader computes all-in shares with the same value; `vectorbt_loop` sets each stock's minimum trading unit via an isomorphic `size_granularity` panel); all engines round fill prices to the 0.01 CNY minimum tick; with costs, buy/sell prices are first derived from the slippage ratio (buy x (1 + slippage), sell x (1 - slippage)), then rounded to 0.01 and clamped to the day's `[low, high]` range, consistent with hikyuu's `fixupSlippagePrice` (backtrader rounds/clamps in the Broker execution layer; `vectorbt_loop` via the explicit execution price matrix with native slippage disabled). Commission is proportional to turnover, with no minimum commission and no separate stamp duty/transfer fee.
- Output scenario construction: each engine obtains its asset curve or performance data with its own native/recommended (fastest) API inside the timed run instead of a hand-maintained ledger, and metric definitions are not forced to match hikyuu: curve scenarios use hikyuu (per-stock) `TradeManager.get_funds_list()`, backtrader's native `Value` observer, `vectorbt_loop` `pf.value(group_by=False)`, NautilusTrader's `portfolio.equity()` account equity, RQAlpha's `sys_analyser` recorded `portfolio.total_value`, vnpy's `calculate_result()` balance; performance scenarios use hikyuu (per-stock) `Performance.statistics()`, backtrader's built-in analyzers (`PyFolio`, `TradeAnalyzer`, `DrawDown`, `SharpeRatio`, `Returns`), `vectorbt_loop` `pf.stats()`, NautilusTrader's `engine.get_result()` summary/stats_pnls, RQAlpha's `sys_analyser` summary, vnpy's `calculate_statistics()` summary. The benchmark measures the runtime and memory cost of these native output paths, not the numeric metric values.

## Part 1: Per-stock backtest (hikyuu / vectorbt_loop / backtrader / NautilusTrader / RQAlpha / vnpy)

Test sizes: N = 1, 10. All output scenarios are shown side by side in the tables below; the table shows the per-scenario `run_once()` elapsed time (s): median of repeated timed runs. Setup/preload, data loading and conversion, warmup, metric extraction and process startup are excluded from the timer (see Timing scope above). `zero` = no commission/slippage, `cost` = commission 0.03% + slippage 0.02%; a blank cell means the engine does not participate in that scenario/size.

### Elapsed time

![Per-stock backtest zero elapsed time](results/figures_dividends/overview_speed_per_stock.png)

> Figure: median elapsed time per output scenario (Per-stock backtest, zero cost; upper: full scale, lower: zoom within 10x of fastest).

![Per-stock backtest cost elapsed time](results/figures_dividends/overview_cost_speed_per_stock.png)

> Figure: median elapsed time per output scenario (Per-stock backtest, cost; upper: full scale, lower: zoom within 10x of fastest).

| Size N | Engine | Curves zero (s) | Curves cost (s) | Perf zero (s) | Perf cost (s) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | hikyuu (per-stock System.run) | 0.00097 | 0.00077 | 0.00043 | 0.00045 |
| 1 | vectorbt_loop (per-stock loop) | 0.00382 | 0.00438 | 0.0210 | 0.0217 |
| 1 | backtrader | 0.0498 | 0.0499 | 0.0600 | 0.0605 |
| 1 | NautilusTrader (per-stock BacktestEngine) | 0.0227 | 0.0217 | 0.0622 | 0.0622 |
| 1 | RQAlpha (per-stock run_func) | 0.2112 | 0.2096 | 0.2077 | 0.2043 |
| 1 | vnpy (per-stock BacktestingEngine) | 0.00476 | 0.00501 | 0.00506 | 0.00473 |
| 10 | hikyuu (per-stock System.run) | 0.0102 | 0.0105 | 0.00468 | 0.00476 |
| 10 | vectorbt_loop (per-stock loop) | 0.0319 | 0.0409 | 0.2035 | 0.2130 |
| 10 | backtrader | 0.8084 | 0.8007 | 0.9976 | 0.9995 |
| 10 | NautilusTrader (per-stock BacktestEngine) | 0.3598 | 0.3552 | 0.7699 | 0.7697 |
| 10 | RQAlpha (per-stock run_func) | 3.510 | 3.440 | 3.506 | 3.444 |
| 10 | vnpy (per-stock BacktestingEngine) | 0.0572 | 0.0569 | 0.0573 | 0.0560 |

### Throughput

Throughput = total bars processed across all stocks in the test universe (sum of each stock's own bars in the window) / `run_once()` elapsed time, in units of 10k bars/s; for a fixed size this is proportional to the reciprocal of elapsed time.

![Per-stock backtest zero throughput](results/figures_dividends/overview_throughput_per_stock.png)

> Figure: throughput per output scenario (Per-stock backtest, zero cost; upper: full scale, lower: zoom within 10x of fastest).

![Per-stock backtest cost throughput](results/figures_dividends/overview_cost_throughput_per_stock.png)

> Figure: throughput per output scenario (Per-stock backtest, cost; upper: full scale, lower: zoom within 10x of fastest).

| Size N | Engine | Curves zero (10k bars/s) | Curves cost (10k bars/s) | Perf zero (10k bars/s) | Perf cost (10k bars/s) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | hikyuu (per-stock System.run) | 103.1 | 129.9 | 231.7 | 220.4 |
| 1 | vectorbt_loop (per-stock loop) | 26.1 | 22.8 | 4.8 | 4.6 |
| 1 | backtrader | 2.0 | 2.0 | 1.7 | 1.7 |
| 1 | NautilusTrader (per-stock BacktestEngine) | 4.4 | 4.6 | 1.6 | 1.6 |
| 1 | RQAlpha (per-stock run_func) | 0.5 | 0.5 | 0.5 | 0.5 |
| 1 | vnpy (per-stock BacktestingEngine) | 21.0 | 19.9 | 19.7 | 21.1 |
| 10 | hikyuu (per-stock System.run) | 160.6 | 155.5 | 350.5 | 344.4 |
| 10 | vectorbt_loop (per-stock loop) | 51.4 | 40.1 | 8.1 | 7.7 |
| 10 | backtrader | 2.0 | 2.0 | 1.6 | 1.6 |
| 10 | NautilusTrader (per-stock BacktestEngine) | 4.6 | 4.6 | 2.1 | 2.1 |
| 10 | RQAlpha (per-stock run_func) | 0.5 | 0.5 | 0.5 | 0.5 |
| 10 | vnpy (per-stock BacktestingEngine) | 28.7 | 28.8 | 28.6 | 29.3 |

### Consistency check

Fills and closed round trips are compared across engines; all engines apply the same ex-rights/ex-dividend events (hikyuu natively, the comparison engines through `--dividends` emulation), and final equity can differ where each engine's native account/analyser accounting or dividend-emulation timing differs.

- N=1: fills identical, closed round trips identical; final equity within the same dividend convention: applying ex-rights/ex-dividends (native or emulated): 6 engines, max 24.0094% (overall vs hikyuu (per-stock System.run): 24.0094%).
- N=10: fills identical, closed round trips identical; final equity within the same dividend convention: applying ex-rights/ex-dividends (native or emulated): 6 engines, max 12.2866% (overall vs hikyuu (per-stock System.run): 12.2866%).

### Memory usage (zero cost)

Measured in a separate child process: baseline RSS is recorded after preload, data preparation/conversion, and warmup, then the process RSS is sampled every 1 ms during a single `run_once()` call to obtain the peak. Preloaded data and per-engine prepared inputs are already resident at baseline, so the reported backtest delta (peak - baseline) covers only the backtest phase, not data loading; engines use different memory representations and the measuring child inherits the preload state, so **total RSS is not directly comparable across engines** — compare mainly the backtest delta (peak - baseline).

![Per-stock backtest memory delta](results/figures_dividends/overview_memory_delta_per_stock.png)

> Figure: backtest-phase peak RSS delta versus baseline per output scenario (Per-stock backtest, MB; upper: full scale, lower: zoom within 10x of lowest).

| Size N | Engine | Curves peak RSS (MB) | Curves delta (MB) | Perf peak RSS (MB) | Perf delta (MB) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | hikyuu (per-stock System.run) | 342.3 | 0.03 | 341.9 | 0.03 |
| 1 | vectorbt_loop (per-stock loop) | 608.0 | 0.03 | 644.9 | 12.97 |
| 1 | backtrader | 409.9 | 0.41 | 410.4 | 1.02 |
| 1 | NautilusTrader (per-stock BacktestEngine) | 379.9 | 0.27 | 385.1 | 1.44 |
| 1 | RQAlpha (per-stock run_func) | 440.7 | 0.27 | 428.8 | 0.34 |
| 1 | vnpy (per-stock BacktestingEngine) | 405.0 | 1.58 | 404.1 | 0.62 |
| 10 | hikyuu (per-stock System.run) | 347.1 | 2.73 | 344.6 | 0.66 |
| 10 | vectorbt_loop (per-stock loop) | 632.8 | 0.06 | 653.8 | 16.58 |
| 10 | backtrader | 420.9 | 5.36 | 424.7 | 14.11 |
| 10 | NautilusTrader (per-stock BacktestEngine) | 396.4 | 6.19 | 402.4 | 8.83 |
| 10 | RQAlpha (per-stock run_func) | 449.9 | 21.95 | 455.0 | 22.31 |
| 10 | vnpy (per-stock BacktestingEngine) | 427.8 | 3.61 | 423.8 | 4.34 |

## Reproduction

```bash
python3 -m pip install backtrader vectorbt nautilus_trader rqalpha vnpy vnpy_ctastrategy   # if not installed yet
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
