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
Plain-python input normalization shared by the factor analysis reports

Every function converts a hikyuu object (Indicator, FactorSet, KData, funds
records, ...) into a plain python structure so that the report layer never
depends on the bound C++ types when composing charts.

The normalized series shape:

    {"name": str | None, "dates": list | None, "values": list[float]}

`dates` keeps the original date objects (hikyuu Datetime for Indicator/KData
sources, datetime.datetime for numpy/pandas sources) or None when the source
carries no dates; `values` replaces the null price with float('nan') so the
series stays aligned for plotting.
"""
import numpy as np

from hikyuu.core import (Factor, FactorSet, Indicator, KData, KRecordList, MF_EqualWeight,
                         krecords_to_np)

# The ohlc/volume/amount field names of the normalized k-line output
KLINE_FIELDS = ("open", "high", "low", "close", "volume", "amount")

# The default funds fields picked from the backtest play records
PLAY_FIELDS = ("cash", "market_value", "net_assets", "total_assets", "total_base", "profit")

# The record attribute names probed for a single value
_VALUE_ATTRS = ("value", "score", "price")

# The record attribute names probed for a date
_DATE_ATTRS = ("datetime", "date")


def _clean_value(x):
    """Convert one cell into a float; None becomes NaN and the null price is already NaN."""
    if x is None:
        return float("nan")
    return float(x)


def _clean_array(a):
    """Vectorized float conversion; the null price is NaN, so no sentinel mapping is needed."""
    return np.asarray(a, dtype=np.float64).tolist()


def _record_value(rec):
    """Pick the first present value attribute from a record object."""
    for attr in _VALUE_ATTRS:
        v = getattr(rec, attr, None)
        if v is not None:
            return v
    return None


def _record_date(rec):
    """Pick the first present date attribute from a record object."""
    for attr in _DATE_ATTRS:
        d = getattr(rec, attr, None)
        if d is not None:
            return d
    return None


def _check_sequence(x, argname):
    """Reject strings and generators: only sized sequences are accepted."""
    if isinstance(x, (str, bytes)) or not hasattr(x, "__len__"):
        raise TypeError(f"{argname} must be a sized sequence (list/tuple), "
                        f"got {type(x).__name__}")
    return x


def _indicator_to_series(ind, name, idx):
    if name is None:
        name = getattr(ind, "long_name", None) or getattr(ind, "name", None)
    # the built-in to_np conversion already aligns the datetime and valueN columns
    return _ndarray_to_series(ind.to_np(), name, idx)


def _dict_to_series(d, name):
    if "values" not in d:
        raise TypeError("a dict series input must contain the 'values' key")
    sub = to_series(d["values"], name=d.get("name", name))
    if "dates" in d and d["dates"] is not None:
        dates = list(d["dates"])
        if len(dates) != len(sub["values"]):
            raise ValueError(f"the dates length ({len(dates)}) does not match "
                             f"the values length ({len(sub['values'])})")
        sub["dates"] = dates
    return sub


def _sequence_to_series(seq, name):
    dates, values = [], []
    all_dated = bool(seq)
    for x in seq:
        if isinstance(x, (int, float, np.integer, np.floating)):
            values.append(_clean_value(x))
            all_dated = False
            continue
        if isinstance(x, (str, bytes)):
            raise TypeError("a series cannot contain str/bytes elements")
        v = _record_value(x)
        if v is None:
            raise TypeError(f"unsupported series element type: {type(x).__name__}")
        values.append(_clean_value(v))
        d = _record_date(x)
        dates.append(d)
        if d is None:
            all_dated = False
    return {"name": name, "dates": dates if all_dated else None, "values": values}


def _np_datetime_column(arr):
    """Convert the datetime64 column of a structured array into python datetimes."""
    return arr["datetime"].astype("datetime64[us]").tolist()


def _ndarray_to_series(arr, name, idx=0):
    if arr is None or getattr(arr, "size", 0) == 0:
        return {"name": name, "dates": None, "values": []}
    names = arr.dtype.names
    if names:
        # the structured layout of Indicator.to_np: 'datetime' (optional) + 'valueN'
        key = f"value{idx}"
        if key not in names:
            raise ValueError(f"the structured array carries no '{key}' column (fields: {names})")
        dates = _np_datetime_column(arr) if "datetime" in names else None
        return {"name": name, "dates": dates, "values": _clean_array(arr[key])}
    if idx:
        raise ValueError("a plain ndarray carries only the result 0")
    return {"name": name, "dates": None, "values": _clean_array(arr)}


def to_series(data, name=None, idx=0):
    """Normalize one time series into the plain {"name", "dates", "values"} dict.

    Accepted sources: hikyuu Indicator (including the get_ic()/get_icir() results),
    a dict with the 'values' (and optional 'dates') key, a pandas Series-like object
    (with the 'values'/'index' attributes), a numpy ndarray (plain or the structured
    array returned by Indicator.to_np), or a list/tuple of numbers or of records
    carrying the value (and optional date) attributes.

    :param data: the source series; None yields an empty series
    :param str name: the series name, defaulting to the source name when available
    :param int idx: the result index to take from a multi-result Indicator
    :return: {"name": str | None, "dates": list | None, "values": list[float]}
    """
    if data is None:
        return {"name": name, "dates": None, "values": []}

    if isinstance(data, Indicator):
        return _indicator_to_series(data, name, idx)

    if isinstance(data, KData):
        raise TypeError("KData is not a single series, use normalize_kline() instead")

    if isinstance(data, dict):
        return _dict_to_series(data, name)

    if isinstance(data, np.ndarray):
        return _ndarray_to_series(data, name, idx)

    if isinstance(data, (list, tuple)):
        return _sequence_to_series(data, name)

    # the pandas Series-like branch, kept duck-typed to avoid the hard pandas import
    if hasattr(data, "values") and hasattr(data, "index"):
        if name is None:
            name = getattr(data, "name", None)
        index = data.index
        # only a date-like index becomes the dates (a default RangeIndex holds ints)
        has_dates = len(index) > 0 and hasattr(index[0], "year")
        return {"name": name, "dates": list(index) if has_dates else None,
                "values": _clean_array(data.values)}

    raise TypeError(f"unsupported series input type: {type(data).__name__}")


def normalize_ic(ic, name=None):
    """Normalize a get_ic()/get_icir() result (an Indicator) or any plain series.

    :param ic: the IC/ICIR series source, None yields an empty series
    :param str name: the series name, defaulting to "IC"
    :return: the normalized series dict
    """
    return to_series(ic, name=name or "IC")


def to_factor(source, ktype=None, name=None):
    """Return a Factor for a Factor or Indicator input.

    A Factor passes through unchanged (its ktype must match ``ktype`` when given);
    an Indicator is wrapped directly into a Factor (the ktype defaults to DAY).

    :param source: Factor | Indicator
    :param ktype: the expected K-line type (None skips the check on a Factor)
    :param name: the Factor name used when wrapping an Indicator
    :return: Factor
    """
    if isinstance(source, Factor):
        if source.is_null():
            raise ValueError("the Factor input is null or carries no formula; "
                             "construct it with Factor(name, formula, ktype)")
        if ktype is not None and str(source.ktype) != str(ktype):
            raise ValueError(f"the Factor ktype ({source.ktype}) does not match "
                             f"the query ktype ({ktype})")
        return source
    if not isinstance(source, Indicator):
        raise TypeError("the factor input must be a Factor or an Indicator, "
                        f"got {type(source).__name__}")
    factor_name = name or source.name or "FACTOR"
    return Factor(factor_name, source, str(ktype) if ktype is not None else "DAY")


def factor_to_mf(source, stocks, query, ref_stk=None, ic_n=1, spearman=True):
    """Resolve a Factor or Indicator input into a single-factor MultiFactorBase.

    An Indicator is wrapped directly into a Factor first; the Factor is then wrapped
    into a one-factor MF_EqualWeight with save_all_factors=True so that get_ic() /
    get_icir() and the layer playback run on the same MultiFactorBase path.

    :param source: Factor | Indicator
    :param sequence(stock) stocks: the security universe
    :param Query query: the query condition (its ktype must match the Factor)
    :param Stock ref_stk: the reference security used for the date alignment (optional)
    :param int ic_n: the forward-return window of the resolved MultiFactorBase
    :param bool spearman: whether the IC uses the Spearman rank correlation
    :return: MultiFactorBase
    """
    if stocks is None or query is None:
        raise ValueError("a Factor or Indicator input requires stocks and query")
    factor = to_factor(source, ktype=query.ktype)
    fs = FactorSet([factor], query.ktype, factor.block)
    return MF_EqualWeight(fs, stocks, query, ref_stk, int(ic_n), bool(spearman), 0, True)


def factor_source_name(source, name=None):
    """The display name of a factor analysis source (Factor/Indicator/MF/series)."""
    if name:
        return name
    if isinstance(source, (Factor, Indicator)):
        return source.name
    return getattr(source, "name", None)


def normalize_factor_set(factor_set, stocks=None, query=None):
    """Normalize a FactorSet (or an equivalent factor mapping) into a plain dict.

    Without stocks/query only the metadata is resolved; with both provided the
    per-stock factor values are computed through FactorSet.get_values (one
    Indicator per factor per stock) and normalized into series dicts.

    :param factor_set: FactorSet | dict[str, series-like] | list/tuple of Factor | None
    :param stocks: the sized sequence of the stocks to compute the values for
    :param query: the KQuery used together with stocks
    :return: {"name": str | None, "names": list[str], "stocks": list[str] | None,
              "values": list[list[dict]] | None}
    """
    if factor_set is None:
        return {"name": None, "names": [], "stocks": None, "values": None}

    if (stocks is None) != (query is None):
        raise ValueError("stocks and query must be provided together")
    if stocks is not None:
        _check_sequence(stocks, "stocks")

    if isinstance(factor_set, dict):
        names = [str(k) for k in factor_set.keys()]
        values = None
        if stocks is not None:
            raise ValueError("a dict factor mapping has no factor formula; "
                             "stocks/query cannot be computed")
    elif hasattr(factor_set, "get_values") and not isinstance(factor_set, (list, tuple)):
        # the FactorSet-like branch (also covers a single Factor object)
        name = getattr(factor_set, "name", None)
        is_set = True
        try:
            names = [f.name for f in factor_set]
        except TypeError:
            is_set = False
            names = [name]
        values = None
        if stocks is not None:
            raw = factor_set.get_values(stocks, query, tovalue=True)
            if is_set:
                # get_values returns one IndicatorList per stock (one Indicator per factor)
                values = [[to_series(ind, name=names[j] if j < len(names) else None)
                           for j, ind in enumerate(inds)] for inds in raw]
            else:
                # a single Factor yields one Indicator per stock
                values = [[to_series(ind, name=names[0])] for ind in raw]
        return {"name": name, "names": names,
                "stocks": [s.market_code for s in stocks] if stocks is not None else None,
                "values": values}
    elif isinstance(factor_set, (list, tuple)):
        _check_sequence(factor_set, "factor_set")
        names = [getattr(f, "name", None) or str(f) for f in factor_set]
        values = None
        if stocks is not None:
            raise ValueError("a plain Factor list must be wrapped in a FactorSet to compute values")
    else:
        raise TypeError(f"unsupported factor set input type: {type(factor_set).__name__}")

    return {"name": None, "names": names, "stocks": None, "values": values}


_ATTRIBUTION_FIELDS = (
    "actual_excess", "factor_contribution", "specific_return", "execution_loss",
    "residual", "closed", "weight_basis", "caveats", "factor_rows", "factor_diagnostics",
    "exec_rows", "loss_tiers", "part_stability", "gates", "period_start", "period_end",
    "rows_consistent", "run_dir",
)

_LOSS_TIER_FIELDS = (
    "rule_given", "node_adjustable", "part_adjustable", "gate_reject", "unallocated",
    "account_cost",
)


def _empty_attribution():
    return {"actual_excess": None, "factor_contribution": None, "specific_return": None,
            "execution_loss": None, "residual": None, "closed": None,
            "weight_basis": None, "caveats": [], "factor_rows": [], "diagnostics": None,
            "exec_rows": [], "loss_tiers": None, "part_stability": None, "gates": None,
            "period_start": None, "period_end": None, "rows_consistent": None, "run_dir": None}


def normalize_attribution(result):
    """Normalize an attribution result into a plain dict.

    Accepted sources: a bound ``compute_attribution`` result (duck-typed through
    ``factor_rows`` / ``exec_rows``, the plugin is not imported here) or a plain dict
    carrying the same field names. The normalized shape::

        {"actual_excess", "factor_contribution", "specific_return", "execution_loss",
         "residual", "closed", "weight_basis", "caveats", "period_start", "period_end",
         "rows_consistent", "run_dir",
         "factor_rows": [{"name", "exposure", "contribution", "static", "timing"}],
         "diagnostics": {"factor_names", "correlation", "vif_max", "collinear",
                         "weighting"} | None,
         "exec_rows": [{"part", "event", "reason", "side", "stock_id", "market_code",
                        "loss"}],
         "loss_tiers": {"rule_given", "node_adjustable", "part_adjustable",
                        "gate_reject", "unallocated", "account_cost"} | None,
         "part_stability": {"rows": [{"part", "loss", "share"}], "sortable", "flipped",
                            "gap"} | None,
         "gates": {str: bool} | None}

    :param result: the attribution result source, None yields an empty structure
    :return: the plain attribution dict described above
    """
    if result is None:
        return _empty_attribution()

    if isinstance(result, dict):
        source = result
    elif hasattr(result, "factor_rows") or hasattr(result, "exec_rows"):
        source = {k: getattr(result, k, None) for k in _ATTRIBUTION_FIELDS}
    else:
        raise TypeError(f"unsupported attribution result type: {type(result).__name__}")

    rows = []
    for raw in source.get("factor_rows") or []:
        rows.append({"name": _attr_row_get(raw, "factor_name"),
                     "exposure": _attr_row_get(raw, "exposure"),
                     "contribution": _attr_row_get(raw, "contribution"),
                     "static": _attr_row_get(raw, "static_contribution"),
                     "timing": _attr_row_get(raw, "timing_contribution")})

    raw_diag = source.get("factor_diagnostics") or source.get("diagnostics")
    diagnostics = None
    if raw_diag is not None:
        correlation = _attr_row_get(raw_diag, "correlation")
        diagnostics = {"factor_names": list(_attr_row_get(raw_diag, "factor_names") or []),
                       "correlation": [list(r) for r in correlation] if correlation else None,
                       "vif_max": _attr_row_get(raw_diag, "vif_max"),
                       "collinear": _attr_row_get(raw_diag, "collinear"),
                       "weighting": _attr_row_get(raw_diag, "weighting")}

    exec_rows = []
    for raw in source.get("exec_rows") or []:
        exec_rows.append({"part": _attr_row_get(raw, "part"),
                          "event": _attr_row_get(raw, "event"),
                          "reason": _attr_row_get(raw, "reason"),
                          "side": _attr_row_get(raw, "side"),
                          "stock_id": _attr_row_get(raw, "stock_id"),
                          "market_code": _attr_row_get(raw, "market_code"),
                          "loss": _attr_row_get(raw, "loss")})

    raw_tiers = source.get("loss_tiers")
    loss_tiers = None
    if raw_tiers is not None:
        loss_tiers = {name: _attr_row_get(raw_tiers, name) for name in _LOSS_TIER_FIELDS}

    raw_stability = source.get("part_stability")
    part_stability = None
    if raw_stability is not None:
        stability_rows = []
        for raw in _attr_row_get(raw_stability, "rows") or []:
            stability_rows.append({"part": _attr_row_get(raw, "part"),
                                   "loss": _attr_row_get(raw, "loss"),
                                   "share": _attr_row_get(raw, "share")})
        part_stability = {"rows": stability_rows,
                          "sortable": _attr_row_get(raw_stability, "sortable"),
                          "flipped": _attr_row_get(raw_stability, "flipped"),
                          "gap": _attr_row_get(raw_stability, "gap")}

    raw_gates = source.get("gates")
    gates = None
    if raw_gates is not None:
        gates = {}
        for key, value in dict(raw_gates).items():
            if isinstance(value, dict):
                gates[str(key)] = bool(value.get("passed"))
            else:
                gates[str(key)] = bool(getattr(value, "passed", value))

    return {"actual_excess": source.get("actual_excess"),
            "factor_contribution": source.get("factor_contribution"),
            "specific_return": source.get("specific_return"),
            "execution_loss": source.get("execution_loss"),
            "residual": source.get("residual"),
            "closed": source.get("closed"),
            "weight_basis": source.get("weight_basis"),
            "caveats": list(source.get("caveats") or []),
            "factor_rows": rows,
            "diagnostics": diagnostics,
            "exec_rows": exec_rows,
            "loss_tiers": loss_tiers,
            "part_stability": part_stability,
            "gates": gates,
            "period_start": source.get("period_start"),
            "period_end": source.get("period_end"),
            "rows_consistent": source.get("rows_consistent"),
            "run_dir": source.get("run_dir")}


def _attr_row_get(row, key):
    """Read one field from a bound attribution row or its dict form."""
    if isinstance(row, dict):
        return row.get(key)
    return getattr(row, key, None)


def _empty_kline():
    return {"dates": None, **{f: [] for f in KLINE_FIELDS}}


def _krecords_array_to_kline(arr):
    """Unpack the combined structured array of KData.to_np/krecords_to_np."""
    if arr is None or getattr(arr, "size", 0) == 0:
        return _empty_kline()
    return {"dates": _np_datetime_column(arr), **{f: _clean_array(arr[f]) for f in KLINE_FIELDS}}


def normalize_kline(kline):
    """Normalize K-line data into a plain dict of the ohlc/volume/amount lists.

    Accepted sources: a KData object (through its combined to_np conversion), a
    KRecord sequence (list/tuple/KRecordList, through krecords_to_np), a list of
    dicts, or a dict mapping the field names (and an optional 'dates'/'datetime'
    key) to series-like values.

    :param kline: the K-line source, None yields an empty structure
    :return: {"dates": list | None, "open": list[float], "high": ..., "low": ...,
              "close": ..., "volume": ..., "amount": ...}
    """
    if kline is None:
        return _empty_kline()

    if isinstance(kline, KData):
        return _krecords_array_to_kline(kline.to_np())

    if isinstance(kline, dict):
        dates = kline.get("dates")
        if dates is None:
            dates = kline.get("datetime")
        fields = {f: to_series(kline[f])["values"] if f in kline else [] for f in KLINE_FIELDS}
        return {"dates": list(dates) if dates is not None else None, **fields}

    if isinstance(kline, (str, bytes)) or not hasattr(kline, "__len__"):
        raise TypeError(f"unsupported k-line input type: {type(kline).__name__}")

    if not isinstance(kline, (list, tuple)):
        # the bound KRecordList-like sequences go through the same combined shortcut
        return _krecords_array_to_kline(krecords_to_np(kline))

    try:
        # krecords_to_np requires the bound KRecordList, not a plain python list
        return _krecords_array_to_kline(krecords_to_np(KRecordList(kline)))
    except (TypeError, RuntimeError):
        pass  # not a KRecord sequence, fall back to the generic record loop

    dates, fields = [], {f: [] for f in KLINE_FIELDS}
    for rec in kline:
        if isinstance(rec, dict):
            d = rec.get("datetime", rec.get("date"))
            get = lambda f: rec.get(f)  # noqa: E731
        else:
            d = _record_date(rec)
            get = lambda f: getattr(rec, f, None)  # noqa: E731
        dates.append(d)
        for f in KLINE_FIELDS:
            fields[f].append(_clean_value(get(f)))
    if not all(d is not None for d in dates):
        dates = None
    return {"dates": dates, **fields}


def normalize_play_output(play, dates=None, fields=None):
    """Normalize a backtest play output into plain per-field series.

    Accepted sources: a list/tuple of dated or dateless funds records (e.g.
    TradeManager.get_funds_list results, MomentResult records), or a dict mapping
    the field names to series-like values.

    :param play: the play output source, None yields an empty structure
    :param dates: the aligned date list for the dateless records (e.g. FundsRecord)
    :param fields: the field names to pick (the records default to PLAY_FIELDS, a dict
        to all its keys)
    :return: {"dates": list | None, "fields": {str: series dict}}
    """
    if play is None:
        return {"dates": None, "fields": {}}

    if dates is not None:
        _check_sequence(dates, "dates")
        dates = list(dates)

    if isinstance(play, dict):
        if fields is not None:
            _check_sequence(fields, "fields")
            names = [f for f in fields if f in play]
            if not names:
                raise TypeError(f"the play dict carries none of the fields {tuple(fields)}")
        else:
            names = list(play)
        series = {}
        for k in names:
            s = to_series(play[k], name=str(k))
            if dates is not None:
                if len(dates) != len(s["values"]):
                    raise ValueError(f"the dates length ({len(dates)}) does not match "
                                     f"the '{k}' values length ({len(s['values'])})")
                s["dates"] = dates
            series[k] = s
        return {"dates": dates, "fields": series}

    if isinstance(play, (list, tuple)):
        _check_sequence(play, "play")
        if not play:
            return {"dates": dates, "fields": {}}
        if fields is not None:
            _check_sequence(fields, "fields")
        field_names = fields or PLAY_FIELDS
        present = [f for f in field_names if hasattr(play[0], f)]
        if not present:
            raise TypeError(f"the play records carry none of the fields {tuple(field_names)}")
        if dates is None:
            probed = [_record_date(r) for r in play]
            dates = probed if all(d is not None for d in probed) else None
        elif len(dates) != len(play):
            raise ValueError(f"the dates length ({len(dates)}) does not match "
                             f"the records length ({len(play)})")
        series = {f: {"name": f, "dates": dates,
                      "values": [_clean_value(getattr(r, f, None)) for r in play]}
                  for f in present}
        return {"dates": dates, "fields": series}

    raise TypeError(f"unsupported play output type: {type(play).__name__}")
