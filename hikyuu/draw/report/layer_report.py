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
The layered-portfolio return report
"""
import math

from hikyuu import Datetime, DatetimeList, Query, get_kdata
from hikyuu.core import htr
from ..drawplot import get_current_draw_engine
from .charts import (RETURN_METRICS, LAYER_COLORS, MAIN_LINE_COLOR, check_updown_scheme,
                     create_sheet, cum_compound, draw_matrix_heatmap, draw_mean_line,
                     draw_monthly_heatmap, draw_placeholder, monthly_return_matrix,
                     nav_to_returns, plot_series, return_stats, updown_cmap)
from .normalize import to_series

# The series-dict keys accepted as one single turnover series
_SERIES_DICT_KEYS = {"name", "dates", "values"}


def _resolve_dates(dates):
    """Resolve the dates argument; a Query resolves through the sh000001 daily bars.

    Any sized sequence of the hikyuu Datetime, datetime/date, pandas Timestamp, the
    yyyymmdd integer or the string forms is normalized to a list of hikyuu Datetime.
    """
    if dates is None:
        return None
    if isinstance(dates, Query):
        resolved = list(get_kdata("sh000001", dates).get_datetime_list())
        if len(resolved) == 0:
            raise ValueError("the dates argument is empty")
        return resolved
    if isinstance(dates, (str, bytes)) or not hasattr(dates, "__len__"):
        raise TypeError(f"unsupported dates type: {type(dates).__name__}")
    if len(dates) == 0:
        raise ValueError("the dates argument is empty")
    return [Datetime(d) for d in dates]


def _resolve_items(src, names):
    """Resolve the layers input into the (name, value) pairs."""
    if isinstance(src, dict):
        if names is not None:
            raise ValueError("names only applies to a list/tuple of layers; "
                             "name the layers with the dict keys")
        return [(str(k), v) for k, v in src.items()]
    if isinstance(src, (list, tuple)):
        if names is not None:
            if not isinstance(names, (list, tuple)):
                raise TypeError("names must be a list/tuple")
            if len(names) != len(src):
                raise ValueError(f"the names length ({len(names)}) does not match "
                                 f"the layers length ({len(src)})")
            return [(str(n), v) for n, v in zip(names, src)]
        return [(f"layer_{i + 1}", v) for i, v in enumerate(src)]
    raise TypeError(f"unsupported layers input type: {type(src).__name__}")


def _resolve_turnover(turnover):
    """Resolve the turnover argument into the (name, value) pairs."""
    if turnover is None:
        return []
    if isinstance(turnover, dict):
        if "values" in turnover and set(turnover) <= _SERIES_DICT_KEYS:
            return [("turnover", turnover)]
        return [(str(k), v) for k, v in turnover.items()]
    if isinstance(turnover, (list, tuple)):
        if turnover and hasattr(turnover[0], "__float__"):
            return [("turnover", turnover)]
        return [(f"turnover_{i + 1}", v) for i, v in enumerate(turnover)]
    return [("turnover", turnover)]


class LayerReturnReport:
    """The layered-portfolio return report: resolves the per-group NAV/return series
    (e.g. the group portfolios assembled with SCFilter_Group and played back through
    SE_MultiFactor2 + PF, given either as the plain series or as the per-group
    TradeManager) into normalized series and composes the report charts.

    By the SCFilter_Group convention the layer list follows the descending score
    order: the first layer holds the highest scores (group_index 0) and is treated
    as the long (top) side, the last one as the short (bottom) side of the spread.

    :param layers: dict[str, series-like | TradeManager] | list/tuple of those,
        None is empty
    :param dates: the aligned date list or Query resolving the TradeManager layers;
        a Query resolves through the sh000001 daily bars like tm_performance
    :param names: the optional display names for a list/tuple of layers
    :param is_nav: whether the plain series layers carry NAV values (True, default)
        or per-period simple returns (False)
    :param top: the long layer of the spread, an index (default 0) or a name
    :param bottom: the short layer of the spread, an index (default -1) or a name
    :param turnover: the optional turnover series (a dict/name mapping, a series or
        a list of them) for the turnover panel
    :param ann_days: the annualization days of the statistics (244 trading days)
    :param updown_scheme: the up/down color scheme of the return-like panels, "intl"
        (default, gains in green, losses in red) or "cn" (the A-share red up, green
        down convention)
    :param short_layers: the optional name list of the real short-book layers; in the
        long-short spread the bottom side contributes its own returns when it is a
        short book (the book already earns the inverse of the price move) and the
        negated ones when it is a long book; the top side always contributes its own
        returns
    :param name: the sheet title name (e.g. the factor name)
    """

    def __init__(self, layers, dates=None, names=None, is_nav=True, top=None, bottom=None,
                 turnover=None, ann_days=244, updown_scheme="intl", short_layers=None,
                 name=None):
        if short_layers is not None and (isinstance(short_layers, (str, bytes))
                                         or not hasattr(short_layers, "__len__")):
            raise TypeError("short_layers must be a sized sequence of the layer names")
        self.layers = layers
        self.dates = dates
        self.names = names
        self.is_nav = is_nav
        self.top = top
        self.bottom = bottom
        self.turnover = turnover
        self.ann_days = ann_days
        self.updown_scheme = check_updown_scheme(updown_scheme)
        self.short_layers = {str(s) for s in short_layers} if short_layers is not None else set()
        self.name = name
        self.series = []
        self.rets = []
        self.navs = []
        self.spread = None
        self.cum_spread = None
        self.monthly = None
        self.stats = {}
        self.turnover_series = []

    def prepare(self):
        """Resolve the layers into the plain NAV/return structures."""
        self.series, self.rets, self.navs = [], [], []
        self.spread = self.cum_spread = self.monthly = None
        self.stats = {}
        self.turnover_series = []
        if self.layers is None:
            return self

        items = _resolve_items(self.layers, self.names)
        dates = _resolve_dates(self.dates)
        for name, value in items:
            if hasattr(value, "get_funds_list"):
                # a TradeManager layer: the NAV curve comes from the daily funds records
                if dates is None:
                    raise ValueError("a TradeManager layer requires the dates argument "
                                     "(pass dates=query)")
                funds = value.get_funds_list(DatetimeList(dates))
                # the flow-adjusted NAV, the same caliber as tm_performance
                vals = [f.net_assets / f.total_base if f.total_base else f.net_assets
                        for f in funds]
                s = to_series(vals, name=name or getattr(value, "name", None))
                s["dates"] = list(dates)
            else:
                s = to_series(value, name=name)
                # the shared dates also align the dateless plain series layers
                if dates is not None and s["dates"] is None and len(dates) == len(s["values"]):
                    s["dates"] = dates
            self.series.append(s)

        lengths = {len(s["values"]) for s in self.series}
        if len(lengths) > 1:
            raise ValueError("the layer series lengths differ; align them first")
        unknown = self.short_layers - {s["name"] for s in self.series}
        if unknown:
            raise ValueError(f"no layer named {sorted(unknown)[0]!r} for the short books")
        # the spread pairs the returns positionally, so the dated layers must share the dates
        dated = [s["dates"] for s in self.series if s["dates"] is not None]
        if len(dated) > 1 and any(d != dated[0] for d in dated[1:]):
            raise ValueError("the layer date lists differ; align the layers first")
        common = next((s["dates"] for s in self.series if s["dates"] is not None), None)
        for s in self.series:
            if s["dates"] is None and common is not None and len(common) == len(s["values"]):
                s["dates"] = common

        for s in self.series:
            rets = s["values"] if not self.is_nav else nav_to_returns(s["values"])
            self.rets.append(rets)
            if self.is_nav:
                base = next((v for v in s["values"] if not math.isnan(v) and v > 0.0), None)
                nav = [v / base if base and not math.isnan(v) else float("nan")
                       for v in s["values"]]
            else:
                nav = cum_compound(rets)
            self.navs.append({"name": s["name"], "dates": s["dates"], "values": nav})

        self._build_spread()
        for s, rets in zip(self.series, self.rets):
            self.stats[s["name"]] = return_stats(rets, self.ann_days)
        if self.spread is not None:
            self.stats["LS"] = return_stats(self.spread["values"], self.ann_days)
            if self.spread["dates"]:
                self.monthly = monthly_return_matrix(self.spread["dates"],
                                                     self.spread["values"])
        self.turnover_series = []
        for key, value in _resolve_turnover(self.turnover):
            ts = to_series(value, name=key)
            # the shared dates also align the dateless turnover series of the same length
            if ts["dates"] is None and common is not None and len(common) == len(ts["values"]):
                ts["dates"] = common
            self.turnover_series.append(ts)
        return self

    def _build_spread(self):
        """Build the top-bottom long-short spread from the resolved layers."""
        n = len(self.rets)
        if n < 2:
            return
        names = [s["name"] for s in self.series]

        def _layer_index(which, default):
            if which is None:
                return default
            if isinstance(which, int) and not isinstance(which, bool):
                if not -n <= which < n:
                    raise IndexError(f"layer index out of range: {which}")
                return which
            try:
                return names.index(str(which))
            except ValueError:
                raise ValueError(f"no layer named {which!r}") from None

        i_top = _layer_index(self.top, 0)
        i_bottom = _layer_index(self.bottom, n - 1)
        top_rets, bottom_rets = self.rets[i_top], self.rets[i_bottom]
        dates = self.series[i_top]["dates"]
        # a real short book already earns the inverse of the price move: add its returns
        bottom_short = self.series[i_bottom]["name"] in self.short_layers
        sign = 1.0 if bottom_short else -1.0
        spread = [a + sign * b if not (math.isnan(a) or math.isnan(b)) else float("nan")
                  for a, b in zip(top_rets, bottom_rets)]
        self.spread = {"name": "LS", "dates": dates, "values": spread}
        self.cum_spread = {"name": "Cum LS", "dates": dates, "values": cum_compound(spread)}

    def render(self):
        """Compose the layer-return sheet as a single-column stack of panels.

        The panels: the layered cumulative NAV curves, the cumulative long-short
        return, the optional turnover panel, the aggregated monthly return heatmap
        and the per-layer statistics heatmap.

        :return: the list of the composed figures ([] when the input is empty)
        """
        if not self.series:
            self.prepare()
        if get_current_draw_engine() != "matplotlib":
            print(htr("LayerReturnReport requires the matplotlib draw engine, "
                      "current: {}").format(get_current_draw_engine()))
            return []
        if not self.series or not any(s["values"] for s in self.series):
            print(htr("LayerReturnReport: the layer series are empty, nothing to draw"))
            return []

        n_turn = 1 if self.turnover_series else 0
        axes = create_sheet(4 + n_turn)
        ax_nav, ax_ls = axes[0], axes[1]
        ax_heat, ax_stats = axes[2 + n_turn], axes[3 + n_turn]

        has_nav = False
        for i, nav in enumerate(self.navs):
            if nav["values"]:
                plot_series(ax_nav, nav, label=nav["name"],
                            color=LAYER_COLORS[i % len(LAYER_COLORS)])
                has_nav = True
        if has_nav:
            ax_nav.legend(loc="upper left")
        else:
            draw_placeholder(ax_nav, "no layer data")
        ax_nav.set_title("Layered Cumulative NAV")

        # cum_compound never emits NaN, so check the raw spread for real data
        if self.spread is not None and any(not math.isnan(v) for v in self.spread["values"]):
            plot_series(ax_ls, self.cum_spread, label="Cumulative LS Return",
                        color=MAIN_LINE_COLOR)
        else:
            draw_placeholder(ax_ls, "no long-short spread")
        ax_ls.set_title("Cumulative Long-Short Return")

        if self.turnover_series:
            ax_turn = axes[2]
            has_turn = False
            for i, ts in enumerate(self.turnover_series):
                if ts["values"]:
                    plot_series(ax_turn, ts, label=ts["name"],
                                color=LAYER_COLORS[i % len(LAYER_COLORS)])
                    has_turn = True
            if has_turn:
                all_vals = [v for ts in self.turnover_series for v in ts["values"]]
                draw_mean_line(ax_turn, all_vals)
                ax_turn.legend(loc="upper left")
            else:
                draw_placeholder(ax_turn, "no turnover data")
            ax_turn.set_title("Turnover Rate")

        if self.monthly is not None:
            draw_monthly_heatmap(ax_heat, self.monthly[0], self.monthly[1],
                                 title="Aggregated Long-Short Return", fmt="{:.2%}",
                                 cmap=updown_cmap(self.updown_scheme))
        else:
            draw_placeholder(ax_heat, "No monthly panel available",
                             title="Aggregated Long-Short Return")

        rows = [s["name"] for s in self.series]
        if self.stats.get("LS") is not None:
            rows.append("LS")
        matrix = [[self.stats[r][m] if self.stats.get(r) else float("nan")
                   for m in RETURN_METRICS] for r in rows]
        draw_matrix_heatmap(ax_stats, rows, RETURN_METRICS, matrix,
                            title="Layer Return Statistics",
                            cmap=updown_cmap(self.updown_scheme))

        fig = ax_nav.figure
        title = self.name or (self.series[0]["name"] if len(self.series) == 1 else None)
        fig.suptitle(f"Layer Return Sheet ({title})" if title else "Layer Return Sheet")
        fig.tight_layout(rect=(0, 0, 1, 0.99))
        return [fig]

    def show(self):
        """Render the report inline in the notebook, preparing only when needed."""
        return self.render()
