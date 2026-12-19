---
layout: post
title: "Three Portfolio (PF) Modes Explained: An RSI + IBS Mean-Reversion Example"
date: 2026-12-20
lang: en
tags: [Strategy, Portfolio]
summary: Run RSI mean reversion and IBS mean reversion as two SYS side by side, and walk through what PF_ModeA / PF_ModeB / PF_ModeC each do, where their defaults differ, and which one to pick.
---

## 1. Why This Article

Once a single-instrument strategy runs, the next step is usually to run several strategies together. In Hikyuu that is the job of **PF (Portfolio)**, which ships three presets: `PF_ModeA / PF_ModeB / PF_ModeC`.

The three names look alike and their parameters are almost identical, but their semantics differ a lot — and so do the results they produce. This article uses the smallest runnable sample — **RSI mean reversion + IBS mean reversion as two SYS, the same stock list, the same initial capital** — to lay out the mechanics, the usage and the fit of each mode.

## 2. Understanding the PF Design: Why Portfolio Logic Deserves Its Own Layer

Most backtesting frameworks work like this: you write a strategy, pick instruments, compute weights and place orders inside its `next()` / `on_bars()`, and the way instruments are combined lives in that strategy code. That shape only ever describes **one** combination — selection logic and money-splitting logic sit side by side, so changing the combination means going back into the strategy code, often substantially.

Behind this sits a difference in what each framework is for: some are local execution engines, some are cloud strategy platforms, some are trading terminals; portfolio-layer abstraction is partly built in some of them and left to the user in others. It is not a question of capability, but of where the boundary is drawn.

**One point has to be made very clear: these frameworks are built for instruction execution — programmatic trading — which is not the same thing as strategy research.** What they are good at is getting orders to the market, managing accounts and positions, connecting to trading interfaces and matching fills: execution work. How a strategy thinks, how it is combined, how the money is split is research work, and it is almost entirely left to the user.

**Hikyuu sits at the other end: it leans towards strategy algorithms, not programmatic trading.**

What it sets out to do is turn an idea into a verifiable backtest result as fast as possible — to make "research" itself smooth. So the portfolio, the capital allocation and the performance evaluation, the research stages, are first-class citizens in Hikyuu rather than something users assemble themselves:

- **PF is an object in its own right**, not a function inside a strategy
- **SE decides who gets picked, AF decides how the money is split, the mode decides how orders land in the account** — each of the three is replaceable
- Swap the AF and the portfolio semantics change immediately; swap the SE and the selection logic changes immediately; swap the mode and the way funds land changes immediately — with not a single line of strategy code touched

### "Leaning towards strategy algorithms" does not mean "ignoring real trading rules"

This is an easy misunderstanding, so let me be explicit: Hikyuu keeps real books; it just does not connect to a broker.

Every detail that affects how credible a backtest is gets dedicated treatment:

| Rule | How Hikyuu handles it |
| --------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Trading costs** | Cost models such as `TC_FixedA2017` cover commission, the ¥5 minimum commission, stamp duty and transfer fees, and come in three versions frozen by year — `TC_FixedAPre2015 / TC_FixedA2015 / TC_FixedA2017` — so a given year's market is backtested with that year's rules |
| **Order delay** | `buy_delay` / `sell_delay` default to `True`: the signal fires on one bar and the fill happens at the next bar's open, avoiding the hidden look-ahead of "compute the signal on today's close and fill at today's close" |
| **Slippage** | A dedicated `SlippageBase` class supports fixed-percentage and normally distributed random slippage (optionally adverse-only); the fill price is rounded to the tick size and clamped into the day's [low, high] |
| **Limit-up/down, suspension** | `can_trade_when_high_eq_low` marks one-price bars as untradeable; an order leg blocked by a suspension is retried at the next tradeable open instead of filling at a stale price |
| **Shorting / margin** | The `support_borrow_stock` switch controls short opening; an order is rejected outright when margin is insufficient rather than shrunk |
| **Rebalance timing** | `trade_on_close` chooses close-of-day or next-open execution, selling before buying so both sides share one price basis |
| **Turnover** | Rebalancing turnover is tracked separately; fills delayed by suspension are not counted |

So Hikyuu **is not the kind of backtest where "the signal is right, so the fills can be whatever"** — that is a fundamental difference from vectorised tools that prioritise speed and do not bother replicating fill details. On the contrary, it turns those trading rules into **replaceable components** (costs, slippage, environment and conditions are all independent `TC_* / SP_* / EV_* / CN_*`), so you can keep real books and still dial freely between "as realistic as possible" and "as fast as possible".

In one sentence: **Hikyuu makes sure the books are right; it does not care who you send them to.**

The two kinds of tools are not substitutes but a division of labour. Connecting to a broker and running live money is the execution framework's job; trying strategies over and over, comparing combinations and reading backtest results is the research tool's job. It is just that many people do research with an execution tool's knife.

## 3. The Three Parts of a PF

A PF is usually assembled from three pieces:

- **SE (Selector)**: who gets a seat at the table on rebalancing day
- **AF (AllocateFunds)**: once selected, how the money is split
- **A set of subsystems (SYS)**: which SYS runs on which instrument

The core difference between the three modes comes down to one sentence: **how the buy/sell orders from the subsystems finally land in the parent account**.

| Mode | Factory | One-line description |
| ---------------- | ----------------------------------- | -------------------------------------------------------------------------- |
| **A Signal aggregation** | `PF_SignalAggregate` / `PF_ModeA` | Subsystems only emit signals; the parent account places orders to the target position |
| **B Fund allocation** | `PF_Simple` / `PF_ModeB` | The parent allocates a quota to each subsystem, which runs in its own shadow account (FOF/MOM style) |
| **C Shared account** | `PF_WithoutAF` / `PF_ModeC` | All subsystems share the parent account's single `TradeManager`; whoever has a signal places the order |

### A distinction that is often blurred: splitting by "strategy" or by "instrument"

Functions like `portfolio_optimizer` in many quant tools do **instrument-level capital allocation**: you feed in a list of tickers, and min-variance, risk parity or max-Sharpe hands back "10% in this stock, 8% in that one". It answers **how one pot of money is spread across instruments**.

What Hikyuu's AF splits is not instruments but **subsystems (SYS)**. The documentation is explicit: the AF operates on "a set of subsystems", while the position size of a single security belongs to `MM` (money management) — **MM and AF have separate duties**:

| Layer | What it controls | Operates on |
| -------- | ---------------------- | -------------- |
| **MM** | How much a single system buys | A single `Stock` |
| **AF** | How much quota each subsystem gets | A set of subsystems |

That separation has a very practical consequence: **two SYS can run completely different selection and trading logic without interfering, meeting only at the "split the money" layer.** Instrument-level weight optimisation, by contrast, assumes every instrument shares one logic — you can tune the weights, but you cannot have this batch of instruments run RSI and that batch run IBS, and you certainly cannot have two systems express independent buy/sell intentions for the same stock.

Put another way, Hikyuu supports both allocation relationships:

- **Case one: one strategy, money split across instruments** — pure asset allocation
- **Case two: one instrument, several strategies, each with its own money** — this is the real difference

Which relationship you get is decided by how the SE is wired:

```python
# Case one: one strategy, RSI, over many instruments -- splitting by instrument
se = SE_Fixed()
se.add_stock_list(stk_list, sys_rsi)      # one SYS, a whole list of instruments

# Case two: the same list, RSI and IBS at once -- splitting by strategy
se = SE_Fixed()
se.add_stock_list(stk_list, sys_rsi)      # this SYS takes this list
se.add_stock_list(stk_list, sys_ibs)      # another SYS takes the same list
```

Case two is the configuration this article uses. Note that `add_stock_list` is called twice over overlapping instruments — **the same stock now has two subsystem instances**, each running independently, with the AF deciding how much quota each gets.

The L1 output in the documentation shows the distinction at a glance:

> L1 system-level allocation: subsystem context → weights `{System: weight}`

The weights are keyed by **`System`**, not by `Stock`. In other words PF allocates "how much money this system gets", not "what percentage this stock gets". Which stocks that money ends up buying, and how many shares, is up to the system's own MM.

## 4. Shared Skeleton: The Code All Three Modes Reuse

To keep the three test scripts focused on the mode differences, pull out what all three need — the same instruments, the same SE, the same capital.

```python
from hikyuu import (load_hikyuu, get_stock, get_part,
                    crtTM, Query, Datetime, TC_FixedA2017,
                    SE_Fixed)

HUB_NAME = "dev"  # change this to your own hub name

options = {
    "stock_list": ["sz000001", "sz000002", "sh600000", "sh600036",
                   "sh601318", "sz002465", "sh600519"],
    "ktype_list": ["day"],
    "load_history_finance": False,
    "load_weight": True,
    "start_spot": False,
    "spot_worker_num": 1,
}
load_hikyuu(**options)

stk_list = [get_stock(code) for code in options["stock_list"]]

start_date = Datetime(20180101)
tm = crtTM(start_date, init_cash=1000000, cost_func=TC_FixedA2017())

# take the two single-instrument SYS as subsystems
sys_rsi = get_part(f"{HUB_NAME}.sys.RSI均值回归")
sys_ibs = get_part(f"{HUB_NAME}.sys.IBS均值回归")

# SE: attach the same instrument list to both SYS
se = SE_Fixed()
se.add_stock_list(stk_list, sys_rsi)
se.add_stock_list(stk_list, sys_ibs)
```

`se.add_stock_list` is called twice here, which is case two above: the same instrument list is covered by both the RSI and the IBS SYS, so every stock carries two independent subsystem instances. This is exactly the setting that exposes the differences between the three modes — they treat "two subsystems on one instrument" completely differently.

## 5. Mode A: Signal Aggregation, Subsystems as Pure Signal Sources

```python
from hikyuu import PF_ModeA, AF_EqualWeight

af = AF_EqualWeight()
pf = PF_ModeA(tm=tm, se=se, af=af, adjust_cycle=1)
pf.set_param("ref_stk", get_stock("sh000300"))
pf.name = "ModeA_信号聚合_RSI_IBS"

pf.run(Query(start_date))
pf.tm.tocsv(".")
pf.performance()
```

![Mode A signal-aggregation performance](images/pf_mode_a_fig0.png)

**What it does**: on every rebalancing day the parent account asks each subsystem — do you want to buy or sell right now? All the "want to buy" instruments are aggregated into a single **target position**, which the parent account then moves to in one go, using the target weights computed by the AF. The subsystems never place real orders and never hold real shares; they only contribute signals.

With RSI and IBS: if both want to buy the same stock, the parent account treats it as one target to buy (with the weight set by the AF); if only one wants to buy, the weight is halved. **The two subsystems' signals dilute or reinforce each other, and the parent account only ever sees the combined target position.**

**When to use it**:

- You have several single-instrument signal systems and want to know how they perform **together** as one strategy
- What you care about is "the overall curve after stacking the signals", not "how much each subsystem earned on its own"
- You do not want the subsystems' money management (MM) to influence the final position — in mode A the MM is bypassed and the target position is computed by the AF

## 6. Mode B: Fund Allocation, Each Subsystem Is a Sub-Fund

```python
from hikyuu import PF_ModeB, AF_EqualWeight

af = AF_EqualWeight()
pf = PF_ModeB(tm=tm, se=se, af=af,
              adjust_cycle=1, adjust_mode="query",
              delay_to_trading_day=True, trade_on_close=True,
              sell_at_not_selected=True)
pf.set_param("ref_stk", get_stock("sh000300"))
pf.name = "ModeB_资金分配_RSI_IBS"

pf.run(Query(start_date))
pf.tm.tocsv(".")
pf.performance()
```

![Mode B fund-allocation performance](images/pf_mode_b_fig0.png)

**What it does**: on every rebalancing day the AF gives each selected subsystem a **quota** (equal weight here, `AF_EqualWeight`). Each subsystem then runs inside its own **shadow account** according to that quota — first a quota calibration (trim the over-allocated, top up the under-allocated), after which the parent account passes the subsystem's actual buy/sell orders through.

With RSI and IBS: each gets its own quota and **runs in its own little ledger**, without interfering with the other. The parent account only merges the mirror orders from the two ledgers and executes them.

**When to use it**:

- You want **FOF/MOM**-style capital allocation: every subsystem is a sub-fund and gets money by weight
- You care about "each subsystem's own P&L contribution" and need a clean quota boundary
- You want a more sophisticated AF (say `AF_FixedWeight`, or allocation by momentum) for strategy-level asset allocation

**Pay special attention to `sell_at_not_selected`**: in mode B it defaults to `True`, meaning "a subsystem not selected on a rebalancing day is force-liquidated". This is the default aligned with the old `SimplePortfolio`, and it must be checked explicitly when switching modes.

## 7. Mode C: Shared Account, Stacking Two SYS on One Account

```python
from hikyuu import PF_ModeC

pf = PF_ModeC(tm=tm, se=se,
              adjust_cycle=1, adjust_mode="query",
              delay_to_trading_day=True, trade_on_close=True,
              sys_use_self_tm=False,
              sell_at_not_selected=False,
              keep_watch_force_sell=False)
pf.set_param("ref_stk", get_stock("sh000300"))
pf.name = "ModeC_共享账户_RSI_IBS"

pf.run(Query(start_date))
pf.tm.tocsv(".")
pf.performance()
```

![Mode C shared-account performance](images/pf_mode_c_fig0.png)

**What it does**: every subsystem **shares the parent account's single `TradeManager`** directly — no AF allocation, no shadow accounts, no quotas. Whichever subsystem emits a buy signal simply buys with the shared account's money, and the same goes for selling. This is exactly the behaviour of the old `Portfolio` before the refactor.

With RSI and IBS: RSI buys when it wants to, IBS buys when it wants to, and the two systems **compete for one pool of cash**. Whoever fires first spends first; when the remaining cash is short, later buys get rejected. This is the most "raw" of the three modes and the closest to literally stacking two SYS on top of each other.

**When to use it**:

- **Backward compatibility**: if you wrote strategies against the old `Portfolio`, mode C reproduces the old results **without changing a single line**
- You simply want "two SYS sharing one pot of money", with no quota or clearing layer in between
- You want to validate a simple stacking idea quickly, without the complexity of an AF

**Note `sys_use_self_tm=False`**: it makes the subsystems use the parent's TM (the key to a shared account); set it to `True` and the subsystems use their own TM, which behaves differently again.

## 8. Default Differences Across the Modes — Where People Get Bitten

Put the key defaults of the three modes side by side:

| Mode | `trade_on_close` | `sell_at_not_selected` |
| ------------ | ------------------ | ------------------------ |
| A Signal aggregation | `True` | `False` |
| B Fund allocation | `True` | **`True`** |
| C Shared account | `True` | `False` |

**Only mode B defaults `sell_at_not_selected` to `True`.** That means: with the same SE and AF, switching from A to B force-liquidates the subsystems that were not selected; switching from B to C flips the behaviour back. **Changing the mode changes the liquidation behaviour**, so always confirm this parameter explicitly when migrating a strategy between modes.

## 9. How to Choose: A Decision Table

| Your need | Choose |
| ------------------------------------------ | ---------------- |
| Care about "the combined curve of several stacked signals" | **A** |
| Want to hand money to different subsystems by weight (FOF/MOM) | **B** |
| Reproduce an existing old `Portfolio` strategy as-is | **C** |
| Want the subsystems' MM to decide how much to buy | **B** or **C** |
| Want the subsystems' MM bypassed and the position set by AF | **A** |
| Want a sophisticated AF for strategy-level asset allocation | **B** |
| Simple stacking, no intermediate layer | **C** |

## 10. Full Code

The three mode test files run the same instrument list, the same initial capital and the same SE configuration:

- `mode_a_信号聚合_test.py`
- `mode_b_资金分配_test.py`
- `mode_c_共享账户_test.py`

The three performance charts above come from `run_and_plot.py` — replace the trailing `plt.show()` in each script with `matplotlib.use("Agg")` + `savefig` to batch-render without a display; the figure is exactly the one `pf.performance()` pops up.

## 11. Closing Thoughts

None of the three modes is better than the others; they differ in semantics:

- **A** is a **signal combiner** — subsystems emit signals, the PF computes the target position
- **B** is a **capital allocator** — subsystems are sub-funds, the PF grants quotas
- **C** is a **compatibility mode** — subsystems share the account directly, whoever has a signal places the order

With the same RSI + IBS pair, the three modes produce very different equity curves, and the difference is not in the strategy but in how orders land in the account. The worst mistake is picking a mode at random and then not understanding why the results diverge — nine times out of ten it is the `sell_at_not_selected` default.

Run the three snippets above and compare the equity curves of the same instrument list and the same pair of SYS under the three modes; that is worth more than reading ten articles.

---

**Environment**

- Hikyuu 3.0.2
- Python 3.12
- Data: daily bars for 7 instruments (sz000001 / sz000002 / sh600000 / sh600036 / sh601318 / sz002465 / sh600519)
- Backtest range: from 2018-01-01
- Initial capital: 1,000,000; cost function `TC_FixedA2017`
