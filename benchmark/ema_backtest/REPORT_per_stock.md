# Hikyuu / VectorBT / Backtrader / NautilusTrader / RQAlpha / vnpy Backtest Performance Comparison Report — Per-stock backtest

> Generated at: 2026-12-25 18:07:35 | Generator script: `benchmark/ema_backtest/run_benchmark.py`

This report covers: Part 1: Per-stock backtest (hikyuu / vectorbt_loop / backtrader / NautilusTrader / RQAlpha / vnpy), test sizes N = 1, 10. All output scenarios (return asset curves / backtest + final performance) are shown in the same side-by-side comparison tables; hikyuu always applies ex-rights/ex-dividend events; the comparison engines run on raw bars without them (pass `--dividends` to enable emulation in every engine and write the separate all-dividends reports).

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

- Data source: system config `/Users/fasiondog/.hikyuu/hikyuu.ini`, loaded uniformly through `hikyuu.interactive` (importing it runs `load_hikyuu()`) followed by `sm.wait_data_ready()` to wait for preload completion (import 8.96s, preload wait 8.94s; process setup only); all engines read the same preloaded hikyuu daily bars.
- Timing scope: each engine/scenario is measured sequentially in its own forked child process (no two engine measurements run concurrently). The reported elapsed time covers **only the timed `run_once()` call** that runs the backtest and builds the scenario's native output (median of repeated timed runs after one unmeasured warmup pass; `gc.collect()` between repeats is outside the timer). **Data loading is not counted**: hikyuu import/preload (above), per-engine universe/data retrieval (`load_universe()` / `get_kdata()`), input conversion and ex-rights/ex-dividend preparation in `prepare()`, warmup, post-run metric extraction (`extract_metrics()`), and child-process startup are all outside the timed region; per-engine `load_sec` and `convert_sec` are stored in `results.json` for reference only and are never included in elapsed time or throughput.
- Engine size limits: none.
- Benchmark group: Part 1: Per-stock backtest (hikyuu / vectorbt_loop / backtrader / NautilusTrader / RQAlpha / vnpy), sizes N=1, 10.
- Backtest range: `2015-01-05 ~ 2024-12-30` (~10 years, 2430 calendar bars). **Coverage is relaxed**: not every stock is required to cover the full window; each stock uses its own actual daily bars within the window (stocks that list mid-window have shorter history, stocks delisted mid-window are only valid before their delisting date); the actual bars per stock are 3 ~ 2430.
- Universe: stock types are limited to A-share/ChiNext/STAR Market/Beijing Stock Exchange, sorted by `(market, code)` and interleaved round-robin across markets; test sizes are nested prefixes of it: N=1 (998 bars), N=10 (16,404 bars).
- Universe sample (N=1): `BJ920000` (full data in `results/results.json` and `.runtime/universe_*.json`).
- Strategy and unified T+1 convention: buy when EMA(12) crosses above EMA(26), sell when it crosses below; signals are generated at the close of day T and **executed at the open of day T+1**; **all-in trading**: each buy uses all available cash, rounded down to the market's minimum trading unit (main board/ChiNext/BSE 100 shares, STAR Market (688/689) 200 shares), and the single buy quantity does not exceed `stock.max_trade_number` (1,000,000 shares, applied uniformly across engines), while sells close the entire position; when costs are enabled, the buy quantity is rounded down after pre-deducting commission from `available cash / (1 + commission rate)`; each stock has an independent account with initial capital 1,000,000. All engines consume the same raw (unadjusted) hikyuu KData daily bars; no separate adjusted-price series is passed to any engine (engine-specific extraction and bar/array/panel conversion happen in `prepare()`, outside the timed region). All engines execute under the same T+1 rule: hikyuu engines explicitly set `buy_delay=True` / `sell_delay=True`, backtrader uses market orders executed at next-day open, and `vectorbt_loop` shifts entry/exit signals by `shift(1)` to the next trading day; NautilusTrader / RQAlpha / vnpy execute the pending signal at the next bar open in their strategy layer; buying and selling on the same execution day is not allowed (`vectorbt_loop` additionally masks same-execution-bar exits; hikyuu engines disable the limit-locked delay `can_trade_when_high_eq_low=True` and add no further price-limit delay rules).
- Dividends and splits convention: hikyuu's `TradeManager` always handles ex-rights/ex-dividend events (stock dividends/capitalization/cash dividends) with no separate switch: on events dated `(entry date, today]` it credits `roundEx(qty x bonus x 0.1, 2)` cash, adds `qty x gift / 10` shares (fractional shares retained), scales `suogu` by ceil/floor, and rounds money/fee/cash/equity to 0.01. By default the comparison engines run on raw bars without ex-rights/ex-dividend handling. `--dividends` enables emulation in every comparison engine and writes separate outputs (`results/results_dividends.json`, `results/figures_dividends/`, `REPORT_per_stock_dividends.md`, `REPORT_batch_dividends.md`) without overwriting the default results/reports: backtrader applies occurred events before matching in `next_open()` (bonus cash credited to the broker, gift/suogu adjust position size and open trade); `vectorbt_loop` builds the equivalent price `G x raw price + D` per holding segment and adjusts the sell-bar commission rate; NautilusTrader, RQAlpha and vnpy emulate the events in their strategy/data layer and report their native account / analyser outputs. With emulation fills and closed round trips match; final equity can differ where native accounting/rounding differs.
- Commission and slippage convention (zero and cost scenarios are tested separately): **zero (no cost)** commission 0, slippage 0; **cost** commission 0.03% of turnover on both sides, slippage 0.02% proportionally on both sides (buy fill price = planned open x (1 + 0.0002), sell fill price = planned open x (1 - 0.0002)). All engines use a linear proportional convention: hikyuu `TC_Fixed(commission=..., lowest_commission=0, stamptax=0, per_lot=0, others=0)` + `SP_FixedPercent(...)`; backtrader `setcommission(commission=...)` + `set_slippage_perc(..., slip_open=True, slip_limit=True, slip_match=True, slip_out=True)` (Broker execution layer then rounds/clamps to 0.01); `vectorbt_loop` uses `fees=...` and explicitly computes the execution price matrix including slippage, 0.01 rounding, and high/low clamping inside the timed region (native `slippage` disabled); NautilusTrader, RQAlpha and vnpy apply the same proportional commission/slippage in their emulated fill/strategy layer with 0.01 price rounding and high/low clamping; no minimum commission, no separate stamp duty/transfer fee.
- Indicator choice and EMA convention: EMA is used instead of MA because MA can be computed with sliding-window/prefix-sum shortcuts, which would distort the compute-performance comparison; EMA is recursive and cannot use such shortcuts. All engines share the same mathematical convention: seeded with the first close, recursively computed with `alpha = 2 / (n + 1)` (hikyuu `EMA`, backtrader custom `bt.Indicator`, `vectorbt_loop` `pandas ewm(adjust=False)`, and the equivalent recursion in the NautilusTrader / RQAlpha / vnpy strategy layer), and crossovers are strictly above/below (previous bar `fast < slow` and current `fast > slow` buys, otherwise sells).
- A-share rounding and trading units: order quantity is rounded to A-share 1 lot = 100 shares; minimum trading units follow actual market rules: main board/ChiNext/BSE 100 shares, STAR Market (688/689) 200 shares (hikyuu validates and rounds automatically via `Stock.min_trade_number`; backtrader computes all-in shares with the same value; `vectorbt_loop` sets each stock's minimum trading unit via an isomorphic `size_granularity` panel); all engines round fill prices to the 0.01 CNY minimum tick; with costs, buy/sell prices are first derived from the slippage ratio (buy x (1 + slippage), sell x (1 - slippage)), then rounded to 0.01 and clamped to the day's `[low, high]` range, consistent with hikyuu's `fixupSlippagePrice` (backtrader rounds/clamps in the Broker execution layer; `vectorbt_loop` via the explicit execution price matrix with native slippage disabled). Commission is proportional to turnover, with no minimum commission and no separate stamp duty/transfer fee.
- Output scenario construction: each engine obtains its asset curve or performance data with its own native/recommended (fastest) API inside the timed run instead of a hand-maintained ledger, and metric definitions are not forced to match hikyuu: curve scenarios use hikyuu (per-stock) `TradeManager.get_funds_list()`, backtrader's native `Value` observer, `vectorbt_loop` `pf.value(group_by=False)`, NautilusTrader's `portfolio.equity()` account equity, RQAlpha's `sys_analyser` recorded `portfolio.total_value`, vnpy's `calculate_result()` balance; performance scenarios use hikyuu (per-stock) `Performance.statistics()`, backtrader's built-in analyzers (`PyFolio`, `TradeAnalyzer`, `DrawDown`, `SharpeRatio`, `Returns`), `vectorbt_loop` `pf.stats()`, NautilusTrader's `engine.get_result()` summary/stats_pnls, RQAlpha's `sys_analyser` summary, vnpy's `calculate_statistics()` summary. The benchmark measures the runtime and memory cost of these native output paths, not the numeric metric values.

## Part 1: Per-stock backtest (hikyuu / vectorbt_loop / backtrader / NautilusTrader / RQAlpha / vnpy)

Test sizes: N = 1, 10. All output scenarios are shown side by side in the tables below; the table shows the per-scenario `run_once()` elapsed time (s): median of repeated timed runs. Setup/preload, data loading and conversion, warmup, metric extraction and process startup are excluded from the timer (see Timing scope above). `zero` = no commission/slippage, `cost` = commission 0.03% + slippage 0.02%; a blank cell means the engine does not participate in that scenario/size.

### Elapsed time

![Per-stock backtest zero elapsed time](results/figures/overview_speed_per_stock.png)

> Figure: median elapsed time per output scenario (Per-stock backtest, zero cost; upper: full scale, lower: zoom within 10x of fastest).

![Per-stock backtest cost elapsed time](results/figures/overview_cost_speed_per_stock.png)

> Figure: median elapsed time per output scenario (Per-stock backtest, cost; upper: full scale, lower: zoom within 10x of fastest).

| Size N | Engine | Curves zero (s) | Curves cost (s) | Perf zero (s) | Perf cost (s) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | hikyuu (per-stock System.run) | 0.00129 | 0.00128 | 0.00043 | 0.00053 |
| 1 | vectorbt_loop (per-stock loop) | 0.00339 | 0.00426 | 0.0210 | 0.0219 |
| 1 | backtrader | 0.0479 | 0.0495 | 0.0616 | 0.0618 |
| 1 | NautilusTrader (per-stock BacktestEngine) | 0.0207 | 0.0206 | 0.0599 | 0.0597 |
| 1 | RQAlpha (per-stock run_func) | 0.1992 | 0.1964 | 0.2058 | 0.2040 |
| 1 | vnpy (per-stock BacktestingEngine) | 0.00465 | 0.00463 | 0.00449 | 0.00451 |
| 10 | hikyuu (per-stock System.run) | 0.0110 | 0.0111 | 0.00446 | 0.00490 |
| 10 | vectorbt_loop (per-stock loop) | 0.0294 | 0.0385 | 0.2032 | 0.2108 |
| 10 | backtrader | 0.7941 | 0.8004 | 1.004 | 0.9992 |
| 10 | NautilusTrader (per-stock BacktestEngine) | 0.3293 | 0.3341 | 0.7455 | 0.7531 |
| 10 | RQAlpha (per-stock run_func) | 3.333 | 3.350 | 3.361 | 3.339 |
| 10 | vnpy (per-stock BacktestingEngine) | 0.0528 | 0.0542 | 0.0540 | 0.0540 |

### Throughput

Throughput = total bars processed across all stocks in the test universe (sum of each stock's own bars in the window) / `run_once()` elapsed time, in units of 10k bars/s; for a fixed size this is proportional to the reciprocal of elapsed time.

![Per-stock backtest zero throughput](results/figures/overview_throughput_per_stock.png)

> Figure: throughput per output scenario (Per-stock backtest, zero cost; upper: full scale, lower: zoom within 10x of fastest).

![Per-stock backtest cost throughput](results/figures/overview_cost_throughput_per_stock.png)

> Figure: throughput per output scenario (Per-stock backtest, cost; upper: full scale, lower: zoom within 10x of fastest).

| Size N | Engine | Curves zero (10k bars/s) | Curves cost (10k bars/s) | Perf zero (10k bars/s) | Perf cost (10k bars/s) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | hikyuu (per-stock System.run) | 77.4 | 77.8 | 233.8 | 189.7 |
| 1 | vectorbt_loop (per-stock loop) | 29.5 | 23.5 | 4.8 | 4.6 |
| 1 | backtrader | 2.1 | 2.0 | 1.6 | 1.6 |
| 1 | NautilusTrader (per-stock BacktestEngine) | 4.8 | 4.8 | 1.7 | 1.7 |
| 1 | RQAlpha (per-stock run_func) | 0.5 | 0.5 | 0.5 | 0.5 |
| 1 | vnpy (per-stock BacktestingEngine) | 21.5 | 21.6 | 22.2 | 22.1 |
| 10 | hikyuu (per-stock System.run) | 148.8 | 147.4 | 367.9 | 334.6 |
| 10 | vectorbt_loop (per-stock loop) | 55.8 | 42.6 | 8.1 | 7.8 |
| 10 | backtrader | 2.1 | 2.0 | 1.6 | 1.6 |
| 10 | NautilusTrader (per-stock BacktestEngine) | 5.0 | 4.9 | 2.2 | 2.2 |
| 10 | RQAlpha (per-stock run_func) | 0.5 | 0.5 | 0.5 | 0.5 |
| 10 | vnpy (per-stock BacktestingEngine) | 31.1 | 30.3 | 30.4 | 30.4 |

### Consistency check

Fills and closed round trips are compared across engines; final equity can differ because hikyuu always applies ex-rights/ex-dividend events while the comparison engines default to raw bars without them.

- N=1: fills identical, closed round trips identical; final equity within the same dividend convention: raw bars (no ex-rights/ex-dividends): 5 engines, max 0.0000%; applying ex-rights/ex-dividends (native or emulated): 1 engine, max 0.0000% (overall vs hikyuu (per-stock System.run): 19.1001%).
- N=10: fills identical, closed round trips identical; final equity within the same dividend convention: raw bars (no ex-rights/ex-dividends): 5 engines, max 0.0000%; applying ex-rights/ex-dividends (native or emulated): 1 engine, max 0.0000% (overall vs hikyuu (per-stock System.run): 11.8392%).

### Memory usage (zero cost)

Measured in a separate child process: baseline RSS is recorded after preload, data preparation/conversion, and warmup, then the process RSS is sampled every 1 ms during a single `run_once()` call to obtain the peak. Preloaded data and per-engine prepared inputs are already resident at baseline, so the reported backtest delta (peak - baseline) covers only the backtest phase, not data loading; engines use different memory representations and the measuring child inherits the preload state, so **total RSS is not directly comparable across engines** — compare mainly the backtest delta (peak - baseline).

![Per-stock backtest memory delta](results/figures/overview_memory_delta_per_stock.png)

> Figure: backtest-phase peak RSS delta versus baseline per output scenario (Per-stock backtest, MB; upper: full scale, lower: zoom within 10x of lowest).

| Size N | Engine | Curves peak RSS (MB) | Curves delta (MB) | Perf peak RSS (MB) | Perf delta (MB) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | hikyuu (per-stock System.run) | 260.9 | 0.03 | 287.9 | 0.11 |
| 1 | vectorbt_loop (per-stock loop) | 620.5 | 0.03 | 642.8 | 27.75 |
| 1 | backtrader | 316.5 | 2.36 | 381.9 | 0.59 |
| 1 | NautilusTrader (per-stock BacktestEngine) | 328.5 | 1.83 | 341.4 | 0.98 |
| 1 | RQAlpha (per-stock run_func) | 393.4 | 2.97 | 421.0 | 2.53 |
| 1 | vnpy (per-stock BacktestingEngine) | 370.7 | 0.83 | 366.1 | 1.22 |
| 10 | hikyuu (per-stock System.run) | 295.2 | 4.05 | 300.8 | 1.09 |
| 10 | vectorbt_loop (per-stock loop) | 611.3 | 0.03 | 645.1 | 32.30 |
| 10 | backtrader | 392.7 | 7.67 | 410.6 | 19.14 |
| 10 | NautilusTrader (per-stock BacktestEngine) | 347.7 | 10.97 | 366.2 | 16.66 |
| 10 | RQAlpha (per-stock run_func) | 435.9 | 33.92 | 429.0 | 29.89 |
| 10 | vnpy (per-stock BacktestingEngine) | 389.4 | 8.28 | 384.7 | 8.31 |

## Reproduction

```bash
python3 -m pip install backtrader vectorbt nautilus_trader rqalpha vnpy vnpy_ctastrategy   # if not installed yet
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
