---
layout: post
title: Implementing a Relative-Momentum Trading Strategy
date: 2026-12-18
lang: en
tags: [Strategy, Momentum]
summary: Implement relative momentum in Hikyuu and throw it at the entire A-share market to see what happens. The goal is to get you through the "change one parameter, test a class of stocks" loop in minutes — not to prove this parameter set makes money.
---

> This article implements relative momentum in Hikyuu and throws it at the entire A-share market to see what happens.
> The goal is to get you through the "change one parameter, test a class of stocks" loop in minutes — not to prove this parameter set makes money.

## Strategy Description

The relative-momentum system (Relative Returns Strategy · ChaoZhang · long-only A-share mapping) asks "who is stronger", not "is it going up": it compares a stock's momentum with that of a benchmark index to judge the stock's relative strength against the broad market — buy when the stock's momentum MA is above the benchmark's momentum MA (to earn the relative excess return), sell when it crosses below.

Momentum is `(close - close[loopback_n]) / close * 100`, i.e. the return over the past loopback_n bars; each momentum series is then smoothed with an ma_n-period SMA. So all it sees is relative strength: if the broad market falls a lot while the stock falls only a little, the stock still counts as strong and a buy is still triggered; conversely, if the market rises a lot and the stock rises only a little, relative momentum turns negative and it sells — even while the position is still in the black.

The original strategy has two switches, `useStopAndIndexReturns` / `useStopAndIndexReturnsMa`: both default to true, which is the "each side's momentum has its own MA" comparison used here; set them to false and it degrades to "the relative difference relativeReturns vs its MA". The benchmark index is given by `ref_stk`, default `sh000001` (SSE Composite Index); inside the SG, `sm[ref_stk]` fetches the data and aligns it to the instrument's trading-day axis.

Signal composition (see the sg component):

- Buy on strong relative momentum: stock momentum MA > index momentum MA
- Sell on weak relative momentum: stock momentum MA < index momentum MA

As for parameters: loopback_n is the momentum lookback window (bars; original Loopback default 40), ma_n is the momentum smoothing MA period (original MALength default 10), ref_stk is the benchmark index code (default sh000001, SSE Composite), and st_p is a fixed-percentage stop-loss; None / omitted disables it (the original strategy suggests a stop; the default shape does not enable it).

In Hikyuu, this rule set is assembled from the components below, using each component's default parameters.

| Component | Name |
| --- | --- |
| Signal generator SG | `SG_Add` = `买入相对动量强` (buy on strong relative momentum) + `卖出相对动量弱` (sell on weak relative momentum) |
| Money management MM | `MM_Nothing` |
| Stop-loss ST | `not set` |
| Take-profit TP | `not set` |
| Profit goal PG | `not set` |
| Slippage SP | `not set` |

The signal is composed by adding two sub-signals (`SG_Add`): `买入相对动量强` (the buy side) and `卖出相对动量弱` (the sell side). Each sub-signal triggers on the bar's closing price; after composition, buy/sell alternation is enabled so entries and exits are issued as one unified signal. How much to buy per trade is decided by MM; with no stop-loss or take-profit attached, a position is held until the opposite signal appears.

## Code Implementation

Core built-in components in the table (such as `MM_Nothing`) are not expanded; only the hub implementations are listed below (docstrings and test scaffolding omitted). The system component first adds the two sub-signals and enables buy/sell alternation:

```python
# hikyuu_hub/sys/相对动量/part.py (composition part)
local_hub = get_current_hub(__file__)
sg1 = get_part(f"{local_hub}.sg.买入相对动量强", loopback_n=loopback_n, ma_n=ma_n, ref_stk=ref_stk)
sg2 = get_part(f"{local_hub}.sg.卖出相对动量弱", loopback_n=loopback_n, ma_n=ma_n, ref_stk=ref_stk)
sg = sg1 + sg2
sg.set_param("alternate", True)
```

Implementations of the two sub-signals:

```python
# hikyuu_hub/part/sg/买入相对动量强/part.py
def diff_ind(loopback_n: int, ma_n: int, ref_stk: str):
    momentum = (CLOSE() - REF(CLOSE(), loopback_n)) / CLOSE() * 100.0
    stock_ma = MA(momentum, ma_n)                       # on the instrument's own axis
    ref_ma = CONTEXT(MA(momentum, ma_n), sm[ref_stk])   # benchmark in its own context, aligned to the instrument's axis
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

(Note: the component names in the hub are in Chinese; they are kept as-is in the code so it runs unchanged.)

One implementation detail worth noting: the index's momentum cannot simply be computed on the stock's bar axis; `CONTEXT(...)` computes it in the benchmark's own context and then aligns it to the instrument's trading-day axis. Otherwise, differences in suspension periods and listing dates would leave the two sides misaligned.

## Reading the Signals from a Chart

Attach the components to the CSI 300 and first look at what the signals look like.

```python
from hikyuu.interactive import *

start_date = Datetime(20200101)
query = Query(start_date)
stk = sm['sh000300']
k = stk.get_kdata(query)

my_sys = get_part("dev.sys.相对动量")
my_sys.tm = crtTM(start_date, init_cash=100000, cost_func=TC_FixedA())
my_sys.run(k)
my_sys.sg.plot()      # signal points
```

![Relative-momentum buy/sell signals](images/signal.png)

The triangles mark the buy and sell points. On the CSI 300, relative momentum fires roughly 2.3 times per year — get a clear picture of whether this is "frequent in-and-out" or "long holding" before talking about performance.

## Single-Instrument Backtest

```python
my_sys.performance()
```

![Relative-momentum single-instrument backtest](images/performance.png)

On the CSI 300 (SH000300): cumulative 24.1%, annualized 3.3%, max drawdown 23.1%, 16 trades.

Here is how to read it: what a single-instrument system evaluates is **the expectancy of this rule itself**, not how it stacks up against anything else. Staying in cash is its counterparty, so what matters is whether the equity curve itself has a positive slope and whether the drawdown is bearable — not how many points it gained relative to some index.

## Performance Across the Entire A-Share Market

First, the evaluation basis: a single-instrument system evaluates **the expectancy of its own timing decisions** — it has no benchmark; cash is the opponent. So we do not look at "relative to buy-and-hold" here; we look at each instrument's own equity result.

```python
keys = ["Account CAGR %", "Total Closed Trades",
        "Win Rate %", "Avg Win / Avg Loss Ratio", "Profit Factor"]
df = analysis_sys_list(stks, query, my_sys, keys=keys)
df[keys].describe()
```

![Relative-momentum CAGR distribution](images/cagr_hist.png)

Running each instrument independently: median annualized return **-3.2%**, 25th–75th percentile **-9.0% ~ +3.6%**, and **36.9%** of instruments end up positive.

Trade-sequence statistics (median across instruments):

| Metric | Median | Reference threshold |
| --- | --- | --- |
| Profit Factor | **0.79** | ≥ 1.3 |
| Win rate | 33.3% | — |
| Payoff ratio (avg win / avg loss) | 1.55 | Multiplied with win rate determines expectancy |
| Number of trades | 20 | ≥ 30 for statistical significance |

**By the single-instrument system's own standard, this rule set does not have positive expectancy**: median Profit Factor 0.79 (below the 1.3 passing line), median annualized return -3.2%, and only 36.9% of instruments positive. A 33.3% win rate paired with a 1.55 payoff ratio still multiplies out to negative expectancy — wins are too few, and each does not earn enough; the losing side gets amplified.

Trend following has the shape of "most instruments lose a little, a few earn a lot": the centre of the annualized distribution sits left of zero, and the right tail pulls expectancy positive. So what matters is whether the tail is long enough and fat enough, not whether the share of positive returns is high.

> For reference: over the same period, the median **annualized** buy-and-hold return of this pool was -0.5%. The single-instrument system does not use it as a benchmark; it is provided only as an order-of-magnitude reference.

## Out of Sample: Throwing the Same Rule at an Unseen Period

All the numbers above come from the same stretch of history. The real question is not "does it make money in sample" but "does it still hold up on a period it has never seen" — here we split the range in two: in-sample 2020-01-01 ~ 2024-10-24, out-of-sample 2024-10-24 ~ 2026-11-12. Not a single character of the rule changed; only the data did.

![Relative-momentum in-sample vs out-of-sample](images/oos_compare.png)

| Basis | Median CAGR | Share positive | Median Profit Factor |
| --- | --- | --- | --- |
| In-sample (2020-01-01 ~ 2024-10-24) | -2.81% | 39.4% | 0.70 |
| Out-of-sample (2024-10-24 ~ 2026-11-12) | -7.17% | 33.7% | 0.47 |

**In-sample already failed the test (median CAGR -2.8%, PF below the threshold), and out-of-sample stays negative at -7.2%** — the two periods agree, which shows the sliver of positive values in sample carries no statistical weight. This is not a "it would work in a different market regime" problem.

> The out-of-sample window is only 2.1 years across 2,899 instruments; a single window can itself be luck. A more rigorous approach is rolling multiple windows (walk-forward); what we give here is the cheapest possible first check.

## Cost Basis: Same Rule, Zero Cost vs Realistic Fees

All the numbers above are after fees. But how much the fees take out is more worth looking at than the result itself — with the same signals, changing only the fee assumption can flip the direction of the conclusion.

![Relative-momentum cost comparison](images/cost_compare.png)

| Basis | Median CAGR | Share positive |
| --- | --- | --- |
| Zero cost | -2.91% | 38.3% |
| Realistic fees | -3.21% | 36.9% |
| Difference | 0.30pp | — |

**Look at the zero-cost column first**: median annualized return is -2.9%, negative with or without fees. The problem is in the signal itself, not in costs — no fee cut will save it.

The median cumulative cost per instrument is about ¥2,013, averaging ¥101 per trade. The code change is a single line: swap `cost_func` for `TC_Zero()` and run again, everything else untouched.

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
