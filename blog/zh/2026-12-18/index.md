---
layout: post
title: 相对动量交易策略实现
date: 2026-12-18
lang: zh
tags: [策略, 动量]
summary: 在 Hikyuu 里实现相对动量，并把它丢进「全 A」看反应。目标是让你几分钟内跑通「改一个参数、看一类标的」这条路径，不是证明这组参数能赚钱。
---

> 本文在 Hikyuu 里实现相对动量，并把它丢进「全 A」看反应。
> 目标是让你几分钟内跑通「改一个参数、看一类标的」这条路径，不是证明这组参数能赚钱。

## 策略描述

相对动量策略系统（Relative Returns Strategy · ChaoZhang · long-only A-share mapping）比的是「谁更强」，而不是「涨不涨」：比较个股与基准指数的动量，判断个股相对大盘的强弱——个股动量 MA 高于基准动量 MA 时买入（赚相对超额），下穿时卖出。

动量取 `(close - close[loopback_n]) / close * 100`，即回看 loopback_n 根 K 线的涨跌幅；两条动量各自做 ma_n 周期 SMA 平滑。因此它眼里只有相对强弱：大盘跌得多、个股跌得少，依然算强，照样触发买入；反过来，大盘涨得多、个股涨得少，相对动量转负就会卖出——哪怕账面上还在赚。

原策略含 `useStopAndIndexReturns` / `useStopAndIndexReturnsMa` 两个开关：二者默认 true，即采用「个股/指数动量各自 MA」比较；为 false 时退化为「相对差 relativeReturns vs 其 MA」。本实现取默认形态（各自动量 MA 比较）。基准指数通过 `ref_stk` 指定，默认 `sh000001` 上证指数；SG 内经 `sm[ref_stk]` 取数并按标的交易日轴对齐。

信号组成（见 sg 部件）：

- 买入相对动量强：个股动量 MA > 指数动量 MA
- 卖出相对动量弱：个股动量 MA < 指数动量 MA

参数上，loopback_n 是动量回看窗口（根，原 Loopback 默认 40），ma_n 是动量平滑 MA 周期（原 MALength 默认 10），ref_stk 是基准指数代码（默认 sh000001 上证指数），st_p 是固定百分比止损；None/不传则禁用（原策略建议止损，默认形态未启用）。

落到 Hikyuu 里，这套规则由下面几个部件拼成，参数沿用部件默认值。

| 部件 | 名称 |
| --- | --- |
| 信号指示器 SG | `SG_Add` = `买入相对动量强` + `卖出相对动量弱` |
| 资金管理 MM | `MM_Nothing` |
| 止损 ST | `未设置` |
| 止盈 TP | `未设置` |
| 盈利目标 PG | `未设置` |
| 移滑价差 SP | `未设置` |

信号由两个子信号相加合成（`SG_Add`）：`买入相对动量强`（买入侧）与 `卖出相对动量弱`（卖出侧），每个子信号按 K 线收盘价触发，组合后开启买卖交替，统一给出买卖。每笔买多少由 MM 决定；没有挂止损止盈，一条信号会一直持有到反向信号出现。

## 代码实现

部件表里的 core 内建部件（如 `MM_Nothing`）不展开，下面只列 hub 里的实现（略去文档字符串与测试脚手架）。系统部件先把这两个子信号相加，并开启买卖交替：

```python
# hikyuu_hub/sys/相对动量/part.py（组合部分）
local_hub = get_current_hub(__file__)
sg1 = get_part(f"{local_hub}.sg.买入相对动量强", loopback_n=loopback_n, ma_n=ma_n, ref_stk=ref_stk)
sg2 = get_part(f"{local_hub}.sg.卖出相对动量弱", loopback_n=loopback_n, ma_n=ma_n, ref_stk=ref_stk)
sg = sg1 + sg2
sg.set_param("alternate", True)
```

各子信号的实现：

```python
# hikyuu_hub/part/sg/买入相对动量强/part.py
def diff_ind(loopback_n: int, ma_n: int, ref_stk: str):
    momentum = (CLOSE() - REF(CLOSE(), loopback_n)) / CLOSE() * 100.0
    stock_ma = MA(momentum, ma_n)                       # 个股轴
    ref_ma = CONTEXT(MA(momentum, ma_n), sm[ref_stk])   # 基准独立 context，随标的轴对齐
    return stock_ma - ref_ma


def part(loopback_n: int = 40, ma_n: int = 10, ref_stk: str = "sh000001"):
    diff = diff_ind(loopback_n, ma_n, ref_stk)
    ret = SG_OneSide(diff > 0, True)
    ret.name = "买入相对动量强"
    return ret
```

```python
# hikyuu_hub/part/sg/卖出相对动量弱/part.py
def diff_ind(loopback_n: int, ma_n: int, ref_stk: str):
    momentum = (CLOSE() - REF(CLOSE(), loopback_n)) / CLOSE() * 100.0
    stock_ma = MA(momentum, ma_n)
    ref_ma = CONTEXT(MA(momentum, ma_n), sm[ref_stk])
    return stock_ma - ref_ma


def part(loopback_n: int = 40, ma_n: int = 10, ref_stk: str = "sh000001"):
    diff = diff_ind(loopback_n, ma_n, ref_stk)
    ret = SG_OneSide(diff < 0, False)
    ret.name = "卖出相对动量弱"
    return ret
```

实现上有个细节值得记一笔：指数的动量不能直接挂在个股的 K 线轴上算，得用 `CONTEXT(...)` 在基准自己的 context 里算完，再按标的的交易日轴对齐。否则停牌、上市日期不一致，两边就对不上。

## 从图看信号

把部件挂到沪深300 上，先看信号长什么样。

```python
from hikyuu.interactive import *

start_date = Datetime(20200101)
query = Query(start_date)
stk = sm['sh000300']
k = stk.get_kdata(query)

my_sys = get_part("dev.sys.相对动量")
my_sys.tm = crtTM(start_date, init_cash=100000, cost_func=TC_FixedA())
my_sys.run(k)
my_sys.sg.plot()      # 信号点
```

![相对动量买卖信号](images/signal.png)

图中三角为买卖点。相对动量在沪深300 上的信号密度是每年约 2.3 次——先把「频繁进出」还是「长持」这件事看清楚，再谈绩效。

## 单标的回测

```python
my_sys.performance()
```

![相对动量单标的回测](images/performance.png)

沪深300（SH000300）上：累计 24.1%、年化 3.3%、最大回撤 23.1%、交易 16 次。

这里只讲怎么读：单标的系统的评价对象是**这条规则自己的期望**，不是它比谁强。空仓就是它的对手盘，所以看的是净值本身有没有正斜率、回撤能不能被承受，而不是相对某个指数多涨了几个点。

## 看下「全 A」的绩效

先说明口径：单标的系统评价的是**时序决策自身的期望**——它没有基准，空仓就是对手。所以这里不看「相对买入持有」，看的是每支标的自己的净值结果。

```python
keys = ["Account CAGR %", "Total Closed Trades",
        "Win Rate %", "Avg Win / Avg Loss Ratio", "Profit Factor"]
df = analysis_sys_list(stks, query, my_sys, keys=keys)
df[keys].describe()
```

![相对动量年化收益分布](images/cagr_hist.png)

每支标的独立跑一遍，年化中位数 **-3.2%**，25~75 分位 **-9.0% ~ +3.6%**，为正的标的占 **36.9%**。

交易序列统计（各标的中位数）：

| 指标 | 中位 | 参考门槛 |
| --- | --- | --- |
| Profit Factor | **0.79** | ≥ 1.3 |
| 胜率 | 33.3% | — |
| 盈亏比（均盈/均亏） | 1.55 | 与胜率相乘决定期望 |
| 交易笔数 | 20 | ≥ 30 才具统计意义 |

**按单标的系统自己的口径，这套规则不具备正期望**：Profit Factor 中位数 0.79（低于 1.3 的合格线），年化中位 -3.2%，为正的标的只占 36.9%。胜率 33.3% 配上 1.55 的盈亏比，乘起来仍是负期望——赢的次数少，单次也没赚够，输的那一边更容易被放大。

趋势跟踪的形状是「多数标的小亏、少数标的赚大钱」：年化分布中心偏在零的左侧，靠右尾把期望拉正。所以要看的是尾部够不够长、够不够厚，而不是正收益占比高不高。

> 参考：同期该池买入持有的**年化**收益中位数为 -0.5%。单标的系统不以它为基准，这里只提供量级参照。

## 样本外：把同一套规则丢到没看过的时段

上面的数字都来自同一段历史。真正要问的不是「样本内赚不赚」，而是「换一段没看过的行情还算不算」——这里把区间切成两段：样本内 2020-01-01 ~ 2024-10-24，样本外 2024-10-24 ~ 2026-11-12，规则一个字没改，只换数据。

![相对动量样本内 vs 样本外](images/oos_compare.png)

| 口径 | 年化中位 | 为正占比 | Profit Factor 中位 |
| --- | --- | --- | --- |
| 样本内（2020-01-01 ~ 2024-10-24） | -2.81% | 39.4% | 0.70 |
| 样本外（2024-10-24 ~ 2026-11-12） | -7.17% | 33.7% | 0.47 |

**样本内已被判不成立（年化中位 -2.8%、PF 未过门槛），样本外 -7.2% 继续为负**——两段结论一致，说明样本内那点正值没有统计分量，不是「换一段行情就好了」的问题。

> 样本外只有 2.1 年、2899 支标的，单一时段本身就可能是运气；更严谨的做法是滚动切多段（walk-forward），这里给的是成本最低的第一次检验。

## 成本口径：同一套规则，零成本 vs 实盘费率

上面所有数字都是扣费之后的结果。但扣费扣掉多少，比结果本身更值得看——同一套信号，只改费率假设就能改变结论的方向。

![相对动量成本对照](images/cost_compare.png)

| 口径 | 年化中位 | 为正占比 |
| --- | --- | --- |
| 零成本 | -2.91% | 38.3% |
| 实盘费率 | -3.21% | 36.9% |
| 差额 | 0.30pp | — |

**先看零成本那一栏**：年化中位 -2.9%，扣不扣费都不为正。问题在信号本身，不在成本——费率再低也救不回来。

单标的累计成本中位约 2,013 元，平均每笔 101 元。对照代码就一句：把 `cost_func` 换成 `TC_Zero()` 再跑一遍，其余不动。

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
