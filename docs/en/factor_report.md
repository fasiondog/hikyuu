# Factor Analysis Report

`hikyuu.draw.report` is a pure Python visualization report layer for factor analysis, inspired by the report layout of [AlphaPurify](https://github.com/eliasswu/AlphaPurify). It composes the results of the existing hikyuu factor/selector/attribution/performance capabilities into static charts shown inline in a notebook.

Design principle: **reuse the existing capabilities, do not reinvent**. The factor storage, the normalization/neutralization, the multi-factor composition, the IC/ICIR, the cross-section scoring, the layered grouping, the attribution regression and the performance statistics are all carried by the existing C++ core; the report layer only does the light reshaping from the results to the chart data, and draws through the `hikyuu.draw` primitives (`Indicator.plot`, `create_figure`, ...) with zero new plotting dependencies; neither the C++ core nor the existing Python interfaces are touched.

```python
from hikyuu.draw.report import FactorICReport, LayerReturnReport, AttributionReport, save_png
```

The examples below assume `from hikyuu import *` and a prepared context (`stocks`, `query`, `ref_stk`, ...); see `hikyuu/examples/notebook/en/011-FactorReport.ipynb` for a complete runnable sample.

## FactorICReport: the IC/ICIR report

It takes a `MultiFactorBase` (calling its `get_ic()` / `get_icir()`, with `set_param("save_all_factors", True)` enabled) or any IC series (the ICIR panel is then unavailable) and composes the AlphaPurify-style single-column IC sheet with seven panels: the IC series with the rolling mean and the mean line, the cumulative IC, the ICIR, the IC self-correlation, the IC Q-Q graph, the monthly IC heatmap and the IC statistics heatmap (mean/std/skew/kurt/t/p).

```python
mf = MF_EqualWeight([MA(CLOSE(), n=5), MA(CLOSE(), n=10)], stocks, query, ref_stk)
mf.set_param("ic_n", 5)
mf.set_param("save_all_factors", True)   # get_ic() needs the saved cross-section factors

rep = FactorICReport(mf, ic_n=0, ir_n=10, name="MA factor")
figs = rep.show(rolling_n=20, acf_lags=20)   # returns the Figure list, inline in the notebook
```

## LayerReturnReport: the layered-portfolio return report

It takes the backtest results of the layered portfolios (assembled with `SCFilter_Group` + `SE_MultiFactor2` + `PF_Simple`) and composes the layer return sheet: the layered cumulative NAV, the cumulative long-short return, the optional turnover panel, the monthly long-short return heatmap and the layer statistics heatmap (annualized return/std, Sharpe, Sortino, Calmar, max drawdown, win rate).

```python
# One portfolio per group: the first layer (group_index=0) is the top-score long side,
# the last one is the bottom-score short side
layers = {}
for i in range(n_group):
    tm = crtTM(Datetime(201801020000), 1000000)
    se = SE_MultiFactor2(mf, filter=SCFilter_Group(n_group, i))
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
(adding the turnover panel), `ann_days` (the annualization days, 244 by default),
`updown_scheme` (the up/down color scheme, "intl" for the international convention by default
or "cn" for the A-share red-up/green-down one) and `name` (the sheet title). The `prepare()`
result is reused by repeated `show()` / `render()` calls.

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
