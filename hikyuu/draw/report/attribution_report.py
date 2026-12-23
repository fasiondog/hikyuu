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
The attribution report (factor and part views)
"""
import math
import os
from collections import defaultdict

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


_PART_LABELS = {
    0: "EV", 1: "CN", 2: "SG", 3: "ST", 4: "TP", 5: "MM", 6: "PG", 7: "SP",
    8: "AF", 9: "PF", 10: "SYS", 11: "INVALID", 12: "UNALLOCATED",
}

_LOSS_TIER_LABELS = {
    "rule_given": "Rule/Market (bound)",
    "node_adjustable": "Node adjustable",
    "part_adjustable": "Part adjustable",
    "gate_reject": "Gate reject",
    "unallocated": "Unallocated",
    "account_cost": "Account cost",
}


def _part_label(part):
    """Resolve a system part id into its short component name."""
    if part is None:
        return "UNKNOWN"
    try:
        return _PART_LABELS.get(int(part), f"part_{int(part)}")
    except (TypeError, ValueError):
        return str(part)


def _draw_contribution_bars(ax, labels, values, pos_color, neg_color, ref=None, ref_label=None):
    """Draw a horizontal signed contribution bar panel with a zero baseline."""
    ax.barh(range(len(labels)), values,
            color=[pos_color if v >= 0 else neg_color for v in values])
    ax.axvline(0.0, color=NEUTRAL_COLOR, linewidth=0.8)
    if ref is not None and math.isfinite(ref):
        ax.axvline(ref, color=REF_LINE_COLOR, linestyle=":", linewidth=2, label=ref_label)
        ax.legend(loc="upper right")
    ax.set_yticks(range(len(labels)))
    ax.set_yticklabels(labels)
    ax.set_xlabel("return")


class AttributionReport:
    """The attribution report: resolves the output of the attribution system
    (a bound compute_attribution result or a plain dict with the same fields) into
    plain structures and composes the report charts.

    Two views are supported:

    - ``factor``: the contribution breakdown (per factor with the static/timing
      split, plus specific/execution/residual), the weighted factor correlation
      heatmap, the optional cumulative pure-alpha curve and the identity summary.
    - ``part``: the execution-segment contribution by system part (SG/MM/ST/...),
      the loss tiers (with the irreducible rule/market bound) and the part
      stability ranking. When the gates fail, this view is diagnostic only.

    ``mode="auto"`` picks the part view for an execution-only result (no factor
    rows but execution rows or loss tiers present) and the factor view otherwise.

    :param result: the attribution result, None renders nothing
    :param alpha: the optional pure-alpha source (factor view only), a dict
        {"portfolio": ..., "benchmark": ...} of NAV series (alpha_is_nav=True) or
        per-period returns (False), or a series of the per-period excess returns
    :param alpha_is_nav: whether the alpha sources carry NAV values (True, default) or
        per-period returns (False)
    :param updown_scheme: the up/down color scheme of the contribution bars, "intl"
        (default, gains in green, losses in red) or "cn" (the A-share red up, green
        down convention)
    :param name: the sheet title suffix (defaults to the run directory name)
    :param mode: "auto" (default), "factor" or "part"
    """

    def __init__(self, result=None, alpha=None, alpha_is_nav=True, updown_scheme="intl",
                 name=None, mode="auto"):
        if mode not in ("auto", "factor", "part"):
            raise ValueError(f"unknown AttributionReport mode: {mode!r}")
        self.result = result
        self.alpha = alpha
        self.alpha_is_nav = alpha_is_nav
        self.updown_scheme = check_updown_scheme(updown_scheme)
        self.name = name
        self.mode = mode
        self.data = None
        self.alpha_series = None
        self.view = None

    def prepare(self):
        """Resolve the attribution result and the alpha series into plain structures."""
        self.data = normalize_attribution(self.result)
        data = self.data
        if self.mode == "auto":
            self.view = ("part" if not data["factor_rows"] and
                         (data["exec_rows"] or data["loss_tiers"] is not None) else "factor")
        else:
            self.view = self.mode
        # the alpha curve belongs to the factor view; the part view never draws it
        self.alpha_series = (_build_alpha(self.alpha, self.alpha_is_nav)
                             if self.view == "factor" else None)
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
        if not data["factor_rows"] and not data["exec_rows"] and data["loss_tiers"] is None \
                and all(v is None for v in scalars):
            print(htr("AttributionReport: the attribution result is empty, nothing to draw"))
            return []
        pos_color, neg_color = updown_colors(self.updown_scheme)
        if self.view == "part":
            return self._render_part(data, pos_color, neg_color)
        return self._render_factor(data, pos_color, neg_color)

    def _finish_sheet(self, fig, data):
        title = self.name
        if title is None and data["run_dir"]:
            title = os.path.basename(str(data["run_dir"]).rstrip("/\\"))
        fig.suptitle(f"Attribution Sheet ({title})" if title else "Attribution Sheet")
        fig.tight_layout(rect=(0, 0, 1, 0.99))
        return [fig]

    def _render_part(self, data, pos_color, neg_color):
        """Compose the execution/part segment sheet."""
        axes = create_sheet(4)
        ax_bars, ax_tiers, ax_stab, ax_summary = axes

        by_part = defaultdict(float)
        for row in data["exec_rows"]:
            loss = row["loss"]
            if loss is None or not math.isfinite(loss):
                continue
            by_part[_part_label(row["part"])] += loss
        if by_part:
            labels = list(by_part)
            _draw_contribution_bars(ax_bars, labels, [by_part[k] for k in labels],
                                    pos_color, neg_color, ref=data["execution_loss"],
                                    ref_label="Execution total")
            ax_bars.set_title("Part Contribution Breakdown")
        else:
            draw_placeholder(ax_bars, "no execution rows", title="Part Contribution Breakdown")

        tiers = data["loss_tiers"]
        if tiers is not None:
            names = list(_LOSS_TIER_LABELS)
            _draw_contribution_bars(ax_tiers, [_LOSS_TIER_LABELS[k] for k in names],
                                    [tiers[k] or 0.0 for k in names], pos_color, neg_color)
            ax_tiers.set_title("Loss Tiers (irreducible bound = rule_given)")
        else:
            draw_placeholder(ax_tiers, "no loss tier diagnostics", title="Loss Tiers")

        stability = data["part_stability"] or {}
        srows = stability.get("rows") or []
        if srows:
            _draw_contribution_bars(ax_stab, [_part_label(r["part"]) for r in srows],
                                    [r["loss"] or 0.0 for r in srows], pos_color, neg_color)
            tag = "sortable" if stability.get("sortable") else "not sortable"
            if stability.get("flipped"):
                tag += ", flipped"
            ax_stab.set_title(f"Part Stability ({tag})")
        else:
            draw_placeholder(ax_stab, "no part stability diagnostics", title="Part Stability")

        lines = []
        ps, pe = data["period_start"], data["period_end"]
        if ps or pe:
            lines.append(f"Window = {ps} .. {pe}")
        if data["execution_loss"] is not None:
            lines.append(f"Execution = {data['execution_loss']:.4f}")
        if data["closed"] is not None:
            lines.append(f"Closed: {'yes' if data['closed'] else 'no'}")
        if data["gates"] and not all(data["gates"].values()):
            failed = ", ".join(k for k, v in data["gates"].items() if not v)
            lines.append(f"Gates failed ({failed}): diagnostic only")
        if data["caveats"]:
            lines.append("Caveats: " + "; ".join(data["caveats"]))
        if data["rows_consistent"] is False:
            lines.append("WARNING: rows_consistent is False (the numbers are not trustworthy)")
        ax_summary.axis("off")
        ax_summary.text(0.02, 0.92, "\n".join(lines) or "no attribution data",
                        transform=ax_summary.transAxes, verticalalignment="top",
                        fontsize=10, family="monospace")
        ax_summary.set_title("Summary")
        return self._finish_sheet(ax_summary.figure, data)

    def _render_factor(self, data, pos_color, neg_color):
        """Compose the factor segment sheet."""
        has_alpha = self.alpha_series is not None and bool(self.alpha_series["values"])
        n_turn = 1 if has_alpha else 0
        axes = create_sheet(3 + n_turn)
        ax_bars, ax_corr = axes[0], axes[1]
        ax_alpha = axes[2] if has_alpha else None
        ax_summary = axes[2 + n_turn]

        rows = data["factor_rows"]
        labels = [r["name"] or f"factor_{i + 1}" for i, r in enumerate(rows)]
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
        ps, pe = data["period_start"], data["period_end"]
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
        if data["rows_consistent"] is False:
            lines.append("WARNING: rows_consistent is False (the numbers are not trustworthy)")
        ax_summary.axis("off")
        ax_summary.text(0.02, 0.92, "\n".join(lines) or "no attribution data",
                        transform=ax_summary.transAxes, verticalalignment="top",
                        fontsize=10, family="monospace")
        ax_summary.set_title("Summary")
        return self._finish_sheet(ax_bars.figure, data)

    def show(self):
        """Render the report inline in the notebook, preparing only when needed."""
        return self.render()
