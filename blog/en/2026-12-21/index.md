---
layout: post
title: Implementing a Kalman Ratio Mean-Reversion Trading Strategy
date: 2026-12-21
lang: en
tags: [Strategy, Mean Reversion]
summary: Implement Kalman ratio mean reversion in Hikyuu, tighten the band to ±1.5σ, and throw it at the entire A-share market. It closes at most 8 trades in seven years — count the signals before you talk about performance.
---

> This article implements Kalman ratio mean reversion in Hikyuu, tightens the band to ±1.5σ, and throws it at the entire A-share market.
> The goal is to get you through the "change one parameter, test a class of stocks" loop in minutes — not to prove this parameter set makes money.

## Strategy Description

The ratio of a stock's price to a benchmark index's price is smoothed by a Kalman filter into a "relative strength" curve. When the curve drops below the lower band (dev standard deviations under the prior day's filtered value) on rising volume, the stock is treated as relatively undervalued and bought; when it rises above the upper band on rising volume, it is treated as relatively overvalued and sold.

The rule itself is two-sided: long below the lower band, short above the upper band. Mapped to long-only A-shares, the short leg becomes an exit from longs, taking the upper-band signal as the exit, with entries and exits alternating inside the system.

As for parameters: q and r are the Kalman process and observation noise, dev is the band width in standard deviations, dev_n is the standard-deviation window, vol_n is the volume EMA period used for the volume confirmation, ref_stk is the benchmark index (SSE Composite by default), and st_p is an optional fixed-percentage stop-loss. This article sets dev to 1.5 (the component default is 2.0) and keeps the rest at their defaults.

In Hikyuu, this rule set is assembled from the components below (parameters as above):

| Component | Name |
| --- | --- |
| Signal generator SG | `SG_Add` = `买入卡尔曼比率低估` (buy when the Kalman ratio is undervalued) + `卖出卡尔曼比率高估` (sell when the Kalman ratio is overvalued) |
| Money management MM | `MM_Nothing` |
| Stop-loss ST | `ST_FixedPercent` (disabled by default) |
| Take-profit TP | `not set` |
| Profit goal PG | `not set` |
| Slippage SP | `not set` |

Unlike the previous articles, this rule has to pull data across symbols: ratio = stock close / benchmark close. Hikyuu's `CONTEXT` locks the benchmark's close series into its own context and aligns it to the stock's trading calendar, so the whole chain stays indicator-only, with no Python recursion.

Two implementation trade-offs are worth spelling out:

1. Smoothing uses the built-in `KALMAN(ind, q, r)` — a scalar Kalman filter where q is the process noise and r the observation noise; indicator-only, no Python loop.
2. The ratio uses the plain price ratio close_stock / close_benchmark. A cross-symbol return ratio is hard to express on the A-share indicator side, whereas a price ratio aligns directly on the trading calendar; the cost is a different noise structure, which shows up in the signal frequency below.

## Code Implementation

Core built-in components in the table are not expanded; only the hub implementations are listed below (docstrings and test scaffolding omitted). The system component first adds the two sub-signals and enables buy/sell alternation:

```python
# hikyuu_hub/sys/卡尔曼比率均值回归/part.py (composition part)
local_hub = get_current_hub(__file__)
sg1 = get_part(f"{local_hub}.sg.买入卡尔曼比率低估",
               q=q, r=r, dev=dev, dev_n=dev_n, vol_n=vol_n, ref_stk=ref_stk)
sg2 = get_part(f"{local_hub}.sg.卖出卡尔曼比率高估",
               q=q, r=r, dev=dev, dev_n=dev_n, vol_n=vol_n, ref_stk=ref_stk)
sg = sg1 + sg2
sg.set_param("alternate", True)

st = ST_FixedPercent(st_p) if st_p is not None else None
ret = SYS_Simple(tm=tm, sg=sg, mm=mm, sp=sp, st=st)
```

The ratio is built by both sub-signals:

```python
# hikyuu_hub/part/sg/买入卡尔曼比率低估/part.py
def kalman_ratio_ind(q, r, dev, dev_n, ref_stk):
    ratio = CLOSE() / CONTEXT(CLOSE(), sm[ref_stk])
    kfilt = KALMAN(ratio, q, r)
    sd = STDEV(kfilt, dev_n)
    upper = REF(kfilt, 1) + dev * sd
    lower = REF(kfilt, 1) - dev * sd
    return kfilt, upper, lower
```

Buy and sell differ only in the direction of the comparison:

```python
kfilt, _, lower = kalman_ratio_ind(q, r, dev, dev_n, ref_stk)
vol_ok = VOL() > EMA(VOL(), vol_n)
ret = SG_OneSide((kfilt < lower) & vol_ok, True)
```

```python
kfilt, upper, _ = kalman_ratio_ind(q, r, dev, dev_n, ref_stk)
vol_ok = VOL() > EMA(VOL(), vol_n)
ret = SG_OneSide((kfilt > upper) & vol_ok, False)
```

The band is anchored on `REF(kfilt, 1)`: today's filtered value is compared against yesterday's band, so the current value cannot drag the band along with it.

## Reading the Signals

Hang the component on Ping An Bank (from 2016, same as the component's own example) and look at the signals first.

```python
from hikyuu.interactive import *

start_date = Datetime(20160101)
stk = sm['sz000001']
k = stk.get_kdata(Query(start_date))

my_sys = get_part("dev.sys.卡尔曼比率均值回归")
my_sys.tm = crtTM(start_date, init_cash=100000, cost_func=TC_FixedA())
my_sys.run(k)
my_sys.sg.plot()      # top panel: price and signals
```

The lower panel is drawn with the same indicators:

```python
ratio = CLOSE() / CONTEXT(CLOSE(), sm['sh000001'])
kfilt = KALMAN(ratio, 0.01, 0.1)
sd = STDEV(kfilt, 20)
```

![Kalman ratio mean reversion: signals and ratio band](images/signal.png)

On the chart: Ping An Bank, 2016-2026, 6 buys and 6 sells; below is the filtered ratio and the ±1.5σ band, which was breached 10 days down and 10 days up out of 2,663 trading days.

The same components on the CSI 300 (from 2020): **1 buy, 1 sell, one round trip in seven years** (buy 2026-02, sell 2026-07). The reason is no mystery — an index-to-index ratio barely moves, and after smoothing it rarely reaches the band. That is the first hurdle of this rule: not whether it makes money, but whether it trades.

## Single-Stock Backtest

```python
my_sys.performance()
```

![Kalman ratio mean reversion: single-stock backtest](images/performance.png)

Ping An Bank (SZ000001), 2016-2026: total **+21.9%**, CAGR **1.9%**, max drawdown **61.6%**, **6** closed trades.

How to read it: a single-stock system is judged on **the rule's own expectancy**, not on beating something. Of the six round trips, the one opened in 2021-06 was held until 2024-05 (almost three years), and NAV peaked at 224k in 2021-02 before falling to 86k — that is where the 61.6% drawdown comes from. Six trades are still not enough to talk about "expectancy", but the chart draws the character of this rule on a single stock: profits come from a few trends, and one long hold can give most of them back.

## The A-Share Pool

Same methodology as before: a single-stock system is judged on the **expectancy of its own timing decisions** — it has no benchmark, and being flat is the alternative. So we do not look at "versus buy & hold", but at each stock's own NAV result.

```python
keys = ["Account CAGR %", "Total Closed Trades", "Profit Factor"]
df = analysis_sys_list(stks, query, my_sys, keys=keys)
df[keys].describe()
```

![Kalman ratio mean reversion: annualized return distribution](images/cagr_hist.png)

Of the 2,716 stocks (listed before 2020-01-01 and still listed), 2,598 took a position: median CAGR **+2.56%**, interquartile range **-1.99% to +7.77%**, positive for **65.0%**; another 118 never took a position and are excluded.

Before looking at returns, look at trade counts:

| Closed trades | Stocks | Share |
| --- | --- | --- |
| 0 | 163 | 6.0% |
| 1 | 561 | 20.7% |
| 2 | 818 | 30.1% |
| ≥3 | 1,174 | 43.2% |

The busiest stock in the pool closed only 8 trades, and **none reaches the 30-trade statistical threshold**; among the 2,553 stocks with closed trades, 26.0% have a Profit Factor above 1.3. **This is not "the rule is invalid" but "the sample is not there yet"**: the +2.6% median is a distribution built from two or three trades per stock, still shaped by single-trade luck.

> For reference: the median **annualized** buy & hold return of the same pool is -1.81%. A single-stock system does not use it as a benchmark; it only gives a sense of scale.

## Why So Few Signals: Unpacking the Four Filters

At a band of 1.5 there are still four filters stacked: Kalman smoothing, a 20-day standard-deviation band, ±1.5σ, and the volume confirmation. Loosen them one at a time and count signals per stock since 2020 (pool median):

| Variant | Median buys | Median sells | Mean buys |
| --- | --- | --- | --- |
| This article (q=0.01, dev=1.5, volume) | 4 | 14 | 4.2 |
| dev=1.0 (narrower band) | 14 | 41 | 14.2 |
| dev=2.0 (component default) | 1 | 5 | 1.3 |
| q=0.05 (faster filter) | 8 | 25 | 8.4 |
| no volume confirmation | 5 | 15 | 5.7 |

The conclusion is blunt: **the band is still the strongest switch** (dev 1.0 → 1.5 → 2.0 gives 14 → 4 → 1 median buys, a factor of three to four per step); the Kalman gain is secondary (q 0.01 → 0.05, 4 → 8); the volume confirmation removes only about a fifth (4 → 5, mean 4.2 → 5.7) — days that reach the band are already rare, so stacking a volume filter on top changes little.

Sell signals outnumber buys (median 14 vs 4), most likely because a stock's "upward surge" relative to the index is more common: limit-ups, consecutive boards and theme rallies can push the ratio through the upper band within days, while relative weakness is usually gradual and the band widens with it, making a downside breach harder.

## Out of Sample: the Same Rule on Unseen Data

Every number above comes from the same stretch of history. The real question is not "does it make money in-sample" but "does it still hold on data it has never seen" — so split the window in two: in-sample 2020-01-01 to 2024-10-24, out-of-sample 2024-10-24 to 2026-11-12, with not a single rule changed, only the data.

```python
q_in = Query(Datetime(20200101), Datetime(20241024))
q_out = Query(Datetime(20241024), Datetime(20261112))
```

![Kalman ratio mean reversion: in-sample vs out-of-sample](images/oos_compare.png)

| Window | Share with closed trades | Median CAGR | Positive | Stocks with a position |
| --- | --- | --- | --- | --- |
| In-sample (2020-01-01 to 2024-10-24) | 84.1% | +2.87% | 61.8% | 2,469 |
| Out-of-sample (2024-10-24 to 2026-11-12) | 42.1% | +6.30% | 63.9% | 1,529 |

In the two out-of-sample years, 1,143 of the 2,716 stocks completed a full trade, and 57.9% still never traded. **This is not "out-of-sample is better" but "out-of-sample is shorter and thinner"**: the +6.30% comes from 1,529 stocks with a position, most of them holding one or two trades — that is not out-of-sample validation.

## Cost Check: Zero Cost vs Live Fees

All numbers above are after costs, but how much the costs take is worth more attention than the result itself — the same signals, with only the fee assumption changed, can flip the conclusion.

![Kalman ratio mean reversion: cost comparison](images/cost_compare.png)

| Assumption | Median CAGR | Positive |
| --- | --- | --- |
| Zero cost | +2.78% | 65.9% |
| Live fees | +2.56% | 65.0% |
| Difference | 0.22pp | — |

Costs take 0.22 percentage points a year; the median cumulative cost per stock is ¥952, or ¥440 per trade. Once the trading frequency rises, fees start to matter: at 1.5σ only 6.0% of stocks never trade, and most have two or three trades.

The code change is one line: swap `cost_func` for `TC_Zero()` and rerun, everything else unchanged.

```python
my_sys.tm = crtTM(start_date, init_cash=100000, cost_func=TC_Zero())
df_zero = analysis_sys_list(stks, query, my_sys, keys=["Account CAGR %"])
```

Methodology notes: 2020-01-01 to 2026-12-18; the pool is the 2,716 A-shares listed before 2020-01-01 and still listed; benchmark `sh000001`; band dev=1.5 (q=0.01, r=0.1), other parameters default; default execution timing (next day's open); costs use `TC_FixedA()` (commission 3.0 bps with a ¥5 minimum; stamp duty 0.5‰ on sells only; transfer fee 0.01‰); prices are unadjusted closes, and dividends/bonus shares are credited by the trade manager from the weight data (the BONUS / GIFT records); the buy & hold line in the chart does not include dividends; slippage is not included — attach `SP_FixedPercent(0.001)` if needed.

## Back to the Opening Question

How to build, run and read this rule in Hikyuu — the steps above have covered it; and whether it works, the numbers have answered: at ±1.5σ it closes at most eight trades in seven years, so "is it worth doing" cannot even be asked yet.

Keep two things separate: **the framework answers "can it be verified"; the rule answers "is it worth doing"**. This article's conclusion sits one step earlier than the previous ones: before expectancy, count the signals. A rule with a median of two trades per stock and a maximum of eight in the pool — any win rate, profit factor or median CAGR is still noise.

If you want to push further, the path is clear: loosen `dev` further (1.5 → 1.0 triples the signal count), switch the ratio to a return ratio, or reduce the Kalman smoothing, and get the trade count into the 30+ range before tuning parameters.

> Every number in this article comes from the code above. Swap a component or a pool, and the same steps will produce your own conclusion.

## Conclusion

**In one sentence**: on A-share daily bars this rule "runs and backtests, but is not yet usable" — at ±1.5σ, 94.0% of the pool trades at least once and the median CAGR is +2.56%, yet the median stock closes only 2 trades and the busiest closes 8, an order of magnitude short of the 30-trade threshold.

**Is it a fit?**

- As a framework exercise and a low-frequency timing component: yes. The logic is a few lines of indicators, the signals are sparse and explainable, and it will not churn inside a portfolio.
- As the main strategy on a single stock: no. The sample is too small, holding periods are long (Ping An Bank held once for almost three years), drawdowns are deep (61.6%), and costs are not negligible (0.22 pp a year).
- It answers "stock versus index", not "index timing": the CSI 300 closed one trade in seven years, because an index-to-index ratio barely moves.

**Does it have potential?**

- Signal frequency is not the dead end: the band is the strongest switch, with dev 1.0 / 1.5 / 2.0 giving 14 / 4 / 1 median buys — the rule can be tuned into a statistically usable density.
- The real structural limit is the ratio definition and the holding period: a price ratio smoothed this way deviates rarely, and when it does trigger the move is often already underway, which means long holds and deep drawdowns.
- The out-of-sample +6.30% is not evidence of potential: only two years, 57.9% of stocks never traded, the sample is too thin.
- Verdict: worth reworking, not worth shipping as is.

**Next steps** (in order of cost-effectiveness)

1. Run a rolling test first: split 2020-2026 into six walk-forward segments and check whether the signal count and CAGR are stable year by year — a single split says nothing about robustness.
2. Then tune the density: set dev to 1.0, or switch the ratio to a return ratio, and get the trade count above 30; as frequency rises, fees take a larger share, so re-check costs on the same basis.
3. Add a time stop: `st_p` is only a fixed-percentage stop and cannot cap a three-year hold; a maximum holding period is the most direct cut against drawdowns like the 61.6% one.
4. Change the usage: single stocks are too sparse; use the portfolio layer (PF / SE) to stack signals across stocks, which is usually more effective than tuning a single stock further.
5. Rerun with your own fees and slippage before using it: at 1.5σ the fee drag is already visible, and slippage is not included.

The component implementations used in this article are published in hikyuu_hub for reference: <https://github.com/fasiondog/hikyuu_hub>

*This article is for quantitative strategy research and educational exchange only and does not constitute investment advice. Investing involves risk; investors should judge independently based on their own circumstances and bear the corresponding risks.*

**Hikyuu Quant Framework is an open-source quantitative trading research framework based on C++/Python**, providing high-performance infrastructure for quant enthusiasts and professionals. Project repositories:

* <https://github.com/fasiondog/hikyuu.git>
* <https://gitee.com/fasiondog/hikyuu.git>
* <https://gitcode.com/hikyuu/hikyuu.git>
