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
# 1. 20261226, Added by fasiondog
# ===============================================================================
"""
The one-click single-factor analysis report
"""
import math

from hikyuu import Query
from hikyuu.core import DatetimeList, Days, Factor, Indicator, StockManager, htr
from ..drawplot import get_current_draw_engine
from .charts import create_sheet, ic_stats
from .ic_report import FactorICReport, resolve_ic_window
from .layer_report import LayerReturnReport
from .normalize import factor_source_name, factor_to_mf

# The annualization periods of the daily-or-coarser Query ktypes
_ANN_DAYS_BY_KTYPE = {"DAY": 244, "WEEK": 52, "MONTH": 12, "QUARTER": 4, "HALFYEAR": 2, "YEAR": 1}

# The verdict categories of factor_verdict
VERDICTS = ("strong", "effective", "weak", "neutral")

# The one-click verdict thresholds
P_THRESHOLD = 0.05      # the IC t-test significance level
ICIR_THRESHOLD = 0.3    # the |ICIR| bar of the moderate evidence
MONO_THRESHOLD = 0.5    # the |rank corr| bar of the layer monotonicity

# The suggestions of the verdict/direction pairs (the English msgids); the short
# mode keys describe the real long-short book
_SUGGESTIONS = {
    ("strong", "positive"):
        "keep the factor: prefer the top-score group as the long side",
    ("strong", "negative"):
        "keep the factor inversely: prefer the bottom-score group as the long side "
        "(or negate the factor)",
    ("effective", "positive"):
        "usable: prefer the top-score group as the long side",
    ("effective", "negative"):
        "usable inversely: the bottom-score group forms the long side (or negate the factor)",
}

_SUGGESTIONS_SHORT = {
    ("strong", "positive"):
        "keep the factor: long the top-score group and short the bottom-score group",
    ("strong", "negative"):
        "keep the factor inversely: long the bottom-score group and short the top-score "
        "group (or negate the factor)",
    ("effective", "positive"):
        "usable: long the top-score group and short the bottom-score group",
    ("effective", "negative"):
        "usable inversely: long the bottom-score group and short the top-score group "
        "(or negate the factor)",
}


def _suggestion(verdict, direction, short=False):
    """The one-line usage suggestion of the verdict/direction pair.

    :param bool short: whether the suggestion addresses the real long-short book
    """
    table = _SUGGESTIONS_SHORT if short else _SUGGESTIONS
    if verdict in ("strong", "effective") and direction in ("positive", "negative"):
        return table[(verdict, direction)]
    if verdict == "weak":
        return "weak evidence: refine the factor construction or extend the sample window"
    return "no significant predictive power in the current sample; not recommended"


def _query_with_recover(query, recover):
    """A copy of the query with the given recovery type."""
    if recover == query.recover_type:
        return query
    if query.query_type == Query.INDEX:
        return Query(query.start, query.end, query.ktype, recover)
    return Query(query.start_datetime, query.end_datetime, query.ktype, recover)


def _ann_days_for_query(query):
    """The annualization periods of a Query ktype (244 A-share trading days per year)."""
    if query is None:
        return 244
    ktype = str(query.ktype).upper()
    if ktype in _ANN_DAYS_BY_KTYPE:
        return _ANN_DAYS_BY_KTYPE[ktype]
    try:
        secs = query.ktype_in_sec.total_seconds()
    except Exception:
        secs = 0
    if secs and 0 < secs < 24 * 3600:
        # A-share intraday sessions: 4 trading hours per day
        return max(1, int(round(244 * 4 * 3600 / secs)))
    return 244


def _ranks(values):
    """The 1-based average ranks with the ties averaged."""
    n = len(values)
    order = sorted(range(n), key=lambda i: values[i])
    out = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            out[order[k]] = avg
        i = j + 1
    return out


def _spearman(xs, ys):
    """The Spearman rank correlation of the paired finite values."""
    pairs = [(a, b) for a, b in zip(xs, ys)
             if a is not None and b is not None
             and math.isfinite(a) and math.isfinite(b)]
    n = len(pairs)
    if n < 3:
        return float("nan")
    rx, ry = _ranks([p[0] for p in pairs]), _ranks([p[1] for p in pairs])
    mx, my = sum(rx) / n, sum(ry) / n
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    vx = sum((a - mx) ** 2 for a in rx)
    vy = sum((b - my) ** 2 for b in ry)
    if vx <= 0.0 or vy <= 0.0:
        return float("nan")
    return cov / math.sqrt(vx * vy)


def factor_verdict(stats, layer_ann_rets=None, ls_stats=None, ic_n=1):
    """The basic one-click verdict of a single factor.

    The four evidence points (each counts one):

    - the IC t-test is significant (finite p with 0 <= p < P_THRESHOLD; when the
      IC series uses an overlapping forward-return window ``ic_n > 1``, the naive
      t is deflated by sqrt(ic_n) before deriving p)
    - the ICIR magnitude reaches the moderate bar (finite IR with |IR| >= ICIR_THRESHOLD)
    - the layer annualized returns are monotonic along the score order toward the
      IC direction (|rank corr| >= MONO_THRESHOLD; the corr is measured along the
      descending score rank, so a positive direction yields a positive corr; the IC
      direction must be known and at least three layers are needed; with exactly
      three layers the adjacent order must be monotonic along the direction because
      a single adjacent swap already yields |rank corr| = 0.5)
    - the long-short spread earns a positive annualized return (finite ann_ret; the
      spread is oriented along the conclusion direction, so a negative factor is
      judged on its inverted spread)

    With layer evidence (at least 2 layers and/or long-short stats): the full score (4) -> "strong", 3 -> "effective",
    2 -> "weak", else "neutral". IC only: 2 points -> "effective", 1 -> "weak",
    else "neutral". Without IC data neither the IC points nor the monotonicity
    point can be earned, so the layer-only evidence stays "neutral". The
    direction follows the finite IC mean sign; when the mean is zero or non-finite
    the direction is "none" and the IC points cannot be earned either.

    :param stats: the ic_stats dict (None when no IC data)
    :param layer_ann_rets: the per-layer annualized returns, ordered from the
        highest-score group to the lowest-score group (score high -> low)
    :param ls_stats: the return_stats dict of the long-short spread (None when absent)
    :param int ic_n: the forward-return window of the IC series (default 1); pass it
        when stats comes from a naive ic_stats call on an overlapping IC series, or
        leave it at 1 when stats was already adjusted with ic_stats(..., overlap=ic_n)
    :return: {"verdict", "direction", "score", "max_score", "monotonicity"}
    """
    score = 0
    direction = "none"
    if stats:
        mean = stats["mean"]
        if math.isfinite(mean):
            if mean > 0.0:
                direction = "positive"
            elif mean < 0.0:
                direction = "negative"
        # IC points require a known direction and finite, in-range inputs
        p, ir = stats["p"], stats["ir"]
        if ic_n and ic_n > 1:
            t = stats.get("t")
            if t is not None and math.isfinite(t):
                p = math.erfc(abs(t) / math.sqrt(2.0 * ic_n))
        if direction != "none":
            if math.isfinite(p) and 0.0 <= p < P_THRESHOLD:
                score += 1
            if math.isfinite(ir) and abs(ir) >= ICIR_THRESHOLD:
                score += 1
    rets = list(layer_ann_rets or [])
    mono = float("nan")
    if len(rets) >= 3:
        # the rets run from the top layer: rank along the descending score order so the
        # positive direction yields a positive correlation
        mono = _spearman(list(range(len(rets), 0, -1)), rets)
        if len(rets) == 3:
            finite_rets = [v for v in rets if v is not None and math.isfinite(v)]
            ordered = (len(finite_rets) == 3 and len(set(finite_rets)) > 1
                       and ((direction == "positive"
                             and finite_rets[0] >= finite_rets[1] >= finite_rets[2])
                            or (direction == "negative"
                                and finite_rets[0] <= finite_rets[1] <= finite_rets[2])))
            consistent = ordered and not math.isnan(mono)
        else:
            consistent = (not math.isnan(mono) and abs(mono) >= MONO_THRESHOLD
                          and ((direction == "positive" and mono > 0.0)
                               or (direction == "negative" and mono < 0.0)))
        if consistent:
            score += 1
    if ls_stats is not None and math.isfinite(ls_stats["ann_ret"]) \
            and ls_stats["ann_ret"] > 0.0:
        score += 1
    has_layers = len(rets) >= 2 or ls_stats is not None
    if has_layers:
        max_score = 4
        verdict = ("strong" if score >= max_score else
                   "effective" if score >= max_score - 1 else
                   "weak" if score >= max_score - 2 else "neutral")
    else:
        max_score = 2 if stats else 0
        verdict = ("effective" if score >= 2 else
                   "weak" if score >= 1 else "neutral")
    return {"verdict": verdict, "direction": direction, "score": score,
            "max_score": max_score, "monotonicity": mono}


class FactorAnalysisReport:
    """The one-click single-factor analysis: resolves the factor source into the
    IC/ICIR sheet, the layered-return sheet (an optional built-in score-group
    playback) and the concluding verdict sheet with the usage suggestion.

    By default the built-in playback is long-only: every group holds an equal-weight
    long portfolio. With ``short=True`` the group opposite to the long side (the
    bottom-score group for a positive factor, the top-score group for a negative one)
    additionally plays back a real short book (sellShort on the rebalancing days,
    covered by the zero-quota clearing), and the spread becomes the long book plus the
    real short book. The spread follows the conclusion direction: the top minus the
    bottom for a positive factor, the bottom minus the top for a negative one, so the
    spread and the usage suggestion always agree.

    The playback runs on the factor's reference dates (the reference stock's own
    dates, or the superimposed stock calendar when no reference stock is set, so a
    suspension of the reference stock does not trigger a full liquidation) and
    executes with the next-day delay (``trade_on_close=False``) so a real short
    book can cover with the short-sale proceeds.

    :param factor: MultiFactorBase (set_param("save_all_factors", True) enables the
        IC panel) | Factor | Indicator (with stocks and query, wrapped directly into a
        Factor and resolved into a one-factor MF_EqualWeight) | any IC series accepted
        by FactorICReport (an Indicator without stocks/query is consumed as an IC series)
    :param stocks: the stock universe of the built-in layer playback (with query);
        the n_groups score-group portfolios are assembled with
        SCFilter_IgnoreNan | SCFilter_Group + SE_MultiFactor2 + PF_Simple and fed into
        LayerReturnReport
    :param query: the playback Query of the layer portfolios (with stocks), passed as-is
        to both trading fills and, by default, MF scoring. SYS trading backtests are not
        recommended on forward-adjusted prices (FORWARD / EQUAL_FORWARD): such a query is
        not rewritten by the report and will trigger the engine look-ahead warning.
    :param mf_recover_type: the independent recovery type of MF scoring in the layer
        playback (default None follows query.recover_type). For example, a NO_RECOVER
        query plus mf_recover_type=Query.FORWARD scores MF on forward-adjusted prices
        while SYS orders fill on unadjusted prices. The IC panel uses query as given.
    :param int n_groups: the score-group count of the layer playback (5); must not
        exceed the stock universe size (otherwise GroupSCFilter would leave empty groups,
        and an empty group in the playback raises ValueError)
    :param init_cash: the initial cash of each layer portfolio (1000000)
    :param int ic_n: the forward-return window of get_ic (0 uses the configured ic_n;
        for a Factor/Indicator input the default window is 1)
    :param int ir_n: the rolling window of get_icir, None skips the ICIR panel
    :param updown_scheme: the up/down color scheme of the return-like panels, "intl"
        (default) or "cn" (the A-share red up, green down convention)
    :param name: the sheet title name (defaults to the factor name)
    :param bool short: whether the group opposite to the long side plays back a real
        short book (False, default, keeps every layer long; True enables
        support_borrow_stock on the short sub-systems and the portfolio internally).
        True runs the short book on PF_Simple Mode B, where the engine skips net-short
        sub-account quota calibration:
        holdings can deviate from the target score group (more visibly over long windows
        or large adjust_cycle), so LS is an approximate playback. conclusion then adds
        "short_holding_match" (mean target-group Jaccard overlap, compared against the
        target selected one reference date earlier because the sub-system fills at the
        next open and the parent mirrors it in the same open stage) and "short_exposure"
        (mean short market value / net assets), also shown in the conclusion metrics
    :param int adjust_cycle: the rebalancing cycle forwarded to PF_Simple (1)
    :param adjust_mode: the rebalancing mode forwarded to PF_Simple ("query")
    :param cost_func: the trade cost model of the layer accounts (None keeps TC_Zero),
        e.g. TC_FixedA() for trading fees; daily margin settlement is not enabled
        (margin_accounting=False), so securities lending interest is not billed and
        TC_MarginInterest only applies its inner trade cost model
    :param ann_days: the annualization periods per year of LayerReturnReport (None
        derives it from query.ktype: 244 for daily, 52 weekly, 12 monthly, 4 quarterly,
        2 half-yearly, 1 yearly, and 244 * bars per A-share session (4 trading hours)
        for intraday bars)
    :param ref_stk: the reference security of a Factor/Indicator factor input (None uses
        the merged trading calendar of stocks)
    """

    def __init__(self, factor=None, stocks=None, query=None, n_groups=5, init_cash=1000000,
                 ic_n=0, ir_n=20, updown_scheme="intl", name=None, short=False,
                 adjust_cycle=1, adjust_mode="query", cost_func=None, mf_recover_type=None,
                 ann_days=None, ref_stk=None):
        if (stocks is None) != (query is None):
            raise ValueError("stocks and query must be provided together")
        if stocks is not None and not isinstance(query, Query):
            raise TypeError("the layer playback query must be a hikyuu Query")
        if stocks is not None and len(stocks) == 0:
            raise ValueError("stocks must not be empty")
        self._input_name = factor_source_name(factor)
        if isinstance(factor, Factor) or (isinstance(factor, Indicator) and stocks is not None):
            if stocks is None:
                raise ValueError("a Factor input requires stocks and query")
            factor = factor_to_mf(factor, stocks, query, ref_stk, ic_n if ic_n > 0 else 1)
        elif stocks is not None and not hasattr(factor, "get_ic"):
            raise ValueError("the layer playback requires a MultiFactorBase-like factor "
                             "carrying get_ic")
        if n_groups < 2:
            raise ValueError("n_groups must be at least 2 to form the long-short spread")
        if stocks is not None and n_groups > len(stocks):
            raise ValueError("n_groups must not exceed the number of stocks")
        if not isinstance(short, bool):
            raise TypeError("short must be a bool")
        if adjust_cycle < 1:
            raise ValueError("adjust_cycle must be at least 1")
        if ann_days is not None and (not isinstance(ann_days, int) or ann_days <= 0):
            raise ValueError("ann_days must be a positive int")
        self.factor = factor
        self.stocks = stocks
        self.query = query
        self.ref_stk = ref_stk
        self.n_groups = n_groups
        self.init_cash = init_cash
        self.ic_n = ic_n
        self.ir_n = ir_n
        self.updown_scheme = updown_scheme
        self.name = name
        self.short = short
        self.adjust_cycle = adjust_cycle
        self.adjust_mode = adjust_mode
        self.cost_func = cost_func
        if mf_recover_type is not None and mf_recover_type not in (
                Query.NO_RECOVER, Query.FORWARD, Query.BACKWARD, Query.EQUAL_FORWARD,
                Query.EQUAL_BACKWARD):
            raise ValueError("invalid mf_recover_type")
        self.mf_recover_type = mf_recover_type
        self.ann_days = ann_days
        self.ic_report = None
        self.layer_report = None
        self.ic_stats = None
        self.conclusion = None
        self.short_holding_match = None
        self.short_exposure = None

    def prepare(self):
        """Resolve the IC/ICIR data, run the optional layer playback and build the
        verdict."""
        self.ic_report = FactorICReport(self.factor, ic_n=self.ic_n, ir_n=self.ir_n,
                                        name=self.name or self._input_name).prepare()
        self.ic_stats = self._compute_ic_stats()
        self.layer_report = None
        self.short_holding_match = None
        self.short_exposure = None
        if self.stocks is not None:
            self._playback_layers()
        self.conclude()
        return self

    def _compute_ic_stats(self):
        """The IC summary statistics (None when there is no IC data)."""
        if self.ic_report is not None and self.ic_report.ic is not None \
                and self.ic_report.ic["values"]:
            overlap = resolve_ic_window(self.factor, self.ic_n)
            return ic_stats(self.ic_report.ic["values"], overlap=overlap)
        return None

    def _ic_direction(self):
        """The factor direction ("positive" / "negative" / "none") from the IC mean."""
        if self.ic_stats and math.isfinite(self.ic_stats["mean"]):
            if self.ic_stats["mean"] > 0.0:
                return "positive"
            if self.ic_stats["mean"] < 0.0:
                return "negative"
        return "none"

    def _playback_layers(self):
        """Assemble and play back one portfolio per score group into LayerReturnReport."""
        from hikyuu.core import (AF_EqualWeight, MM_Nothing, PF_Simple, SCFilter_Group,
                                 SCFilter_IgnoreNan, SE_MultiFactor2, SG_Cycle,
                                 SG_CycleShort, SYS_Simple, crtTM, parallel_run_sys)
        # the playback works on a clone: SE_MultiFactor2 writes its query / stock list /
        # reference stock into the factor in place, and the descending score order must
        # hold so G1 is always the top-score group
        factor = self.factor.clone()
        factor.set_param("mode", 0)
        ref_stk = factor.get_ref_stock()
        # without ref_stk the factor uses the superimposed calendar of its stocks, not sh000001
        dates = list(StockManager.instance().get_trading_calendar(self.stocks, self.query)) \
            if ref_stk.is_null() else list(ref_stk.get_datetime_list(self.query))
        if not dates:
            raise ValueError("the query resolves to no reference dates")
        inverted = self._ic_direction() == "negative"

        def new_tm():
            if self.cost_func is None:
                return crtTM(dates[0], self.init_cash)
            return crtTM(dates[0], self.init_cash, self.cost_func)

        def new_pf(tm, se):
            pf = PF_Simple(tm=tm, af=AF_EqualWeight(), se=se,
                           adjust_cycle=self.adjust_cycle, adjust_mode=self.adjust_mode,
                           trade_on_close=False)
            # drive on the reference dates: a suspension of the reference stock must not
            # turn the market-calendar day into an empty selection and a full liquidation
            pf.set_axis_mode("calendar")
            pf.set_date_axis(dates)
            return pf

        # trading uses self.query unchanged; mf_recover_type only overrides the MF scoring
        # recovery via SE_MultiFactor2 (None follows the query recovery)
        mf_recover = int(self.mf_recover_type if self.mf_recover_type is not None
                         else self.query.recover_type)

        proto = SYS_Simple(sg=SG_Cycle(), mm=MM_Nothing())
        pf_list = []
        layers = {}
        for i in range(self.n_groups):
            tm = new_tm()
            # explicit filter replaces SE_MultiFactor2's default IgnoreNan, so chain it back;
            # each SE gets its own factor clone to keep parallel playback independent
            se = SE_MultiFactor2(factor.clone(), filter=SCFilter_IgnoreNan()
                                 | SCFilter_Group(self.n_groups, i))
            se.set_param("mf_recover_type", mf_recover)
            for stk in self.stocks:
                se.add_stock(stk, proto)
            pf_list.append(new_pf(tm, se))
            layers[f"G{i + 1}"] = tm
        short_layers = []
        short_info = None
        if self.short:
            # the real short book of the group opposite to the long side
            short_group = 0 if inverted else self.n_groups - 1
            short_name = f"G{short_group + 1}_S"
            tm = new_tm()
            # do not pyramid the short: the net-short quota calibration is not supported by
            # the engine, so a repeated sellShort on an existing short only hits the margin limit
            short_mm = MM_Nothing()
            short_mm.set_param("if_have_short_will_not_sell_short", True)
            short_proto = SYS_Simple(sg=SG_CycleShort(), mm=short_mm)
            short_proto.set_param("support_borrow_stock", True)
            se = SE_MultiFactor2(factor.clone(), filter=SCFilter_IgnoreNan()
                                 | SCFilter_Group(self.n_groups, short_group))
            se.set_param("mf_recover_type", mf_recover)
            for stk in self.stocks:
                se.add_stock(stk, short_proto)
            pf = new_pf(tm, se)
            pf.set_param("support_borrow_stock", True)
            pf_list.append(pf)
            layers[short_name] = tm
            short_layers.append(short_name)
            short_info = (tm, short_group)
        # GIL is released for pure C++ portfolios inside parallel_run_sys
        parallel_run_sys(pf_list, self.query, reset=True, reset_all=False)
        empty_layers = sorted(name for name, tm in layers.items()
                              if len(tm.get_trade_list()) <= 1)
        # any empty group (a no-data stock, or the whole window inside the indicator
        # warmup) must fail loudly: a flat INIT-only book would render as a misleading
        # 0%-return layer instead of an error
        if empty_layers:
            raise ValueError("the playback has empty score groups: " + ", ".join(empty_layers))
        if short_info is not None:
            tm, short_group = short_info
            # the diagnostic target must use the same query / stock universe / recovery as
            # the SE playback; the outer factor clone was never synced by SE_MultiFactor2
            diag_recover = (self.mf_recover_type if self.mf_recover_type is not None
                            else self.query.recover_type)
            diag_factor = factor.clone()
            diag_factor.query = _query_with_recover(self.query, diag_recover)
            diag_factor.set_stock_list(self.stocks)
            diag_factor.set_ref_stock(ref_stk)
            self.short_holding_match, self.short_exposure = \
                self._short_book_diagnostics(tm, diag_factor, dates, short_group)
        if inverted:
            top, bottom = f"G{self.n_groups}", ("G1_S" if self.short else "G1")
        else:
            top = "G1"
            bottom = f"G{self.n_groups}_S" if self.short else f"G{self.n_groups}"
        ann_days = self.ann_days if self.ann_days is not None \
            else _ann_days_for_query(self.query)
        self.layer_report = LayerReturnReport(layers, dates=dates, top=top, bottom=bottom,
                                              short_layers=short_layers,
                                              updown_scheme=self.updown_scheme,
                                              name=self.name, ann_days=ann_days).prepare()

    def _rebalance_indices(self, dates):
        """The reference-date indices on which PF_Simple rebalances (query/day cycle or
        week/month/quarter/year period with delay_to_trading_day)."""
        mode = str(self.adjust_mode).lower()
        if mode in ("week", "month", "quarter", "year"):
            getter = {"week": "start_of_week", "month": "start_of_month",
                      "quarter": "start_of_quarter", "year": "start_of_year"}[mode]
            out, last_period = [], None
            for i, d in enumerate(dates):
                ps = getattr(d, getter)()
                if ps != last_period and d.start_of_day() >= ps + Days(self.adjust_cycle - 1):
                    out.append(i)
                    last_period = ps
            return out
        cycle = max(1, int(self.adjust_cycle))
        return [i for i in range(len(dates)) if i % cycle == 0]

    def _short_book_diagnostics(self, tm, factor, dates, short_group):
        """Consistency of the Mode B short book with its target score group.

        With trade_on_close=False the target selected on a rebalancing date r reaches
        the parent book at the open of reference date r+1 (the sub-system fills at r+1
        and the parent mirrors it in the same open stage), so the holdings at date d are
        compared with the target of the latest rebalancing date at least one reference
        date earlier.

        :return: (mean Jaccard overlap with the target group, mean short MV / net assets)
            over the reference dates after the first non-empty rebalancing target
        """
        events = []
        for t in tm.get_trade_list():
            b = str(t.business)
            if b == "BUSINESS.SELL_SHORT":
                events.append((t.datetime.start_of_day(), t.datetime, t.stock.market_code, t.number))
            elif b == "BUSINESS.BUY_SHORT":
                events.append((t.datetime.start_of_day(), t.datetime, t.stock.market_code, -t.number))
        events.sort(key=lambda e: e[1])
        funds = tm.get_funds_list(DatetimeList(list(dates)))
        rebal = self._rebalance_indices(dates)
        held, overlaps, exposures = {}, [], []
        target = set()
        ti = 0
        ri = 0
        for i, d in enumerate(dates):
            while ti < len(events) and events[ti][0] <= d:
                code = events[ti][2]
                held[code] = held.get(code, 0.0) + events[ti][3]
                ti += 1
            while ri < len(rebal) and rebal[ri] <= i - 1:
                vals = [r for r in factor.get_scores(dates[rebal[ri]])
                        if math.isfinite(r.value)]
                vals.sort(key=lambda r: r.value, reverse=True)
                tot = len(vals)
                s0 = tot * short_group // self.n_groups
                s1 = tot * (short_group + 1) // self.n_groups
                target = {r.stock.market_code for r in vals[s0:s1]} if s0 < tot else set()
                ri += 1
            if target:
                current = {k for k, v in held.items() if v > 1e-6}
                overlaps.append(len(current & target) / len(current | target))
                f = funds[i] if i < len(funds) else None
                if f is not None and f.net_assets > 0.0:
                    exposures.append(f.short_market_value / f.net_assets)
        overlap = sum(overlaps) / len(overlaps) if overlaps else float("nan")
        exposure = sum(exposures) / len(exposures) if exposures else float("nan")
        return overlap, exposure

    def _layer_ann_rets(self, long_only=False):
        """The per-layer annualized returns (NaN when a layer carries no statistics);
        the short books are excluded with ``long_only`` (their returns run against the
        price move and would break the monotonicity reading)."""
        rets = []
        for s in self.layer_report.series:
            if long_only and s["name"] in self.layer_report.short_layers:
                continue
            st = self.layer_report.stats.get(s["name"])
            rets.append(st["ann_ret"] if st else float("nan"))
        return rets

    def conclude(self):
        """Build the one-click verdict from the prepared IC/layer statistics."""
        self.ic_stats = self._compute_ic_stats()
        layer_ann_rets = (self._layer_ann_rets(long_only=True)
                          if self.layer_report is not None else None)
        ls = self.layer_report.stats.get("LS") if self.layer_report is not None else None
        self.conclusion = factor_verdict(self.ic_stats, layer_ann_rets, ls)
        if self.short and self.layer_report is not None:
            self.conclusion["short_holding_match"] = self.short_holding_match
            self.conclusion["short_exposure"] = self.short_exposure
        return self.conclusion

    def _conclusion_metric_lines(self, localized):
        """The metric lines of the conclusion; localized through htr when requested."""
        def tr(s):
            return htr(s) if localized else s

        def fmt(x, spec):
            return format(x, spec) if x is not None and math.isfinite(x) else "n/a"

        def fmt_pct(x, digits=1):
            # return_stats already reports the percent numbers (e.g. 3.12 for 3.12%)
            return f"{x:.{digits}f}%" if x is not None and math.isfinite(x) else "n/a"

        lines = []
        if self.ic_stats:
            lines.append(tr("IC mean = {m} (t = {t}, p = {p}), ICIR = {ir}, IC>0 = {pos}")
                         .format(m=fmt(self.ic_stats["mean"], ".4f"),
                                 t=fmt(self.ic_stats["t"], ".2f"),
                                 p=fmt(self.ic_stats["p"], ".4f"),
                                 ir=fmt(self.ic_stats["ir"], ".4f"),
                                 pos=fmt(self.ic_stats["pos_ratio"], ".1%")))
        if self.layer_report is not None:
            lines.append(tr("Layer ann ret (score high -> low): {}").format(
                " / ".join(fmt_pct(v, 1) for v in self._layer_ann_rets(long_only=True))))
            if self.short:
                short_name = next(iter(self.layer_report.short_layers))
                st = self.layer_report.stats.get(short_name)
                lines.append(tr("Real short book ({}) ann ret: {}").format(
                    short_name, fmt_pct(st["ann_ret"] if st else None, 1)))
            mono = self.conclusion["monotonicity"] if self.conclusion else float("nan")
            if not math.isnan(mono):
                lines.append(tr("Layer monotonicity (rank corr) = {}").format(fmt(mono, ".2f")))
            ls = self.layer_report.stats.get("LS")
            if ls:
                lines.append(tr("Long-Short: ann = {}, Sharpe = {}, MDD = {}").format(
                    fmt_pct(ls["ann_ret"], 2), fmt(ls["sharpe"], ".2f"),
                    fmt_pct(ls["mdd"], 2)))
            if self.short and self.short_holding_match is not None:
                lines.append(tr("Short playback (approximate Mode B): target overlap = {ov}, "
                                "short MV/NAV = {ex}")
                             .format(ov=fmt(self.short_holding_match, ".1%"),
                                     ex=fmt(self.short_exposure, ".2f")))
        return lines

    def conclusion_text(self):
        """The localized multi-line conclusion text for the console."""
        if self.conclusion is None or self.ic_report is None:
            self.prepare()
        conc = self.conclusion
        name = self.name or self._input_name
        lines = [htr("=== Factor Analysis Conclusion ({}) ===").format(name or "")]
        lines += self._conclusion_metric_lines(localized=True)
        lines.append(htr("Verdict: {} (direction: {}, score {}/{})").format(
            htr(conc["verdict"]), htr(conc["direction"]), conc["score"], conc["max_score"]))
        lines.append(htr("Suggestion: {}").format(
            htr(_suggestion(conc["verdict"], conc["direction"], short=self.short))))
        return "\n".join(lines)

    def _conclusion_lines(self):
        """The English in-figure conclusion lines."""
        conc = self.conclusion
        lines = [f"Verdict: {conc['verdict']} (direction: {conc['direction']}, "
                 f"score {conc['score']}/{conc['max_score']})"]
        lines += self._conclusion_metric_lines(localized=False)
        sugg = _suggestion(conc["verdict"], conc["direction"], short=self.short)
        lines.append(f"Suggestion: {sugg}")
        return lines

    def _render_conclusion(self):
        """Compose the conclusion sheet as a single text panel."""
        ax = create_sheet(1)[0]
        ax.axis("off")
        ax.text(0.02, 0.92, "\n".join(self._conclusion_lines()), transform=ax.transAxes,
                verticalalignment="top", fontsize=10, family="monospace")
        ax.set_title("Conclusion")
        fig = ax.figure
        name = self.name or self._input_name
        fig.suptitle(f"Factor Conclusion ({name})" if name else "Factor Conclusion")
        fig.tight_layout(rect=(0, 0, 1, 0.99))
        return fig

    def render(self):
        """Compose the one-click sheets: the IC sheet, the layer sheet (when the layer
        playback is enabled) and the conclusion sheet.

        :return: the list of the composed figures ([] when the input is empty)
        """
        if self.ic_report is None:
            self.prepare()
        if get_current_draw_engine() != "matplotlib":
            print(htr("FactorAnalysisReport requires the matplotlib draw engine, "
                      "current: {}").format(get_current_draw_engine()))
            return []
        figs = list(self.ic_report.render())
        if self.layer_report is not None:
            figs += self.layer_report.render()
        if not figs:
            return []
        figs.append(self._render_conclusion())
        return figs

    def show(self):
        """Render the sheets inline in the notebook and print the localized conclusion."""
        figs = self.render()
        if figs:
            print(self.conclusion_text())
        return figs
