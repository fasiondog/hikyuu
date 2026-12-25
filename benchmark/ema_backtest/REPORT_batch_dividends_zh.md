# Hikyuu / VectorBT 回测性能对比报告 —— 批量/并行回测（所有引擎均应用除权除息）

> 生成时间：2026-12-25 18:31:20 | 生成脚本：`benchmark/ema_backtest/run_benchmark.py`

本报告涵盖：Part 2：批量/并行回测（hikyuu_parallel / hikyuu_multi / vectorbt 面板），测试规模 N = 100, 1000, 3000, 6000。所有输出场景（收益资产曲线 / 回测 + 期末绩效）均在相同的并排对比表中展示；所有引擎均应用除权除息事件：hikyuu 原生处理，所有对比引擎通过 `--dividends` 模拟处理。

## 运行环境

| 项目 | 值 |
| --- | --- |
| 操作系统 | macOS-27.3-arm64-arm-64bit-Mach-O |
| CPU | Apple M4 (10 threads) |
| 内存 | 16.0 GB |
| Python | 3.13.12 |
| hikyuu | 3.0.3 |
| vectorbt | 1.2.2 |
| numpy / pandas | 2.5.5 / 3.0.5 |

## 数据集与统一约定

- 数据来源：系统配置 `/Users/fasiondog/.hikyuu/hikyuu.ini`，统一通过 `hikyuu.interactive` 加载（导入时会执行 `load_hikyuu()`），随后用 `sm.wait_data_ready()` 等待预加载完成（导入耗时 9.11s，预加载等待 8.80s；仅进程准备阶段）；所有引擎读取同一份预加载的 hikyuu 日线数据。
- 计时范围：每个引擎/场景都在各自 fork 的子进程中顺序测量（任意两个引擎的测量不会并发执行）。报告的耗时**仅覆盖计时的 `run_once()` 调用**，该调用执行回测并构造场景的原生输出（N = 100 取多次重复计时的中位数；N = 1000, 3000, 6000 为单次计时；在一次不计时的预热后执行；重复之间会调用 `gc.collect()`，在计时器之外）。**不计入数据加载时间**：hikyuu 导入/预加载（见上）、各引擎在 `prepare()` 中读取股票池/数据（`load_universe()` / `get_kdata()`）、输入转换与除权除息准备、预热、运行后指标提取（`extract_metrics()`）以及子进程启动，全部位于计时范围之外；各引擎的 `load_sec` 与 `convert_sec` 仅写入 `results.json` 供参考，绝不计入耗时或吞吐量。
- 引擎规模限制：无。
- 基准分组：Part 2：批量/并行回测（hikyuu_parallel / hikyuu_multi / vectorbt 面板），规模 N=100, 1000, 3000, 6000。
- 回测区间：`2015-01-05 ~ 2024-12-30`（约 10 年，2430 个日历 bar）。**覆盖要求已放宽**：不要求每只股票都覆盖完整窗口；每只股票使用其在窗口内的实际日线（窗口中途上市的股票历史较短，窗口中途退市的股票仅在其退市日之前有效）；每只股票的实际 bar 数为 3 ~ 2430。
- 股票池：股票类型限定为 A 股/创业板/科创板/北交所，按 `(market, code)` 排序并在各市场间轮询交错排列；测试规模为其嵌套前缀：N=100（176,045 根 bar）、N=1000（1,960,449 根 bar）、N=3000（6,008,900 根 bar）、N=6000（9,041,391 根 bar）。
- 股票池样例（N=100）：`BJ920000, SH600000, SZ000001, BJ920001, SH600004, SZ000002, BJ920002, SH600006, SZ000006, BJ920006`（完整数据见 `results/results_dividends.json` 与 `.runtime/universe_*.json`）。
- 策略与统一 T+1 约定：EMA(12) 上穿 EMA(26) 买入，下穿卖出；信号在第 T 日收盘生成，并在第 T+1 日开盘**成交**；**全仓交易**：每次买入使用所有可用现金，按向下取整到该市场的最小交易单位（主板/创业板/北交所 100 股，科创板（688/689）200 股），且单笔买入数量不超过 `stock.max_trade_number`（1,000,000 股，所有引擎统一应用），卖出则清仓全部持仓；启用成本时，买入数量按 `available cash / (1 + commission rate)` 预先扣除佣金后再向下取整；每只股票使用独立账户，初始资金 1,000,000。所有引擎使用相同的原始（未复权）hikyuu KData 日线；不向任何引擎传入单独的复权价格序列（各引擎特有的数据提取与 bar/数组/面板转换在 `prepare()` 中完成，位于计时范围之外）。所有引擎在相同的 T+1 规则下成交：hikyuu 引擎显式设置 `buy_delay=True` / `sell_delay=True`，`vectorbt` 将入场/出场信号通过 `shift(1)` 移到下一交易日；不允许在同一执行日买入并卖出（`vectorbt` 还会屏蔽同一执行 bar 的出场；hikyuu 引擎关闭涨跌停锁定延迟 `can_trade_when_high_eq_low=True`，且不添加额外的涨跌停延迟规则）。
- 除权除息与拆股约定：hikyuu 的 `TradeManager` 始终处理除权除息事件（送股/转增/现金分红），没有单独开关：对于日期在 `(entry date, today]` 内的事件，将 `roundEx(qty x bonus x 0.1, 2)` 现金计入账户，增加 `qty x gift / 10` 股（保留零股），按向上/向下取整缩放 `suogu`，并将资金/手续费/现金/权益四舍五入到 0.01。默认情况下，对比引擎运行在不含除权除息处理的原始 K 线上。`--dividends` 会在每个对比引擎中启用模拟，并写入单独输出（`results/results_dividends.json`、`results/figures_dividends/`、`REPORT_per_stock_dividends.md`、`REPORT_batch_dividends.md`），不会覆盖默认结果/报告：`vectorbt` 为每个持仓区间构造等价价格 `G x raw price + D`，并调整卖出 bar 的佣金率。启用模拟后，成交与闭合买卖回合一致；期末权益可能因原生记账/取整方式不同而存在差异。
- 批量输出约定：每个批量引擎在计时运行内使用各自的原生输出 API。`hikyuu_parallel` 使用 `parallel_run_sys_np`，直接返回结构化的 `numpy.ndarray`，包含每个账户的每日总资产曲线（字段 `datetime`、`total_assets`、`system_index`），不会构造逐条记录的 `FundsRecord` Python 对象；`vectorbt` 使用 `pf.value(group_by=False)` 返回数值矩阵。`hikyuu_multi` 使用 `inner_analysis_sys_list`（`analysis_sys_list_multi` 的原生核心），直接返回最终绩效统计，不生成资产曲线。因此 `hikyuu_parallel` 仅参与曲线场景，`hikyuu_multi` 仅参与绩效场景。
- vectorbt 面板使用**按位置对齐**：每一列是该股票自己的 bar 序列（左对齐，不做日历对齐），使信号生成与 T+1 执行时序匹配 hikyuu 的逐股序列语义（若按日历对齐，停牌日会留下 NaN，信号落在停牌日后的订单将无法成交，与 hikyuu 的逐股交易日语义不一致；实测会导致成交笔数差异）。
- 佣金与滑点约定（zero 与 cost 两个成本场景分别测试）：**zero（无成本）** 佣金 0、滑点 0；**cost（成本场景）** 双边佣金为成交额的 0.03%，双边滑点为 0.02%（买入成交价 = 计划开盘价 x (1 + 0.0002)，卖出成交价 = 计划开盘价 x (1 - 0.0002)）。所有引擎采用线性比例约定：hikyuu `TC_Fixed(commission=..., lowest_commission=0, stamptax=0, per_lot=0, others=0)` + `SP_FixedPercent(...)`；`vectorbt` 使用 `fees=...`，并在计时范围内显式计算包含滑点、0.01 取整与最高/最低价限制的执行价格矩阵（禁用原生 `slippage`）；无最低佣金，无单独的印花税/过户费。
- 指标选择与 EMA 约定：选用 EMA 而非 MA，是因为 MA 可以借助滑动窗口/前缀和等方式取巧计算，会干扰计算性能的公平比较；EMA 具有递归依赖，无法使用这类取巧方式。所有引擎采用相同的数学约定：以第一根收盘价作为种子，按 `alpha = 2 / (n + 1)` 递归计算（hikyuu `EMA`、`vectorbt` `pandas ewm(adjust=False)`），交叉为严格大于/小于（前一根 bar `fast < slow` 且当前 `fast > slow` 时买入，否则卖出）。
- A 股取整与交易单位：委托数量按 A 股 1 手 = 100 股取整；最小交易单位遵循实际市场规则：主板/创业板/北交所 100 股，科创板（688/689）200 股（hikyuu 通过 `Stock.min_trade_number` 自动校验并取整；`vectorbt` 通过同构的 `size_granularity` 面板设置每只股票的最小交易单位）；所有引擎将成交价取整到 0.01 元最小价位；启用成本时，先按滑点比例推导买卖价格（买入 x (1 + slippage)，卖出 x (1 - slippage)），再取整到 0.01 并限制在当日 `[low, high]` 范围内，与 hikyuu 的 `fixupSlippagePrice` 一致（`vectorbt` 通过显式执行价格矩阵实现并禁用原生滑点）。佣金按成交额比例收取，无最低佣金，无单独的印花税/过户费。
- 输出场景构造：每个引擎在计时运行内使用各自原生/推荐（最快）的 API 获取资产曲线或绩效数据，而不是使用手工维护的账本；且不强制指标定义与 hikyuu 一致：曲线场景使用 hikyuu_parallel `parallel_run_sys_np` 曲线数组、`vectorbt` `pf.value(group_by=False)`；绩效场景使用 hikyuu_multi `inner_analysis_sys_list`（`analysis_sys_list_multi` 的原生核心，返回最终绩效统计）、`vectorbt` `pf.stats()`。本基准衡量的是这些原生输出路径的运行时间与内存开销，而非性能指标的数值。

## Part 2：批量/并行回测（hikyuu_parallel / hikyuu_multi / vectorbt 面板）

测试规模：N = 100, 1000, 3000, 6000。所有输出场景在下方表格中并排展示；表格给出各场景的 `run_once()` 耗时（秒）：N = 100 取多次重复计时的中位数；N = 1000, 3000, 6000 为单次计时。准备/预加载、数据加载与转换、预热、指标提取和进程启动均不计入计时（见上方“计时范围”）。`zero` = 无佣金/滑点，`cost` = 佣金 0.03% + 滑点 0.02%；空白单元格表示该引擎不参与该场景/规模。

### 耗时

![批量/并行回测 零成本耗时](results/figures_dividends/overview_speed_batch.png)

> 图：各输出场景的中位耗时（批量/并行回测，零成本；上图：全量刻度，下图：最快引擎 10 倍范围内的放大）。

![批量/并行回测 成本场景耗时](results/figures_dividends/overview_cost_speed_batch.png)

> 图：各输出场景的中位耗时（批量/并行回测，成本场景；上图：全量刻度，下图：最快引擎 10 倍范围内的放大）。

| 规模 N | 引擎 | 曲线 zero (s) | 曲线 cost (s) | 绩效 zero (s) | 绩效 cost (s) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 100 | hikyuu_parallel（批量并行） | 0.0284 | 0.0286 |  |  |
| 100 | hikyuu_multi（inner_analysis_sys_list） |  |  | 0.0305 | 0.0293 |
| 100 | vectorbt（面板向量化） | 0.0356 | 0.0423 | 0.0593 | 0.0660 |
| 1000 | hikyuu_parallel（批量并行） | 0.3131 | 0.3131 |  |  |
| 1000 | hikyuu_multi（inner_analysis_sys_list） |  |  | 0.3000 | 0.2986 |
| 1000 | vectorbt（面板向量化） | 0.3747 | 0.4181 | 1.228 | 1.280 |
| 3000 | hikyuu_parallel（批量并行） | 0.9483 | 0.9484 |  |  |
| 3000 | hikyuu_multi（inner_analysis_sys_list） |  |  | 0.8973 | 0.8918 |
| 3000 | vectorbt（面板向量化） | 1.152 | 1.353 | 2.239 | 2.329 |
| 6000 | hikyuu_parallel（批量并行） | 1.401 | 1.404 |  |  |
| 6000 | hikyuu_multi（inner_analysis_sys_list） |  |  | 1.318 | 1.306 |
| 6000 | vectorbt（面板向量化） | 2.024 | 2.234 | 3.167 | 3.371 |

### 吞吐量

吞吐量 = 测试股票池中所有股票处理的 bar 总数（各股票在窗口内自身 bar 数之和） / `run_once()` 耗时，单位为 10k bars/s；在固定规模下，它与耗时成反比。

![批量/并行回测 零成本吞吐量](results/figures_dividends/overview_throughput_batch.png)

> 图：各输出场景的吞吐量（批量/并行回测，零成本；上图：全量刻度，下图：最快引擎 10 倍范围内的放大）。

![批量/并行回测 成本场景吞吐量](results/figures_dividends/overview_cost_throughput_batch.png)

> 图：各输出场景的吞吐量（批量/并行回测，成本场景；上图：全量刻度，下图：最快引擎 10 倍范围内的放大）。

| 规模 N | 引擎 | 曲线 zero (10k bars/s) | 曲线 cost (10k bars/s) | 绩效 zero (10k bars/s) | 绩效 cost (10k bars/s) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 100 | hikyuu_parallel（批量并行） | 619.8 | 614.5 |  |  |
| 100 | hikyuu_multi（inner_analysis_sys_list） |  |  | 577.3 | 600.4 |
| 100 | vectorbt（面板向量化） | 493.9 | 416.5 | 296.7 | 266.8 |
| 1000 | hikyuu_parallel（批量并行） | 626.2 | 626.1 |  |  |
| 1000 | hikyuu_multi（inner_analysis_sys_list） |  |  | 653.5 | 656.5 |
| 1000 | vectorbt（面板向量化） | 523.2 | 468.8 | 159.6 | 153.1 |
| 3000 | hikyuu_parallel（批量并行） | 633.7 | 633.6 |  |  |
| 3000 | hikyuu_multi（inner_analysis_sys_list） |  |  | 669.7 | 673.8 |
| 3000 | vectorbt（面板向量化） | 521.5 | 444.0 | 268.4 | 258.0 |
| 6000 | hikyuu_parallel（批量并行） | 645.3 | 644.2 |  |  |
| 6000 | hikyuu_multi（inner_analysis_sys_list） |  |  | 686.0 | 692.3 |
| 6000 | vectorbt（面板向量化） | 446.6 | 404.7 | 285.5 | 268.2 |

### 一致性检查

跨引擎对比成交笔数与闭合买卖回合数；所有引擎应用相同的除权除息事件（hikyuu 原生处理，对比引擎通过 `--dividends` 模拟处理），期末权益的差异可能来自各引擎原生账户/分析器的记账方式或除权除息模拟时点不同。

- N=100：成交笔数一致，闭合买卖回合数一致；相同除权除息约定下的期末权益：应用除权除息（原生或模拟）：3 个引擎，最大差异 0.0000%（总体相对 hikyuu_parallel（批量并行）：0.0000%）。
- N=1000：成交笔数一致，闭合买卖回合数一致；相同除权除息约定下的期末权益：应用除权除息（原生或模拟）：3 个引擎，最大差异 0.0000%（总体相对 hikyuu_parallel（批量并行）：0.0000%）。
- N=3000：成交笔数一致，闭合买卖回合数一致；相同除权除息约定下的期末权益：应用除权除息（原生或模拟）：3 个引擎，最大差异 0.0000%（总体相对 hikyuu_parallel（批量并行）：0.0000%）。
- N=6000：成交笔数一致，闭合买卖回合数一致；相同除权除息约定下的期末权益：应用除权除息（原生或模拟）：3 个引擎，最大差异 0.0000%（总体相对 hikyuu_parallel（批量并行）：0.0000%）。

### 内存占用（零成本）

在单独的子进程中测量：先完成预加载、数据准备/转换和预热，然后记录基线 RSS；随后在单次 `run_once()` 调用期间每 1 ms 采样一次进程 RSS 以取得峰值。预加载数据与各引擎准备好的输入在基线时已经常驻内存，因此报告的增量（peak - baseline）仅覆盖回测阶段，不含数据加载；由于各引擎内存表示不同，且测量子进程继承了预加载状态，**总 RSS 不能跨引擎直接比较**——主要比较回测增量（peak - baseline）。

![批量/并行回测 内存增量](results/figures_dividends/overview_memory_delta_batch.png)

> 图：各输出场景回测阶段相对基线的峰值 RSS 增量（批量/并行回测，MB；上图：全量刻度，下图：最低值 10 倍范围内的放大）。

| 规模 N | 引擎 | 曲线 峰值 RSS (MB) | 曲线 增量 (MB) | 绩效 峰值 RSS (MB) | 绩效 增量 (MB) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 100 | hikyuu_parallel（批量并行） | 304.0 | 25.84 |  |  |
| 100 | hikyuu_multi（inner_analysis_sys_list） |  |  | 338.2 | 10.30 |
| 100 | vectorbt（面板向量化） | 655.9 | 16.75 | 694.5 | 34.48 |
| 1000 | hikyuu_parallel（批量并行） | 643.0 | 149.28 |  |  |
| 1000 | hikyuu_multi（inner_analysis_sys_list） |  |  | 495.2 | 64.92 |
| 1000 | vectorbt（面板向量化） | 1333.1 | 9.45 | 1374.0 | 30.36 |
| 3000 | hikyuu_parallel（批量并行） | 1294.3 | 445.59 |  |  |
| 3000 | hikyuu_multi（inner_analysis_sys_list） |  |  | 832.9 | 171.09 |
| 3000 | vectorbt（面板向量化） | 2983.0 | 45.27 | 3010.6 | 87.25 |
| 6000 | hikyuu_parallel（批量并行） | 1787.4 | 669.75 |  |  |
| 6000 | hikyuu_multi（inner_analysis_sys_list） |  |  | 1099.6 | 246.66 |
| 6000 | vectorbt（面板向量化） | 4381.0 | 201.73 | 4412.3 | 374.36 |

## 复现

```bash
python3 -m pip install vectorbt   # 如尚未安装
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
