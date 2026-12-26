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
Chart composition helpers shared by the factor analysis reports

The line curves go through the draw iplot primitive (Indicator.plot); the plain
matrix heatmap, the Q-Q plot and the autocorrelation bars have no matching draw
primitive, so they degrade to direct calls on the axes provided by create_figure.
"""
import math
import weakref
from collections import OrderedDict
from statistics import NormalDist

import numpy as np
from matplotlib.ticker import FixedLocator

from hikyuu import Datetime, DatetimeList, Query, PRICELIST
from ..drawplot import ax_set_locator_formatter

_MONTH_LABELS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
                 "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

# The fixed colors shared by the chart helpers
MAIN_LINE_COLOR = "darkgreen"
REF_LINE_COLOR = "red"
NEUTRAL_COLOR = "gray"

# The line palette of the multi-layer panels (the top layer first)
LAYER_COLORS = ("darkgreen", "crimson", "royalblue", "darkorange", "purple",
                "teal", "brown", "gray", "olive", "navy")

# The up/down color scheme of the return-like panels: "intl" draws gains in green and
# losses in red, "cn" draws gains in red and losses in green
# (the A-share convention)
UPDOWN_SCHEMES = {
    "intl": {"pos": "darkgreen", "neg": "crimson", "cmap": "RdYlGn"},
    "cn": {"pos": "crimson", "neg": "darkgreen", "cmap": "RdYlGn_r"},
}


def check_updown_scheme(scheme):
    """Validate the up/down color scheme name, "intl" (default) or "cn"."""
    if not isinstance(scheme, str) or scheme not in UPDOWN_SCHEMES:
        raise ValueError(f"unknown up/down scheme: {scheme!r} (known: {tuple(UPDOWN_SCHEMES)})")
    return scheme


def updown_colors(scheme="intl"):
    """The (positive, negative) colors of the up/down scheme."""
    entry = UPDOWN_SCHEMES[check_updown_scheme(scheme)]
    return entry["pos"], entry["neg"]


def updown_cmap(scheme="intl"):
    """The heatmap colormap of the up/down scheme."""
    return UPDOWN_SCHEMES[check_updown_scheme(scheme)]["cmap"]


def create_sheet(n, figsize=None):
    """A single-column sheet of n independent stacked axes.

    The draw create_figure primitive caps at 4 shared-x axes, so the taller
    diagnostic sheets degrade to a plain matplotlib subplots column.
    """
    import matplotlib.pyplot as plt
    _, axes = plt.subplots(n, 1, figsize=figsize or (10, 4.2 * n))
    return list(axes) if n > 1 else [axes]


# Per-axes memo of the installed date locator and alignment, keyed by the dates list
# object itself: the series of one panel share one dates list, so the O(n) rebuild runs once
_AX_DATES_MEMO = weakref.WeakKeyDictionary()


def _thin_last_ticks(ax, min_gap):
    """Drop the fixed ticks too close to the last one, their labels would overlap."""
    loc = ax.xaxis.get_major_locator()
    if isinstance(loc, FixedLocator) and len(loc.locs) > 2:
        keep = [p for p in loc.locs if p == loc.locs[-1] or loc.locs[-1] - p >= min_gap]
        ax.xaxis.set_major_locator(FixedLocator(keep))


def series_to_indicator(series, align=None):
    """Rebuild an Indicator (PRICELIST) from a normalized series dict."""
    values = series["values"]
    dates = series.get("dates")
    if dates:
        if align is None:
            align = DatetimeList([Datetime(d) for d in dates])
        return PRICELIST(values, align_dates=align)
    return PRICELIST(values)


def plot_series(ax, series, label=None, **kwargs):
    """Draw one normalized series on the axes through the draw iplot primitive."""
    dates = series.get("dates")
    memo = _AX_DATES_MEMO.get(ax)
    if dates and memo is not None and memo[0] is dates:
        align = memo[1]
    elif dates:
        align = DatetimeList([Datetime(d) for d in dates])
    else:
        align = None
    ind = series_to_indicator(series, align=align)
    if len(ind) == 0:
        return
    ind.plot(axes=ax, new=False, legend_on=True, label=label or series.get("name") or "", **kwargs)
    if dates and (memo is None or memo[0] is not dates):
        # getDayLocatorAndFormatter divides by len(dates)//10, skip it for short series
        if len(dates) >= 10:
            ax_set_locator_formatter(ax, dates, Query.DAY)
            _thin_last_ticks(ax, max(1, len(dates) // 10))
        _AX_DATES_MEMO[ax] = (dates, align)


def rolling_mean(values, n):
    """The n-window trailing mean as a plain list, NaN-aware (min_periods=1)."""
    if n is None or n < 1:
        return None
    arr = np.asarray(values, dtype=float)
    finite = ~np.isnan(arr)
    cs = np.concatenate(([0.0], np.cumsum(np.where(finite, arr, 0.0))))
    cnt = np.concatenate(([0], np.cumsum(finite.astype(np.int64))))
    idx = np.arange(len(arr))
    lo = np.maximum(0, idx - n + 1)
    s = cs[idx + 1] - cs[lo]
    c = cnt[idx + 1] - cnt[lo]
    return np.where(c > 0, s / np.maximum(c, 1), np.nan).tolist()


def cum_sum(values):
    """The cumulative sum as a plain list, skipping NaN."""
    out, acc = [], 0.0
    for v in values:
        if not math.isnan(v):
            acc += v
        out.append(acc)
    return out


def nav_to_returns(values):
    """The per-period simple returns of a NAV curve, NaN and non-positive guarded."""
    out = []
    prev = None
    for v in values:
        if prev is None or math.isnan(prev) or math.isnan(v) or prev <= 0.0:
            out.append(float("nan"))
        else:
            out.append(v / prev - 1.0)
        prev = v
    return out


def cum_compound(values, base=1.0):
    """The compounded cumulative curve of the per-period returns, NaN treated as flat."""
    out, acc = [], base
    for v in values:
        if not math.isnan(v):
            acc *= 1.0 + v
        out.append(acc)
    return out


def ic_stats(values, overlap=1):
    """The summary statistics of an IC series: n / mean / std / IR / t / p / skew / kurtosis.

    :param int overlap: the forward-return window of the IC series; when greater than 1,
        adjacent IC observations share overlap-1 days and the naive t is deflated by
        sqrt(overlap) before the normal-approximation p value is derived
    """
    finite = [v for v in values if not math.isnan(v)]
    n = len(finite)
    if n == 0:
        return None
    mean = sum(finite) / n
    std = math.sqrt(sum((v - mean) ** 2 for v in finite) / (n - 1)) if n > 1 else 0.0
    ir = mean / std if std > 0 else float("nan")
    t = mean / std * math.sqrt(n) if std > 0 else float("nan")
    if overlap and overlap > 1 and math.isfinite(t):
        t /= math.sqrt(overlap)
    # the p value of the one-sample t test, normal approximation (n is large here)
    p = math.erfc(abs(t) / math.sqrt(2)) if std > 0 else float("nan")
    pop_std = math.sqrt(sum((v - mean) ** 2 for v in finite) / n) if n else 0.0
    skew = sum((v - mean) ** 3 for v in finite) / n / pop_std ** 3 if pop_std > 0 else float("nan")
    kurt = (sum((v - mean) ** 4 for v in finite) / n / pop_std ** 4 - 3) \
        if pop_std > 0 else float("nan")
    pos = sum(1 for v in finite if v > 0) / n
    return {"n": n, "mean": mean, "std": std, "ir": ir, "t": t, "p": p,
            "skew": skew, "kurt": kurt, "pos_ratio": pos}


STATS_METRICS = ("mean", "std", "skew", "kurt", "t", "p")


RETURN_METRICS = ("ann_ret", "ann_std", "sharpe", "sortino", "calmar", "mdd", "win_rate")


def return_stats(values, ann_days=244):
    """The summary statistics of a per-period return series.

    ann_ret/ann_std/mdd/win_rate are returned in percent; Sharpe/Sortino use a zero
    risk-free rate; Sortino is the annualized return over the full-sample downside
    deviation; Calmar is the annualized return over the absolute max drawdown.
    """
    finite = [v for v in values if not math.isnan(v)]
    n = len(finite)
    if n == 0:
        return None
    total = math.prod(1.0 + v for v in finite)
    if total > 0:
        ann_ret = (total ** (ann_days / n) - 1.0) * 100.0
    else:
        ann_ret = -100.0
    mean = sum(finite) / n
    std = math.sqrt(sum((v - mean) ** 2 for v in finite) / (n - 1)) if n > 1 else 0.0
    ann_std = std * math.sqrt(ann_days) * 100.0
    sharpe = ann_ret / ann_std if ann_std > 0 else float("nan")
    downside = math.sqrt(sum(v * v for v in finite if v < 0) / n) * math.sqrt(ann_days) * 100.0
    sortino = ann_ret / downside if downside > 0 else float("nan")
    curve = cum_compound(finite)
    # the drawdown is measured against the initial capital, and a wiped-out curve must not
    # divide by zero
    peak, mdd = 1.0, 0.0
    for c in curve:
        peak = max(peak, c)
        if peak > 0:
            mdd = max(mdd, (peak - c) / peak)
    calmar = ann_ret / (mdd * 100.0) if mdd > 0 else float("nan")
    win = sum(1 for v in finite if v > 0) / n
    return {"ann_ret": ann_ret, "ann_std": ann_std, "sharpe": sharpe, "sortino": sortino,
            "calmar": calmar, "mdd": mdd * 100.0, "win_rate": win * 100.0}


def _monthly_groups(dates, values):
    """Group the finite (date, value) pairs by the (year, month) key in order."""
    groups = OrderedDict()
    for d, v in zip(dates, values):
        if math.isnan(v):
            continue
        groups.setdefault((d.year, d.month), []).append(v)
    return groups


def _monthly_matrix(groups, agg):
    """Fold the per-month value lists with agg into the (years, 12-month matrix)."""
    if not groups:
        return None
    years = sorted({y for y, _ in groups})
    matrix = [[float("nan")] * 12 for _ in years]
    row_of = {y: i for i, y in enumerate(years)}
    for (y, m), vals in groups.items():
        matrix[row_of[y]][m - 1] = agg(vals)
    return years, matrix


def monthly_mean_matrix(dates, values):
    """Aggregate the series into the (years, 12-month matrix) of the per-month means."""
    if not dates:
        return None
    return _monthly_matrix(_monthly_groups(dates, values), lambda vals: sum(vals) / len(vals))


def monthly_return_matrix(dates, values):
    """Aggregate the return series into the (years, 12-month matrix) of the per-month
    compounded returns (prod(1 + v) - 1)."""
    if not dates:
        return None
    return _monthly_matrix(_monthly_groups(dates, values),
                           lambda vals: math.prod(1.0 + v for v in vals) - 1.0)


def draw_monthly_heatmap(ax, years, matrix, title="", fmt="{:.4f}", cmap="RdYlGn"):
    """Draw the year x month matrix heatmap with the cell values annotated."""
    data = np.ma.masked_invalid(np.asarray(matrix, dtype=float))
    im = ax.imshow(data, cmap=cmap, aspect="auto")
    ax.set_xticks(range(12))
    ax.set_xticklabels(_MONTH_LABELS)
    ax.set_yticks(range(len(years)))
    ax.set_yticklabels([str(y) for y in years])
    for i in range(len(years)):
        for j in range(12):
            v = matrix[i][j]
            if not math.isnan(v):
                ax.text(j, i, fmt.format(v), ha="center", va="center", fontsize=7)
    ax.figure.colorbar(im, ax=ax, fraction=0.02, pad=0.02)
    if title:
        ax.set_title(title)


def draw_matrix_heatmap(ax, row_labels, col_labels, matrix, title="", fmt="{:.4f}", cmap="RdYlGn"):
    """Draw the generic row x col matrix heatmap with the cell values annotated."""
    data = np.ma.masked_invalid(np.asarray(matrix, dtype=float))
    im = ax.imshow(data, cmap=cmap, aspect="auto")
    ax.set_xticks(range(len(col_labels)))
    ax.set_xticklabels(col_labels)
    if row_labels:
        ax.set_yticks(range(len(row_labels)))
        ax.set_yticklabels([str(r) for r in row_labels])
    else:
        ax.set_yticks([])
    for i in range(len(matrix)):
        for j in range(len(col_labels)):
            v = matrix[i][j]
            if not math.isnan(v):
                ax.text(j, i, fmt.format(v), ha="center", va="center", fontsize=7)
    ax.figure.colorbar(im, ax=ax, fraction=0.02, pad=0.02)
    if title:
        ax.set_title(title)
    return im


def draw_stats_heatmap(ax, stats, title=""):
    """Draw the one-row metric heatmap of the IC statistics."""
    vals = [stats[m] for m in STATS_METRICS]
    draw_matrix_heatmap(ax, [], STATS_METRICS, [vals], title=title)


def draw_placeholder(ax, msg, title=None):
    """Gray centered placeholder for a panel without data."""
    ax.text(0.5, 0.5, msg, transform=ax.transAxes, ha="center", va="center",
            color=NEUTRAL_COLOR)
    if title:
        ax.set_title(title)


def draw_mean_line(ax, values, label="Mean"):
    """The red dotted horizontal mean line with the Mean annotation at the top-right."""
    finite = [v for v in values if not math.isnan(v)]
    if not finite:
        return None
    mean = sum(finite) / len(finite)
    ax.axhline(mean, color=REF_LINE_COLOR, linestyle=":", linewidth=2, label=label)
    ax.text(0.99, 0.99, f"Mean = {mean:.4f}", transform=ax.transAxes,
            horizontalalignment="right", verticalalignment="top", color=REF_LINE_COLOR)
    return mean


def save_png(figs, out_dir, prefix="", dpi=110):
    """Save the composed figures as PNG files into out_dir; returns the saved paths.

    A single Figure is accepted as well as a list of figures.
    """
    import os
    if hasattr(figs, "savefig"):
        figs = [figs]
    os.makedirs(out_dir, exist_ok=True)
    paths = []
    for i, fig in enumerate(figs, 1):
        path = os.path.join(out_dir, f"{prefix}report_fig{i}.png")
        fig.savefig(path, dpi=dpi, bbox_inches="tight")
        paths.append(os.path.abspath(path))
    return paths


def qq_data(values):
    """The theoretical quantiles against the standardized sample quantiles."""
    sample = sorted(v for v in values if not math.isnan(v))
    n = len(sample)
    if n < 3:
        return None
    mean = sum(sample) / n
    std = math.sqrt(sum((v - mean) ** 2 for v in sample) / (n - 1))
    if std <= 0:
        return None
    sample = [(v - mean) / std for v in sample]
    nd = NormalDist()
    theo = [nd.inv_cdf((i + 0.5) / n) for i in range(n)]
    return theo, sample


def draw_qq(ax, qq, title=""):
    """Draw the Q-Q scatter with the red dotted 45-degree reference line."""
    theo, sample = qq
    ax.scatter(theo, sample, s=10, color=MAIN_LINE_COLOR, alpha=0.7)
    lo = min(theo[0], sample[0])
    hi = max(theo[-1], sample[-1])
    ax.plot([lo, hi], [lo, hi], color=REF_LINE_COLOR, linestyle=":", linewidth=2,
            label="Base Line")
    ax.set_xlabel("Theoretical Quantiles")
    ax.set_ylabel("Sample Quantiles")
    if title:
        ax.set_title(title)


def acf_data(values, max_lag=20):
    """The autocorrelation coefficients of the lags 1..max_lag, NaN-pair masked."""
    arr = np.asarray(values, dtype=float)
    n = len(arr)
    lags, acf = [], []
    for lag in range(1, min(max_lag, n - 1) + 1):
        a, b = arr[:-lag], arr[lag:]
        mask = np.isfinite(a) & np.isfinite(b)
        if mask.sum() < 3:
            acf.append(float("nan"))
        else:
            x, y = a[mask], b[mask]
            sx, sy = x.std(), y.std()
            acf.append(float(((x - x.mean()) * (y - y.mean())).mean() / (sx * sy))
                       if sx > 0 and sy > 0 else float("nan"))
        lags.append(lag)
    return lags, acf


def draw_acf(ax, lags, acf, title=""):
    """Draw the autocorrelation markers with the red dotted mean line."""
    ax.scatter(lags, acf, s=16, color=MAIN_LINE_COLOR, alpha=0.8)
    finite = [v for v in acf if not math.isnan(v)]
    if finite:
        mean = sum(finite) / len(finite)
        ax.axhline(mean, color=REF_LINE_COLOR, linestyle=":", linewidth=2,
                   label="Mean Self-Corr")
        ax.text(0.99, 0.99, f"Mean = {mean:.4f}", transform=ax.transAxes,
                horizontalalignment="right", verticalalignment="top", color=REF_LINE_COLOR)
    ax.axhline(0.0, color=NEUTRAL_COLOR, linewidth=0.8)
    ax.set_xlabel("lag")
    ax.set_ylabel("Self-Correlation")
    if title:
        ax.set_title(title)
