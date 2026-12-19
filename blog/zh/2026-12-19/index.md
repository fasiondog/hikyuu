---
layout: post
title: IBS均值回归交易策略实现
date: 2026-12-19
lang: zh
tags: [策略, 均值回归]
summary: 在 Hikyuu 里实现 IBS 均值回归，并把它丢进「全 A」看反应。目标是让你几分钟内跑通「改一个参数、看一类标的」这条路径，不是证明这组参数能赚钱。
---

> 本文在 Hikyuu 里实现 IBS 均值回归，并把它丢进「全 A」看反应。
> 目标是让你几分钟内跑通「改一个参数、看一类标的」这条路径，不是证明这组参数能赚钱。

## 策略描述

收盘价贴近当日最低价（IBS 低于超卖阈值）时买入；IBS 高于超买阈值时平仓，同时带固定百分比止损与固定百分比盈利目标。

参数上，buy_th 是 IBS 超卖买入阈值，sell_th 是 IBS 超买卖出阈值，st_p 是固定百分比止损，pg_p 是固定百分比盈利目标。

落到 Hikyuu 里，这套规则由下面几个部件拼成，参数沿用部件默认值。

| 部件 | 名称 |
| --- | --- |
| 信号指示器 SG | `SG_Add` = `买入IBS极端低位` + `卖出IBS极端高位` |
| 资金管理 MM | `MM_Nothing` |
| 止损 ST | `ST_FixedPercent` |
| 止盈 TP | `未设置` |
| 盈利目标 PG | `PG_FixedPercent` |
| 移滑价差 SP | `未设置` |

信号由两个子信号相加合成（`SG_Add`）：`买入IBS极端低位`（买入侧）与 `卖出IBS极端高位`（卖出侧），每个子信号按 K 线收盘价触发，组合后开启买卖交替，统一给出买卖。每笔买多少由 MM 决定；配合了止损止盈部件，单笔风险因此有上限。

## 代码实现

部件表里的 core 内建部件（如 `MM_Nothing`）不展开，下面只列 hub 里的实现（略去文档字符串与测试脚手架）。系统部件先把这两个子信号相加，并开启买卖交替：

```python
# hikyuu_hub/sys/IBS均值回归/part.py（组合部分）
local_hub = get_current_hub(__file__)
sg1 = get_part(f"{local_hub}.sg.买入IBS极端低位", buy_th=buy_th)
sg2 = get_part(f"{local_hub}.sg.卖出IBS极端高位", sell_th=sell_th)
sg = sg1 + sg2
sg.set_param("alternate", True)
```

各子信号的实现：

```python
# hikyuu_hub/part/sg/买入IBS极端低位/part.py
def part(buy_th: float = 5.0):
    ibs = (CLOSE() - LOW()) / (HIGH() - LOW()) * 100
    cond = ibs < buy_th
    ret = SG_OneSide(cond, True)
    ret.name = "买入IBS极端低位"
    return ret
```

```python
# hikyuu_hub/part/sg/卖出IBS极端高位/part.py
def part(sell_th: float = 99.0):
    ibs = (CLOSE() - LOW()) / (HIGH() - LOW()) * 100
    cond = ibs > sell_th
    ret = SG_OneSide(cond, False)
    ret.name = "卖出IBS极端高位"
    return ret
```

## 从图看信号

把部件挂到沪深300 上，先看信号长什么样。

```python
from hikyuu.interactive import *

start_date = Datetime(20200101)
query = Query(start_date)
stk = sm['sh000300']
k = stk.get_kdata(query)

my_sys = get_part("dev.sys.IBS均值回归")
my_sys.tm = crtTM(start_date, init_cash=100000, cost_func=TC_FixedA())
my_sys.run(k)
my_sys.sg.plot()      # 信号点
```

![IBS均值回归买卖信号](images/signal.png)

图中三角为买卖点。IBS均值回归在沪深300 上的信号密度是每年约 8.5 次——先把「频繁进出」还是「长持」这件事看清楚，再谈绩效。

## 单标的回测

```python
my_sys.performance()
```

![IBS均值回归单标的回测](images/performance.png)

沪深300（SH000300）上：累计 0.6%、年化 0.1%、最大回撤 16.0%、交易 58 次。

这里只讲怎么读：单标的系统的评价对象是**这条规则自己的期望**，不是它比谁强。空仓就是它的对手盘，所以看的是净值本身有没有正斜率、回撤能不能被承受，而不是相对某个指数多涨了几个点。

## 看下「全 A」的绩效

先说明口径：单标的系统评价的是**时序决策自身的期望**——它没有基准，空仓就是对手。所以这里不看「相对买入持有」，看的是每支标的自己的净值结果。

```python
keys = ["Account CAGR %", "Total Closed Trades",
        "Win Rate %", "Avg Win / Avg Loss Ratio", "Profit Factor"]
df = analysis_sys_list(stks, query, my_sys, keys=keys)
df[keys].describe()
```

![IBS均值回归年化收益分布](images/cagr_hist.png)

每支标的独立跑一遍，年化中位数 **+0.5%**，25~75 分位 **-3.4% ~ +4.7%**，为正的标的占 **53.4%**。

交易序列统计（各标的中位数）：

| 指标 | 中位 | 参考门槛 |
| --- | --- | --- |
| Profit Factor | **1.03** | ≥ 1.3 |
| 胜率 | 35.7% | — |
| 盈亏比（均盈/均亏） | 1.91 | 与胜率相乘决定期望 |
| 交易笔数 | 41 | ≥ 30 才具统计意义 |

**按单标的系统自己的口径，这套规则不具备正期望**：Profit Factor 中位数 1.03（低于 1.3 的合格线），年化中位 +0.5%，为正的标的只占 53.4%。胜率再高也没用——赢的次数多、单次赚得少，输的次数少、单次亏得多，乘起来仍然归零。

均值回归的形状是「高胜率、低盈亏比」：赢的次数多但单次赚得少，输的次数少但单次亏得多。这种形态下，胜率看着漂亮，真正决定生死的是盈亏比与成本——盈亏比 1.91 配上 36% 胜率，乘起来仍有正期望。

> 参考：同期该池买入持有的**年化**收益中位数为 -0.5%。单标的系统不以它为基准，这里只提供量级参照。

## 样本外：把同一套规则丢到没看过的时段

上面的数字都来自同一段历史。真正要问的不是「样本内赚不赚」，而是「换一段没看过的行情还算不算」——这里把区间切成两段：样本内 2020-01-01 ~ 2024-10-24，样本外 2024-10-24 ~ 2026-11-12，规则一个字没改，只换数据。

![IBS均值回归样本内 vs 样本外](images/oos_compare.png)

| 口径 | 年化中位 | 为正占比 | Profit Factor 中位 |
| --- | --- | --- | --- |
| 样本内（2020-01-01 ~ 2024-10-24） | -0.14% | 49.0% | 0.98 |
| 样本外（2024-10-24 ~ 2026-11-12） | +1.61% | 56.7% | 1.11 |

**样本内已判不成立（年化中位 -0.1%），样本外 +1.6% 反而为正**——单个时段的正值不足以推翻门槛判定：它更可能来自仓位暴露或运气，要证明规则有效，得解释这一段为什么不同，而不是拿它当反例。

> 样本外只有 2.1 年、2899 支标的，单一时段本身就可能是运气；更严谨的做法是滚动切多段（walk-forward），这里给的是成本最低的第一次检验。

## 成本口径：同一套规则，零成本 vs 实盘费率

上面所有数字都是扣费之后的结果。但扣费扣掉多少，比结果本身更值得看——同一套信号，只改费率假设就能改变结论的方向。

![IBS均值回归成本对照](images/cost_compare.png)

| 口径 | 年化中位 | 为正占比 |
| --- | --- | --- |
| 零成本 | +1.18% | 58.7% |
| 实盘费率 | +0.51% | 53.4% |
| 差额 | 0.67pp | — |

**零成本下年化中位 +1.2%，按实盘费率 +0.5%，成本拖累 0.7 个百分点/年，占零成本收益的 57%**——结论对费率敏感。实盘使用时必须按自己的费率复核。

单标的累计成本中位约 4,608 元，平均每笔 112 元。对照代码就一句：把 `cost_func` 换成 `TC_Zero()` 再跑一遍，其余不动。

```python
my_sys.tm = crtTM(start_date, init_cash=100000, cost_func=TC_Zero())
df_zero = analysis_sys_list(stks, query, my_sys, keys=["Account CAGR %"])
```

口径说明：2020-01-01 至 最新；标的池为「全 A」中 2020-01-01 前上市且当前存续的 2899 支；默认成交时点（次日开盘）；成本用 `TC_FixedA()`（佣金万 3.0、最低 5 元；印花税 0.5‰ 卖出单边；过户费 0.01‰）；未计滑点，如需计入请挂 `SP_FixedPercent(0.001)`；策略与基准两侧均使用不复权收盘，除权会让持有收益偏低，要更严谨两侧同时换成复权价。

## 回到开头那个问题

这套规则在 Hikyuu 里怎么搭、怎么跑、怎么看结果，上面几步已经走完；它到底有没有用，数字也给了答案——扣掉成本之后，它不赚。

两件事要分开：**框架解决「能不能验证」，规则解决「值不值得做」**。前者可以复用，后者每换一套规则都要重答一遍，而答案只能由你自己的数据跑出来。

> 本文所有数字都来自上面几段代码。换一个部件、换一个标的池，同样的步骤就能得到你的结论。

文中用到的部件实现已发布至 hikyuu_hub，可自行查阅：<https://github.com/fasiondog/hikyuu_hub>

*本文仅用于量化策略研究和学习交流，不构成任何投资建议。投资有风险，投资者应根据自身情况独立判断并承担相应风险*

**Hikyuu Quant Framework 基于C++/Python 的开源量化交易研究框架** ，为量化交易爱好者和专业人员提供高性能底层架构支持。项目地址:

* <https://github.com/fasiondog/hikyuu.git>
* <https://gitee.com/fasiondog/hikyuu.git>
* <https://gitcode.com/hikyuu/hikyuu.git>
