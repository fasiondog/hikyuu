#!/usr/bin/python
# -*- coding: utf-8 -*-
# cp936
#
# The MIT License (MIT)
#
# Copyright (c) 2010-2026 fasiondog
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

# ===============================================================================
# history:
# 1. 20261221, Added by fasiondog
# ===============================================================================
"""
The IC/ICIR report
"""
from hikyuu.core import Factor, Indicator, Query, htr
from ..drawplot import get_current_draw_engine
from .charts import (MAIN_LINE_COLOR, REF_LINE_COLOR, acf_data, create_sheet, cum_sum,
                     draw_acf, draw_monthly_heatmap, draw_placeholder, draw_qq,
                     draw_stats_heatmap, ic_stats, monthly_mean_matrix, plot_series,
                     qq_data, rolling_mean)
from .normalize import factor_source_name, factor_to_mf, normalize_ic, to_factor


def resolve_ic_window(source, ic_n=0):
    """The effective forward-return window of the IC series (1 when unknown)."""
    if ic_n is not None and ic_n > 0:
        return int(ic_n)
    if source is not None and hasattr(source, "have_param"):
        try:
            if source.have_param("ic_n"):
                n = int(source.get_param("ic_n"))
                if n > 1:
                    return n
        except Exception:
            pass
    return 1


class FactorICReport:
    """The IC/ICIR report: resolves MultiFactorBase.get_ic()/get_icir() results (or any
    plain IC series) into normalized series and composes the report charts.

    A Factor is resolved into a one-factor MF_EqualWeight before the IC is computed;
    an Indicator is treated as a factor formula when stocks and query are given (wrapped
    directly into a Factor), otherwise it is consumed as a plain IC series.

    :param source: MultiFactorBase | Factor | Indicator | any series accepted by normalize_ic
    :param int ic_n: the forward-return window of get_ic (0 uses the configured ic_n;
        for a Factor/Indicator input the default window is 1); the overlap window also
        deflates the IC t statistic before deriving p
    :param int ir_n: the rolling window of get_icir, None skips the ICIR series
    :param name: the sheet title name (defaults to the source name)
    :param stocks: the stock universe of a Factor/Indicator factor input
    :param query: the Query of a Factor/Indicator factor input
    :param ref_stk: the reference security of a Factor/Indicator factor input
    """

    def __init__(self, source, ic_n=0, ir_n=20, name=None, stocks=None, query=None,
                 ref_stk=None):
        if (stocks is None) != (query is None):
            raise ValueError("stocks and query must be provided together")
        if query is not None and not isinstance(query, Query):
            raise TypeError("query must be a hikyuu Query")
        if stocks is not None and len(stocks) == 0:
            raise ValueError("stocks must not be empty")
        if isinstance(source, Factor) and stocks is None:
            raise ValueError("a Factor source requires stocks and query")
        if isinstance(source, Factor) or (isinstance(source, Indicator) and stocks is not None):
            to_factor(source, ktype=query.ktype)
        self.source = source
        self.stocks = stocks
        self.query = query
        self.ref_stk = ref_stk
        self.ic_n = ic_n
        self.ir_n = ir_n
        self.name = name
        self._default_name = factor_source_name(source)
        self._mf = None
        self.ic = None
        self.icir = None

    def _resolve_source(self):
        """Resolve a Factor/Indicator factor input into a single-factor MF; others pass through."""
        src = self.source
        if isinstance(src, Factor) or (isinstance(src, Indicator) and self.stocks is not None):
            if self._mf is None:
                self._mf = factor_to_mf(src, self.stocks, self.query, self.ref_stk,
                                        self.ic_n if self.ic_n > 0 else 1)
            return self._mf
        return src

    def prepare(self):
        """Resolve the ic/icir series into plain python structures."""
        src = self._resolve_source()
        if src is None:
            self.ic = None
            self.icir = None
            return self
        if hasattr(src, "get_ic"):
            self.ic = normalize_ic(src.get_ic(self.ic_n), name="IC")
            if self.ir_n is not None and hasattr(src, "get_icir"):
                self.icir = normalize_ic(src.get_icir(self.ir_n, self.ic_n), name="ICIR")
                # the rolling ICIR indicator carries no dates, inherit the IC ones
                if self.icir["dates"] is None and self.ic["dates"] is not None \
                        and len(self.icir["values"]) == len(self.ic["dates"]):
                    self.icir["dates"] = self.ic["dates"]
        else:
            self.ic = normalize_ic(src)
            self.icir = None
        return self

    def render(self, rolling_n=20, acf_lags=20):
        """Compose the IC sheet as a single-column stack of diagnostic panels.

        The panels: IC with the rolling mean and the red dotted mean line,
        cumulative IC, ICIR, IC self-correlation, Q-Q, the monthly IC heatmap
        and the IC statistics heatmap.

        :param int rolling_n: the rolling-mean window of the IC curve, None disables it
        :param int acf_lags: the maximum lag of the self-correlation panel
        :return: the list of the composed figures ([] when the input is empty)
        """
        if self.ic is None or not self.ic["values"]:
            self.prepare()
        if get_current_draw_engine() != "matplotlib":
            print(htr("FactorICReport requires the matplotlib draw engine, "
                      "current: {}").format(get_current_draw_engine()))
            return []
        ic = self.ic
        if ic is None or not ic["values"]:
            msg = htr("FactorICReport: the IC series is empty, nothing to draw")
            get_param = getattr(self.source, "get_param", None)
            if get_param is not None:
                try:
                    if not get_param("save_all_factors"):
                        msg += htr(' (call set_param("save_all_factors", True) to save the '
                                   'factors)')
                except Exception:
                    pass  # a duck-typed source may not carry the parameter
            print(msg)
            return []

        values = ic["values"]
        dates = ic.get("dates")
        icir = self.icir
        ax_ic, ax_cum, ax_icir, ax_acf, ax_qq, ax_heat, ax_stats = create_sheet(7)

        plot_series(ax_ic, ic, label="IC", color="lightgreen")
        roll = rolling_mean(values, rolling_n)
        if roll is not None:
            plot_series(ax_ic, {"dates": dates, "values": roll},
                        label=f"Rolling {rolling_n} Mean", color=MAIN_LINE_COLOR)
        stats = ic_stats(values, overlap=resolve_ic_window(self._resolve_source(), self.ic_n))
        if stats:
            ax_ic.axhline(stats["mean"], color=REF_LINE_COLOR, linestyle=":", linewidth=2,
                          label="Mean IC")
            ax_ic.legend(loc="upper left")
            ax_ic.text(0.99, 0.99, f"Mean = {stats['mean']:.4f}", transform=ax_ic.transAxes,
                       horizontalalignment="right", verticalalignment="top",
                       color=REF_LINE_COLOR)
        ax_ic.set_title("IC")

        plot_series(ax_cum, {"name": "CumIC", "dates": dates, "values": cum_sum(values)},
                    label="Cumulative IC", color=MAIN_LINE_COLOR)
        ax_cum.set_title("Cumulative IC")

        if icir is not None and icir["values"]:
            plot_series(ax_icir, icir, label="ICIR")
        else:
            draw_placeholder(ax_icir, "no ICIR data")
        ax_icir.set_title("ICIR")

        lags, acf = acf_data(values, acf_lags)
        if lags:
            draw_acf(ax_acf, lags, acf, title="IC Self-Correlation")
        else:
            draw_placeholder(ax_acf, "not enough IC values", title="IC Self-Correlation")

        qq = qq_data(values)
        if qq is not None:
            draw_qq(ax_qq, qq, title="IC Q-Q Graph")
        else:
            draw_placeholder(ax_qq, "not enough finite IC values", title="IC Q-Q Graph")

        monthly = monthly_mean_matrix(dates, values) if dates else None
        if monthly is not None:
            draw_monthly_heatmap(ax_heat, monthly[0], monthly[1], title="Aggregated IC")
        else:
            draw_placeholder(ax_heat, "No monthly panel available", title="Aggregated IC")

        if stats:
            draw_stats_heatmap(ax_stats, stats, title="IC Statistics")
        else:
            draw_placeholder(ax_stats, "No stats panel available", title="IC Statistics")

        fig = ax_ic.figure
        name = self.name or self._default_name
        fig.suptitle(f"IC Sheet ({name})" if name else "IC Sheet")
        fig.tight_layout(rect=(0, 0, 1, 0.99))
        return [fig]

    def show(self, *args, **kwargs):
        """Render the report inline in the notebook, preparing only when needed."""
        return self.render(*args, **kwargs)
