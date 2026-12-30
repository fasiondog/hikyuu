# 因子分析报表

`hikyuu.draw.report` 是一个纯 Python 的因子分析可视化报表层，参考 [AlphaPurify](https://github.com/eliasswu/AlphaPurify) 的报表呈现思路，把 Hikyuu 现有因子/选股/归因/绩效能力产出的结果编排成静态图表，在 notebook 中内联展示。

设计原则：**全部复用现有能力，不重复造轮子**。因子存储、标准化/中性化、多因子合成、IC/ICIR、截面评分、分层分组、归因回归、绩效统计均由既有 C++ 核心承接，报表层只做「结果 → 图表」的轻量整形，绘图复用 `hikyuu.draw` 模块原语（`Indicator.plot`、`create_figure` 等），零新增绘图依赖；不改动任何 C++ 核心与既有 Python 接口。

```python
from hikyuu.draw.report import (FactorICReport, LayerReturnReport, AttributionReport,
                                FactorAnalysisReport, save_png)
```

以下示例假定已 `from hikyuu import *` 并准备好 `stocks`、`query`、`ref_stk` 等上下文变量；完整可运行示例见 `hikyuu/examples/notebook/zh/011-FactorReport.ipynb`。

## FactorICReport：IC/ICIR 报表

输入 `MultiFactorBase`（自动调用 `get_ic()` / `get_icir()`，需已 `set_param("save_all_factors", True)`）、`Factor`（因子分析主体），或任意 IC 序列（此时无 ICIR 面板）。传入 `Factor`，或同时提供 `stocks` + `query`（可选 `ref_stk` 作日期对齐的参考证券）的 `Indicator` 作为因子输入时：`Indicator` 先直接封装为 `Factor`（`Factor(name, indicator, ktype=query.ktype)`），再连同 `Factor` 一起封装为单因子 `MF_EqualWeight`（`save_all_factors=True`）后计算 IC/ICIR，结果与等价 `MF_EqualWeight([因子公式], stocks, query, ref_stk, ic_n, ...)` 一致，此时 `ic_n=0` 的默认前瞻窗口为 1。未提供 `stocks`/`query` 的 `Indicator` 仍按普通 IC 序列处理。产出 AlphaPurify 风格的单列 IC Sheet，共 7 个面板：IC 时序 + 滚动均值 + Mean 线、累计 IC、ICIR、IC 自相关、IC Q-Q 图、月度 IC 热力图、IC 统计热力图（mean/std/skew/kurt/t/p）。当 IC 使用重叠的前瞻收益窗口（`ic_n > 1`）时，`ic_stats` 会先将朴素 t 统计量除以 `sqrt(ic_n)` 再计算 p 值，避免把重叠样本当作独立样本而高估显著性；`FactorICReport` 自动使用因子配置的 `ic_n`（或显式传入的 `ic_n`）。

```python
mf = MF_EqualWeight([MA(CLOSE(), n=5), MA(CLOSE(), n=10)], stocks, query, ref_stk)
mf.set_param("ic_n", 5)
mf.set_param("save_all_factors", True)   # get_ic() 需要保存各截面因子值

rep = FactorICReport(mf, ic_n=0, ir_n=10, name="MA 因子")
figs = rep.show(rolling_n=20, acf_lags=20)   # 返回 Figure 列表，notebook 内联展示

# 直接传入 Factor（或 Indicator，均需 stocks + query 提供计算上下文）
factor = Factor("ROC5", ROC(CLOSE(), n=5), "DAY")
rep = FactorICReport(factor, ic_n=5, stocks=stocks, query=query, ref_stk=ref_stk)
```

## LayerReturnReport：分层组合收益报表

输入各分层组合的回测结果（`SCFilter_IgnoreNan` + `SCFilter_Group` + `SE_MultiFactor2` + `PF_Simple` 组装），产出分层收益 Sheet：各分层累计净值、多空价差累计收益、（可选）换手率、月度多空收益热力图、分层绩效统计热力图（年化收益/波动、Sharpe、Sortino、Calmar、最大回撤、胜率）。

```python
# 每个分组一个组合：第一层（group_index=0）为最高分多头层，最后一层为最低分空头层
layers = {}
for i in range(n_group):
    tm = crtTM(Datetime(201801020000), 1000000)
    # 显式 filter 会替换 SE_MultiFactor2 默认的 SCFilter_IgnoreNan，需用 | 自行串联以剔除 NaN 评分
    se = SE_MultiFactor2(mf, filter=SCFilter_IgnoreNan() | SCFilter_Group(n_group, i))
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

其余可选参数：`top` / `bottom`（多空层，层名或索引，默认首层与末层）、`names`（list/tuple 输入时的层名映射）、`turnover`（追加换手率面板）、`ann_days`（年化周期数，默认 244，适用于日线；周线/月线等应传入对应周期数，`FactorAnalysisReport` 会按 `query.ktype` 自动推导）、`updown_scheme`（涨跌配色方案，默认 `"intl"` 国际惯例涨绿跌红，`"cn"` 为 A 股红涨绿跌）、`short_layers`（真实空头账本层名列表：价差计算中仅 `bottom` 层按是否空头决定加减——`bottom` 为空头账本时按自身收益**相加**、为多头层时按收益**相减**；`top` 层始终按自身收益**相加**）、`name`（sheet 标题）。`prepare()` 的结果可被 `show()` / `render()` 多次复用。

## FactorAnalysisReport：一键式单因子综合分析

输入一个单因子（`Factor`，或同时提供 `stocks` + `query` 的 `Indicator`（内部直接封装为 `Factor`）；也兼容 `MultiFactorBase` 或任意 IC 序列），一键完成 IC/ICIR 诊断、（可选的）分层组合回测，并给出结论与使用建议。产出三张 sheet：

- **IC Sheet**：复用 `FactorICReport` 的 IC/ICIR 七面板诊断图
- **分层收益 Sheet**（提供 `stocks` + `query` 时）：内部自动按因子评分构建 `SCFilter_IgnoreNan` + `SCFilter_Group` + `SE_MultiFactor2` + `PF_Simple` 分组组合并回测，复用 `LayerReturnReport`
- **结论 Sheet**：综合 IC 显著性（p）、ICIR 强度、分层收益单调性（秩相关）与多空收益四项证据，给出四档结论（strong / effective / weak / neutral）、方向（正向 / 反向 / 无）与使用建议

```python
mf = MF_EqualWeight([MA(CLOSE(), n=5)], stocks, query, ref_stk)
mf.set_param("save_all_factors", True)

rep = FactorAnalysisReport(mf, stocks=stocks, query=query, n_groups=5, name="MA 因子")
figs = rep.show()   # 返回 [IC Sheet, 分层收益 Sheet, 结论 Sheet]，并打印本地化结论文本
print(rep.conclusion_text())   # 结论文本可单独获取

# 以 Factor 为输入主体（Indicator 直接传入亦可，内部封装为 Factor；需 stocks + query）
factor = Factor("ROC5", ROC(CLOSE(), n=5), "DAY")
rep = FactorAnalysisReport(factor, stocks=stocks, query=query, ref_stk=ref_stk,
                           n_groups=5)
```

`Factor` / `Indicator` 因子输入必须同时提供 `stocks` 与 `query`（`ref_stk` 可选，缺省使用股票池合并交易日历），内部封装为单因子 `MF_EqualWeight`（`save_all_factors=True`）后走与多因子完全相同的 IC/ICIR、分层回放与结论路径，结果与等价 `MF_EqualWeight([因子公式], stocks, query, ref_stk, ic_n, ...)` 一致；`Factor` 的 `ktype` 必须与 `query.ktype` 一致，空 / 无公式的 `Factor` 构造时抛 `ValueError`。`ic_n=0` 时 `Factor` / `Indicator` 输入的默认前瞻窗口为 1（`MultiFactorBase` 输入仍使用其配置的 `ic_n`）；未提供 `stocks`/`query` 的 `Indicator` 仍按普通 IC 序列处理；标题默认取 `Factor` / `Indicator` 名称。

**回测口径**：回放按因子的参考日期驱动（有参考证券时取参考证券自身的日期序列，参考股停牌日直接跳过而不会变成空选股；无参考证券时取股票池的合并交易日历 `StockManager.get_trading_calendar(stocks, query)`，与因子参考日期一致），并按次日延迟成交（`trade_on_close=False`）。默认**仅多头**——n 个分组各建一个等权多头组合，「多空（LS）」收益为多空两侧逐期收益差合成的价差曲线。`short=True` 时支持真实多空：与多头方向相反的分组（正向因子为最低分分组、反向因子为最高分分组）额外回测一个**真实空头账本**（`SG_CycleShort` 在调仓日发卖出信号，开空后不重复加仓，离开组合的成员由零配额清算自动回补，内部已为空头子系统与组合账本开启 `support_borrow_stock` 融券权限），此时多空收益 = 多头账本 + 对应真实空头账本。价差方向与结论方向一致：正向因子的多头侧为最高分组、反向因子为最低分组；无真实空头账本时为多头侧减去另一侧的多头层，`short=True` 时为多头账本加另一侧的真实空头账本。分层单调性证据始终只统计多头层；short 模式的建议对正向因子给出「做多最高分组、做空最低分组」，反向因子反之。账本默认使用 `TC_Zero()`（不含交易费用），传入 `cost_func`（如 `TC_FixedA()`）可计入交易费用模型收取的交易/借券费用；回放未开启日结（`margin_accounting=False`），不计融券利息——即使传入 `TC_MarginInterest` 也只生效其内层交易费用模型，利率参数不参与计息。注意 `short=True` 的真实空头账本在 `PF_Simple` Mode B 下回放，由于引擎对净空头子账户跳过配额校准，持仓在部分窗口或较大 `adjust_cycle` 下会偏离目标分组，此时多空（LS）曲线为**近似回放**；结论字典额外提供 `short_holding_match`（持仓与目标分组的平均 Jaccard 重合度）与 `short_exposure`（平均空头市值/净资产，理想满仓空头约为 1），并在结论指标行展示。诊断使用的目标分组按报告的 `query`、`stocks` 与 `mf_recover_type` 重算（与回放口径一致，而非因子自身的构造参数）；由于 `trade_on_close=False` 下子系统在调仓日 r 的次日开盘成交、组合再于 r+2 开盘镜像成交，日期 d 的持仓与最近一个不晚于 d-2 的调仓日所选目标比较（首个非空目标日之前不计入）。回放中若出现空分组（例如股票池含无数据证券导致有效评分不足，或查询窗口整体处于指标预热期内导致任何分组都无成交），`prepare()` 会抛出 `ValueError`，避免 0% 收益的空层被误读为真实回测结果。结论指标行中的分层年化收益固定按评分由高到低排列（仅多头层），真实空头账本的年化收益在单独一行标注层名展示。

结论评分规则（每项计 1 分）：IC t 检验显著（有限 p 满足 0 <= p < 0.05；IC 重叠窗口 `ic_n > 1` 时先将朴素 t 按 `sqrt(ic_n)` 收缩再计算 p，`factor_verdict` 可传 `ic_n` 对未收缩的 `ic_stats` 结果重算 p）、|ICIR| >= 0.3（IR 有限）、分层年化收益沿评分方向单调（|秩相关| >= 0.5 且相关符号与 IC 方向一致，且至少需要 3 个分层；恰为 3 层时要求按方向相邻单调且不全相等——单次相邻逆序的 |秩相关| 恰为 0.5，不算单调）、多空年化收益为正（年化有限）。有分层证据（至少 2 个分层收益和/或多空统计）时：满分（4 分）strong、3 分 effective、2 分 weak、其余 neutral；仅 IC 证据时：2 分 effective、1 分 weak、其余 neutral。方向由有限的 IC 均值符号决定（非有限或 0 均记为 none）：正向表示评分越高收益越高；仅 `strong` / `effective` 评级给出方向性建议（正向因子建议做多高分组、反向因子建议反向使用或对因子取负），`weak` 给出改进建议，`neutral` 建议不使用。方向为 none（含缺少 IC 数据）时无法判定方向，IC 两项与单调性项均不得分，仅凭分层证据最高只能得到 neutral。不提供 `stocks`/`query` 时跳过分层回测，仅依据 IC 证据给出结论；评分阈值常量（`P_THRESHOLD` / `ICIR_THRESHOLD` / `MONO_THRESHOLD`）与 `factor_verdict` 可独立复用（`from hikyuu.draw.report import P_THRESHOLD, ICIR_THRESHOLD, MONO_THRESHOLD, factor_verdict`）。

其余可选参数：`short`（是否构建真实空头账本，默认 False）、`n_groups`（分组数，默认 5，不得超过股票池证券数）、`init_cash`（各分组组合初始资金，默认 1000000）、`ic_n` / `ir_n`（透传 `FactorICReport`）、`adjust_cycle` / `adjust_mode`（透传 `PF_Simple` 的调仓参数，默认 1 与 `"query"`）、`cost_func`（各层账本的交易成本模型，None 保持 `TC_Zero()`）、`ref_stk`（`Factor` / `Indicator` 输入的日期对齐参考证券，缺省用股票池合并交易日历）、`mf_recover_type`（分层回放中 MF 评分的复权类型，默认 `None` 跟随 `query.recover_type`；MF 评分可以使用前复权而 `SYS` 交易回测下单不建议前复权，可通过该参数显式独立指定 MF 复权方式）、`ann_days`（分层统计的年化周期数，默认 `None` 按 `query.ktype` 推导：日线 244、周线 52、月线 12、季线 4、半年线 2、年线 1，日内按 A 股每日 4 小时交易时间折算；也可显式传入正整数覆盖）、`updown_scheme`（涨跌配色方案）、`name`（sheet 标题，默认取因子名）。

复权口径分离示例（`SYS` 交易成交不建议用前复权以避免未来函数偏差，`MF` 因子评分可以用前复权保持价格连续）：

```python
# 交易 query 不复权（SYS 下单用不复权行情），同时显式指定 MF 用前复权评分
query = Query(Datetime(20110101), Datetime(20120101), Query.DAY, Query.NO_RECOVER)
rep = FactorAnalysisReport(mf, stocks=stocks, query=query,
                           mf_recover_type=Query.FORWARD).prepare()
```

报告不会修改传入的 `query`：若 `query` 本身传入 `FORWARD` / `EQUAL_FORWARD` 前复权，交易端仍按该 `query` 执行并触发引擎的 look-ahead bias 告警。`mf_recover_type` 只作用于内置分层回放的 MF 因子评分；IC 面板始终按传入的 `query` 原样计算。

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
