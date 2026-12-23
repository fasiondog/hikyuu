#!/usr/bin/python
# -*- coding: utf-8 -*-

# ===============================================================================
# Author: fasiondog
# History: 1) 20261221, Added by fasiondog
#          regression tests for the hikyuu.draw.report package: the input
#          normalization utilities, the chart data helpers and the
#          FactorICReport/LayerReturnReport composition
# ===============================================================================

import os

os.environ.setdefault("MPLBACKEND", "Agg")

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
from hikyuu.draw.report import FactorICReport, LayerReturnReport, AttributionReport, save_png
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
        q = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.FORWARD)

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
        query = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.FORWARD)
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
        query = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.FORWARD)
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


def suite():
    return unittest.TestSuite([
        unittest.TestLoader().loadTestsFromTestCase(ReportNormalizeTest),
        unittest.TestLoader().loadTestsFromTestCase(ReportChartsTest),
        unittest.TestLoader().loadTestsFromTestCase(ReportRenderTest),
    ])


if __name__ == "__main__":
    unittest.TextTestRunner(verbosity=2).run(suite())
