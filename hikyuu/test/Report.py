#!/usr/bin/python
# -*- coding: utf-8 -*-

# ===============================================================================
# Author: fasiondog
# History: 1) 20261221, Added by fasiondog
#          regression tests for the hikyuu.draw.report package: the input
#          normalization utilities, the chart data helpers and the
#          FactorICReport/LayerReturnReport composition
# ===============================================================================

import contextlib
import io
import math
import tempfile
import unittest
import matplotlib.pyplot as plt
from matplotlib.colors import to_rgba
from test_init import *
import numpy as np
import pandas as pd
from hikyuu import constant
from hikyuu.draw.report import (FactorICReport, LayerReturnReport, AttributionReport,
                                FactorAnalysisReport, factor_verdict, save_png)
from hikyuu.draw.report import charts as report_charts
from hikyuu.draw.report.charts import (acf_data, create_sheet, cum_compound, cum_sum,
                                       draw_mean_line, draw_matrix_heatmap,
                                       draw_monthly_heatmap, draw_stats_heatmap, ic_stats,
                                       monthly_mean_matrix, monthly_return_matrix,
                                       nav_to_returns, plot_series, qq_data, return_stats,
                                       rolling_mean, updown_cmap, updown_colors)
from hikyuu.draw.report.normalize import (to_series, normalize_attribution,
                                          normalize_factor_set, normalize_kline,
                                          normalize_play_output)
from hikyuu.draw.report.factor_analysis_report import (_ann_days_for_query, _spearman,
                                                       _suggestion, VERDICTS)
import os

os.environ.setdefault("MPLBACKEND", "Agg")


class ReportNormalizeTest(unittest.TestCase):
    def test_to_series_plain_containers(self):
        # null price cells become NaN so the series stays aligned
        s = to_series([1.0, 2.0, constant.null_price])
        self.assertIsNone(s["dates"])
        self.assertEqual(len(s["values"]), 3)
        self.assertTrue(math.isnan(s["values"][2]))

        # empty and None inputs yield the empty series
        self.assertEqual(to_series([])["values"], [])
        self.assertEqual(to_series(None)["values"], [])

        # the dict form passes the dates through and takes the series name from the dict
        s = to_series({"name": "x", "dates": [1, 2], "values": [0.5, 0.6]})
        self.assertEqual(s["name"], "x")
        self.assertEqual(s["dates"], [1, 2])

        # numpy and pandas sources
        self.assertEqual(to_series(np.array([1.0, 2.0]))["values"], [1.0, 2.0])
        s = to_series(pd.Series([1.0, 2.0], index=pd.to_datetime(["2020-01-01", "2020-01-02"])))
        self.assertEqual(len(s["dates"]), 2)
        self.assertEqual(s["values"], [1.0, 2.0])

    def test_to_series_pandas_index(self):
        # a default RangeIndex is not date-like and must not become the dates
        s = to_series(pd.Series([0.1, -0.1, 0.2]))
        self.assertIsNone(s["dates"])
        self.assertEqual(s["values"], [0.1, -0.1, 0.2])
        # a string index is not date-like either, an empty index stays dateless
        self.assertIsNone(to_series(pd.Series([1.0], index=["a"]))["dates"])
        self.assertIsNone(to_series(pd.Series([], dtype=float))["dates"])
        # a DatetimeIndex still becomes the dates
        s = to_series(pd.Series([1.0, 2.0], index=pd.to_datetime(["2020-01-01", "2020-01-02"])))
        self.assertEqual(len(s["dates"]), 2)
        # the default-index series renders instead of crashing on the int dates
        figs = FactorICReport(pd.Series([0.1, -0.1, 0.2])).show()
        self.assertEqual(len(figs), 1)
        plt.close("all")

    def test_to_series_dict_length_mismatch(self):
        # a dict whose dates and values lengths differ is rejected up front
        with self.assertRaises(ValueError):
            to_series({"dates": [1, 2], "values": [0.1]})

    def test_to_series_rejects_invalid_inputs(self):
        # generators would be silently exhausted, strings are not series
        with self.assertRaises(TypeError):
            to_series((x for x in [1.0]))
        with self.assertRaises(TypeError):
            to_series("abc")
        with self.assertRaises(TypeError):
            to_series({"dates": [1]})  # missing the values key
        with self.assertRaises(TypeError):
            to_series([object()])  # elements carry no value attribute

    def test_to_series_indicator(self):
        # the Indicator source keeps the dates and maps the invalid prefix to NaN
        k = sm["sh000001"].get_kdata(Query(-50))
        s = to_series(k.close)
        self.assertEqual(len(s["values"]), 50)
        self.assertEqual(len(s["dates"]), 50)

        ma = MA(k.close, 5)
        s = to_series(ma)
        self.assertEqual(len(s["values"]), 50)
        self.assertTrue(math.isnan(s["values"][0]))

    def test_normalize_kline(self):
        # the KData and the KRecord list paths must give identical results
        k = sm["sh000001"].get_kdata(Query(-50))
        kl = normalize_kline(k)
        self.assertEqual(len(kl["dates"]), 50)
        for f in ("open", "high", "low", "close", "volume", "amount"):
            self.assertEqual(len(kl[f]), 50)
        kl2 = normalize_kline(list(k))
        self.assertEqual(kl2["close"], kl["close"])
        self.assertEqual(kl2["dates"], kl["dates"])

        # the dict form only fills the given fields
        kl3 = normalize_kline({"close": [1.0, 2.0], "dates": [3, 4]})
        self.assertEqual(kl3["close"], [1.0, 2.0])
        self.assertEqual(kl3["open"], [])

        # None and empty inputs
        self.assertEqual(normalize_kline(None)["close"], [])
        with self.assertRaises(TypeError):
            normalize_kline("abc")

    def test_normalize_factor_set(self):
        stks = [sm['sh000001'], sm['sz000001']]
        q = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.NO_RECOVER)

        fs = FactorSet("report_norm_test")
        fs.add("F1", MA(CLOSE(), n=5))
        fs.add("F2", MA(CLOSE(), n=10))

        # metadata only without stocks/query
        meta = normalize_factor_set(fs)
        self.assertEqual(meta["names"], ["F1", "F2"])
        self.assertIsNone(meta["values"])

        # per-stock values: one series per factor per stock
        panel = normalize_factor_set(fs, stocks=stks, query=q)
        self.assertEqual(len(panel["values"]), 2)
        self.assertEqual(len(panel["values"][0]), 2)
        self.assertGreater(len(panel["values"][0][0]["values"]), 0)
        self.assertEqual(panel["values"][0][1]["name"], "F2")

        # stocks and query must be provided together
        with self.assertRaises(ValueError):
            normalize_factor_set(fs, stocks=stks)

        # None and the dict mapping
        self.assertEqual(normalize_factor_set(None)["names"], [])
        d = normalize_factor_set({"a": [1.0, 2.0]})
        self.assertEqual(d["names"], ["a"])
        # a dict mapping cannot compute values for stocks
        with self.assertRaises(ValueError):
            normalize_factor_set({"a": [1.0]}, stocks=stks, query=q)

    def test_normalize_play_output(self):
        # the funds records carry no own dates, they align to the given date list
        k = sm["sh000001"].get_kdata(Query(-50))
        tm = crtTM(Datetime(201101040000), 100000)
        dates = k.get_datetime_list()
        fl = tm.get_funds_list(dates)
        play = normalize_play_output(fl, dates=dates)
        self.assertIn("net_assets", play["fields"])
        self.assertEqual(len(play["fields"]["net_assets"]["values"]), len(fl))
        self.assertEqual(play["dates"], list(dates))

        # the dates length must match the records length
        with self.assertRaises(ValueError):
            normalize_play_output(fl, dates=list(dates)[:10])

        # the dict form normalizes every entry as a series and aligns the dates
        play2 = normalize_play_output({"ret": [0.1, 0.2]})
        self.assertEqual(play2["fields"]["ret"]["values"], [0.1, 0.2])
        dates2 = [Datetime(202001030000), Datetime(202001060000)]
        play3 = normalize_play_output({"ret": [0.1, 0.2]}, dates=dates2)
        self.assertEqual(play3["fields"]["ret"]["dates"], dates2)
        with self.assertRaises(ValueError):
            normalize_play_output({"ret": [0.1]}, dates=dates2)

        # the fields argument also filters the dict entries
        play4 = normalize_play_output({"ret": [0.1, 0.2], "nav": [1.0, 1.1]}, fields=["ret"])
        self.assertEqual(list(play4["fields"]), ["ret"])
        with self.assertRaises(TypeError):
            normalize_play_output({"ret": [0.1]}, fields=["nav"])

        # None and empty inputs
        self.assertEqual(normalize_play_output(None)["fields"], {})
        self.assertEqual(normalize_play_output([])["fields"], {})


class ReportChartsTest(unittest.TestCase):
    def test_rolling_mean(self):
        self.assertEqual(rolling_mean([1.0, 2.0, 3.0], 2), [1.0, 1.5, 2.5])
        # NaN cells are skipped in the window mean
        r = rolling_mean([float("nan"), 2.0], 2)
        self.assertTrue(math.isnan(r[0]))
        self.assertEqual(r[1], 2.0)
        self.assertIsNone(rolling_mean([1.0], 0))
        # boundary window sizes: n=1 keeps the NaN cells, a window longer than the
        # series means one single window, an all-NaN series yields all NaN
        r1 = rolling_mean([1.0, float("nan"), 3.0], 1)
        self.assertEqual(r1[0], 1.0)
        self.assertTrue(math.isnan(r1[1]))
        self.assertEqual(r1[2], 3.0)
        r2 = rolling_mean([1.0, 2.0], 5)
        self.assertEqual(r2[0], 1.0)
        self.assertEqual(r2[1], 1.5)
        self.assertTrue(all(math.isnan(v) for v in rolling_mean([float("nan")] * 3, 2)))

    def test_cum_sum(self):
        self.assertEqual(cum_sum([1.0, float("nan"), 2.0]), [1.0, 1.0, 3.0])

    def test_ic_stats(self):
        s = ic_stats([0.1, -0.1, 0.1, -0.1])
        self.assertEqual(s["n"], 4)
        self.assertAlmostEqual(s["mean"], 0.0)
        self.assertAlmostEqual(s["pos_ratio"], 0.5)
        # the symmetric sample has zero skew and a zero t statistic
        self.assertAlmostEqual(s["skew"], 0.0)
        self.assertAlmostEqual(s["t"], 0.0)
        self.assertAlmostEqual(s["p"], 1.0)
        self.assertIsNone(ic_stats([]))
        self.assertIsNone(ic_stats([float("nan")]))

    def test_ic_stats_overlap(self):
        # an overlapping forward-return window deflates the naive t by sqrt(overlap)
        vals = [0.10, 0.20, 0.05, 0.15, 0.12, 0.18, 0.08, 0.14]
        naive = ic_stats(vals)
        adj = ic_stats(vals, overlap=4)
        self.assertAlmostEqual(adj["t"], naive["t"] / 2.0)
        self.assertAlmostEqual(adj["p"], math.erfc(abs(adj["t"]) / math.sqrt(2.0)))
        self.assertGreater(adj["p"], naive["p"])
        # overlap 1 / 0 / None leave the naive statistics untouched
        for ov in (0, 1, None):
            self.assertAlmostEqual(ic_stats(vals, overlap=ov)["t"], naive["t"])
            self.assertAlmostEqual(ic_stats(vals, overlap=ov)["p"], naive["p"])

    def test_monthly_mean_matrix(self):
        dates = [Datetime(202001050000), Datetime(202001200000), Datetime(202003020000)]
        years, matrix = monthly_mean_matrix(dates, [0.1, 0.3, float("nan")])
        self.assertEqual(years, [2020])
        self.assertAlmostEqual(matrix[0][0], 0.2)
        self.assertTrue(math.isnan(matrix[0][1]))
        self.assertTrue(math.isnan(matrix[0][2]))
        # all-NaN values or missing dates yield no matrix
        self.assertIsNone(monthly_mean_matrix(dates, [float("nan")] * 3))
        self.assertIsNone(monthly_mean_matrix(None, [0.1]))

    def test_monthly_return_matrix(self):
        dates = [Datetime(202001050000), Datetime(202001200000), Datetime(202003020000)]
        years, matrix = monthly_return_matrix(dates, [0.1, 0.1, float("nan")])
        self.assertEqual(years, [2020])
        # the january cells compound 1.1 * 1.1 - 1
        self.assertAlmostEqual(matrix[0][0], 0.21)
        self.assertTrue(math.isnan(matrix[0][1]))
        self.assertTrue(math.isnan(matrix[0][2]))
        self.assertIsNone(monthly_return_matrix(None, [0.1]))

    def test_nav_to_returns(self):
        r = nav_to_returns([100.0, 110.0, 99.0, float("nan"), 50.0])
        self.assertTrue(math.isnan(r[0]))
        self.assertAlmostEqual(r[1], 0.1)
        self.assertAlmostEqual(r[2], -0.1)
        self.assertTrue(math.isnan(r[3]))
        self.assertTrue(math.isnan(r[4]))
        # a non-positive previous NAV yields a NaN return
        self.assertTrue(math.isnan(nav_to_returns([0.0, 10.0])[1]))

    def test_cum_compound(self):
        c = cum_compound([0.1, -0.1, float("nan")])
        self.assertAlmostEqual(c[0], 1.1)
        self.assertAlmostEqual(c[1], 0.99)
        self.assertAlmostEqual(c[2], 0.99)

    def test_return_stats(self):
        s = return_stats([0.1, -0.1, 0.1, -0.1])
        self.assertEqual(s["win_rate"], 50.0)
        self.assertAlmostEqual(s["ann_ret"], (0.9801 ** (244 / 4) - 1) * 100, places=6)
        # the compounded curve dips to 0.9801 against the 1.1 peak
        self.assertAlmostEqual(s["mdd"], (1.1 - 0.9801) / 1.1 * 100, places=6)
        # a monotonic gain series has zero std, so the ratios are undefined
        s2 = return_stats([0.01] * 10)
        self.assertTrue(math.isnan(s2["sharpe"]))
        self.assertTrue(math.isnan(s2["sortino"]))
        self.assertTrue(math.isnan(s2["calmar"]))
        self.assertAlmostEqual(s2["win_rate"], 100.0)
        self.assertIsNone(return_stats([]))
        self.assertIsNone(return_stats([float("nan")]))

    def test_return_stats_total_loss(self):
        # a wiped-out curve seeds the drawdown from the initial capital and stays finite
        s = return_stats([-1.0, 0.0, 0.0])
        self.assertEqual(s["ann_ret"], -100.0)
        self.assertEqual(s["mdd"], 100.0)
        self.assertEqual(s["win_rate"], 0.0)

    def test_updown_scheme(self):
        # the intl scheme is the default; the cn scheme swaps the gain/loss colors and flips
        # the return heatmaps to the red-high colormap
        self.assertEqual(updown_colors(), ("darkgreen", "crimson"))
        self.assertEqual(updown_cmap(), "RdYlGn")
        self.assertEqual(updown_colors("cn"), ("crimson", "darkgreen"))
        self.assertEqual(updown_cmap("cn"), "RdYlGn_r")
        fig, ax = plt.subplots()
        draw_monthly_heatmap(ax, [2020], [[0.1] * 12], cmap=updown_cmap("cn"))
        self.assertEqual(ax.images[0].get_cmap().name, "RdYlGn_r")
        plt.close(fig)
        fig, ax = plt.subplots()
        draw_monthly_heatmap(ax, [2020], [[0.1] * 12])
        self.assertEqual(ax.images[0].get_cmap().name, "RdYlGn")
        plt.close(fig)
        with self.assertRaises(ValueError):
            updown_colors("xxx")
        with self.assertRaises(ValueError):
            updown_colors(["cn"])
        with self.assertRaises(ValueError):
            updown_cmap("xxx")

    def test_updown_scheme_report_param(self):
        # the scheme is a per-report parameter; an unknown name is rejected at construction
        layers = {"a": [1.0, 1.1, 0.9], "b": [1.0, 0.95, 1.05]}
        figs = LayerReturnReport(layers, updown_scheme="cn").show()
        images = [im for ax in figs[0].get_axes() for im in ax.images]
        self.assertTrue(images)
        self.assertTrue(all(im.get_cmap().name == "RdYlGn_r" for im in images))
        plt.close("all")
        figs = LayerReturnReport(layers).show()
        images = [im for ax in figs[0].get_axes() for im in ax.images]
        self.assertTrue(images)
        self.assertTrue(all(im.get_cmap().name == "RdYlGn" for im in images))
        plt.close("all")

        result = {"actual_excess": 0.1,
                  "factor_rows": [{"factor_name": "F1", "exposure": 0.5,
                                   "contribution": 0.12, "static_contribution": 0.12,
                                   "timing_contribution": 0.0}]}
        figs = AttributionReport(result, updown_scheme="cn").show()
        bars = figs[0].get_axes()[0].patches
        self.assertEqual(bars[0].get_facecolor(), to_rgba("crimson"))
        plt.close("all")
        figs = AttributionReport(result).show()
        bars = figs[0].get_axes()[0].patches
        self.assertEqual(bars[0].get_facecolor(), to_rgba("darkgreen"))
        plt.close("all")

        with self.assertRaises(ValueError):
            LayerReturnReport(layers, updown_scheme="xxx")
        with self.assertRaises(ValueError):
            LayerReturnReport(layers, updown_scheme=["cn"])
        with self.assertRaises(ValueError):
            AttributionReport(result, updown_scheme="xxx")

    def test_save_png(self):
        figs = LayerReturnReport({"a": [1.0, 1.1, 0.9], "b": [1.0, 0.95, 1.05]}).show()
        with tempfile.TemporaryDirectory() as tmp:
            paths = save_png(figs, tmp, prefix="lr_")
            self.assertEqual(len(paths), 1)
            self.assertTrue(paths[0].endswith("lr_report_fig1.png"))
            self.assertGreater(os.path.getsize(paths[0]), 0)
        plt.close("all")

    def test_save_png_single_figure(self):
        # a single Figure is accepted as well as a list
        figs = LayerReturnReport({"a": [1.0, 1.1, 0.9], "b": [1.0, 0.95, 1.05]}).show()
        with tempfile.TemporaryDirectory() as tmp:
            paths = save_png(figs[0], tmp)
            self.assertEqual(len(paths), 1)
            self.assertTrue(paths[0].endswith("report_fig1.png"))
        plt.close("all")

    def test_draw_exports_report(self):
        # the report package hangs off hikyuu.draw like the vl/el/kf submodules
        import hikyuu.draw as hdraw
        self.assertIn("report", hdraw.__all__)
        self.assertTrue(hasattr(hdraw, "report"))
        self.assertTrue(hasattr(hdraw.report, "FactorICReport"))

    def test_draw_stats_heatmap_annotates_values(self):
        # the one-row strip carries no row labels, its cells still must be annotated
        fig, ax = plt.subplots()
        stats = {"mean": 0.1, "std": 0.2, "skew": 0.0, "kurt": -0.5, "t": 2.0, "p": 0.05}
        draw_stats_heatmap(ax, stats)
        self.assertEqual(len(ax.texts), 6)
        plt.close(fig)

    def test_qq_data(self):
        # the sample quantiles are standardized, so they are zero-mean unit-std
        theo, sample = qq_data([0.1, 0.2, 0.3, 0.4])
        self.assertEqual(len(theo), 4)
        self.assertAlmostEqual(sum(sample), 0.0, places=9)
        self.assertAlmostEqual(sample[0], -sample[-1], places=9)
        self.assertLess(theo[0], theo[-1])
        self.assertIsNone(qq_data([0.1, 0.2]))
        self.assertIsNone(qq_data([0.5, 0.5, 0.5]))  # zero std

    def test_acf_data(self):
        # a perfectly alternating series has the lag-1 autocorrelation near -1
        lags, acf = acf_data([1.0, -1.0] * 10, max_lag=2)
        self.assertEqual(lags, [1, 2])
        self.assertAlmostEqual(acf[0], -1.0, places=6)
        self.assertAlmostEqual(acf[1], 1.0, places=6)
        # too short series produce no lags
        self.assertEqual(acf_data([1.0], 5)[0], [])

    def test_create_sheet_boundary(self):
        # the single-axes branch (n == 1) and the multi-axes list branch
        self.assertEqual(len(create_sheet(1)), 1)
        self.assertEqual(len(create_sheet(3)), 3)
        plt.close("all")

    def test_draw_mean_line(self):
        fig, ax = plt.subplots()
        self.assertAlmostEqual(draw_mean_line(ax, [0.1, 0.3]), 0.2)
        self.assertEqual(len(ax.lines), 1)
        self.assertEqual(len(ax.texts), 1)
        # an all-NaN series draws nothing
        self.assertIsNone(draw_mean_line(ax, [float("nan")]))
        self.assertEqual(len(ax.lines), 1)
        plt.close(fig)

    def test_draw_matrix_heatmap_minimal(self):
        # the 1x1 matrix with no row labels still annotates its single cell
        fig, ax = plt.subplots()
        draw_matrix_heatmap(ax, [], ["metric"], [[0.5]])
        self.assertEqual(len(ax.texts), 1)
        self.assertEqual(len(ax.get_yticks()), 0)
        plt.close(fig)

    def test_plot_series_dates_memo(self):
        # the per-axes memo reuses the DatetimeList alignment across the panel series
        fig, ax = plt.subplots()
        dates = [Datetime(202001030000), Datetime(202001060000), Datetime(202001070000)]
        plot_series(ax, {"dates": dates, "values": [1.0, 1.1, 0.9]})
        self.assertIn(ax, report_charts._AX_DATES_MEMO)
        align = report_charts._AX_DATES_MEMO[ax][1]
        plot_series(ax, {"dates": dates, "values": [1.0, 0.95, 1.05]})
        # the shared dates object hits the memo, the alignment is built only once
        self.assertIs(report_charts._AX_DATES_MEMO[ax][1], align)
        self.assertEqual(len(ax.lines), 2)
        # different dates on the same axes refresh the memo
        d2 = [Datetime(202001030000), Datetime(202001060000), Datetime(202001090000)]
        plot_series(ax, {"dates": d2, "values": [1.0, 1.0, 1.0]})
        self.assertIsNot(report_charts._AX_DATES_MEMO[ax][1], align)
        self.assertEqual(len(ax.lines), 3)
        plt.close(fig)


class ReportRenderTest(unittest.TestCase):
    def _build_mf(self):
        stks = [sm['sh000001'], sm['sz000001']]
        query = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.NO_RECOVER)
        mf = MF_EqualWeight([MA(CLOSE(), n=5)], stks, query, stks[0])
        mf.set_param('save_all_factors', True)
        return mf

    def test_ic_report_prepare_from_mf(self):
        mf = self._build_mf()
        rep = FactorICReport(mf).prepare()
        self.assertIsNotNone(rep.ic)
        self.assertGreater(len(rep.ic["values"]), 0)
        self.assertIsNotNone(rep.icir)
        self.assertEqual(rep.icir["name"], "ICIR")

    def test_ic_report_prepare_from_plain_series(self):
        # a plain series source is normalized directly, without the ICIR part
        rep = FactorICReport([0.1, 0.2, 0.3]).prepare()
        self.assertEqual(rep.ic["name"], "IC")
        self.assertEqual(rep.ic["values"], [0.1, 0.2, 0.3])
        self.assertIsNone(rep.icir)

    def test_ic_report_prepare_from_factor_and_indicator(self):
        # a Factor / Indicator factor input is wrapped into a single-factor MF and
        # yields the same IC / ICIR series as the equivalent MF_EqualWeight
        stks = [sm['sh000001'], sm['sz000001']]
        query = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.NO_RECOVER)
        ind = MA(CLOSE(), n=5)
        factor = Factor("ft_ic_input", ind, "DAY")
        mf = MF_EqualWeight([ind], stks, query, stks[0], 5, True, 0, True)
        rep_mf = FactorICReport(mf, ic_n=5).prepare()
        rep_f = FactorICReport(factor, ic_n=5, stocks=stks, query=query,
                               ref_stk=stks[0]).prepare()
        rep_i = FactorICReport(ind, ic_n=5, stocks=stks, query=query,
                               ref_stk=stks[0]).prepare()
        self.assertGreater(len(rep_f.ic["values"]), 0)
        self.assertTrue(np.allclose(rep_mf.ic["values"], rep_f.ic["values"], equal_nan=True))
        self.assertTrue(np.allclose(rep_mf.ic["values"], rep_i.ic["values"], equal_nan=True))
        self.assertTrue(np.allclose(rep_mf.icir["values"], rep_f.icir["values"], equal_nan=True))
        # the default window of a Factor input is 1
        rep_default = FactorICReport(factor, stocks=stks, query=query,
                                     ref_stk=stks[0]).prepare()
        mf1 = MF_EqualWeight([ind], stks, query, stks[0], 1, True, 0, True)
        self.assertTrue(np.allclose(rep_default.ic["values"],
                                    FactorICReport(mf1).prepare().ic["values"], equal_nan=True))
        # the default title uses the Factor / Indicator name
        figs = FactorICReport(factor, stocks=stks, query=query, ref_stk=stks[0]).show()
        self.assertEqual(figs[0]._suptitle.get_text(), "IC Sheet (FT_IC_INPUT)")
        figs_i = FactorICReport(ind, stocks=stks, query=query, ref_stk=stks[0]).show()
        self.assertEqual(figs_i[0]._suptitle.get_text(), "IC Sheet (MA)")
        plt.close("all")

    def test_ic_report_factor_input_validation(self):
        stks = [sm['sh000001'], sm['sz000001']]
        query = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.NO_RECOVER)
        ind = MA(CLOSE(), n=5)
        factor = Factor("ft_ic_validation", ind, "DAY")
        with self.assertRaises(ValueError):
            FactorICReport(factor)  # a Factor input needs stocks and query
        with self.assertRaises(ValueError):
            FactorICReport(factor, stocks=stks)
        with self.assertRaises(TypeError):
            FactorICReport(factor, stocks=stks, query=[1, 2])
        with self.assertRaises(ValueError):
            FactorICReport(factor, stocks=[], query=query)
        with self.assertRaises(ValueError):
            FactorICReport(Factor("ft_ic_week", ind, "WEEK"), stocks=stks, query=query)
        with self.assertRaises(ValueError):
            FactorICReport(Factor("NO_SUCH_FACTOR_FT_IC", "DAY"), stocks=stks, query=query)
        # an Indicator without stocks/query stays a plain IC series
        rep = FactorICReport(PRICELIST([0.1, -0.1, 0.2])).prepare()
        self.assertEqual(rep.ic["values"], [0.1, -0.1, 0.2])
        self.assertIsNone(rep.icir)

    def test_ic_report_render(self):
        mf = self._build_mf()
        figs = FactorICReport(mf).show()
        # the AlphaPurify-style sheet is a single column of seven panels
        self.assertEqual(len(figs), 1)
        titles = [ax.get_title() for ax in figs[0].get_axes() if ax.get_title()]
        self.assertEqual(titles, ["IC", "Cumulative IC", "ICIR", "IC Self-Correlation",
                                  "IC Q-Q Graph", "Aggregated IC", "IC Statistics"])
        self.assertTrue(figs[0]._suptitle.get_text().startswith("IC Sheet"))
        plt.close("all")

    def test_ic_report_render_empty_input(self):
        # the empty source skips the drawing instead of raising
        self.assertEqual(FactorICReport(None).render(), [])
        self.assertEqual(FactorICReport([]).render(), [])

    def test_ic_report_render_short_series(self):
        # a 2-point series degrades the ICIR/Q-Q/monthly panels to placeholders
        # instead of raising (the minimum non-empty input)
        figs = FactorICReport([0.1, -0.1]).show()
        self.assertEqual(len(figs), 1)
        titles = [ax.get_title() for ax in figs[0].get_axes() if ax.get_title()]
        self.assertEqual(titles, ["IC", "Cumulative IC", "ICIR", "IC Self-Correlation",
                                  "IC Q-Q Graph", "Aggregated IC", "IC Statistics"])
        plt.close("all")

    def test_ic_report_requires_save_all_factors(self):
        # without save_all_factors get_ic() is empty; the skip message carries the hint
        stks = [sm['sh000001'], sm['sz000001']]
        query = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.NO_RECOVER)
        mf = MF_EqualWeight([MA(CLOSE(), n=5)], stks, query, stks[0])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            figs = FactorICReport(mf).show()
        self.assertEqual(figs, [])
        self.assertIn("save_all_factors", buf.getvalue())

    def test_ic_report_name_and_prepare_reuse(self):
        # the name overrides the title and the prepared IC data is reused by show()
        rep = FactorICReport([0.1, -0.1], name="MyIC").prepare()
        calls = []
        orig = rep.prepare
        rep.prepare = lambda: calls.append(1) or orig()
        figs = rep.show()
        self.assertEqual(len(figs), 1)
        self.assertEqual(figs[0]._suptitle.get_text(), "IC Sheet (MyIC)")
        self.assertEqual(calls, [])
        plt.close("all")

    def test_layer_report_prepare_nav(self):
        dates = [Datetime(202001030000), Datetime(202001060000), Datetime(202001070000)]
        lr = LayerReturnReport({"top": {"dates": dates, "values": [100.0, 110.0, 99.0]},
                                "bottom": {"dates": dates, "values": [100.0, 90.0, 91.0]}}).prepare()
        self.assertEqual([s["name"] for s in lr.series], ["top", "bottom"])
        # the NAV curves normalize to the first finite value
        self.assertAlmostEqual(lr.navs[0]["values"][0], 1.0)
        self.assertAlmostEqual(lr.navs[0]["values"][1], 1.1)
        self.assertAlmostEqual(lr.navs[1]["values"][1], 0.9)
        # the per-period returns come from the NAV ratios
        self.assertAlmostEqual(lr.rets[0][1], 0.1)
        self.assertAlmostEqual(lr.rets[0][2], -0.1)
        # the spread is the first layer minus the last one (the descending score order)
        self.assertAlmostEqual(lr.spread["values"][1], 0.2)
        self.assertAlmostEqual(lr.cum_spread["values"][1], 1.2)
        self.assertIn("LS", lr.stats)
        self.assertIsNotNone(lr.stats["LS"])
        self.assertIsNotNone(lr.monthly)

    def test_layer_report_spread_sides(self):
        dates = [Datetime(202001030000), Datetime(202001060000), Datetime(202001070000)]
        layers = {"top": {"dates": dates, "values": [100.0, 110.0, 99.0]},
                  "bottom": {"dates": dates, "values": [100.0, 90.0, 91.0]}}
        # the sides are selectable by name or index
        lr = LayerReturnReport(layers, top="bottom", bottom="top").prepare()
        self.assertAlmostEqual(lr.spread["values"][1], -0.2)
        lr2 = LayerReturnReport(layers, top=1, bottom=0).prepare()
        self.assertAlmostEqual(lr2.spread["values"][1], -0.2)
        with self.assertRaises(ValueError):
            LayerReturnReport(layers, top="missing").prepare()
        with self.assertRaises(IndexError):
            LayerReturnReport(layers, top=5).prepare()
        # a single layer cannot form a spread
        lr3 = LayerReturnReport({"only": {"dates": dates, "values": [1.0, 2.0, 1.5]}}).prepare()
        self.assertIsNone(lr3.spread)
        self.assertNotIn("LS", lr3.stats)

    def test_layer_report_prepare_returns_input(self):
        # with is_nav=False the series are the per-period returns themselves
        lr = LayerReturnReport({"a": [0.1, 0.2, -0.1], "b": [0.0, 0.1, 0.0]},
                               is_nav=False).prepare()
        self.assertAlmostEqual(lr.spread["values"][0], 0.1)
        self.assertAlmostEqual(lr.navs[0]["values"][2], 1.1 * 1.2 * 0.9)

    def test_layer_report_prepare_with_tm(self):
        # a TradeManager layer takes its NAV curve from the funds records
        dates = sm["sh000001"].get_kdata(Query(-20)).get_datetime_list()
        tm1 = crtTM(Datetime(201101040000), 100000)
        tm2 = crtTM(Datetime(201101040000), 200000)
        lr = LayerReturnReport({"top": tm1, "bottom": tm2}, dates=dates).prepare()
        self.assertEqual(len(lr.series[0]["values"]), len(dates))
        self.assertEqual(lr.series[0]["dates"], list(dates))
        self.assertAlmostEqual(lr.navs[0]["values"][0], 1.0)
        # the flat NAV curves give zero returns and a zero spread
        self.assertTrue(all(v == 0.0 for v in lr.rets[0][1:]))
        self.assertAlmostEqual(lr.spread["values"][1], 0.0)
        self.assertIsNotNone(lr.monthly)
        # a TradeManager layer requires the dates argument
        with self.assertRaises(ValueError):
            LayerReturnReport({"a": crtTM(Datetime(201101040000), 100000)}).prepare()

    def test_layer_report_input_validation(self):
        with self.assertRaises(ValueError):
            LayerReturnReport({"a": [1.0], "b": [1.0, 2.0]}).prepare()
        with self.assertRaises(TypeError):
            LayerReturnReport([1.0, 2.0]).prepare()
        with self.assertRaises(ValueError):
            LayerReturnReport(["a", "b"], names=["only_one"]).prepare()
        with self.assertRaises(TypeError):
            LayerReturnReport({"a": [1.0]}, dates=1.5).prepare()

    def test_layer_report_names_dict_rejected(self):
        # names only pairs with a list/tuple input; a dict names its layers by the keys
        with self.assertRaises(ValueError):
            LayerReturnReport({"a": [1.0, 2.0]}, names=["x"]).prepare()

    def test_layer_report_dates_flexible(self):
        # python datetimes / pandas DatetimeIndex / yyyymmdd ints are accepted as dates
        import datetime as dt
        n = 12
        dts = [dt.datetime(2020, 1, 1) + dt.timedelta(days=i) for i in range(n)]
        layers = {"top": [100.0 + i for i in range(n)],
                  "bottom": [100.0 - 0.5 * i for i in range(n)]}
        lr = LayerReturnReport(layers, dates=dts).prepare()
        # the shared dates align the dateless plain series layers too
        self.assertEqual(len(lr.series[0]["dates"]), n)
        self.assertIsNotNone(lr.monthly)
        idx = pd.date_range("2020-01-01", periods=n)
        lr2 = LayerReturnReport(layers, dates=idx).prepare()
        self.assertEqual(len(lr2.series[0]["dates"]), n)
        lr3 = LayerReturnReport(layers, dates=[20200101 + i for i in range(n)]).prepare()
        self.assertEqual(len(lr3.series[0]["dates"]), n)

    def test_layer_report_turnover_dates(self):
        # the shared dates also align the dateless turnover series of the same length
        n = 10
        dates = [20200101 + i for i in range(n)]
        layers = {"top": [1.0 + 0.01 * i for i in range(n)],
                  "bottom": [1.0 - 0.01 * i for i in range(n)]}
        rep = LayerReturnReport(layers, dates=dates, turnover={"top": [0.1] * n}).prepare()
        self.assertEqual(len(rep.turnover_series[0]["dates"]), n)
        self.assertIsNotNone(rep.monthly)
        rep2 = LayerReturnReport(layers, dates=dates,
                                 turnover={"top": [0.1] * (n - 2)}).prepare()
        self.assertIsNone(rep2.turnover_series[0]["dates"])

    def test_layer_report_short_layers(self):
        # a short book already earns the inverse of the price move: the spread adds its
        # returns instead of subtracting the long-book ones
        dates = [Datetime(202001030000), Datetime(202001060000), Datetime(202001070000)]
        layers = {"top": {"dates": dates, "values": [100.0, 110.0, 99.0]},
                  "bottom": {"dates": dates, "values": [100.0, 105.0, 107.0]}}
        lr = LayerReturnReport(layers).prepare()
        self.assertAlmostEqual(lr.spread["values"][1], 0.05)
        lr2 = LayerReturnReport(layers, short_layers=["bottom"]).prepare()
        self.assertEqual(lr2.short_layers, {"bottom"})
        self.assertAlmostEqual(lr2.spread["values"][1], 0.15)
        self.assertAlmostEqual(lr2.spread["values"][2],
                               lr2.rets[0][2] + lr2.rets[1][2])
        # the sides remain selectable by name; an unknown short book is rejected
        lr3 = LayerReturnReport(layers, short_layers=["top"], top="bottom",
                                bottom="top").prepare()
        self.assertAlmostEqual(lr3.spread["values"][1], 0.15)
        with self.assertRaises(ValueError):
            LayerReturnReport(layers, short_layers=["missing"]).prepare()
        with self.assertRaises(TypeError):
            LayerReturnReport(layers, short_layers="bottom").prepare()

    def test_layer_report_render(self):
        dates = sm["sh000001"].get_kdata(Query(-60)).get_datetime_list()
        values = [100 + (5 if i % 2 else -3) for i in range(len(dates))]
        layers = {"top": {"dates": dates, "values": values},
                  "bottom": {"dates": dates, "values": [100 - (3 if i % 2 else -5)
                                                        for i in range(len(dates))]}}
        figs = LayerReturnReport(layers, name="test_factor").show()
        self.assertEqual(len(figs), 1)
        titles = [ax.get_title() for ax in figs[0].get_axes() if ax.get_title()]
        self.assertEqual(titles, ["Layered Cumulative NAV", "Cumulative Long-Short Return",
                                  "Aggregated Long-Short Return", "Layer Return Statistics"])
        self.assertEqual(figs[0]._suptitle.get_text(), "Layer Return Sheet (test_factor)")

        # the turnover argument adds the panel between the spread and the heatmap
        turnover = {"top": {"dates": dates, "values": [0.1 * (i % 3) for i in range(len(dates))]}}
        figs2 = LayerReturnReport(layers, turnover=turnover).show()
        titles2 = [ax.get_title() for ax in figs2[0].get_axes() if ax.get_title()]
        self.assertEqual(titles2, ["Layered Cumulative NAV", "Cumulative Long-Short Return",
                                   "Turnover Rate", "Aggregated Long-Short Return",
                                   "Layer Return Statistics"])
        plt.close("all")

    def test_layer_report_render_empty_input(self):
        self.assertEqual(LayerReturnReport(None).render(), [])
        self.assertEqual(LayerReturnReport({}).render(), [])

    def test_attribution_report_prepare(self):
        result = {
            "actual_excess": 0.007, "factor_contribution": 0.006, "specific_return": 0.002,
            "execution_loss": -0.001, "residual": 0.0, "closed": True,
            "weight_basis": "target", "caveats": ["gap_attribution=cause_chain"],
            "factor_rows": [
                {"factor_name": "F1", "exposure": 0.5, "contribution": 0.01,
                 "static_contribution": 0.008, "timing_contribution": 0.002},
                {"factor_name": "F2", "exposure": -0.2, "contribution": -0.004,
                 "static_contribution": -0.004, "timing_contribution": 0.0},
            ],
            "diagnostics": {"factor_names": ["F1", "F2"], "correlation": [[1.0, 0.3], [0.3, 1.0]],
                            "vif_max": 1.3, "collinear": False, "weighting": "wls"},
        }
        data = normalize_attribution(result)
        self.assertEqual(data["actual_excess"], 0.007)
        self.assertEqual([r["name"] for r in data["factor_rows"]], ["F1", "F2"])
        self.assertEqual(data["factor_rows"][0]["static"], 0.008)
        self.assertEqual(data["diagnostics"]["correlation"], [[1.0, 0.3], [0.3, 1.0]])

        # the bound-object path duck-types the same fields and matches the dict form
        class _FakeDiag:
            factor_names = ["F1", "F2"]
            correlation = [[1.0, 0.3], [0.3, 1.0]]
            vif_max = 1.3
            collinear = False
            weighting = "wls"

        class _FakeRow:
            def __init__(self, name, exposure, contribution, static, timing):
                self.factor_name = name
                self.exposure = exposure
                self.contribution = contribution
                self.static_contribution = static
                self.timing_contribution = timing

        class _FakeResult:
            def __init__(self):
                self.factor_rows = [_FakeRow("F1", 0.5, 0.01, 0.008, 0.002),
                                    _FakeRow("F2", -0.2, -0.004, -0.004, 0.0)]
                self.factor_diagnostics = _FakeDiag()
                self.actual_excess = 0.007
                self.factor_contribution = 0.006
                self.specific_return = 0.002
                self.execution_loss = -0.001
                self.residual = 0.0
                self.closed = True
                self.weight_basis = "target"
                self.caveats = ["gap_attribution=cause_chain"]

        bound = normalize_attribution(_FakeResult())
        self.assertEqual(bound, data)

        # None yields the empty structure, unsupported types are rejected
        self.assertEqual(normalize_attribution(None)["factor_rows"], [])
        with self.assertRaises(TypeError):
            normalize_attribution(42)

    def test_attribution_report_render(self):
        result = {
            "actual_excess": 0.007, "factor_contribution": 0.006, "specific_return": 0.002,
            "execution_loss": -0.001, "residual": 0.0, "closed": True,
            "factor_rows": [
                {"factor_name": "F1", "exposure": 0.5, "contribution": 0.01,
                 "static_contribution": 0.008, "timing_contribution": 0.002},
                {"factor_name": "F2", "exposure": -0.2, "contribution": -0.004,
                 "static_contribution": -0.004, "timing_contribution": 0.0},
            ],
            "diagnostics": {"factor_names": ["F1", "F2"], "correlation": [[1.0, 0.3], [0.3, 1.0]],
                            "vif_max": 1.3, "collinear": False, "weighting": "wls"},
        }
        figs = AttributionReport(result, name="demo_run").show()
        self.assertEqual(len(figs), 1)
        titles = [ax.get_title() for ax in figs[0].get_axes() if ax.get_title()]
        self.assertEqual(titles, ["Factor Contribution Breakdown", "Factor Correlation",
                                  "Summary"])
        self.assertEqual(figs[0]._suptitle.get_text(), "Attribution Sheet (demo_run)")

        # the alpha argument adds the pure-alpha panel before the summary
        alpha = {"portfolio": [100.0, 102.0, 101.0, 104.0],
                 "benchmark": [100.0, 101.0, 101.5, 103.0]}
        figs2 = AttributionReport(result, alpha=alpha).show()
        titles2 = [ax.get_title() for ax in figs2[0].get_axes() if ax.get_title()]
        self.assertEqual(titles2, ["Factor Contribution Breakdown", "Factor Correlation",
                                   "Cumulative Pure Alpha", "Summary"])

        # mismatched portfolio/benchmark lengths are rejected
        with self.assertRaises(ValueError):
            AttributionReport(result, alpha={"portfolio": [1.0], "benchmark": [1.0, 2.0]}).prepare()

        plt.close("all")

    def test_layer_report_render_short_dated(self):
        # a dated series shorter than 10 points must not trip the date locator division
        dates = [Datetime(202001030000), Datetime(202001060000), Datetime(202001070000)]
        lr = LayerReturnReport({"top": {"dates": dates, "values": [1.0, 1.1, 0.9]},
                                "bottom": {"dates": dates, "values": [1.0, 0.95, 1.05]}}).show()
        self.assertEqual(len(lr), 1)
        plt.close("all")

    def test_layer_report_date_mismatch(self):
        # equal-length layers with different dates would misalign the spread silently
        d1 = [Datetime(202001030000), Datetime(202001060000)]
        d2 = [Datetime(202001030000), Datetime(202001080000)]
        with self.assertRaises(ValueError):
            LayerReturnReport({"a": {"dates": d1, "values": [1.0, 1.1]},
                               "b": {"dates": d2, "values": [1.0, 0.9]}}).prepare()

    def test_attribution_report_render_empty_input(self):
        self.assertEqual(AttributionReport(None).render(), [])
        self.assertEqual(AttributionReport({}).render(), [])

    def test_attribution_report_alpha_all_nan(self):
        # an alpha source without any finite excess return drops the alpha panel
        result = {"actual_excess": 0.1, "factor_rows": [],
                  "diagnostics": {"factor_names": ["F1"], "correlation": [[1.0]]}}
        figs = AttributionReport(result, alpha={"portfolio": [100.0, float("nan")],
                                                "benchmark": [100.0, 100.0]}).show()
        titles = [ax.get_title() for ax in figs[0].get_axes() if ax.get_title()]
        self.assertEqual(titles, ["Factor Contribution Breakdown", "Factor Correlation",
                                  "Summary"])
        plt.close("all")

    def test_attribution_report_dict_run_dir_title(self):
        # a plain dict result still resolves the title from its run_dir field
        result = {"actual_excess": 0.1, "run_dir": "runs/2026/factor_case_01"}
        figs = AttributionReport(result).show()
        self.assertEqual(figs[0]._suptitle.get_text(),
                         "Attribution Sheet (factor_case_01)")
        plt.close("all")

    def test_layer_report_show_reuses_prepare(self):
        # the already prepared data is reused, show() does not prepare again
        rep = LayerReturnReport({"a": [1.0, 1.1, 0.9], "b": [1.0, 0.95, 1.05]}).prepare()
        calls = []
        orig = rep.prepare
        rep.prepare = lambda: calls.append(1) or orig()
        figs = rep.show()
        self.assertEqual(len(figs), 1)
        self.assertEqual(calls, [])
        plt.close("all")

    def test_attribution_alpha_partial_dict(self):
        # a half pair tells the user the two required keys instead of a series error
        with self.assertRaises(ValueError) as ctx:
            AttributionReport({"actual_excess": 0.1},
                              alpha={"portfolio": [100.0, 101.0]}).prepare()
        self.assertIn("benchmark", str(ctx.exception))

    def test_attribution_summary_window_and_trust(self):
        result = {"actual_excess": 0.1, "period_start": 20240102, "period_end": 20241231,
                  "rows_consistent": False}
        figs = AttributionReport(result).show()
        # the summary is the third panel (the colorbar axes come after it)
        summary = figs[0].get_axes()[2].texts[0].get_text()
        self.assertIn("Window = 20240102 .. 20241231", summary)
        self.assertIn("WARNING: rows_consistent is False", summary)
        plt.close("all")

    def test_layer_report_all_nan_spread(self):
        # an all-NaN spread shows the placeholder instead of a flat 1.0 line
        nan = float("nan")
        figs = LayerReturnReport({"top": [nan, nan], "bottom": [nan, nan]},
                                 is_nav=False).show()
        texts = [t.get_text() for t in figs[0].get_axes()[1].texts]
        self.assertIn("no long-short spread", texts)
        plt.close("all")

    def test_attribution_report_part_view(self):
        # an execution-only result selects the part view in auto mode
        result = {
            "execution_loss": -0.012, "closed": False,
            "period_start": 20240102, "period_end": 20241231,
            "gates": {"G1": True, "G2a": True, "G2b": False, "G3": False},
            "caveats": ["factor_segment=unavailable"],
            "exec_rows": [
                {"part": 7, "loss": -0.02, "event": 5, "reason": 14},
                {"part": 2, "loss": 0.008, "event": 4, "reason": 12},
            ],
            "loss_tiers": {"rule_given": 0.0, "node_adjustable": 0.0, "part_adjustable": -0.012,
                           "gate_reject": 0.0, "unallocated": 0.0, "account_cost": 0.0},
            "part_stability": {"rows": [{"part": 7, "loss": -0.02, "share": 1.0},
                                        {"part": 2, "loss": 0.008, "share": -0.4}],
                               "sortable": True, "flipped": False, "gap": 0.01},
        }
        rep = AttributionReport(result, updown_scheme="cn", name="part_demo")
        self.assertEqual(rep.prepare().view, "part")
        figs = rep.show()
        self.assertEqual(len(figs), 1)
        axes = figs[0].get_axes()
        titles = [ax.get_title() for ax in axes]
        self.assertEqual(titles, ["Part Contribution Breakdown",
                                  "Loss Tiers (irreducible bound = rule_given)",
                                  "Part Stability (sortable)", "Summary"])
        self.assertEqual([t.get_text() for t in axes[0].get_yticklabels()], ["SP", "SG"])
        bars = axes[0].patches
        self.assertEqual(bars[0].get_facecolor(), to_rgba("darkgreen"))
        self.assertEqual(bars[1].get_facecolor(), to_rgba("crimson"))
        summary = axes[3].texts[0].get_text()
        self.assertIn("Execution = -0.0120", summary)
        self.assertIn("Gates failed (G2b, G3): diagnostic only", summary)
        self.assertEqual(figs[0]._suptitle.get_text(), "Attribution Sheet (part_demo)")

        # explicit mode overrides auto selection; invalid mode is rejected
        rep2 = AttributionReport(result, mode="factor")
        self.assertEqual(rep2.prepare().view, "factor")
        with self.assertRaises(ValueError):
            AttributionReport(result, mode="xxx")

        # the alpha curve belongs to the factor view only: the part view ignores it
        rep3 = AttributionReport(result, mode="part", alpha="not-a-series")
        self.assertIsNone(rep3.prepare().alpha_series)
        plt.close("all")

    def test_attribution_report_part_view_bound_object(self):
        # the bound result duck-types exec_rows / loss_tiers / part_stability / gates
        class _Gate:
            def __init__(self, passed):
                self.passed = passed

        class _ExecRow:
            part = 5
            loss = -0.003

        class _Tier:
            rule_given = 0.0
            node_adjustable = 0.0
            part_adjustable = -0.003
            gate_reject = 0.0
            unallocated = 0.0
            account_cost = 0.0

        class _StabilityRow:
            part = 5
            loss = -0.003
            share = 1.0

        class _Stability:
            rows = [_StabilityRow()]
            sortable = False
            flipped = True
            gap = 0.001

        class _BoundResult:
            factor_rows = []
            factor_diagnostics = None
            exec_rows = [_ExecRow()]
            loss_tiers = _Tier()
            part_stability = _Stability()
            gates = {"G1": _Gate(True), "G2b": _Gate(False)}
            execution_loss = -0.003
            closed = False
            caveats = []
            period_start = None
            period_end = None
            rows_consistent = None
            run_dir = None

        data = normalize_attribution(_BoundResult())
        self.assertEqual(data["exec_rows"][0]["part"], 5)
        self.assertEqual(data["loss_tiers"]["part_adjustable"], -0.003)
        self.assertEqual(data["gates"], {"G1": True, "G2b": False})
        figs = AttributionReport(_BoundResult()).show()
        titles = [ax.get_title() for ax in figs[0].get_axes() if ax.get_title()]
        self.assertEqual(titles, ["Part Contribution Breakdown",
                                  "Loss Tiers (irreducible bound = rule_given)",
                                  "Part Stability (not sortable, flipped)", "Summary"])
        plt.close("all")


class FactorAnalysisTest(unittest.TestCase):
    def _stats(self, p, ir, mean):
        # a minimal ic_stats-shaped dict for the verdict mapping tests
        return {"n": 100, "mean": mean, "std": 0.1, "ir": ir, "t": mean / 0.01,
                "p": p, "skew": 0.0, "kurt": 0.0, "pos_ratio": 0.5}

    def _pool(self):
        # the A-share stocks carrying 2011 data in the test data (no index)
        return [sm['sz000002'], sm['sz000001'], sm['sh600004'],
                sm['sh600000'], sm['sz000004'], sm['sh600005']]

    def test_spearman(self):
        self.assertAlmostEqual(_spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0)
        self.assertAlmostEqual(_spearman([1, 2, 3, 4], [40, 30, 20, 10]), -1.0)
        # the ties are averaged and the non-finite pairs are dropped
        self.assertAlmostEqual(_spearman([1, 1, 3], [5, 5, 9]), 1.0)
        self.assertAlmostEqual(_spearman([1, 2, None, 4], [10, 20, float("nan"), 40]), 1.0)
        # fewer than 3 valid pairs or a constant side carry no correlation
        self.assertTrue(math.isnan(_spearman([1, 2], [10, 20])))
        self.assertTrue(math.isnan(_spearman([1, 1, 1], [10, 20, 30])))

    def test_threshold_constants_top_level_export(self):
        from hikyuu.draw.report import (ICIR_THRESHOLD, MONO_THRESHOLD, P_THRESHOLD,
                                        factor_verdict as fv_top)
        from hikyuu.draw.report import __all__ as report_all
        from hikyuu.draw.report.factor_analysis_report import (
            ICIR_THRESHOLD as icir_sub, MONO_THRESHOLD as mono_sub,
            P_THRESHOLD as p_sub, factor_verdict as fv_sub)
        self.assertEqual(P_THRESHOLD, p_sub)
        self.assertEqual(ICIR_THRESHOLD, icir_sub)
        self.assertEqual(MONO_THRESHOLD, mono_sub)
        self.assertIs(fv_top, fv_sub)
        for name in ("P_THRESHOLD", "ICIR_THRESHOLD", "MONO_THRESHOLD"):
            self.assertIn(name, report_all)

    def test_factor_verdict_ic_only(self):
        # the IC-only mapping: 2 points -> effective, 1 -> weak, 0 -> neutral
        self.assertEqual(factor_verdict(self._stats(0.001, 0.5, 0.05))["verdict"], "effective")
        self.assertEqual(factor_verdict(self._stats(0.001, 0.1, 0.05))["verdict"], "weak")
        self.assertEqual(factor_verdict(self._stats(0.5, 0.1, 0.05))["verdict"], "neutral")
        # the direction follows the IC mean sign
        self.assertEqual(factor_verdict(self._stats(0.001, 0.5, -0.05))["direction"],
                         "negative")
        self.assertEqual(factor_verdict(self._stats(0.001, 0.5, 0.0))["direction"], "none")
        # no IC data at all stays neutral
        self.assertEqual(factor_verdict(None)["verdict"], "neutral")

    def test_factor_verdict_ic_overlap_window(self):
        # t = 2.0 is significant naively (p ~ 0.0455) but not after deflating for ic_n = 5
        stats = self._stats(0.0455, 0.1, 0.02)
        self.assertEqual(factor_verdict(stats)["score"], 1)
        adj = factor_verdict(stats, ic_n=5)
        self.assertEqual((adj["score"], adj["verdict"]), (0, "neutral"))
        # the deflated p is erfc(|t| / sqrt(2 * ic_n))
        self.assertGreater(math.erfc(2.0 / math.sqrt(10.0)), 0.05)

    def test_factor_verdict_three_layer_monotonicity(self):
        stats = self._stats(0.001, 0.5, 0.05)
        ls = {"ann_ret": 12.0}
        # a single adjacent swap in three layers yields |rank corr| = 0.5 but is not
        # monotonic and must not earn the monotonicity point
        swapped = factor_verdict(stats, [15.0, 5.0, 10.0], ls)
        self.assertAlmostEqual(swapped["monotonicity"], 0.5)
        self.assertEqual(swapped["score"], 3)
        self.assertNotEqual(swapped["verdict"], "strong")
        # the monotonic order earns the point
        mono = factor_verdict(stats, [15.0, 10.0, 5.0], ls)
        self.assertEqual((mono["score"], mono["verdict"]), (4, "strong"))
        # the negative direction mirrors the rule
        neg = self._stats(0.001, -0.5, -0.05)
        self.assertEqual(factor_verdict(neg, [5.0, 10.0, 15.0], ls)["score"], 4)
        self.assertEqual(factor_verdict(neg, [5.0, 15.0, 10.0], ls)["score"], 3)
        # flat layers are not monotonic either
        self.assertEqual(factor_verdict(stats, [10.0, 10.0, 10.0], ls)["score"], 3)

    def test_ann_days_for_query(self):
        start, end = Datetime(20110104), Datetime(20111206)
        cases = {Query.DAY: 244, Query.WEEK: 52, Query.MONTH: 12, Query.QUARTER: 4,
                 "HALFYEAR": 2, Query.YEAR: 1, Query.MIN: 58560, Query.MIN5: 11712,
                 Query.MIN60: 976}
        for ktype, expected in cases.items():
            q = Query(start, end, ktype, Query.NO_RECOVER)
            self.assertEqual(_ann_days_for_query(q), expected)
        self.assertEqual(_ann_days_for_query(None), 244)

    def test_factor_verdict_with_layers(self):
        # the rising layer returns along the descending score order back a positive factor
        rets = [15.0, 10.0, 5.0, 0.0, -5.0]
        ls = {"ann_ret": 12.0, "sharpe": 1.2}
        conc = factor_verdict(self._stats(0.001, 0.5, 0.05), rets, ls)
        self.assertEqual(conc["verdict"], "strong")
        self.assertEqual(conc["score"], 4)
        self.assertAlmostEqual(conc["monotonicity"], 1.0)
        # a lost point drops the verdict one level
        self.assertEqual(factor_verdict(self._stats(0.001, 0.5, 0.05), rets,
                                        {"ann_ret": -3.0, "sharpe": -0.3})["verdict"],
                         "effective")
        # the reversed layer order breaks the monotonicity point (3 points remain)
        conc2 = factor_verdict(self._stats(0.001, 0.5, 0.05), list(reversed(rets)), ls)
        self.assertEqual(conc2["verdict"], "effective")
        self.assertLess(conc2["monotonicity"], -0.9)
        # a single layer scores neither the monotonicity nor the layer-only points;
        # the IC points and the LS point still count (3/4 -> effective)
        one = factor_verdict(self._stats(0.001, 0.5, 0.05), [15.0], ls)
        self.assertEqual(one["max_score"], 4)
        self.assertEqual(one["score"], 3)
        self.assertEqual(one["verdict"], "effective")
        self.assertTrue(math.isnan(one["monotonicity"]))
        # without the LS stats a single layer falls back to the IC-only scale
        self.assertEqual(factor_verdict(self._stats(0.001, 0.5, 0.05), [15.0])["max_score"], 2)

    def test_factor_verdict_negative_direction(self):
        # a negative factor is judged on its inverted spread (bottom minus top), so a
        # strong negative factor reaches the full score
        rets = [-5.0, 0.0, 5.0, 10.0, 15.0]
        conc = factor_verdict(self._stats(0.001, -0.5, -0.05), rets, {"ann_ret": 20.0})
        self.assertEqual(conc["verdict"], "strong")
        self.assertEqual(conc["score"], 4)
        self.assertEqual(conc["direction"], "negative")
        self.assertAlmostEqual(conc["monotonicity"], -1.0)
        # a negative spread loses the LS point
        self.assertEqual(factor_verdict(self._stats(0.001, -0.5, -0.05), rets,
                                        {"ann_ret": -20.0})["verdict"], "effective")
        # without IC data the direction is unknown: the monotonicity point is not
        # awarded and the layer-only evidence stays neutral
        no_ic = factor_verdict(None, [0.2, 0.15, 0.1, 0.05, 0.0], {"ann_ret": 0.2})
        self.assertEqual(no_ic["max_score"], 4)
        self.assertEqual(no_ic["score"], 1)
        self.assertEqual(no_ic["verdict"], "neutral")
        # two layers cannot score the monotonicity point, so strong is unreachable
        two = factor_verdict(self._stats(0.001, 0.5, 0.05), [0.1, 0.05], {"ann_ret": 5.0})
        self.assertEqual(two["max_score"], 4)
        self.assertEqual(two["score"], 3)
        self.assertEqual(two["verdict"], "effective")
        self.assertTrue(math.isnan(two["monotonicity"]))
        # the LS point is independent of the layer returns
        ls_only = factor_verdict(self._stats(0.001, 0.5, 0.05), None, {"ann_ret": 5.0})
        self.assertEqual(ls_only["score"], 3)
        self.assertEqual(ls_only["verdict"], "effective")

    def test_factor_verdict_nonfinite_and_none_direction(self):
        # non-finite or out-of-range p never earns the p point
        for p in (float("inf"), float("-inf"), float("nan"), -0.01):
            conc = factor_verdict(self._stats(p, 0.5, 0.05))
            self.assertEqual((conc["score"], conc["verdict"]), (1, "weak"))
        # non-finite IR never earns the IR point
        for ir in (float("inf"), float("-inf"), float("nan")):
            conc = factor_verdict(self._stats(0.001, ir, 0.05))
            self.assertEqual((conc["score"], conc["verdict"]), (1, "weak"))
        # non-finite LS annualized return never earns the LS point
        for v in (float("inf"), float("-inf"), float("nan")):
            ls_only = factor_verdict(None, None, {"ann_ret": v})
            self.assertEqual((ls_only["score"], ls_only["verdict"]), (0, "neutral"))
            conc = factor_verdict(self._stats(0.001, 0.5, 0.05), [15.0, 10.0, 5.0],
                                  {"ann_ret": v})
            self.assertEqual(conc["score"], 3)
            self.assertNotEqual(conc["verdict"], "strong")
        # zero or non-finite IC mean -> direction none, IC points withheld, no verdict above neutral
        for mean in (0.0, float("nan"), float("inf"), float("-inf")):
            stats = self._stats(0.001, 0.5, mean)
            ic_only = factor_verdict(stats)
            self.assertEqual(ic_only["direction"], "none")
            self.assertEqual((ic_only["score"], ic_only["verdict"]), (0, "neutral"))
            layered = factor_verdict(stats, [15.0, 10.0, 5.0], {"ann_ret": 12.0})
            self.assertEqual(layered["direction"], "none")
            self.assertEqual(layered["verdict"], "neutral")
            self.assertIn("not recommended", _suggestion(layered["verdict"],
                                                         layered["direction"]))

    def test_suggestion(self):
        self.assertIn("top-score group", _suggestion("effective", "positive"))
        self.assertIn("negate the factor", _suggestion("strong", "negative"))
        self.assertIn("weak evidence", _suggestion("weak", "positive"))
        self.assertIn("not recommended", _suggestion("neutral", "none"))
        # the short mode describes the real long-short book
        self.assertIn("short the bottom-score group",
                      _suggestion("effective", "positive", short=True))
        self.assertIn("long the bottom-score group and short the top-score group",
                      _suggestion("effective", "negative", short=True))

    def test_analysis_report_ic_only(self):
        # a plain IC series source: the IC sheet + the conclusion sheet, no layer sheet
        rep = FactorAnalysisReport([0.1, -0.1, 0.15, -0.05, 0.2, 0.05, -0.02],
                                   name="demo").prepare()
        self.assertIn(rep.conclusion["verdict"], VERDICTS)
        self.assertIn(rep.conclusion["direction"], ("positive", "negative", "none"))
        figs = rep.show()
        self.assertEqual(len(figs), 2)
        self.assertEqual(figs[0]._suptitle.get_text(), "IC Sheet (demo)")
        self.assertEqual(figs[1]._suptitle.get_text(), "Factor Conclusion (demo)")
        titles = [ax.get_title() for ax in figs[1].get_axes() if ax.get_title()]
        self.assertEqual(titles, ["Conclusion"])
        self.assertIn("Verdict:", figs[1].get_axes()[0].texts[0].get_text())
        plt.close("all")

    def test_analysis_report_full_run(self):
        # the one-click run builds the group portfolios and the layer sheet itself
        stks = self._pool()
        query = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.NO_RECOVER)
        mf = MF_EqualWeight([MA(CLOSE(), n=5)], stks, query, stks[0])
        mf.set_param('save_all_factors', True)
        before = (mf.get_stock_list_num(), mf.get_param("mode"))
        rep = FactorAnalysisReport(mf, stocks=stks, query=query, n_groups=3).prepare()
        self.assertEqual([s["name"] for s in rep.layer_report.series], ["G1", "G2", "G3"])
        self.assertIsNotNone(rep.ic_stats)
        self.assertEqual(rep.conclusion["max_score"], 4)
        # the playback works on a clone and never rewrites the caller's factor
        self.assertEqual((mf.get_stock_list_num(), mf.get_param("mode")), before)
        # the conclusion percentages match the statistics (not scaled twice)
        text = rep.conclusion_text()
        for name in ("G1", "G2", "G3"):
            st = rep.layer_report.stats[name]
            if st:
                self.assertIn(f"{st['ann_ret']:.1f}%", text)
        ls = rep.layer_report.stats["LS"]
        self.assertIn(f"{ls['ann_ret']:.2f}%", text)
        self.assertIn(f"{ls['mdd']:.2f}%", text)
        # repeated prepare is stable
        conc = dict(rep.conclusion)
        rep.prepare()
        self.assertEqual(rep.conclusion, conc)
        figs = rep.show()
        self.assertEqual(len(figs), 3)
        self.assertEqual(figs[1]._suptitle.get_text(), "Layer Return Sheet")
        self.assertEqual(figs[2]._suptitle.get_text(), "Factor Conclusion (MF_EqualWeight)")
        plt.close("all")

    def test_analysis_report_short_mode(self):
        # short=True adds the real short book of the group opposite to the long side
        # and the spread becomes the long book plus the short book
        stks = self._pool()
        query = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.NO_RECOVER)
        mf = MF_EqualWeight([MA(CLOSE(), n=5)], stks, query, stks[0])
        mf.set_param('save_all_factors', True)
        rep = FactorAnalysisReport(mf, stocks=stks, query=query, n_groups=3,
                                   short=True).prepare()
        inverted = rep.conclusion["direction"] == "negative"
        short_name = "G1_S" if inverted else "G3_S"
        long_name = "G3" if inverted else "G1"
        # all n long layers stay for the monotonicity view, the short book appends
        self.assertEqual([s["name"] for s in rep.layer_report.series],
                         ["G1", "G2", "G3", short_name])
        self.assertEqual(rep.layer_report.short_layers, {short_name})
        # the spread is the long book plus the real short book
        names = [s["name"] for s in rep.layer_report.series]
        long_rets = rep.layer_report.rets[names.index(long_name)]
        short_rets = rep.layer_report.rets[names.index(short_name)]
        for a, b, s in zip(long_rets, short_rets, rep.layer_report.spread["values"]):
            if not (math.isnan(a) or math.isnan(b)):
                self.assertAlmostEqual(s, a + b)
        # the real short book actually shorted and covered
        tm = rep.layer_report.layers[short_name]
        businesses = {str(t.business) for t in tm.get_trade_list()}
        self.assertIn("BUSINESS.SELL_SHORT", businesses)
        self.assertIn("BUSINESS.BUY_SHORT", businesses)
        # the monotonicity evidence uses the long layers only
        self.assertEqual(len(rep._layer_ann_rets()), 4)
        self.assertEqual(len(rep._layer_ann_rets(long_only=True)), 3)
        # short mode exposes the Mode B approximation diagnostics
        ov, ex = rep.conclusion["short_holding_match"], rep.conclusion["short_exposure"]
        self.assertTrue(math.isfinite(ov) and 0.0 < ov <= 1.0)
        self.assertTrue(math.isfinite(ex) and ex > 0.0)
        text = "\n".join(rep._conclusion_lines())
        score_line = next(l for l in text.splitlines()
                          if l.startswith("Layer ann ret (score high -> low): "))
        short_line = next(l for l in text.splitlines()
                          if l.startswith(f"Real short book ({short_name}) ann ret: "))
        short_st = rep.layer_report.stats[short_name]
        self.assertEqual(len(score_line.split(": ", 1)[1].split(" / ")), 3)
        self.assertIn(f"{short_st['ann_ret']:.1f}%", short_line)
        self.assertNotIn("top -> bottom", text)
        from hikyuu.core import htr
        self.assertIn(htr("Layer ann ret (score high -> low): {}").format(""),
                      rep.conclusion_text())
        self.assertIn(htr("Real short book ({}) ann ret: {}").format(short_name, ""),
                      rep.conclusion_text())
        self.assertIn("approximate Mode B", text)
        self.assertIn("target overlap", text)
        self.assertIn(f"{ov:.1%}", rep.conclusion_text())
        long_only_rep = FactorAnalysisReport(mf, stocks=stks, query=query, n_groups=3).prepare()
        self.assertNotIn("short_holding_match", long_only_rep.conclusion)
        figs = rep.show()
        self.assertEqual(len(figs), 3)
        self.assertEqual(figs[2]._suptitle.get_text(), "Factor Conclusion (MF_EqualWeight)")
        plt.close("all")
        # the short flag rejects non-bool values
        with self.assertRaises(TypeError):
            FactorAnalysisReport(short="yes")

    def test_analysis_report_cross_market_calendar(self):
        # a null-ref factor uses the superimposed stock calendar, not the sh000001 axis
        from hikyuu import StockManager
        nyse = next(s for s in sm.get_stock_list() if s.market_code == "NYSEDJI")
        shf = next(s for s in sm.get_stock_list() if s.market_code == "SHFRB0000")
        czc = next(s for s in sm.get_stock_list() if s.market_code == "CZCSR0000")
        stks = [nyse, shf, czc, self._pool()[0]]
        query = Query(Datetime(20110104), Datetime(20111231), Query.DAY, Query.NO_RECOVER)
        mf = MF_EqualWeight([MA(CLOSE(), n=5)], stks, query)
        mf.set_param('save_all_factors', True)
        self.assertTrue(mf.get_ref_stock().is_null())
        expected = list(StockManager.instance().get_trading_calendar(stks, query))
        self.assertTrue(expected)
        self.assertNotEqual(expected, list(sm['sh000001'].get_datetime_list(query)))
        rep = FactorAnalysisReport(mf, stocks=stks, query=query, n_groups=2,
                                   short=True).prepare()
        self.assertEqual(list(rep.layer_report.dates), expected)
        self.assertEqual(set(rep.layer_report.series[0]["dates"]), set(expected))
        for tm in rep.layer_report.layers.values():
            trades = [t for t in tm.get_trade_list() if str(t.business) != "BUSINESS.INIT"]
            self.assertGreater(len(trades), 0)

    def test_analysis_report_reference_axis(self):
        # the playback runs on the reference stock's own dates: the reference stock
        # sh600000 was suspended on 2011-04-28 while the market traded, and the axis
        # must skip that day instead of turning it into an empty selection
        stks = self._pool()
        query = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.NO_RECOVER)
        ref = sm['sh600000']
        ref_dates = list(ref.get_datetime_list(query))
        mkt_dates = list(sm['sh000001'].get_datetime_list(query))
        self.assertLess(len(ref_dates), len(mkt_dates))
        mf = MF_EqualWeight([MA(CLOSE(), n=5)], stks, query, ref)
        mf.set_param('save_all_factors', True)
        rep = FactorAnalysisReport(mf, stocks=stks, query=query, n_groups=3).prepare()
        self.assertEqual(rep.layer_report.series[0]["dates"], ref_dates)

    def test_analysis_report_negative_direction_playback(self):
        # a reversed factor takes the inverted branch end to end: lowest-score group long,
        # highest-score group real short (G1_S), spread oriented along the IC direction
        stks = self._pool()
        query = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.NO_RECOVER)
        mf = MF_EqualWeight([MA(CLOSE(), n=5) * -1], stks, query, stks[0])
        mf.set_param('save_all_factors', True)
        rep = FactorAnalysisReport(mf, stocks=stks, query=query, n_groups=3,
                                   short=True).prepare()
        self.assertEqual(rep.conclusion["direction"], "negative")
        self.assertEqual(rep.layer_report.top, "G3")
        self.assertEqual(rep.layer_report.bottom, "G1_S")
        self.assertEqual([s["name"] for s in rep.layer_report.series],
                         ["G1", "G2", "G3", "G1_S"])
        self.assertEqual(rep.layer_report.short_layers, {"G1_S"})
        long_rets = rep.layer_report.rets[
            [s["name"] for s in rep.layer_report.series].index("G3")]
        short_rets = rep.layer_report.rets[
            [s["name"] for s in rep.layer_report.series].index("G1_S")]
        for a, b, s in zip(long_rets, short_rets, rep.layer_report.spread["values"]):
            if not (math.isnan(a) or math.isnan(b)):
                self.assertAlmostEqual(s, a + b)
        self.assertEqual(len(rep._layer_ann_rets(long_only=True)), 3)
        tm = rep.layer_report.layers["G1_S"]
        self.assertIn("BUSINESS.SELL_SHORT", {str(t.business) for t in tm.get_trade_list()})
        text = "\n".join(rep._conclusion_lines())
        self.assertIn(f"Real short book (G1_S) ann ret: {rep.layer_report.stats['G1_S']['ann_ret']:.1f}%",
                      text)
        if rep.conclusion["verdict"] in ("strong", "effective"):
            from hikyuu.core import htr
            self.assertIn(htr(_suggestion(rep.conclusion["verdict"], "negative", short=True)),
                          rep.conclusion_text())
        plt.close("all")

    def test_analysis_report_cost_and_adjust(self):
        # the cost model and the rebalancing parameters reach the layer accounts
        stks = self._pool()
        query = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.NO_RECOVER)
        mf = MF_EqualWeight([MA(CLOSE(), n=5)], stks, query, stks[0])
        mf.set_param('save_all_factors', True)
        cost = TC_FixedA()
        rep = FactorAnalysisReport(mf, stocks=stks, query=query, n_groups=3,
                                   adjust_cycle=5, adjust_mode="day",
                                   cost_func=cost).prepare()
        self.assertEqual(rep.adjust_cycle, 5)
        self.assertEqual(rep.adjust_mode, "day")
        for tm in rep.layer_report.layers.values():
            self.assertIsNotNone(tm.cost_func)
            self.assertEqual(tm.cost_func.name, "FixedATradeCost")
        # with short=True, passing TC_MarginInterest still applies only the inner trade
        # cost model and bills no INTEREST (margin daily settlement stays off)
        rep_s = FactorAnalysisReport(mf, stocks=stks, query=query, n_groups=3,
                                     short=True,
                                     cost_func=TC_MarginInterest(
                                         TC_FixedA(), default_borrow_stock_rate=0.08)).prepare()
        interest_records = 0
        for tm in rep_s.layer_report.layers.values():
            for t in tm.get_trade_list():
                if str(t.business) == "BUSINESS.INTEREST":
                    interest_records += 1
        self.assertEqual(interest_records, 0)
        with self.assertRaises(ValueError):
            FactorAnalysisReport(adjust_cycle=0)

    def test_analysis_report_nan_warmup(self):
        # chaining SCFilter_Group must keep SCFilter_IgnoreNan: all-NaN warmup cross
        # sections are not grouped and no trades execute on those dates
        stks = self._pool()
        query = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.NO_RECOVER)
        mf = MF_EqualWeight([MA(CLOSE(), n=120)], stks, query, stks[0])
        mf.set_param('save_all_factors', True)
        dates = list(mf.get_ref_stock().get_datetime_list(query))
        nan_dates = set()
        for d in dates[:130]:
            recs = mf.get_scores(d)
            if recs and all(math.isnan(r.value) for r in recs):
                nan_dates.add(d)
            else:
                break
        self.assertGreaterEqual(len(nan_dates), 100)
        rep = FactorAnalysisReport(mf, stocks=stks, query=query, n_groups=3,
                                   short=True).prepare()
        self.assertEqual(len(rep.layer_report.layers), 4)
        total_trades = 0
        for tm in rep.layer_report.layers.values():
            # exclude BUSINESS.INIT account-opening bookkeeping records
            trades = [t for t in tm.get_trade_list() if str(t.business) != "BUSINESS.INIT"]
            total_trades += len(trades)
            self.assertEqual(sum(1 for t in trades if t.datetime in nan_dates), 0)
        # groups still trade after the warmup (the assertions above are not vacuous)
        self.assertGreater(total_trades, 0)

    def test_analysis_report_mf_recover_type(self):
        stks = self._pool()
        q_forward = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.FORWARD)
        q_no_recover = Query(Datetime(20110104), Datetime(20111206), Query.DAY,
                             Query.NO_RECOVER)
        mf_f = MF_EqualWeight([MA(CLOSE(), n=20)], stks, q_forward, stks[0])
        mf_f.set_param('save_all_factors', True)
        mf_n = MF_EqualWeight([MA(CLOSE(), n=20)], stks, q_no_recover, stks[0])
        mf_n.set_param('save_all_factors', True)

        for bad in (-1, 999, "FORWARD"):
            with self.assertRaises(ValueError):
                FactorAnalysisReport(mf_f, stocks=stks, query=q_forward, mf_recover_type=bad)

        # explicit mf_recover_type overrides the MF's own query recovery for scoring
        rep_explicit = FactorAnalysisReport(mf_f, stocks=stks, query=q_no_recover,
                                            mf_recover_type=Query.FORWARD).prepare()
        rep_follow = FactorAnalysisReport(mf_n, stocks=stks, query=q_no_recover,
                                          mf_recover_type=Query.FORWARD).prepare()
        # MF follows NO_RECOVER by default here while trading query is passed through unchanged
        FactorAnalysisReport(mf_n, stocks=stks, query=q_no_recover).prepare()
        for i in range(1, rep_explicit.n_groups + 1):
            name = f"G{i}"
            self.assertAlmostEqual(rep_explicit.layer_report.stats[name]["ann_ret"],
                                   rep_follow.layer_report.stats[name]["ann_ret"],
                                   places=12)
            self.assertTrue(math.isfinite(
                rep_explicit.layer_report.stats[name]["ann_ret"]))

    def test_analysis_report_ic_overlap_adjustment(self):
        stks = self._pool()
        query = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.NO_RECOVER)
        mf = MF_EqualWeight([MA(CLOSE(), n=5)], stks, query, stks[0])
        mf.set_param('save_all_factors', True)
        self.assertEqual(mf.get_param("ic_n"), 5)
        # the default report follows the factor's ic_n and deflates the t statistic
        rep = FactorAnalysisReport(mf, stocks=stks, query=query, n_groups=3).prepare()
        naive = ic_stats(rep.ic_report.ic["values"])
        self.assertAlmostEqual(rep.ic_stats["t"], naive["t"] / math.sqrt(5.0))
        self.assertAlmostEqual(rep.ic_stats["p"],
                               math.erfc(abs(rep.ic_stats["t"]) / math.sqrt(2.0)))
        # an explicit ic_n overrides the configured window
        rep2 = FactorAnalysisReport(mf, stocks=stks, query=query, n_groups=3,
                                    ic_n=2).prepare()
        naive2 = ic_stats(rep2.ic_report.ic["values"])
        self.assertAlmostEqual(rep2.ic_stats["t"], naive2["t"] / math.sqrt(2.0))

    def test_analysis_report_ann_days(self):
        stks = self._pool()
        query = Query(Datetime(20110104), Datetime(20111230), Query.WEEK, Query.NO_RECOVER)
        mf = MF_EqualWeight([MA(CLOSE(), n=5)], stks, query, stks[0])
        mf.set_param('save_all_factors', True)
        # a weekly query derives the 52-period annualization instead of the daily 244
        rep = FactorAnalysisReport(mf, stocks=stks, query=query, n_groups=3).prepare()
        self.assertEqual(rep.layer_report.ann_days, 52)
        name = rep.layer_report.series[0]["name"]
        self.assertAlmostEqual(rep.layer_report.stats[name]["ann_ret"],
                               return_stats(rep.layer_report.rets[0], 52)["ann_ret"])
        self.assertNotAlmostEqual(rep.layer_report.stats[name]["ann_ret"],
                                  return_stats(rep.layer_report.rets[0], 244)["ann_ret"])
        # an explicit ann_days overrides the ktype-derived value
        rep2 = FactorAnalysisReport(mf, stocks=stks, query=query, n_groups=3,
                                    ann_days=12).prepare()
        self.assertEqual(rep2.layer_report.ann_days, 12)
        self.assertAlmostEqual(rep2.layer_report.stats[name]["ann_ret"],
                               return_stats(rep2.layer_report.rets[0], 12)["ann_ret"])

    def test_analysis_report_short_diagnostics_sync(self):
        # the diagnostic target uses the report query / stock universe / recovery,
        # not the factor's own construction parameters
        stks = self._pool()
        q_full = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.NO_RECOVER)
        q_half = Query(Datetime(20110104), Datetime(20110630), Query.DAY, Query.NO_RECOVER)
        mf_full = MF_EqualWeight([MA(CLOSE(), n=5)], stks, q_full, stks[0])
        mf_full.set_param('save_all_factors', True)
        rep_full = FactorAnalysisReport(mf_full, stocks=stks, query=q_full, n_groups=3,
                                        short=True).prepare()
        self.assertTrue(math.isfinite(rep_full.short_holding_match))
        # a factor constructed on a shorter query still yields the same diagnostic
        mf_half = MF_EqualWeight([MA(CLOSE(), n=5)], stks, q_half, stks[0])
        mf_half.set_param('save_all_factors', True)
        rep_half = FactorAnalysisReport(mf_half, stocks=stks, query=q_full, n_groups=3,
                                        short=True).prepare()
        self.assertAlmostEqual(rep_half.short_holding_match, rep_full.short_holding_match)
        self.assertAlmostEqual(rep_half.short_exposure, rep_full.short_exposure)
        # a factor constructed on a smaller universe still yields the same diagnostic
        mf_small = MF_EqualWeight([MA(CLOSE(), n=5)], stks[:4], q_full, stks[0])
        mf_small.set_param('save_all_factors', True)
        rep_small = FactorAnalysisReport(mf_small, stocks=stks, query=q_full, n_groups=3,
                                         short=True).prepare()
        self.assertAlmostEqual(rep_small.short_holding_match, rep_full.short_holding_match)
        self.assertAlmostEqual(rep_small.short_exposure, rep_full.short_exposure)

    def test_analysis_report_short_diagnostics_alignment(self):
        # the parent book mirrors the target selected one reference date earlier:
        # the sub-system fills at r+1 and the parent executes in the same open stage
        stks = self._pool()
        query = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.NO_RECOVER)
        mf = MF_EqualWeight([ROC(CLOSE(), 3) * -1], stks, query, stks[0])
        mf.set_param('save_all_factors', True)
        rep = FactorAnalysisReport(mf, stocks=stks, query=query, n_groups=3,
                                   short=True).prepare()
        inverted = rep.conclusion["direction"] == "negative"
        short_group = 0 if inverted else rep.n_groups - 1
        dates = list(rep.layer_report.dates)
        tm = rep.layer_report.layers["G1_S" if inverted else "G3_S"]
        diag = mf.clone()
        diag.set_param("mode", 0)
        diag.set_stock_list(stks)
        diag.set_ref_stock(stks[0])
        diag.query = query

        def target(d):
            vals = [r for r in diag.get_scores(d) if math.isfinite(r.value)]
            vals.sort(key=lambda r: r.value, reverse=True)
            tot = len(vals)
            s0 = tot * short_group // rep.n_groups
            s1 = tot * (short_group + 1) // rep.n_groups
            return {r.stock.market_code for r in vals[s0:s1]} if s0 < tot else set()

        first_r = next(i for i, d in enumerate(dates) if target(d))
        sells = [t.datetime for t in tm.get_trade_list()
                 if str(t.business) == "BUSINESS.SELL_SHORT"]
        self.assertEqual(min(sells), dates[first_r + 1])
        events = []
        for t in tm.get_trade_list():
            b = str(t.business)
            if b == "BUSINESS.SELL_SHORT":
                events.append((t.datetime.start_of_day(), t.datetime,
                               t.stock.market_code, t.number))
            elif b == "BUSINESS.BUY_SHORT":
                events.append((t.datetime.start_of_day(), t.datetime,
                               t.stock.market_code, -t.number))
        events.sort(key=lambda e: e[1])
        held, overlaps, lag0, ti = {}, [], [], 0
        for i, d in enumerate(dates):
            while ti < len(events) and events[ti][0] <= d:
                held[events[ti][2]] = held.get(events[ti][2], 0.0) + events[ti][3]
                ti += 1
            cur = {k for k, v in held.items() if v > 1e-6}
            tgt = target(dates[i - 1]) if i >= 1 else set()
            if tgt:
                overlaps.append(len(cur & tgt) / len(cur | tgt))
            tgt0 = target(d)
            if tgt0:
                lag0.append(len(cur & tgt0) / len(cur | tgt0))
        self.assertAlmostEqual(rep.short_holding_match, sum(overlaps) / len(overlaps))
        # the same-day comparison is systematically lower
        self.assertGreater(rep.short_holding_match, sum(lag0) / len(lag0))
        self.assertTrue(math.isfinite(rep.short_exposure) and rep.short_exposure > 0.0)

    def test_analysis_report_input_validation(self):
        stks = self._pool()
        query = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.NO_RECOVER)
        mf = MF_EqualWeight([MA(CLOSE(), n=5)], stks, query, stks[0])
        mf.set_param('save_all_factors', True)
        with self.assertRaises(ValueError):
            FactorAnalysisReport(stocks=stks)  # query missing
        with self.assertRaises(ValueError):
            FactorAnalysisReport(query=query)  # stocks missing
        with self.assertRaises(ValueError):
            # a plain series source cannot drive the layer playback
            FactorAnalysisReport([0.1, 0.2], stocks=stks, query=query)
        with self.assertRaises(TypeError):
            FactorAnalysisReport(mf, stocks=stks, query=[1, 2])
        with self.assertRaises(ValueError):
            FactorAnalysisReport(mf, stocks=[], query=query)  # empty universe
        with self.assertRaises(ValueError):
            FactorAnalysisReport(n_groups=1)
        with self.assertRaises(ValueError):
            FactorAnalysisReport(mf, stocks=stks, query=query, n_groups=len(stks) + 1)
        for bad in (0, -1, 1.5, "52"):
            with self.assertRaises(ValueError):
                FactorAnalysisReport(mf, stocks=stks, query=query, ann_days=bad)
        # a query resolving to no reference dates is rejected instead of indexing []
        future = Query(Datetime(20990101), Datetime(20991231), Query.DAY, Query.NO_RECOVER)
        with self.assertRaises(ValueError):
            FactorAnalysisReport(mf, stocks=stks, query=future).prepare()
        # a partially empty playback (a no-data stock leaves one group empty) is rejected
        stks_nan = stks + [sm['NASDAQNDX']]
        mf_nan = MF_EqualWeight([MA(CLOSE(), n=5)], stks_nan, query, stks[0])
        mf_nan.set_param('save_all_factors', True)
        with self.assertRaises(ValueError):
            FactorAnalysisReport(mf_nan, stocks=stks_nan, query=query,
                                 n_groups=len(stks_nan)).prepare()
        # an all-empty playback (the whole query window stays inside the MA warmup,
        # so every group only carries the INIT record) is rejected the same way
        mf_warm = MF_EqualWeight([MA(CLOSE(), n=300)], stks, query, stks[0])
        mf_warm.set_param('save_all_factors', True)
        with self.assertRaises(ValueError):
            FactorAnalysisReport(mf_warm, stocks=stks, query=query, n_groups=3).prepare()

    def test_analysis_report_factor_and_indicator_input(self):
        # Factor / Indicator inputs run the same IC + layer playback as the equivalent MF
        stks = self._pool()
        query = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.NO_RECOVER)
        ind = MA(CLOSE(), n=5)
        factor = Factor("ft_analysis_input", ind, "DAY")
        mf = MF_EqualWeight([ind], stks, query, stks[0], 5, True, 0, True)
        rep_mf = FactorAnalysisReport(mf, stocks=stks, query=query, ic_n=5,
                                      n_groups=3).prepare()
        rep_f = FactorAnalysisReport(factor, stocks=stks, query=query, ic_n=5, n_groups=3,
                                     ref_stk=stks[0]).prepare()
        rep_i = FactorAnalysisReport(ind, stocks=stks, query=query, ic_n=5, n_groups=3,
                                     ref_stk=stks[0]).prepare()
        self.assertEqual(rep_f.conclusion["verdict"], rep_mf.conclusion["verdict"])
        self.assertEqual(rep_f.conclusion["direction"], rep_mf.conclusion["direction"])
        self.assertEqual(rep_f.conclusion["score"], rep_mf.conclusion["score"])
        self.assertEqual(rep_f.ic_stats, rep_mf.ic_stats)
        self.assertEqual(rep_f._layer_ann_rets(), rep_mf._layer_ann_rets())
        self.assertTrue(np.allclose(rep_f.ic_report.ic["values"],
                                    rep_mf.ic_report.ic["values"], equal_nan=True))
        self.assertTrue(np.allclose(rep_i.ic_report.ic["values"],
                                    rep_mf.ic_report.ic["values"], equal_nan=True))
        self.assertEqual(rep_i._layer_ann_rets(), rep_mf._layer_ann_rets())
        # the default title uses the Factor / Indicator name
        self.assertEqual(rep_f._input_name, "FT_ANALYSIS_INPUT")
        self.assertEqual(rep_i._input_name, "MA")
        figs = rep_f.show()
        self.assertEqual(figs[0]._suptitle.get_text(), "IC Sheet (FT_ANALYSIS_INPUT)")
        self.assertEqual(figs[-1]._suptitle.get_text(),
                         "Factor Conclusion (FT_ANALYSIS_INPUT)")
        self.assertIn("FT_ANALYSIS_INPUT", rep_f.conclusion_text())
        plt.close("all")

    def test_analysis_report_factor_input_validation(self):
        stks = self._pool()
        query = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.NO_RECOVER)
        ind = MA(CLOSE(), n=5)
        factor = Factor("ft_analysis_validation", ind, "DAY")
        with self.assertRaises(ValueError):
            FactorAnalysisReport(factor)  # a Factor input needs stocks and query
        with self.assertRaises(ValueError):
            FactorAnalysisReport(factor, stocks=stks)
        with self.assertRaises(TypeError):
            FactorAnalysisReport(factor, stocks=stks, query=[1, 2])
        with self.assertRaises(ValueError):
            FactorAnalysisReport(Factor("ft_analysis_week", ind, "WEEK"),
                                 stocks=stks, query=query)
        with self.assertRaises(ValueError):
            FactorAnalysisReport(Factor("NO_SUCH_FACTOR_FT_ANALYSIS", "DAY"),
                                 stocks=stks, query=query)
        # a plain IC series without stocks/query keeps the existing IC-only path
        rep = FactorAnalysisReport([0.1, -0.1, 0.15], name="demo").prepare()
        self.assertIn(rep.conclusion["verdict"], VERDICTS)

    def test_analysis_report_empty_input(self):
        # the empty source renders nothing instead of raising
        self.assertEqual(FactorAnalysisReport(None).render(), [])
        self.assertEqual(FactorAnalysisReport([]).render(), [])


def suite():
    return unittest.TestSuite([
        unittest.TestLoader().loadTestsFromTestCase(ReportNormalizeTest),
        unittest.TestLoader().loadTestsFromTestCase(ReportChartsTest),
        unittest.TestLoader().loadTestsFromTestCase(ReportRenderTest),
        unittest.TestLoader().loadTestsFromTestCase(FactorAnalysisTest),
    ])


if __name__ == "__main__":
    unittest.TextTestRunner(verbosity=2).run(suite())
