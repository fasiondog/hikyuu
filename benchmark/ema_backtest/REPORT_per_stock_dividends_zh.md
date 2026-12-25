# Hikyuu / VectorBT / Backtrader / NautilusTrader / RQAlpha / vnpy 回测性能对比报告 —— 逐股回测（所有引擎均应用除权除息）

> 生成时间：2026-12-25 18:31:20 | 生成脚本：`benchmark/ema_backtest/run_benchmark.py`

本报告涵盖：Part 1：逐股回测（hikyuu / vectorbt_loop / backtrader / NautilusTrader / RQAlpha / vnpy），测试规模 N = 1, 10。所有输出场景（收益资产曲线 / 回测 + 期末绩效）均在相同的并排对比表中展示；所有引擎均应用除权除息事件：hikyuu 原生处理，所有对比引擎通过 `--dividends` 模拟处理。

## 运行环境

| 项目 | 值 |
| --- | --- |
| 操作系统 | macOS-27.3-arm64-arm-64bit-Mach-O |
| CPU | Apple M4 (10 threads) |
| 内存 | 16.0 GB |
| Python | 3.13.12 |
| hikyuu | 3.0.3 |
| vectorbt | 1.2.2 |
| backtrader | 1.9.78.123 |
| NautilusTrader | 1.231.0 |
| RQAlpha | 6.5.1 |
| vnpy / vnpy_ctastrategy | 4.6.0 / 1.5.1 |
| numpy / pandas | 2.5.5 / 3.0.5 |

## 数据集与统一约定

- 数据来源：系统配置 `/Users/fasiondog/.hikyuu/hikyuu.ini`，统一通过 `hikyuu.interactive` 加载（导入时会执行 `load_hikyuu()`），随后用 `sm.wait_data_ready()` 等待预加载完成（导入耗时 9.11s，预加载等待 8.80s；仅进程准备阶段）；所有引擎读取同一份预加载的 hikyuu 日线数据。
- 计时范围：每个引擎/场景都在各自 fork 的子进程中顺序测量（任意两个引擎的测量不会并发执行）。报告的耗时**仅覆盖计时的 `run_once()` 调用**，该调用执行回测并构造场景的原生输出（多次重复计时的中位数；在一次不计时的预热后执行；重复之间会调用 `gc.collect()`，在计时器之外）。**不计入数据加载时间**：hikyuu 导入/预加载（见上）、各引擎在 `prepare()` 中读取股票池/数据（`load_universe()` / `get_kdata()`）、输入转换与除权除息准备、预热、运行后指标提取（`extract_metrics()`）以及子进程启动，全部位于计时范围之外；各引擎的 `load_sec` 与 `convert_sec` 仅写入 `results.json` 供参考，绝不计入耗时或吞吐量。
- 引擎规模限制：无。
- 基准分组：Part 1：逐股回测（hikyuu / vectorbt_loop / backtrader / NautilusTrader / RQAlpha / vnpy），规模 N=1, 10。
- 回测区间：`2015-01-05 ~ 2024-12-30`（约 10 年，2430 个日历 bar）。**覆盖要求已放宽**：不要求每只股票都覆盖完整窗口；每只股票使用其在窗口内的实际日线（窗口中途上市的股票历史较短，窗口中途退市的股票仅在其退市日之前有效）；每只股票的实际 bar 数为 3 ~ 2430。
- 股票池：股票类型限定为 A 股/创业板/科创板/北交所，按 `(market, code)` 排序并在各市场间轮询交错排列；测试规模为其嵌套前缀：N=1（998 根 bar）、N=10（16,404 根 bar）。
- 股票池样例（N=1）：`BJ920000`（完整数据见 `results/results_dividends.json` 与 `.runtime/universe_*.json`）。
- 策略与统一 T+1 约定：EMA(12) 上穿 EMA(26) 买入，下穿卖出；信号在第 T 日收盘生成，并在第 T+1 日开盘**成交**；**全仓交易**：每次买入使用所有可用现金，按向下取整到该市场的最小交易单位（主板/创业板/北交所 100 股，科创板（688/689）200 股），且单笔买入数量不超过 `stock.max_trade_number`（1,000,000 股，所有引擎统一应用），卖出则清仓全部持仓；启用成本时，买入数量按 `available cash / (1 + commission rate)` 预先扣除佣金后再向下取整；每只股票使用独立账户，初始资金 1,000,000。所有引擎使用相同的原始（未复权）hikyuu KData 日线；不向任何引擎传入单独的复权价格序列（各引擎特有的数据提取与 bar/数组/面板转换在 `prepare()` 中完成，位于计时范围之外）。所有引擎在相同的 T+1 规则下成交：hikyuu 引擎显式设置 `buy_delay=True` / `sell_delay=True`，backtrader 使用在次日开盘成交的市价单，`vectorbt_loop` 将入场/出场信号通过 `shift(1)` 移到下一交易日；NautilusTrader / RQAlpha / vnpy 在各自策略层于下一根 bar 开盘执行待定信号；不允许在同一执行日买入并卖出（`vectorbt_loop` 还会屏蔽同一执行 bar 的出场；hikyuu 引擎关闭涨跌停锁定延迟 `can_trade_when_high_eq_low=True`，且不添加额外的涨跌停延迟规则）。
- 除权除息与拆股约定：hikyuu 的 `TradeManager` 始终处理除权除息事件（送股/转增/现金分红），没有单独开关：对于日期在 `(entry date, today]` 内的事件，将 `roundEx(qty x bonus x 0.1, 2)` 现金计入账户，增加 `qty x gift / 10` 股（保留零股），按向上/向下取整缩放 `suogu`，并将资金/手续费/现金/权益四舍五入到 0.01。默认情况下，对比引擎运行在不含除权除息处理的原始 K 线上。`--dividends` 会在每个对比引擎中启用模拟，并写入单独输出（`results/results_dividends.json`、`results/figures_dividends/`、`REPORT_per_stock_dividends.md`、`REPORT_batch_dividends.md`），不会覆盖默认结果/报告：backtrader 在 `next_open()` 撮合前应用已发生的事件（红利现金记入 broker，送股/缩股调整持仓数量与未平仓交易）；`vectorbt_loop` 为每个持仓区间构造等价价格 `G x raw price + D`，并调整卖出 bar 的佣金率；NautilusTrader、RQAlpha 和 vnpy 在各自策略/数据层模拟这些事件，并报告各自原生的账户/分析器输出。启用模拟后，成交与闭合买卖回合一致；期末权益可能因原生记账/取整方式不同而存在差异。
- 佣金与滑点约定（zero 与 cost 两个成本场景分别测试）：**zero（无成本）** 佣金 0、滑点 0；**cost（成本场景）** 双边佣金为成交额的 0.03%，双边滑点为 0.02%（买入成交价 = 计划开盘价 x (1 + 0.0002)，卖出成交价 = 计划开盘价 x (1 - 0.0002)）。所有引擎采用线性比例约定：hikyuu `TC_Fixed(commission=..., lowest_commission=0, stamptax=0, per_lot=0, others=0)` + `SP_FixedPercent(...)`；backtrader `setcommission(commission=...)` + `set_slippage_perc(..., slip_open=True, slip_limit=True, slip_match=True, slip_out=True)`（由 Broker 执行层四舍五入/限制到 0.01）；`vectorbt_loop` 使用 `fees=...`，并在计时范围内显式计算包含滑点、0.01 取整与最高/最低价限制的执行价格矩阵（禁用原生 `slippage`）；NautilusTrader、RQAlpha 和 vnpy 在模拟的成交/策略层应用相同的比例佣金/滑点，并按 0.01 价格取整及最高/最低价限制；无最低佣金，无单独的印花税/过户费。
- 指标选择与 EMA 约定：选用 EMA 而非 MA，是因为 MA 可以借助滑动窗口/前缀和等方式取巧计算，会干扰计算性能的公平比较；EMA 具有递归依赖，无法使用这类取巧方式。所有引擎采用相同的数学约定：以第一根收盘价作为种子，按 `alpha = 2 / (n + 1)` 递归计算（hikyuu `EMA`、backtrader 自定义 `bt.Indicator`、`vectorbt_loop` `pandas ewm(adjust=False)`，以及 NautilusTrader / RQAlpha / vnpy 策略层中的等价递归），交叉为严格大于/小于（前一根 bar `fast < slow` 且当前 `fast > slow` 时买入，否则卖出）。
- A 股取整与交易单位：委托数量按 A 股 1 手 = 100 股取整；最小交易单位遵循实际市场规则：主板/创业板/北交所 100 股，科创板（688/689）200 股（hikyuu 通过 `Stock.min_trade_number` 自动校验并取整；backtrader 以相同数值计算全仓股数；`vectorbt_loop` 通过同构的 `size_granularity` 面板设置每只股票的最小交易单位）；所有引擎将成交价取整到 0.01 元最小价位；启用成本时，先按滑点比例推导买卖价格（买入 x (1 + slippage)，卖出 x (1 - slippage)），再取整到 0.01 并限制在当日 `[low, high]` 范围内，与 hikyuu 的 `fixupSlippagePrice` 一致（backtrader 在 Broker 执行层取整/限制；`vectorbt_loop` 通过显式执行价格矩阵实现并禁用原生滑点）。佣金按成交额比例收取，无最低佣金，无单独的印花税/过户费。
- 输出场景构造：每个引擎在计时运行内使用各自原生/推荐（最快）的 API 获取资产曲线或绩效数据，而不是使用手工维护的账本；且不强制指标定义与 hikyuu 一致：曲线场景使用 hikyuu（逐股）`TradeManager.get_funds_list()`、backtrader 原生的 `Value` observer、`vectorbt_loop` `pf.value(group_by=False)`、NautilusTrader 的 `portfolio.equity()` 账户权益、RQAlpha `sys_analyser` 记录的 `portfolio.total_value`、vnpy 的 `calculate_result()` 余额；绩效场景使用 hikyuu（逐股）`Performance.statistics()`、backtrader 内置分析器（`PyFolio`、`TradeAnalyzer`、`DrawDown`、`SharpeRatio`、`Returns`）、`vectorbt_loop` `pf.stats()`、NautilusTrader 的 `engine.get_result()` summary/stats_pnls、RQAlpha 的 `sys_analyser` summary、vnpy 的 `calculate_statistics()` summary。本基准衡量的是这些原生输出路径的运行时间与内存开销，而非性能指标的数值。

## Part 1：逐股回测（hikyuu / vectorbt_loop / backtrader / NautilusTrader / RQAlpha / vnpy）

测试规模：N = 1, 10。所有输出场景在下方表格中并排展示；表格给出各场景的 `run_once()` 耗时（秒）：多次重复计时的中位数。准备/预加载、数据加载与转换、预热、指标提取和进程启动均不计入计时（见上方“计时范围”）。`zero` = 无佣金/滑点，`cost` = 佣金 0.03% + 滑点 0.02%；空白单元格表示该引擎不参与该场景/规模。

### 耗时

![逐股回测 零成本耗时](results/figures_dividends/overview_speed_per_stock.png)

> 图：各输出场景的中位耗时（逐股回测，零成本；上图：全量刻度，下图：最快引擎 10 倍范围内的放大）。

![逐股回测 成本场景耗时](results/figures_dividends/overview_cost_speed_per_stock.png)

> 图：各输出场景的中位耗时（逐股回测，成本场景；上图：全量刻度，下图：最快引擎 10 倍范围内的放大）。

| 规模 N | 引擎 | 曲线 zero (s) | 曲线 cost (s) | 绩效 zero (s) | 绩效 cost (s) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | hikyuu（逐股 System.run） | 0.00097 | 0.00077 | 0.00043 | 0.00045 |
| 1 | vectorbt_loop（逐股循环） | 0.00382 | 0.00438 | 0.0210 | 0.0217 |
| 1 | backtrader | 0.0498 | 0.0499 | 0.0600 | 0.0605 |
| 1 | NautilusTrader（逐股 BacktestEngine） | 0.0227 | 0.0217 | 0.0622 | 0.0622 |
| 1 | RQAlpha（逐股 run_func） | 0.2112 | 0.2096 | 0.2077 | 0.2043 |
| 1 | vnpy（逐股 BacktestingEngine） | 0.00476 | 0.00501 | 0.00506 | 0.00473 |
| 10 | hikyuu（逐股 System.run） | 0.0102 | 0.0105 | 0.00468 | 0.00476 |
| 10 | vectorbt_loop（逐股循环） | 0.0319 | 0.0409 | 0.2035 | 0.2130 |
| 10 | backtrader | 0.8084 | 0.8007 | 0.9976 | 0.9995 |
| 10 | NautilusTrader（逐股 BacktestEngine） | 0.3598 | 0.3552 | 0.7699 | 0.7697 |
| 10 | RQAlpha（逐股 run_func） | 3.510 | 3.440 | 3.506 | 3.444 |
| 10 | vnpy（逐股 BacktestingEngine） | 0.0572 | 0.0569 | 0.0573 | 0.0560 |

### 吞吐量

吞吐量 = 测试股票池中所有股票处理的 bar 总数（各股票在窗口内自身 bar 数之和） / `run_once()` 耗时，单位为 10k bars/s；在固定规模下，它与耗时成反比。

![逐股回测 零成本吞吐量](results/figures_dividends/overview_throughput_per_stock.png)

> 图：各输出场景的吞吐量（逐股回测，零成本；上图：全量刻度，下图：最快引擎 10 倍范围内的放大）。

![逐股回测 成本场景吞吐量](results/figures_dividends/overview_cost_throughput_per_stock.png)

> 图：各输出场景的吞吐量（逐股回测，成本场景；上图：全量刻度，下图：最快引擎 10 倍范围内的放大）。

| 规模 N | 引擎 | 曲线 zero (10k bars/s) | 曲线 cost (10k bars/s) | 绩效 zero (10k bars/s) | 绩效 cost (10k bars/s) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | hikyuu（逐股 System.run） | 103.1 | 129.9 | 231.7 | 220.4 |
| 1 | vectorbt_loop（逐股循环） | 26.1 | 22.8 | 4.8 | 4.6 |
| 1 | backtrader | 2.0 | 2.0 | 1.7 | 1.7 |
| 1 | NautilusTrader（逐股 BacktestEngine） | 4.4 | 4.6 | 1.6 | 1.6 |
| 1 | RQAlpha（逐股 run_func） | 0.5 | 0.5 | 0.5 | 0.5 |
| 1 | vnpy（逐股 BacktestingEngine） | 21.0 | 19.9 | 19.7 | 21.1 |
| 10 | hikyuu（逐股 System.run） | 160.6 | 155.5 | 350.5 | 344.4 |
| 10 | vectorbt_loop（逐股循环） | 51.4 | 40.1 | 8.1 | 7.7 |
| 10 | backtrader | 2.0 | 2.0 | 1.6 | 1.6 |
| 10 | NautilusTrader（逐股 BacktestEngine） | 4.6 | 4.6 | 2.1 | 2.1 |
| 10 | RQAlpha（逐股 run_func） | 0.5 | 0.5 | 0.5 | 0.5 |
| 10 | vnpy（逐股 BacktestingEngine） | 28.7 | 28.8 | 28.6 | 29.3 |

### 一致性检查

跨引擎对比成交笔数与闭合买卖回合数；所有引擎应用相同的除权除息事件（hikyuu 原生处理，对比引擎通过 `--dividends` 模拟处理），期末权益的差异可能来自各引擎原生账户/分析器的记账方式或除权除息模拟时点不同。

- N=1：成交笔数一致，闭合买卖回合数一致；相同除权除息约定下的期末权益：应用除权除息（原生或模拟）：6 个引擎，最大差异 24.0094%（总体相对 hikyuu（逐股 System.run）：24.0094%）。
- N=10：成交笔数一致，闭合买卖回合数一致；相同除权除息约定下的期末权益：应用除权除息（原生或模拟）：6 个引擎，最大差异 12.2866%（总体相对 hikyuu（逐股 System.run）：12.2866%）。

### 内存占用（零成本）

在单独的子进程中测量：先完成预加载、数据准备/转换和预热，然后记录基线 RSS；随后在单次 `run_once()` 调用期间每 1 ms 采样一次进程 RSS 以取得峰值。预加载数据与各引擎准备好的输入在基线时已经常驻内存，因此报告的增量（peak - baseline）仅覆盖回测阶段，不含数据加载；由于各引擎内存表示不同，且测量子进程继承了预加载状态，**总 RSS 不能跨引擎直接比较**——主要比较回测增量（peak - baseline）。

![逐股回测 内存增量](results/figures_dividends/overview_memory_delta_per_stock.png)

> 图：各输出场景回测阶段相对基线的峰值 RSS 增量（逐股回测，MB；上图：全量刻度，下图：最低值 10 倍范围内的放大）。

| 规模 N | 引擎 | 曲线 峰值 RSS (MB) | 曲线 增量 (MB) | 绩效 峰值 RSS (MB) | 绩效 增量 (MB) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | hikyuu（逐股 System.run） | 342.3 | 0.03 | 341.9 | 0.03 |
| 1 | vectorbt_loop（逐股循环） | 608.0 | 0.03 | 644.9 | 12.97 |
| 1 | backtrader | 409.9 | 0.41 | 410.4 | 1.02 |
| 1 | NautilusTrader（逐股 BacktestEngine） | 379.9 | 0.27 | 385.1 | 1.44 |
| 1 | RQAlpha（逐股 run_func） | 440.7 | 0.27 | 428.8 | 0.34 |
| 1 | vnpy（逐股 BacktestingEngine） | 405.0 | 1.58 | 404.1 | 0.62 |
| 10 | hikyuu（逐股 System.run） | 347.1 | 2.73 | 344.6 | 0.66 |
| 10 | vectorbt_loop（逐股循环） | 632.8 | 0.06 | 653.8 | 16.58 |
| 10 | backtrader | 420.9 | 5.36 | 424.7 | 14.11 |
| 10 | NautilusTrader（逐股 BacktestEngine） | 396.4 | 6.19 | 402.4 | 8.83 |
| 10 | RQAlpha（逐股 run_func） | 449.9 | 21.95 | 455.0 | 22.31 |
| 10 | vnpy（逐股 BacktestingEngine） | 427.8 | 3.61 | 423.8 | 4.34 |

## 复现

```bash
python3 -m pip install backtrader vectorbt nautilus_trader rqalpha vnpy vnpy_ctastrategy   # 如尚未安装
python3 benchmark/ema_backtest/run_benchmark.py --per-stock-sizes 1,10 --batch-sizes 100,1000,3000,6000 --repeats 3 --output-scenarios curve,performance --dividends
# 使用 --output-scenarios curve,performance 和 --cost-scenarios zero,cost 控制场景
# 默认：hikyuu 始终应用除权除息；对比引擎使用原始 K 线；
# 加 --dividends 可让所有对比引擎模拟除权除息，并写入
# results/results_dividends.json、results/figures_dividends/、REPORT_per_stock_dividends.md /
# REPORT_batch_dividends.md，不会覆盖默认的结果/图表/报告；
# 默认情况下结果会累加到已有结果文件（使用 --reset-results 可丢弃旧结果）
# 默认运行写入 REPORT_per_stock.md / REPORT_batch.md；--dividends 写入
# REPORT_per_stock_dividends.md / REPORT_batch_dividends.md（逐股与批量始终分开）。
```

- 输出：`benchmark/ema_backtest/results/results_dividends.json`（完整数据），图表位于 `benchmark/ema_backtest/results/figures_dividends/`，报告为 `REPORT_per_stock_dividends.md`、`REPORT_batch_dividends.md`。
- 数据：直接通过 `hikyuu.interactive` 使用系统配置 `~/.hikyuu/hikyuu.ini`，并在测量前等待 `sm.wait_data_ready()` 预加载完成；该预加载/准备耗时不计入任何报告的耗时（见“计时范围”），脚本不再生成隔离配置或单独加载本地数据。
