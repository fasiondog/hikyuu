# 因子分析报表

`hikyuu.draw.report` 是一个纯 Python 的因子分析可视化报表层，参考 [AlphaPurify](https://github.com/eliasswu/AlphaPurify) 的报表呈现思路，把 Hikyuu 现有因子/选股/归因/绩效能力产出的结果编排成静态图表，在 notebook 中内联展示。

设计原则：**全部复用现有能力，不重复造轮子**。因子存储、标准化/中性化、多因子合成、IC/ICIR、截面评分、分层分组、归因回归、绩效统计均由既有 C++ 核心承接，报表层只做「结果 → 图表」的轻量整形，绘图复用 `hikyuu.draw` 模块原语（`Indicator.plot`、`create_figure` 等），零新增绘图依赖；不改动任何 C++ 核心与既有 Python 接口。

```python
from hikyuu.draw.report import FactorICReport, LayerReturnReport, AttributionReport, save_png
```

以下示例假定已 `from hikyuu import *` 并准备好 `stocks`、`query`、`ref_stk` 等上下文变量；完整可运行示例见 `hikyuu/examples/notebook/zh/011-FactorReport.ipynb`。

## FactorICReport：IC/ICIR 报表

输入 `MultiFactorBase`（自动调用 `get_ic()` / `get_icir()`，需已 `set_param("save_all_factors", True)`），或任意 IC 序列（此时无 ICIR 面板）。产出 AlphaPurify 风格的单列 IC Sheet，共 7 个面板：IC 时序 + 滚动均值 + Mean 线、累计 IC、ICIR、IC 自相关、IC Q-Q 图、月度 IC 热力图、IC 统计热力图（mean/std/skew/kurt/t/p）。

```python
mf = MF_EqualWeight([MA(CLOSE(), n=5), MA(CLOSE(), n=10)], stocks, query, ref_stk)
mf.set_param("ic_n", 5)
mf.set_param("save_all_factors", True)   # get_ic() 需要保存各截面因子值

rep = FactorICReport(mf, ic_n=0, ir_n=10, name="MA 因子")
figs = rep.show(rolling_n=20, acf_lags=20)   # 返回 Figure 列表，notebook 内联展示
```

## LayerReturnReport：分层组合收益报表

输入各分层组合的回测结果（`SCFilter_Group` + `SE_MultiFactor2` + `PF_Simple` 组装），产出分层收益 Sheet：各分层累计净值、多空价差累计收益、（可选）换手率、月度多空收益热力图、分层绩效统计热力图（年化收益/波动、Sharpe、Sortino、Calmar、最大回撤、胜率）。

```python
# 每个分组一个组合：第一层（group_index=0）为最高分多头层，最后一层为最低分空头层
layers = {}
for i in range(n_group):
    tm = crtTM(Datetime(201801020000), 1000000)
    se = SE_MultiFactor2(mf, filter=SCFilter_Group(n_group, i))
    proto = SYS_Simple(sg=SG_Cycle(), mm=MM_Nothing())
    for stk in stocks:
        se.add_stock(stk, proto)
    PF_Simple(tm=tm, af=AF_EqualWeight(), se=se).run(query)
    layers[f"G{i + 1}"] = tm

rep = LayerReturnReport(layers, dates=query, name="MA 因子")   # turnover=... 可追加换手率面板
figs = rep.show()
```

`layers` 的值支持两类：

- **TradeManager**：经 `get_funds_list(dates)` 提取资金流调整后的净值曲线（`net_assets / total_base`，与 `tm_performance` 同口径）；`dates` 接受 `Query`（经 sh000001 日线解析）、hikyuu `DatetimeList`、python `datetime`/`date`、pandas `DatetimeIndex` 等序列
- **序列**（Indicator/list/dict 等任意 `to_series` 支持的形式）：默认视为净值（`is_nav=True`，归一到首值），`is_nav=False` 时视为逐期收益；自身不带日期时也会应用 `dates`

其余可选参数：`top` / `bottom`（多空层，层名或索引，默认首层与末层）、`names`（list/tuple 输入时的层名映射）、`turnover`（追加换手率面板）、`ann_days`（年化天数，默认 244）、`updown_scheme`（涨跌配色方案，默认 `"intl"` 国际惯例涨绿跌红，`"cn"` 为 A 股红涨绿跌）、`name`（sheet 标题）。`prepare()` 的结果可被 `show()` / `render()` 多次复用。

## AttributionReport：归因报表（因子 / 部件）

输入既有归因体系 `compute_attribution` / `run_attribution` 的结果（或同字段名的 dict），产出归因 Sheet。`mode` 支持 `"auto"`（默认）、`"factor"`、`"part"`：

- **因子视图**（`mode="factor"`）：因子收益贡献分解（各因子 static/timing 堆叠横条 + Specific/Execution/Residual）、加权暴露相关性矩阵热力图、（可选）纯 alpha 累计曲线、恒等式摘要文本。
- **部件视图**（`mode="part"`）：执行段按系统部件汇总的贡献横条（SG/MM/ST/TP/PG/SP 等，虚线标执行段合计）、损耗六档（`rule_given` 为不可优化下限）、部件稳定性排序与诊断摘要。闸门未通过时摘要标注「diagnostic only」，只作诊断、不作为结论。
- **`mode="auto"`**：无 `factor_rows` 但有 `exec_rows` 或 `loss_tiers` 时自动选部件视图，否则选因子视图。

```python
from hikyuu.analysis.attribution import AttributionOptions, compute_attribution, run_attribution

# 因子段（提供 factor_input_dir）
options = AttributionOptions(run_dir, market_data_dir, factor_input_dir=factor_input_dir)
result = compute_attribution(options)
rep = AttributionReport(result, name="demo",
                        alpha={"portfolio": tm_nav, "benchmark": benchmark_nav})  # alpha 可选
figs = rep.show()

# 部件段（只出执行段）
exec_result = run_attribution(run_dir)
figs = AttributionReport(exec_result, mode="part", updown_scheme="cn").show()
```

`alpha` 仅用于因子视图，支持 `{"portfolio": ..., "benchmark": ...}`（NAV 序列，默认 `alpha_is_nav=True`；逐期收益传 `alpha_is_nav=False`）或逐期超额收益序列；摘要面板同时显示结果对象的 `period_start`/`period_end` 窗口，`rows_consistent` 为 False 时给出不可信告警。

归因结果对象为鸭子类型读取，报表包不 import 插件包；插件未安装时可用同字段名的普通 dict 传入。完整可运行示例见 `hikyuu/examples/notebook/zh/012-AttributionPart.ipynb`、`013-AttributionFactor.ipynb` 与 `014-AttributionCombined.ipynb`（同一结果的两段视图）。

## 配色方案

收益类面板（涨跌着色、收益热力图色板）默认沿用 AlphaPurify 的国际惯例（涨=绿、跌=红）。配色方案是报表实例级参数，构造时通过 `updown_scheme` 切换为 A 股「红涨绿跌」惯例：

```python
figs = LayerReturnReport(layers, dates=query, updown_scheme="cn").show()
rep = AttributionReport(result, updown_scheme="cn")
```

`updown_scheme` 只影响该报表实例：`"intl"`（默认，涨绿跌红，热力图色板 RdYlGn）或 `"cn"`（红涨绿跌，热力图色板 RdYlGn_r），未知取值在构造时报 ValueError。分层收益报表的月度多空收益热力图与分层绩效统计热力图都使用该方案的色板；IC 面板与归因相关性矩阵不是涨跌指标，保持固定 RdYlGn 色板。

## 导出 PNG

`show()` 返回 `Figure` 列表（当前每张 sheet 为 1 个 Figure，可取 `fig = rep.show()[0]`）；`save_png` 同时接受单个 `Figure` 或列表：

```python
figs = rep.show()
save_png(figs, "./output", prefix="ic_", dpi=120)   # 返回保存的文件路径列表
```

## 注意事项

- 报表依赖 matplotlib 绘图引擎，其他引擎下提示并跳过渲染
- 输入为空或缺数据时，对应面板显示占位提示而不是抛错
- 在脚本或循环中连续渲染时，可用 `matplotlib.pyplot.close(fig)` / `plt.close("all")` 释放 Figure
- 图内文字（面板标题、图例、占位提示等）固定为英文（沿用 AlphaPurify 风格）；控制台提示随语言本地化
- 所有输入经归一化工具（子模块 `hikyuu.draw.report.normalize` 中的 `to_series` 等）转为纯 Python 结构
- 矩阵热力图/Q-Q/自相关等无 draw 原语的部分，直接在各 axes 上绘制
