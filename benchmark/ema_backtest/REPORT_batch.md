# Hikyuu / VectorBT / Backtrader 回测性能对比报告 — 批量/并行回测

> 生成时间：2026-12-23 04:26:40　|　自动生成脚本：`benchmark/ema_backtest/run_benchmark.py`

本报告对应：二、批量/并行回测（hikyuu_parallel / hikyuu_multi / vectorbt 面板），测试规模 N = 1000, 3000, 6000。全部输出场景（返回资产曲线 / 不返回资产曲线 / 回测+期末绩效统计）合并为一张横向对比表；分红送转统一采用 hikyuu 默认处理口径。

## 测试环境

| 项目 | 值 |
| --- | --- |
| 操作系统 | macOS-27.3-arm64-arm-64bit-Mach-O |
| CPU | Apple M4（10 线程） |
| 内存 | 16.0 GB |
| Python | 3.13.12 |
| hikyuu | 3.0.3 |
| vectorbt | 1.2.2 |
| backtrader | 1.9.78.123 |
| numpy / pandas | 2.5.5 / 3.0.5 |

## 数据集与统一口径

- 数据源：系统配置 `/Users/fasiondog/.hikyuu/hikyuu.ini`，统一通过 `hikyuu.interactive` （`load_hikyuu()`）加载，并调用 `sm.wait_data_ready()` 等待预加载完成（导入 8.73s，预加载等待 8.94s）；各引擎统一使用同一份系统预加载的日线数据。
- 引擎规模限制：无。
- 测试分组：二、批量/并行回测（hikyuu_parallel / hikyuu_multi / vectorbt 面板），规模 N=1000, 3000, 6000。
- 回测区间：`2015-01-05 ~ 2024-12-30`（约 10 年，日历 2430 根）。**覆盖口径放宽**：不要求所有股票完整覆盖窗口，每只股票使用其自身在窗口内的实际日线（窗口内上市的股票历史较短，窗口内退市的股票仅在其退市日前有效）；实际每只股票日线数 998 ~ 998 根。
- 股票池：股票类型限定为 A 股/创业板/科创板/北交所，按 `(market, code)` 排序后在各市场间轮询交错排列；测试规模为其嵌套前缀：N=1000（1,960,449 根）、N=3000（6,008,900 根）、N=6000（9,041,391 根）。
- 股票池样例（N=1000）：`BJ920000, SH600000, SZ000001, BJ920001, SH600004, SZ000002, BJ920002, SH600006, SZ000006, BJ920006`（完整数据见 `results/results.json` 与 `.runtime/universe_*.json`）。
- 策略与统一 T+1 口径：EMA(12) 上穿 EMA(26) 买入，下穿卖出；T 日收盘产生信号，**T+1 交易日开盘价成交**；**全仓（all-in）交易**：每次买入使用账户全部可用现金，按板块最小交易单位（主板/创业板/北交所 100 股、科创板（688/689）200 股）向下取整，且单笔买入数量不超过 `stock.maxTradeNumber`（100 万股，各引擎统一应用），卖出全部持仓；含成本时买入数量按 `可用现金 ÷ (1 + 手续费率)` 预扣手续费后取整；每只股票独立账户，初始资金 1,000,000 元。所有引擎统一按 T+1 规则执行：hikyuu 显式设置 `buy_delay=True` / `sell_delay=True`，backtrader 使用下一交易日开盘成交的市价单，vectorbt 将入场/出场信号 `shift(1)` 到下一交易日；同一执行日不允许买入当日卖出（vectorbt 额外屏蔽同执行 bar 退出；hikyuu 系引擎关闭一字板延迟 `can_trade_when_high_eq_low=True`，不再叠加额外涨跌停延迟规则）。
- 分红送转口径：hikyuu `TradeManager` 默认处理除权除息事件（送股/转增/派息），无单独开关；各引擎统一按该口径复现（backtrader 在 `next_open()` 撮合前应用已发生事件，vectorbt 按持仓段构造等效价 `G × 原始价 + D` 并折算卖出 bar 手续费率），使持仓、现金与期末权益口径一致。
- vectorbt 面板采用**位置对齐**：每列为个股自身的 bar 序列（左对齐，不做日历对齐），使信号产生与 T+1 执行的时序和 hikyuu 个股序列语义完全一致（若按日历对齐，停牌日为 NaN，信号后一天恰逢停牌时订单将不成交，与 hikyuu/backtrader 按个股交易日序列执行的语义不一致，已实测会造成成交数差异）。
- 手续费与滑点口径（zero / cost 两个成本情景在所有场景下分别测试）：**zero（无成本）** 手续费 0、滑点 0；**cost（含成本）** 手续费双边按成交额 0.03%，滑点双边按比例 0.02%（买入成交价 = 计划开盘价 × (1 + 0.0002)，卖出成交价 = 计划开盘价 × (1 - 0.0002)）。各引擎统一使用线性比例口径：hikyuu 系 `TC_Fixed(commission=…, lowest_commission=0, stamptax=0, per_lot=0, others=0)` + `SP_FixedPercent(…)`；backtrader `setcommission(commission=…)` + `set_slippage_perc(…, slip_open=True, slip_limit=True, slip_match=True, slip_out=True)`（Broker 执行层再按 0.01 取整/限幅）；vectorbt 使用 `fees=…`，并在计时内显式计算含滑点、0.01 取整与高低价限幅的执行价矩阵（关闭其原生 `slippage`）；不设最低佣金，不另计印花税/过户费。
- 统一使用 EMA（递归指数移动平均，无法像 MA 那样用前缀和/滚动窗口取巧），各引擎采用同一数学口径：以首根收盘价播种、`alpha = 2 / (n + 1)` 递归递推（hikyuu `EMA` / backtrader 自定义 `bt.Indicator` / vectorbt 侧 `pandas ewm(adjust=False)`），交叉判定统一为严格上穿/下穿（前一根 `fast < slow` 且当前 `fast > slow` 买入，反之卖出）。
- A 股取整与交易单位：下单数量按 A 股 1 手 = 100 股取整；最小交易单位按板块真实规则，主板/创业板/北交所 100 股、科创板（688/689）200 股（hikyuu 由 `Stock.min_trade_number` 自动校验并取整，backtrader 以同一数值计算全仓股数，vectorbt 通过同形 `size_granularity` 面板设置每股最小交易单位）；所有引擎统一将成交价四舍五入到 0.01 元最小价位；含成本时先按滑点比例得到买卖价（买入 ×(1+滑点)、卖出 ×(1-滑点)），再取整到 0.01 元，并将价格限制在当日 `[low, high]` 区间内，与 hikyuu `fixupSlippagePrice` 一致（backtrader 在 Broker 执行层取整/限幅，vectorbt 通过显式执行价矩阵实现，关闭其原生 slippage）。手续费按成交额比例计算，不设最低佣金、不另计印花税/过户费。

## 二、批量/并行回测（hikyuu_parallel / hikyuu_multi / vectorbt 面板）

测试规模：N = 1000、3000、6000。全部输出场景合并为一张表横向对比；表中为各场景回测的中位耗时（s），`zero` 为无手续费/滑点，`cost` 为含手续费 0.03% + 滑点 0.02%；空白表示该引擎不参与对应场景/规模。

### 耗时对比

![批量/并行回测 zero 回测耗时对比](results/figures/overview_speed_batch.png)

> 图：批量/并行回测各输出场景中位耗时对比（zero 情景，对数轴）。

![批量/并行回测 cost 回测耗时对比](results/figures/overview_cost_speed_batch.png)

> 图：批量/并行回测各输出场景中位耗时对比（cost 情景，对数轴）。

| 规模 N | 引擎 | 返回资产曲线 zero (s) | 返回资产曲线 cost (s) | 不返回资产曲线 zero (s) | 不返回资产曲线 cost (s) | 回测 + 期末绩效统计 zero (s) | 回测 + 期末绩效统计 cost (s) |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1000 | hikyuu_parallel（批量并行） | 1.201 | 1.235 | 0.2940 | 0.2945 |  |  |
| 1000 | hikyuu_multi（analysis_sys_list_multi） |  |  |  |  | 0.2977 | 0.2996 |
| 1000 | vectorbt（整面板向量化） | 0.3341 | 0.4606 | 0.2850 | 0.3254 | 0.4082 | 0.4528 |
| 3000 | hikyuu_parallel（批量并行） | 6.742 | 6.754 | 0.9110 | 0.9111 |  |  |
| 3000 | hikyuu_multi（analysis_sys_list_multi） |  |  |  |  | 0.8841 | 0.8760 |
| 3000 | vectorbt（整面板向量化） | 1.117 | 1.261 | 0.9318 | 1.055 | 2.142 | 2.227 |
| 6000 | hikyuu_parallel（批量并行） | 10.601 | 10.589 | 1.375 | 1.373 |  |  |
| 6000 | hikyuu_multi（analysis_sys_list_multi） |  |  |  |  | 1.301 | 1.294 |
| 6000 | vectorbt（整面板向量化） | 2.221 | 2.400 | 1.763 | 1.941 | 3.313 | 3.627 |

### 一致性校验

- N=1000：成交笔数完全一致，已平仓回合完全一致，期末权益最大相对差异（相对 hikyuu_parallel（批量并行）） 0.0002%。
- N=3000：成交笔数完全一致，已平仓回合完全一致，期末权益最大相对差异（相对 hikyuu_parallel（批量并行）） 0.0002%。
- N=6000：成交笔数完全一致，已平仓回合完全一致，期末权益最大相对差异（相对 hikyuu_parallel（批量并行）） 0.0001%。

### 内存占用（zero 情景）

在独立子进程中测量：数据准备/转换完成并预热后记录基线 RSS，回测执行期间以 1 ms 间隔采样当前进程 RSS 得到峰值；各引擎内存表示不同且测量子进程继承预加载状态，**总 RSS 不可直接横向比较**，主要参考回测增量（峰值 − 基线）。

![批量/并行回测内存增量对比](results/figures/overview_memory_delta_batch.png)

> 图：批量/并行回测各输出场景回测阶段峰值相对基线的内存增量（MB，对数轴）。

| 规模 N | 引擎 | 返回资产曲线 峰值 RSS (MB) | 返回资产曲线 增量 (MB) | 不返回资产曲线 峰值 RSS (MB) | 不返回资产曲线 增量 (MB) | 回测 + 期末绩效统计 峰值 RSS (MB) | 回测 + 期末绩效统计 增量 (MB) |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1000 | hikyuu_parallel（批量并行） | 1023.3 | 569.98 | 525.4 | 72.00 |  |  |
| 1000 | hikyuu_multi（analysis_sys_list_multi） |  |  |  |  | 458.5 | 66.34 |
| 1000 | vectorbt（整面板向量化） | 1346.6 | 3.64 | 1352.6 | 8.00 | 1374.1 | 34.86 |
| 3000 | hikyuu_parallel（批量并行） | 2376.7 | 1568.39 | 1003.1 | 194.56 |  |  |
| 3000 | hikyuu_multi（analysis_sys_list_multi） |  |  |  |  | 799.2 | 167.12 |
| 3000 | vectorbt（整面板向量化） | 2775.2 | 60.97 | 2796.5 | 97.66 | 2901.9 | 50.61 |
| 6000 | hikyuu_parallel（批量并行） | 3124.5 | 2045.08 | 1367.5 | 288.09 |  |  |
| 6000 | hikyuu_multi（analysis_sys_list_multi） |  |  |  |  | 1050.2 | 235.78 |
| 6000 | vectorbt（整面板向量化） | 3601.6 | 812.36 | 3596.1 | 1158.77 | 3652.4 | 924.19 |

## 复现方式

```bash
python3 -m pip install backtrader vectorbt   # 若尚未安装
python3 benchmark/ema_backtest/run_benchmark.py --per-stock-sizes 1,10 --batch-sizes 1000,3000,6000 --repeats 3 --output-scenarios curve,no_curve,performance
# 可用 --output-scenarios curve,no_curve,performance 与 --cost-scenarios zero,cost 控制场景
# 默认按规模累积合并已有 results.json（可用 --reset-results 丢弃旧结果）
# 逐股与批量/并行分别生成报告：REPORT_per_stock.md / REPORT_batch.md
```

- 输出：`benchmark/ema_backtest/results/results.json`（完整数据）与报告 `REPORT_per_stock.md`、`REPORT_batch.md`。
- 数据：直接使用系统配置 `~/.hikyuu/hikyuu.ini` 下的 `hikyuu.interactive`，并等待 `sm.wait_data_ready()` 预加载完成后开始测量；脚本不再生成隔离配置或单独加载本地数据。
