# Factor Analysis Report

`hikyuu.draw.report` is a pure Python visualization report layer for factor analysis, inspired by the report layout of [AlphaPurify](https://github.com/eliasswu/AlphaPurify). It composes the results of the existing hikyuu factor/selector/attribution/performance capabilities into static charts shown inline in a notebook.

Design principle: **reuse the existing capabilities, do not reinvent**. The factor storage, the normalization/neutralization, the multi-factor composition, the IC/ICIR, the cross-section scoring, the layered grouping, the attribution regression and the performance statistics are all carried by the existing C++ core; the report layer only does the light reshaping from the results to the chart data, and draws through the `hikyuu.draw` primitives (`Indicator.plot`, `create_figure`, ...) with zero new plotting dependencies; neither the C++ core nor the existing Python interfaces are touched.

```python
from hikyuu.draw.report import (FactorICReport, LayerReturnReport, AttributionReport,
                                FactorAnalysisReport, save_png)
```

The examples below assume `from hikyuu import *` and a prepared context (`stocks`, `query`, `ref_stk`, ...); see `hikyuu/examples/notebook/en/011-FactorReport.ipynb` for a complete runnable sample.

## FactorICReport: the IC/ICIR report

It takes a `MultiFactorBase` (calling its `get_ic()` / `get_icir()`, with `set_param("save_all_factors", True)` enabled), a `Factor` (the factor input subject), or any IC series (the ICIR panel is then unavailable) and composes the AlphaPurify-style single-column IC sheet with seven panels: the IC series with the rolling mean and the mean line, the cumulative IC, the ICIR, the IC self-correlation, the IC Q-Q graph, the monthly IC heatmap and the IC statistics heatmap (mean/std/skew/kurt/t/p). When the IC series uses an overlapping forward-return window (`ic_n > 1`), `ic_stats` deflates the naive t statistic by `sqrt(ic_n)` before deriving p, so overlapping observations are not treated as independent; `FactorICReport` resolves the window from the factor's configured `ic_n` (or an explicit `ic_n`).

```python
mf = MF_EqualWeight([MA(CLOSE(), n=5), MA(CLOSE(), n=10)], stocks, query, ref_stk)
mf.set_param("ic_n", 5)
mf.set_param("save_all_factors", True)   # get_ic() needs the saved cross-section factors

rep = FactorICReport(mf, ic_n=0, ir_n=10, name="MA factor")
figs = rep.show(rolling_n=20, acf_lags=20)   # returns the Figure list, inline in the notebook

# Pass a Factor directly (or an Indicator), both need stocks + query as the context
factor = Factor("ROC5", ROC(CLOSE(), n=5), "DAY")
rep = FactorICReport(factor, ic_n=5, stocks=stocks, query=query, ref_stk=ref_stk)
```

A `Factor` source, or an `Indicator` given together with `stocks` + `query` (an optional
`ref_stk` sets the reference security of the date alignment), is treated as a factor input: the
`Indicator` is first wrapped directly into a `Factor` (`Factor(name, indicator,
ktype=query.ktype)`), then both are resolved into a single-factor `MF_EqualWeight`
(`save_all_factors=True`) to compute the IC/ICIR, matching the equivalent
`MF_EqualWeight([formula], stocks, query, ref_stk, ic_n, ...)`; the default forward window of a
`Factor`/`Indicator` input is 1 when `ic_n=0`. An `Indicator` passed without `stocks`/`query`
keeps being consumed as a plain IC series.

## LayerReturnReport: the layered-portfolio return report

It takes the backtest results of the layered portfolios (assembled with `SCFilter_IgnoreNan` + `SCFilter_Group` + `SE_MultiFactor2` + `PF_Simple`) and composes the layer return sheet: the layered cumulative NAV, the cumulative long-short return, the optional turnover panel, the monthly long-short return heatmap and the layer statistics heatmap (annualized return/std, Sharpe, Sortino, Calmar, max drawdown, win rate).

```python
# One portfolio per group: the first layer (group_index=0) is the top-score long side,
# the last one is the bottom-score short side
layers = {}
for i in range(n_group):
    tm = crtTM(Datetime(201801020000), 1000000)
    # an explicit filter replaces SE_MultiFactor2's default SCFilter_IgnoreNan, so chain it with |
    se = SE_MultiFactor2(mf, filter=SCFilter_IgnoreNan() | SCFilter_Group(n_group, i))
    proto = SYS_Simple(sg=SG_Cycle(), mm=MM_Nothing())
    for stk in stocks:
        se.add_stock(stk, proto)
    PF_Simple(tm=tm, af=AF_EqualWeight(), se=se).run(query)
    layers[f"G{i + 1}"] = tm

rep = LayerReturnReport(layers, dates=query, name="MA factor")  # turnover=... adds the turnover panel
figs = rep.show()
```

The `layers` values support two forms:

- **TradeManager**: the NAV curve is extracted through `get_funds_list(dates)` flow-adjusted
  (`net_assets / total_base`, the same caliber as `tm_performance`); `dates` takes a `Query`
  (resolved through the sh000001 daily bars), a hikyuu `DatetimeList`, python `datetime`/`date`,
  a pandas `DatetimeIndex` and similar sequences
- **Series** (any form accepted by `to_series`): treated as NAV by default (`is_nav=True`,
  normalized to the first value) or as the per-period returns with `is_nav=False`; the shared
  `dates` also aligns the dateless series layers

Other optional parameters: `top` / `bottom` (the long/short layers, a name or an index, the
first and last layer by default), `names` (the layer names for a list/tuple input), `turnover`
(adding the turnover panel), `ann_days` (the annualization periods per year, 244 by default for
daily bars; pass the matching period count for weekly/monthly data — `FactorAnalysisReport`
derives it from `query.ktype`),
`updown_scheme` (the up/down color scheme, "intl" for the international convention by default
or "cn" for the A-share red-up/green-down one), `short_layers` (the name list of the real
short-book layers: in the spread only the `bottom` side depends on it — a short book contributes
its own returns and a long book contributes the negated ones — while the `top` side always
contributes its own returns) and `name` (the sheet title). The `prepare()`
result is reused by repeated `show()` / `render()` calls.

## FactorAnalysisReport: the one-click single-factor analysis

It takes one single factor (a `Factor`, or an `Indicator` given together with `stocks` + `query` and wrapped directly into a `Factor`; a `MultiFactorBase` or any IC series remains supported) and performs the IC/ICIR
diagnostics, the optional layered-portfolio playback and the concluding verdict with the usage
suggestion in one call. Three sheets are composed:

- **IC Sheet**: the seven-panel IC/ICIR diagnostics reused from `FactorICReport`
- **Layer Return Sheet** (when `stocks` + `query` are given): the score-group portfolios are
  assembled and played back internally (`SCFilter_IgnoreNan` + `SCFilter_Group` + `SE_MultiFactor2` + `PF_Simple`)
  and reused from `LayerReturnReport`
- **Conclusion Sheet**: combines the four evidence points (the IC significance (p), the ICIR
  strength, the layer-return monotonicity (the rank corr) and the long-short return) into a
  four-level verdict (strong / effective / weak / neutral), a direction
  (positive / negative / none) and a usage suggestion

```python
mf = MF_EqualWeight([MA(CLOSE(), n=5)], stocks, query, ref_stk)
mf.set_param("save_all_factors", True)

rep = FactorAnalysisReport(mf, stocks=stocks, query=query, n_groups=5, name="MA factor")
figs = rep.show()   # returns [IC Sheet, Layer Return Sheet, Conclusion Sheet] and prints
                    # the localized conclusion text
print(rep.conclusion_text())   # the conclusion text is also available separately

# Use a Factor as the input subject (an Indicator works too, wrapped into a Factor;
# stocks + query are required)
factor = Factor("ROC5", ROC(CLOSE(), n=5), "DAY")
rep = FactorAnalysisReport(factor, stocks=stocks, query=query, ref_stk=ref_stk,
                           n_groups=5)
```

A `Factor` / `Indicator` factor input requires both `stocks` and `query` (`ref_stk` is optional,
defaulting to the merged trading calendar of the stocks); it is resolved into a single-factor
`MF_EqualWeight` (`save_all_factors=True`) and then runs the same IC/ICIR, layer playback and
verdict paths as a multi-factor input, matching the equivalent
`MF_EqualWeight([formula], stocks, query, ref_stk, ic_n, ...)`. The `Factor` ktype must match
`query.ktype`, and a null / formula-less `Factor` raises `ValueError` at construction. When
`ic_n=0` the default forward window of a `Factor` / `Indicator` input is 1 (a `MultiFactorBase`
input keeps using its configured `ic_n`); an `Indicator` without `stocks`/`query` stays a plain
IC series; the sheet title defaults to the `Factor` / `Indicator` name.

**Backtest caliber**: the playback runs on the factor's reference dates (the reference stock's
own dates when set, so a reference-stock suspension is skipped instead of becoming an empty
selection; when no reference stock is set, the superimposed stock calendar
`StockManager.get_trading_calendar(stocks, query)`, matching the factor's reference calendar)
and trades with the next-day delay (`trade_on_close=False`). The default is **long-only** — the
n groups each hold an equal-weight long portfolio and the "long-short (LS)" return stays
synthetic. `short=True` supports a real long-short book: the group opposite to the long side
(the bottom-score group for a positive factor, the top-score group for a negative one)
additionally plays back a **real short book** (`SG_CycleShort` emits a sell signal on the
rebalancing days; the short is opened on entry and not pyramided; the members leaving the group
are covered by the zero-quota clearing; `support_borrow_stock` is enabled internally on the
short sub-systems and the portfolio), and the spread becomes the long book plus the opposite real
short book. The spread is oriented along the conclusion direction: the long side is the
top-score group for a positive factor and the bottom-score group for a negative one; without a
real short book the spread is the long side minus the opposite long book, with `short=True` it
is the long book plus the opposite real short book, so the spread and the usage suggestion
always agree. The accounts use `TC_Zero()` by default (no trading fees or borrowing cost); pass
`cost_func` (e.g. `TC_FixedA()`) to charge the fees defined by the cost model. The playback
does not enable daily margin settlement (`margin_accounting=False`), so securities lending
interest is never billed: passing `TC_MarginInterest` here only applies its inner trade cost
model and ignores its interest rates. Also note that the `short=True` real short book plays back on `PF_Simple` Mode B, where the engine skips net-short sub-account quota calibration: its holdings can deviate from the target score group in some windows or with a large `adjust_cycle`, so the long-short (LS) curve is an **approximate playback**. The conclusion dict then carries `short_holding_match` (mean Jaccard overlap between held shorts and the target group) and `short_exposure` (mean short market value / net assets, near 1 for a fully invested short book), also shown in the conclusion metric lines. The diagnostic target group is recomputed with the report's `query`, `stocks` and `mf_recover_type` (matching the playback caliber rather than the factor's own construction parameters); with `trade_on_close=False` the sub-system fills at the open of the reference date r+1 after the rebalancing date r and the parent mirrors it in the same open stage, so the holdings at date d are compared with the target of the latest rebalancing date not later than d-1 (dates before the first non-empty target are skipped). An empty playback group (e.g. a no-data stock in the universe leaves one group empty, or the whole query window stays inside the indicator warmup so that no group trades at all) raises `ValueError` in `prepare()` so that a flat 0%-return empty layer is never mistaken for a real backtest result. The layer annualized-return line always lists the long layers from the highest-score group to the lowest-score group, and the real short book's annualized return is shown on its own line with its layer name. The monotonicity evidence always counts the long
layers only; in the short mode the suggestion is phrased as "long the top-score group and
short the bottom-score group" for a positive factor (and the reverse for a negative one).

The scoring rules (one point each): the IC t-test is significant (finite p with 0 <= p < 0.05;
when the IC uses an overlapping window `ic_n > 1`, the naive t is deflated by `sqrt(ic_n)`
before deriving p, and `factor_verdict` accepts `ic_n` to recompute p from an unadjusted
`ic_stats` result), finite IR with |ICIR| >= 0.3, the layer annualized returns are monotonic
along the score direction (|rank corr| >= 0.5 and the correlation sign agrees with the IC
direction; at least three layers are needed, and with exactly three layers the adjacent order
must be monotonic along the direction and not all equal — a single adjacent swap already yields
|rank corr| = 0.5 and does not count) and the long-short annualized return is positive and finite. With
layer evidence (at least 2 layer returns and/or the long-short statistics): the full score (4) ->
strong, 3 -> effective, 2 -> weak, otherwise neutral; IC only: 2 points -> effective, 1 point ->
weak, otherwise neutral. The direction follows the finite IC mean sign (zero or non-finite mean
yields none): positive means the higher scores earn the higher returns; only `strong` / `effective`
verdicts carry a directional suggestion (the positive factor suggests its direction, a negative
factor suggests the inverse usage or negating the factor), `weak` gives refinement advice and
`neutral` is not recommended. When the direction is none (including
missing IC data) it is unknown, so neither the IC points nor the monotonicity point can be
earned and the layer-only evidence stays neutral. Without `stocks`/`query` the layer playback is skipped and the verdict
relies on the IC evidence only; the threshold constants (`P_THRESHOLD` / `ICIR_THRESHOLD` /
`MONO_THRESHOLD`) and `factor_verdict` are independently reusable (`from hikyuu.draw.report
import P_THRESHOLD, ICIR_THRESHOLD, MONO_THRESHOLD, factor_verdict`).

Other optional parameters: `short` (whether to build the real short book, False by default),
`n_groups` (the group count, 5 by default; must not exceed the stock universe size),
`init_cash` (the initial cash of each group
portfolio, 1000000 by default), `ic_n` / `ir_n` (forwarded to `FactorICReport`), `adjust_cycle` /
`adjust_mode` (the rebalancing parameters forwarded to `PF_Simple`, 1 and "query" by default),
`cost_func` (the trade cost model of the layer accounts, None keeps `TC_Zero()`),
`ref_stk` (the reference security of the date alignment for a `Factor` / `Indicator` input, the merged trading calendar of the stocks by default), `mf_recover_type` (the recovery type of MF scoring in the layer playback, `None` by default
following `query.recover_type`; MF scoring may use forward adjustment while SYS trading backtests
should not, so pass this parameter to specify the MF recovery independently of the trading query),
`ann_days` (the annualization periods per year of the layer statistics, `None` by default to
derive it from `query.ktype`: 244 daily, 52 weekly, 12 monthly, 4 quarterly, 2 half-yearly, 1
yearly, and the bars per 4-hour A-share session for intraday bars; a positive int overrides it),
`updown_scheme` (the up/down color scheme) and `name` (the sheet title, defaulting to the
factor name).

Separating the two recovery settings (`SYS` order fills should avoid forward adjustment to prevent
look-ahead bias, while `MF` factor scoring may use forward-adjusted prices for continuity):

```python
# Unadjusted trading query for SYS fills + explicit forward-adjusted MF scoring
query = Query(Datetime(20110101), Datetime(20120101), Query.DAY, Query.NO_RECOVER)
rep = FactorAnalysisReport(mf, stocks=stocks, query=query,
                           mf_recover_type=Query.FORWARD).prepare()
```

The report never rewrites `query`: if `query` itself is `FORWARD` / `EQUAL_FORWARD`, trading runs on
that query as given and triggers the engine's look-ahead bias warning. `mf_recover_type` only
affects MF scoring in the built-in layer playback; the IC panel always uses `query` as given.

## AttributionReport: factor and part attribution reports

It takes the result of `compute_attribution` / `run_attribution` (or a plain dict with the same fields) and composes the attribution sheet. `mode` accepts `"auto"` (default), `"factor"` and `"part"`:

- **Factor view** (`mode="factor"`): the contribution breakdown (the per-factor static/timing stacked bars plus Specific/Execution/Residual), the weighted exposure correlation heatmap, the optional cumulative pure-alpha curve and the identity summary text.
- **Part view** (`mode="part"`): the execution-segment contribution aggregated by system part (SG/MM/ST/TP/PG/SP, ...), with a dotted line for the execution total; the six loss tiers (`rule_given` is the irreducible bound); the part stability ranking and diagnostic summary. When a gate fails, the summary marks it "diagnostic only".
- **`mode="auto"`**: picks the part view when there are no `factor_rows` but `exec_rows` or `loss_tiers` are present, otherwise the factor view.

```python
from hikyuu.analysis.attribution import AttributionOptions, compute_attribution, run_attribution

# Factor segment (provide factor_input_dir)
options = AttributionOptions(run_dir, market_data_dir, factor_input_dir=factor_input_dir)
result = compute_attribution(options)
rep = AttributionReport(result, name="demo",
                        alpha={"portfolio": tm_nav, "benchmark": benchmark_nav})  # alpha is optional
figs = rep.show()

# Execution / part segment
exec_result = run_attribution(run_dir)
figs = AttributionReport(exec_result, mode="part", updown_scheme="cn").show()
```

`alpha` applies to the factor view only and accepts a `{"portfolio": ..., "benchmark": ...}` dict (NAV series,
`alpha_is_nav=True` by default; per-period returns with `alpha_is_nav=False`) or a series of
the per-period excess returns; the summary panel also shows the `period_start`/`period_end`
window of the result object and warns when `rows_consistent` is False.

The attribution result is duck-typed, the report package does not import the plugin package; with the plugin absent, a plain dict carrying the same field names works as well. Complete runnable examples: `hikyuu/examples/notebook/en/012-AttributionPart.ipynb`, `013-AttributionFactor.ipynb` and `014-AttributionCombined.ipynb` (both views of one result).

## The color scheme

The return-like panels (the gain/loss colors and the return heatmap colormap) follow the international convention of AlphaPurify by default (gains in green, losses in red). The scheme is a per-report parameter, switched through `updown_scheme` at construction to the A-share "red up, green down" convention:

```python
figs = LayerReturnReport(layers, dates=query, updown_scheme="cn").show()
rep = AttributionReport(result, updown_scheme="cn")
```

`updown_scheme` only affects the report instance it is given: `"intl"` (default, gains in green, losses in red, the RdYlGn heatmap colormap) or `"cn"` (red up, green down, the RdYlGn_r colormap); an unknown value raises ValueError at construction. The monthly long-short return heatmap and the layer statistics heatmap of the layer sheet both use that colormap; the IC panels and the attribution correlation matrix are not up/down metrics and keep the fixed RdYlGn colormap.

## Exporting PNG

`show()` returns the list of the composed figures (one Figure per sheet today, so
`fig = rep.show()[0]`); `save_png` accepts a single `Figure` as well as a list:

```python
figs = rep.show()
save_png(figs, "./output", prefix="ic_", dpi=120)   # returns the saved file paths
```

## Notes

- The reports require the matplotlib draw engine; on another engine they print a hint and skip
- Empty inputs or missing data render a placeholder panel instead of raising
- Figures stay open: close them with `matplotlib.pyplot.close(fig)` / `plt.close("all")` when
  rendering in a loop or a script
- All inputs are normalized into plain python structures through the helpers of the
  `hikyuu.draw.report.normalize` submodule (`to_series`, ...)
- The panels without a draw primitive (the matrix heatmap, the Q-Q plot, the autocorrelation)
  degrade to direct calls on the axes
- The on-chart text (panel titles, legends, placeholders) is fixed English (the
  AlphaPurify style); console messages follow the language localization
