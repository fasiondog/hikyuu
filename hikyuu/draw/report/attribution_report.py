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
The factor attribution report
"""
import math
import os

from hikyuu.core import htr
from ..drawplot import get_current_draw_engine
from .charts import (MAIN_LINE_COLOR, NEUTRAL_COLOR, REF_LINE_COLOR, check_updown_scheme,
                     create_sheet, cum_compound, draw_matrix_heatmap, draw_placeholder,
                     nav_to_returns, plot_series, updown_colors)
from .normalize import normalize_attribution, to_series


def _build_alpha(alpha, alpha_is_nav):
    """Resolve the alpha input into the cumulative pure-alpha series dict.

    The dict {"portfolio": ..., "benchmark": ...} takes the per-period excess return as
    the portfolio return minus the benchmark one; the two series are NAV curves
    (alpha_is_nav=True) or the per-period returns (alpha_is_nav=False). A plain series
    input is the per-period excess return directly (or the NAV form with alpha_is_nav).
    Returns None when no finite excess return exists.
    """
    if alpha is None:
        return None
    if isinstance(alpha, dict) and ("portfolio" in alpha or "benchmark" in alpha):
        if "portfolio" not in alpha or "benchmark" not in alpha:
            raise ValueError('the alpha dict must contain both "portfolio" and '
                             f'"benchmark" (got keys: {sorted(alpha)})')
        p = to_series(alpha["portfolio"])
        b = to_series(alpha["benchmark"])
        if len(p["values"]) != len(b["values"]):
            raise ValueError("the portfolio and benchmark series lengths differ")
        p_rets = nav_to_returns(p["values"]) if alpha_is_nav else p["values"]
        b_rets = nav_to_returns(b["values"]) if alpha_is_nav else b["values"]
        rets = [a - c if not (math.isnan(a) or math.isnan(c)) else float("nan")
                for a, c in zip(p_rets, b_rets)]
        dates = p["dates"] if p["dates"] is not None else b["dates"]
    else:
        s = to_series(alpha)
        rets = s["values"] if not alpha_is_nav else nav_to_returns(s["values"])
        dates = s["dates"]
    # cum_compound never emits NaN, so check the raw excess returns for real data
    if not any(not math.isnan(v) for v in rets):
        return None
    return {"name": "Pure Alpha", "dates": dates, "values": cum_compound(rets)}


def _result_field(result, key):
    """Read one field from the bound attribution result or its dict form."""
    if isinstance(result, dict):
        return result.get(key)
    return getattr(result, key, None)


class AttributionReport:
    """The factor attribution report: resolves the output of the attribution system
    (a bound compute_attribution result or a plain dict with the same fields) into
    plain structures and composes the report charts.

    The panels: the contribution breakdown (per factor with the static/timing
    split, plus specific/execution/residual), the weighted factor correlation
    heatmap, the optional cumulative pure-alpha curve and the identity summary text.

    :param result: the attribution result, None renders nothing
    :param alpha: the optional pure-alpha source, a dict {"portfolio": ..., "benchmark": ...}
        of NAV series (alpha_is_nav=True) or per-period returns (False), or a series of
        the per-period excess returns
    :param alpha_is_nav: whether the alpha sources carry NAV values (True, default) or
        per-period returns (False)
    :param updown_scheme: the up/down color scheme of the contribution bars, "intl"
        (default, gains in green, losses in red) or "cn" (the A-share red up, green
        down convention)
    :param name: the sheet title suffix (defaults to the run directory name)
    """

    def __init__(self, result=None, alpha=None, alpha_is_nav=True, updown_scheme="intl",
                 name=None):
        self.result = result
        self.alpha = alpha
        self.alpha_is_nav = alpha_is_nav
        self.updown_scheme = check_updown_scheme(updown_scheme)
        self.name = name
        self.data = None
        self.alpha_series = None

    def prepare(self):
        """Resolve the attribution result and the alpha series into plain structures."""
        self.data = normalize_attribution(self.result)
        self.alpha_series = _build_alpha(self.alpha, self.alpha_is_nav)
        return self

    def render(self):
        """Compose the attribution sheet as a single-column stack of panels.

        :return: the list of the composed figures ([] when the input is empty)
        """
        if self.data is None:
            self.prepare()
        if get_current_draw_engine() != "matplotlib":
            print(htr("AttributionReport requires the matplotlib draw engine, "
                      "current: {}").format(get_current_draw_engine()))
            return []
        data = self.data
        scalars = (data["actual_excess"], data["factor_contribution"], data["specific_return"],
                   data["execution_loss"], data["residual"])
        if not data["factor_rows"] and all(v is None for v in scalars):
            print(htr("AttributionReport: the attribution result is empty, nothing to draw"))
            return []

        has_alpha = self.alpha_series is not None and bool(self.alpha_series["values"])
        n_turn = 1 if has_alpha else 0
        axes = create_sheet(3 + n_turn)
        ax_bars, ax_corr = axes[0], axes[1]
        ax_alpha = axes[2] if has_alpha else None
        ax_summary = axes[2 + n_turn]

        rows = data["factor_rows"]
        labels = [r["name"] or f"factor_{i + 1}" for i, r in enumerate(rows)]
        pos_color, neg_color = updown_colors(self.updown_scheme)
        for i, r in enumerate(rows):
            if r["static"] is None or r["timing"] is None:
                v = r["contribution"] or 0.0
                ax_bars.barh(i, v, color=pos_color if v >= 0 else neg_color)
            else:
                c = pos_color if r["static"] >= 0 else neg_color
                ax_bars.barh(i, r["static"], color=c)
                if r["timing"]:
                    ax_bars.barh(i, r["timing"], left=r["static"], color=c, alpha=0.55)
        others = [data["specific_return"], data["execution_loss"], data["residual"]]
        for j, v in enumerate(others, start=len(rows)):
            if v is not None:
                ax_bars.barh(j, v, color=pos_color if v >= 0 else neg_color)
        labels += ["Specific", "Execution", "Residual"]
        ax_bars.axvline(0.0, color=NEUTRAL_COLOR, linewidth=0.8)
        if data["actual_excess"] is not None:
            ax_bars.axvline(data["actual_excess"], color=REF_LINE_COLOR, linestyle=":",
                            linewidth=2, label="Actual Excess")
            ax_bars.legend(loc="upper right")
        ax_bars.set_yticks(range(len(labels)))
        ax_bars.set_yticklabels(labels)
        ax_bars.set_title("Factor Contribution Breakdown")

        diag = data["diagnostics"]
        if diag and diag["correlation"] and diag["factor_names"]:
            # the correlation sign is not an up/down metric, keep the neutral colormap
            draw_matrix_heatmap(ax_corr, diag["factor_names"], diag["factor_names"],
                                diag["correlation"], title="Factor Correlation", fmt="{:.2f}",
                                cmap="RdYlGn")
        else:
            draw_placeholder(ax_corr, "no correlation diagnostics", title="Factor Correlation")

        if has_alpha:
            plot_series(ax_alpha, self.alpha_series, label="Pure Alpha",
                        color=MAIN_LINE_COLOR)
            ax_alpha.axhline(0.0, color=NEUTRAL_COLOR, linewidth=0.8)
            ax_alpha.set_title("Cumulative Pure Alpha")

        lines = []
        ps = _result_field(self.result, "period_start")
        pe = _result_field(self.result, "period_end")
        if ps or pe:
            lines.append(f"Window = {ps} .. {pe}")
        if data["actual_excess"] is not None:
            lines.append(f"Actual Excess = {data['actual_excess']:.4f}")
        parts = []
        if data["factor_contribution"] is not None:
            parts.append(f"Factor = {data['factor_contribution']:.4f}")
        if data["specific_return"] is not None:
            parts.append(f"Specific = {data['specific_return']:.4f}")
        if data["execution_loss"] is not None:
            parts.append(f"Execution = {data['execution_loss']:.4f}")
        if data["residual"] is not None:
            parts.append(f"Residual = {data['residual']:.4f}")
        if parts:
            lines.append("   ".join(parts))
        if diag:
            bits = []
            if diag["weighting"]:
                bits.append(f"Weighting: {diag['weighting']}")
            if diag["vif_max"] is not None:
                bits.append(f"VIF max: {diag['vif_max']:.2f}")
            if diag["collinear"] is not None:
                bits.append("Collinear: yes" if diag["collinear"] else "Collinear: no")
            if bits:
                lines.append("   ".join(bits))
        if data["caveats"]:
            lines.append("Caveats: " + "; ".join(data["caveats"]))
        if data["closed"] is not None:
            lines.append(f"Closed: {'yes' if data['closed'] else 'no'}")
        if _result_field(self.result, "rows_consistent") is False:
            lines.append("WARNING: rows_consistent is False (the numbers are not trustworthy)")
        ax_summary.axis("off")
        ax_summary.text(0.02, 0.92, "\n".join(lines) or "no attribution data",
                        transform=ax_summary.transAxes, verticalalignment="top",
                        fontsize=10, family="monospace")
        ax_summary.set_title("Summary")

        fig = ax_bars.figure
        title = self.name
        if title is None:
            run_dir = _result_field(self.result, "run_dir")
            if run_dir:
                title = os.path.basename(str(run_dir).rstrip("/\\"))
        fig.suptitle(f"Attribution Sheet ({title})" if title else "Attribution Sheet")
        fig.tight_layout(rect=(0, 0, 1, 0.99))
        return [fig]

    def show(self):
        """Render the report inline in the notebook, preparing only when needed."""
        return self.render()
