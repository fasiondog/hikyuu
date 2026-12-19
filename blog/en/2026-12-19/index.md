---
layout: post
title: Implementing an IBS Mean-Reversion Trading Strategy
date: 2026-12-19
lang: en
tags: [Strategy, Mean Reversion]
summary: Implement IBS mean reversion in Hikyuu and throw it at the entire A-share market to see what happens. The goal is to get you through the "change one parameter, test a class of stocks" loop in minutes — not to prove this parameter set makes money.
---

> This article implements IBS mean reversion in Hikyuu and throws it at the entire A-share market to see what happens.
> The goal is to get you through the "change one parameter, test a class of stocks" loop in minutes — not to prove this parameter set makes money.

## Strategy Description

Buy when the close sits close to the day's low (IBS below the oversold threshold); close the position when IBS rises above the overbought threshold, with a fixed-percentage stop-loss and a fixed-percentage profit goal attached.

As for parameters: buy_th is the IBS oversold buy threshold, sell_th is the IBS overbought sell threshold, st_p is the fixed-percentage stop-loss, and pg_p is the fixed-percentage profit goal.

In Hikyuu, this rule set is assembled from the components below, using each component's default parameters.

| Component | Name |
| --- | --- |
| Signal generator SG | `SG_Add` = `买入IBS极端低位` (buy at an extreme low IBS) + `卖出IBS极端高位` (sell at an extreme high IBS) |
| Money management MM | `MM_Nothing` |
| Stop-loss ST | `ST_FixedPercent` |
| Take-profit TP | `not set` |
| Profit goal PG | `PG_FixedPercent` |
| Slippage SP | `not set` |

The signal is composed by adding two sub-signals (`SG_Add`): `买入IBS极端低位` (the buy side) and `卖出IBS极端高位` (the sell side). Each sub-signal triggers on the bar's closing price; after composition, buy/sell alternation is enabled so entries and exits are issued as one unified signal. How much to buy per trade is decided by MM; with the stop-loss and profit-goal components attached, the per-trade risk is therefore capped.

## Code Implementation

Core built-in components in the table (such as `MM_Nothing`) are not expanded; only the hub implementations are listed below (docstrings and test scaffolding omitted). The system component first adds the two sub-signals and enables buy/sell alternation:

```python
# hikyuu_hub/sys/IBS均值回归/part.py (composition part)
local_hub = get_current_hub(__file__)
sg1 = get_part(f"{local_hub}.sg.买入IBS极端低位", buy_th=buy_th)
sg2 = get_part(f"{local_hub}.sg.卖出IBS极端高位", sell_th=sell_th)
sg = sg1 + sg2
sg.set_param("alternate", True)
```

Implementations of the two sub-signals:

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

(Note: the component names in the hub are in Chinese; they are kept as-is in the code so it runs unchanged.)

## Reading the Signals from a Chart

Attach the components to the CSI 300 and first look at what the signals look like.

```python
from hikyuu.interactive import *

start_date = Datetime(20200101)
query = Query(start_date)
stk = sm['sh000300']
k = stk.get_kdata(query)

my_sys = get_part("dev.sys.IBS均值回归")
my_sys.tm = crtTM(start_date, init_cash=100000, cost_func=TC_FixedA())
my_sys.run(k)
my_sys.sg.plot()      # signal points
```

![IBS mean-reversion buy/sell signals](images/signal.png)

The triangles mark the buy and sell points. On the CSI 300, IBS mean reversion fires about 8.5 times per year — get a clear picture of whether this is "frequent in-and-out" or "long holding" before talking about performance.

## Single-Instrument Backtest

```python
my_sys.performance()
```

![IBS mean-reversion single-instrument backtest](images/performance.png)

On the CSI 300 (SH000300): cumulative 0.6%, annualized 0.1%, max drawdown 16.0%, 58 trades.

Here is how to read it: what a single-instrument system evaluates is **the expectancy of this rule itself**, not how it stacks up against anything else. Staying in cash is its counterparty, so what matters is whether the equity curve itself has a positive slope and whether the drawdown is bearable — not how many points it gained relative to some index.

## Performance Across the Entire A-Share Market

First, the evaluation basis: a single-instrument system evaluates **the expectancy of its own timing decisions** — it has no benchmark; cash is the opponent. So we do not look at "relative to buy-and-hold" here; we look at each instrument's own equity result.

```python
keys = ["Account CAGR %", "Total Closed Trades",
        "Win Rate %", "Avg Win / Avg Loss Ratio", "Profit Factor"]
df = analysis_sys_list(stks, query, my_sys, keys=keys)
df[keys].describe()
```

![IBS mean-reversion CAGR distribution](images/cagr_hist.png)

Running each instrument independently: median annualized return **+0.5%**, 25th–75th percentile **-3.4% ~ +4.7%**, and **53.4%** of instruments end up positive.

Trade-sequence statistics (median across instruments):

| Metric | Median | Reference threshold |
| --- | --- | --- |
| Profit Factor | **1.03** | ≥ 1.3 |
| Win rate | 35.7% | — |
| Payoff ratio (avg win / avg loss) | 1.91 | Multiplied with win rate determines expectancy |
| Number of trades | 41 | ≥ 30 for statistical significance |

**By the single-instrument system's own standard, this rule set does not have positive expectancy**: median Profit Factor 1.03 (below the 1.3 passing line), median annualized return +0.5%, and only 53.4% of instruments positive. A high win rate does not save it either — more wins that each earn little, fewer losses that each cost a lot, and the product still comes out at zero.

Mean reversion has the shape of "high win rate, low payoff ratio": many wins that each earn little, few losses that each cost a lot. In this shape the win rate looks good, but what really decides survival is the payoff ratio and the costs — a payoff ratio of 1.91 with a 36% win rate still multiplies out to positive expectancy.

> For reference: over the same period, the median **annualized** buy-and-hold return of this pool was -0.5%. The single-instrument system does not use it as a benchmark; it is provided only as an order-of-magnitude reference.

## Out of Sample: Throwing the Same Rule at an Unseen Period

All the numbers above come from the same stretch of history. The real question is not "does it make money in sample" but "does it still hold up on a period it has never seen" — here we split the range in two: in-sample 2020-01-01 ~ 2024-10-24, out-of-sample 2024-10-24 ~ 2026-11-12. Not a single character of the rule changed; only the data did.

![IBS mean-reversion in-sample vs out-of-sample](images/oos_compare.png)

| Basis | Median CAGR | Share positive | Median Profit Factor |
| --- | --- | --- | --- |
| In-sample (2020-01-01 ~ 2024-10-24) | -0.14% | 49.0% | 0.98 |
| Out-of-sample (2024-10-24 ~ 2026-11-12) | +1.61% | 56.7% | 1.11 |

**In-sample already failed the test (median CAGR -0.1%), while out-of-sample turns positive at +1.6%** — a positive value in a single window is not enough to overturn the threshold verdict: it more likely comes from position exposure or luck. To show the rule works, you have to explain why this window is different, rather than treat it as a counterexample.

> The out-of-sample window is only 2.1 years across 2,899 instruments; a single window can itself be luck. A more rigorous approach is rolling multiple windows (walk-forward); what we give here is the cheapest possible first check.

## Cost Basis: Same Rule, Zero Cost vs Realistic Fees

All the numbers above are after fees. But how much the fees take out is more worth looking at than the result itself — with the same signals, changing only the fee assumption can flip the direction of the conclusion.

![IBS mean-reversion cost comparison](images/cost_compare.png)

| Basis | Median CAGR | Share positive |
| --- | --- | --- |
| Zero cost | +1.18% | 58.7% |
| Realistic fees | +0.51% | 53.4% |
| Difference | 0.67pp | — |

**At zero cost the median annualized return is +1.2%; at realistic fees it is +0.5% — costs take out 0.7 percentage points a year, 57% of the zero-cost return** — the conclusion is sensitive to the fee assumption. In live trading you must re-check against your own fee schedule.

The median cumulative cost per instrument is about ¥4,608, averaging ¥112 per trade. The code change is a single line: swap `cost_func` for `TC_Zero()` and run again, everything else untouched.

```python
my_sys.tm = crtTM(start_date, init_cash=100000, cost_func=TC_Zero())
df_zero = analysis_sys_list(stks, query, my_sys, keys=["Account CAGR %"])
```

Methodology notes: 2020-01-01 to latest; the pool is the 2,899 A-shares listed before 2020-01-01 and still listed today; default execution timing (next day's open); costs use `TC_FixedA()` (commission 3.0 bps, i.e. 0.03%, with a ¥5 minimum; stamp duty 0.5‰ on sells only; transfer fee 0.01‰); slippage not included — attach `SP_FixedPercent(0.001)` if needed; both strategy and benchmark sides use unadjusted closing prices, so ex-dividend events understate holding returns — for more rigor, switch both sides to adjusted prices.

## Back to the Opening Question

How to build, run, and read this rule set in Hikyuu — the steps above have walked through all of it; and whether it actually works, the numbers have answered too — after costs, it does not make money.

Keep two things separate: **the framework answers "can it be verified"; the rule answers "is it worth doing"**. The former is reusable; the latter must be re-answered for every new rule set, and the answer can only come from running your own data.

> Every number in this article comes from the code snippets above. Swap a component, swap a stock pool, and the same steps will produce your own conclusion.

The component implementations used in this article are published in hikyuu_hub for reference: <https://github.com/fasiondog/hikyuu_hub>

*This article is for quantitative strategy research and educational exchange only and does not constitute investment advice. Investing involves risk; investors should judge independently based on their own circumstances and bear the corresponding risks.*

**Hikyuu Quant Framework is an open-source quantitative trading research framework based on C++/Python**, providing high-performance infrastructure for quant enthusiasts and professionals. Project repositories:

* <https://github.com/fasiondog/hikyuu.git>
* <https://gitee.com/fasiondog/hikyuu.git>
* <https://gitcode.com/hikyuu/hikyuu.git>
