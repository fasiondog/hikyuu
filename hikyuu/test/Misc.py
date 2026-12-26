#!/usr/bin/python
# -*- coding: utf-8 -*-
# gb18030

# ===============================================================================
# Author: fasiondog
# History: regression tests for the batch helpers parallel_run_sys, get_funds_list
#          and get_performance_list: results stay correct, and the GIL is released
#          while running pure C++ inputs so other Python threads keep running.
#          The same holds for the system entries (System/MultiSystem run, runMoment):
#          the GIL is released there as well, Python parts included.
# ===============================================================================

import threading
import time
import unittest

from test_init import *


def _make_sys(stock, kdata):
    sys = SYS_Simple()
    sys.tm = crtTM()
    sys.mm = MM_Nothing()
    sys.sg = SG_Cross(MA(CLOSE(), n=5), MA(CLOSE(), n=20))
    sys.to = kdata
    return sys


def _make_ms(stock, kdata, count=1):
    ms = MultiSystem("MS")
    ms.tm = crtTM()
    for _ in range(count):
        ms.add(_make_sys(stock, kdata))
    return ms


_TARGET_WINDOW = 0.5


def _spin_fraction(work):
    """Run work() once with a spinning background Python thread and return the fraction
    of its free-running speed the spinner kept.

    The absolute iteration count is machine speed and load dependent (a busy test suite
    may starve the spinner), so the rate is normalized by the spinner's own free rate
    measured just before the work: ~1% while the GIL is held, tens of percent when it
    is released, shrinking under CPU saturation."""
    counter = [0]
    stop = threading.Event()

    def spin():
        while not stop.is_set():
            counter[0] += 1
            time.sleep(0)

    thread = threading.Thread(target=spin)
    thread.start()
    time.sleep(0.05)
    # the free-running rate under the current machine speed and load
    before = counter[0]
    start = time.perf_counter()
    time.sleep(0.1)
    free_rate = (counter[0] - before) / (time.perf_counter() - start)
    # the rate while work() runs
    before = counter[0]
    start = time.perf_counter()
    work()
    elapsed = time.perf_counter() - start
    progress = counter[0] - before
    stop.set()
    thread.join()
    if free_rate <= 0 or elapsed <= 0:
        return 0.0
    return progress / (free_rate * elapsed)


def _measure_progress(work, attempts=3):
    """The best of a few attempts, so a transient scheduling hiccup does not fail the
    check."""
    return max(_spin_fraction(work) for _ in range(attempts))


def _calibrated_work(build_call, probe):
    """Repeat the probe call until the measured window is long enough, so the
    progress assertion stays stable across machines of different speed.

    The window targets ~0.5s of work; fast operations (e.g. a single
    runMoment step) need many repetitions to fill it, while slow operations are
    capped by a maximum total window so the suite does not hang."""
    start = time.perf_counter()
    probe()
    elapsed = time.perf_counter() - start
    max_window = 5.0
    rounds = max(1, int(_TARGET_WINDOW / max(elapsed, 1e-9)))
    rounds = min(rounds, max(1, int(max_window / max(elapsed, 1e-9))))

    def work():
        for _ in range(rounds):
            probe()

    work.rounds = rounds
    return work


def _gil_holding_control(rounds):
    """A pure-Python workload performing the same number of GIL-holding calls as the
    work under check, so both measurements give the spinner the same boundary steals
    while the GIL is held; it serves as the reference level of _assert_releases_gil."""
    start = time.perf_counter()
    total = 0
    for i in range(10000):
        total += i
    unit = time.perf_counter() - start  # seconds per 10000 busy iterations
    body = max(1, int(10000 * (_TARGET_WINDOW / max(rounds, 1)) / max(unit, 1e-9)))

    def work():
        for _ in range(rounds):
            total = 0
            for i in range(body):
                total += i

    return work


def _assert_releases_gil(testcase, work):
    """Check on testcase that work() releases the GIL, adaptive to machine speed and
    load: the spinner's fraction of its free rate while work() runs is compared with a
    GIL-holding pure-Python control of the same call count. Releasing the GIL leaves
    the spinner a multiple of the control level (measured 4x-50x here), holding it does
    not (~1x). The control is measured only when the fraction is not already clearly
    above any control level."""
    released = _measure_progress(work)
    if released > 0.1:
        return
    held = _measure_progress(_gil_holding_control(work.rounds))
    testcase.assertGreater(
        released, held * 2.5, 'the GIL does not appear to be released: fraction '
        '{:.4f}, GIL-holding control {:.4f}'.format(released, held))


class MiscTest(unittest.TestCase):
    def setUp(self):
        self.stock = sm['sh000001']
        self.kdata = self.stock.get_kdata(Query(0, 10000))
        self.ref_dates = self.kdata.get_datetime_list()

    def test_parallel_run_sys_result(self):
        sys_list = [_make_sys(self.stock, self.kdata) for _ in range(4)]
        result = parallel_run_sys(sys_list, Query(0, 10000), reset=True)
        self.assertEqual(len(result), 4)
        for funds in result:
            self.assertGreater(len(funds), 0)

    def test_parallel_run_sys_portfolio(self):
        # PF_Simple portfolios (MultiSystem) run through parallel_run_sys just like pf.run
        q = Query(Datetime(20110104), Datetime(20111206), Query.DAY)
        stks = [sm['sh600000'], sm['sz000002'], sm['sh600004']]

        def build_pf():
            tm = crtTM(Datetime(20110104), 1000000)
            proto = SYS_Simple(tm=crtTM(), mm=MM_Nothing(), sg=SG_AllwaysBuy())
            proto.set_param("buy_delay", False)
            proto.set_param("sell_delay", False)
            se = SE_Fixed(stks, proto)
            return PF_Simple(tm=tm, af=AF_EqualWeight(), se=se, adjust_cycle=1)

        pf_par, pf_seq = build_pf(), build_pf()
        fl_par = parallel_run_sys([pf_par], q, reset=True)
        pf_seq.run(q)
        fl_par2 = parallel_run_sys([pf_par], q, reset=True)
        self.assertEqual(len(fl_par), 1)
        self.assertEqual(len(fl_par[0]), len(fl_par2[0]))
        for a, b in zip(fl_par[0], fl_par2[0]):
            self.assertAlmostEqual(a.total_assets, b.total_assets, places=6)
        tm_par, tm_seq = pf_par.tm, pf_seq.tm
        self.assertEqual(len(tm_par.get_trade_list()), len(tm_seq.get_trade_list()))
        self.assertGreater(len(tm_par.get_trade_list()), 1)
        self.assertEqual(parallel_run_sys([], q, reset=True), [])

    def test_parallel_run_sys_np_result(self):
        import numpy as np

        sys_list = [_make_sys(self.stock, self.kdata) for _ in range(4)]
        curves = parallel_run_sys_np(sys_list, Query(0, 10000), reset=True)
        funds_list = parallel_run_sys(sys_list, Query(0, 10000), reset=True)
        self.assertIsInstance(curves, np.ndarray)
        self.assertEqual(curves.dtype.names, ("datetime", "total_assets", "system_index"))
        self.assertEqual(curves.dtype["datetime"], np.dtype("datetime64[ms]"))
        self.assertEqual(curves.dtype["total_assets"], np.dtype("float64"))
        self.assertEqual(curves.dtype["system_index"], np.dtype("int32"))
        self.assertEqual(len(curves), sum(len(funds) for funds in funds_list))
        offset = 0
        for sys_index, funds in enumerate(funds_list):
            seg = curves[offset:offset + len(funds)]
            if len(funds):
                self.assertTrue(np.all(seg["system_index"] == sys_index))
                expected = [f.total_assets for f in funds]
                np.testing.assert_allclose(
                    seg["total_assets"], expected, rtol=0, atol=1e-9
                )
                self.assertFalse(np.isnat(seg["datetime"][0]))
                self.assertTrue(np.all(np.diff(seg["datetime"]) > np.timedelta64(0, "ms")))
            offset += len(funds)

    def test_parallel_run_sys_np_wide_result(self):
        import numpy as np

        sys_list = [_make_sys(self.stock, self.kdata) for _ in range(4)]
        curves = parallel_run_sys_np(sys_list, Query(0, 10000), reset=True, wide=True)
        long_curves = parallel_run_sys_np(sys_list, Query(0, 10000), reset=True)
        self.assertIsInstance(curves, np.ndarray)
        self.assertEqual(curves.dtype.names, ("datetime", "total_assets"))
        self.assertEqual(curves.dtype["datetime"], np.dtype("datetime64[ms]"))
        self.assertEqual(curves["total_assets"].dtype, np.dtype("float64"))
        self.assertEqual(curves["total_assets"].shape[1], len(sys_list))
        self.assertEqual(len(curves), len(np.unique(long_curves["datetime"])))
        if len(curves):
            self.assertTrue(np.all(np.diff(curves["datetime"]) > np.timedelta64(0, "ms")))
        for i in range(len(sys_list)):
            seg = long_curves[long_curves["system_index"] == i]
            if len(seg):
                pos = np.searchsorted(curves["datetime"], seg["datetime"])
                np.testing.assert_allclose(
                    curves["total_assets"][pos, i], seg["total_assets"], rtol=0, atol=1e-9
                )

    def test_parallel_run_sys_df_result(self):
        import numpy as np
        import pandas as pd

        sys_list = [_make_sys(self.stock, self.kdata) for _ in range(4)]
        df = parallel_run_sys_df(sys_list, Query(0, 10000), reset=True)
        curves = parallel_run_sys_np(sys_list, Query(0, 10000), reset=True)
        self.assertIsInstance(df, pd.DataFrame)
        self.assertEqual(
            list(df.columns),
            ["sys_name", "market_code", "stock_name", "datetime", "total_assets"],
        )
        self.assertEqual(df["datetime"].dtype, np.dtype("datetime64[ms]"))
        self.assertEqual(df["total_assets"].dtype, np.dtype("float64"))
        for col in ("sys_name", "market_code", "stock_name"):
            self.assertIsInstance(df[col].dtype, pd.CategoricalDtype)
        self.assertEqual(len(df), len(curves))
        if len(df):
            self.assertEqual(str(df["market_code"].iloc[0]), str(self.stock.market_code))
            self.assertEqual(str(df["stock_name"].iloc[0]), str(self.stock.name))
            self.assertEqual(str(df["sys_name"].iloc[0]), str(sys_list[0].name))
        offset = 0
        for sys_index in range(len(sys_list)):
            count = int(np.count_nonzero(curves["system_index"] == sys_index))
            seg = df.iloc[offset:offset + count]
            curve = curves[offset:offset + count]
            if count:
                np.testing.assert_array_equal(seg["datetime"].to_numpy(), curve["datetime"])
                np.testing.assert_allclose(
                    seg["total_assets"].to_numpy(),
                    curve["total_assets"],
                    rtol=0,
                    atol=1e-9,
                )
            offset += count

    def test_parallel_run_sys_df_wide_result(self):
        import numpy as np
        import pandas as pd

        sys_list = [_make_sys(self.stock, self.kdata) for _ in range(4)]
        df = parallel_run_sys_df(sys_list, Query(0, 10000), reset=True, wide=True)
        curves = parallel_run_sys_np(sys_list, Query(0, 10000), reset=True)
        self.assertIsInstance(df, pd.DataFrame)
        self.assertEqual(df.index.name, "datetime")
        self.assertEqual(df.index.dtype, np.dtype("datetime64[ms]"))
        self.assertTrue(df.index.is_monotonic_increasing)
        self.assertEqual(len(df.columns), len(sys_list))
        for i in range(len(sys_list)):
            self.assertEqual(str(df.columns[i]), str(self.stock.market_code))
            curve = curves[curves["system_index"] == i]
            if len(curve):
                values = df.iloc[:, i].loc[curve["datetime"]].to_numpy()
                np.testing.assert_allclose(
                    values, curve["total_assets"], rtol=0, atol=1e-9
                )

    def test_parallel_run_sys_np_wide_diff_dates(self):
        import numpy as np

        other = sm['sh600000']
        if other.is_null():
            self.skipTest('sh600000 is not available')
        query = Query(0, 10000)
        sys_list = [
            _make_sys(self.stock, self.kdata),
            _make_sys(other, other.get_kdata(query)),
        ]
        long_curves = parallel_run_sys_np(sys_list, query, reset=True)
        wide_curves = parallel_run_sys_np(sys_list, query, reset=True, wide=True)
        df_wide = parallel_run_sys_df(sys_list, query, reset=True, wide=True)
        self.assertEqual(len(wide_curves), len(np.unique(long_curves["datetime"])))
        self.assertTrue(np.all(np.diff(wide_curves["datetime"]) > np.timedelta64(0, "ms")))
        self.assertEqual(df_wide.shape, (len(wide_curves), len(sys_list)))
        self.assertTrue(np.isnan(wide_curves["total_assets"]).any())
        for i in range(len(sys_list)):
            seg = long_curves[long_curves["system_index"] == i]
            pos = np.searchsorted(wide_curves["datetime"], seg["datetime"])
            np.testing.assert_allclose(
                wide_curves["total_assets"][pos, i], seg["total_assets"], rtol=0, atol=1e-9
            )
            values = df_wide.iloc[:, i].to_numpy()
            np.testing.assert_allclose(values[pos], seg["total_assets"], rtol=0, atol=1e-9)
            missing = np.ones(len(wide_curves), dtype=bool)
            missing[pos] = False
            self.assertTrue(np.all(np.isnan(wide_curves["total_assets"][missing, i])))
            self.assertTrue(np.all(np.isnan(values[missing])))

    def test_parallel_run_sys_np_empty_and_none(self):
        import numpy as np
        import pandas as pd

        query = Query(0, 10000)
        empty_np = parallel_run_sys_np([], query, reset=True)
        self.assertEqual(empty_np.dtype.names, ("datetime", "total_assets", "system_index"))
        self.assertEqual(len(empty_np), 0)
        empty_wide = parallel_run_sys_np([], query, reset=True, wide=True)
        self.assertEqual(empty_wide.dtype.names, ("datetime", "total_assets"))
        self.assertEqual(len(empty_wide), 0)
        empty_df = parallel_run_sys_df([], query, reset=True)
        self.assertEqual(
            list(empty_df.columns),
            ["sys_name", "market_code", "stock_name", "datetime", "total_assets"],
        )
        self.assertEqual(empty_df.shape, (0, 5))
        empty_df_wide = parallel_run_sys_df([], query, reset=True, wide=True)
        self.assertEqual(empty_df_wide.shape, (0, 0))
        self.assertIsInstance(empty_df_wide, pd.DataFrame)

        sys_list = [_make_sys(self.stock, self.kdata), None]
        curves = parallel_run_sys_np(sys_list, query, reset=True)
        wide_curves = parallel_run_sys_np(sys_list, query, reset=True, wide=True)
        df_wide = parallel_run_sys_df(sys_list, query, reset=True, wide=True)
        self.assertTrue(np.all(curves["system_index"] == 0))
        self.assertEqual(len(curves), len(self.ref_dates))
        self.assertEqual(wide_curves["total_assets"].shape, (len(self.ref_dates), 2))
        self.assertTrue(np.isnan(wide_curves["total_assets"][:, 1]).all())
        self.assertTrue(df_wide.iloc[:, 1].isna().all())

    def test_parallel_run_sys_np_wide_large_batch(self):
        import numpy as np

        query = Query(Datetime(2003, 1, 1), Datetime(2011, 12, 6))
        sys_list = [_make_sys(self.stock, self.kdata) for _ in range(64)]
        long_curves = parallel_run_sys_np(sys_list, query, reset=True)
        wide_curves = parallel_run_sys_np(sys_list, query, reset=True, wide=True)
        self.assertEqual(wide_curves["total_assets"].shape[1], len(sys_list))
        self.assertEqual(len(wide_curves), len(np.unique(long_curves["datetime"])))
        # 64 系统的批量宽表输出：覆盖长表并行填充（64 > 100000/2166=46），宽表日期一致性
        # 检查与块填充按阈值走串行（64 < 200000/2166=92，单块 1 < 2），属正确决策
        self.assertGreaterEqual(len(sys_list) * len(wide_curves), 100000)
        for i in range(len(sys_list)):
            seg = long_curves[long_curves["system_index"] == i]
            pos = np.searchsorted(wide_curves["datetime"], seg["datetime"])
            np.testing.assert_allclose(
                wide_curves["total_assets"][pos, i], seg["total_assets"], rtol=0, atol=1e-9
            )

    def test_parallel_run_sys_releases_gil(self):
        sys_list = [_make_sys(self.stock, self.kdata) for _ in range(20)]
        def probe(): return parallel_run_sys(sys_list, Query(0, 10000), reset=True)
        _assert_releases_gil(self, _calibrated_work(None, probe))

    def test_sys_run_releases_gil(self):
        sys = _make_sys(self.stock, self.kdata)

        def probe():
            return sys.run(self.kdata, True, True)

        _assert_releases_gil(self, _calibrated_work(None, probe))

    def test_sys_run_query_releases_gil(self):
        sys = _make_sys(self.stock, self.kdata)

        def probe():
            return sys.run(Query(0, 10000), True, True)

        _assert_releases_gil(self, _calibrated_work(None, probe))

    def test_sys_run_with_python_part(self):
        # The GIL is released even with Python parts: the trampolines reacquire it per
        # callback, so a Python part must still be driven and produce trades.
        class MySG(SignalBase):
            def __init__(self):
                super().__init__("MySG")

            def _clone(self):
                return MySG()

            def _calculate(self, kdata):
                self._add_buy_signal(kdata[10].datetime)
                self._add_sell_signal(kdata[len(kdata) // 2].datetime)

        sys = _make_sys(self.stock, self.kdata)
        sys.sg = MySG()
        sys.run(self.kdata, True, True)
        self.assertGreater(len(sys.tm.get_trade_list()), 1)

    def test_multi_system_run_releases_gil(self):
        ms = _make_ms(self.stock, self.kdata, 3)

        def probe():
            return ms.run(self.kdata, True, True)

        _assert_releases_gil(self, _calibrated_work(None, probe))

    def test_multi_system_run_moment_releases_gil(self):
        ms = _make_ms(self.stock, self.kdata)
        ms.run(self.kdata, True, True)
        last = self.kdata[-1].datetime

        def probe():
            return ms.runMoment(last)

        _assert_releases_gil(self, _calibrated_work(None, probe))

    def test_multi_system_run_with_python_part(self):
        class MySG(SignalBase):
            def __init__(self):
                super().__init__("MySG")

            def _clone(self):
                return MySG()

            def _calculate(self, kdata):
                self._add_buy_signal(kdata[10].datetime)
                self._add_sell_signal(kdata[len(kdata) // 2].datetime)

        ms = MultiSystem("MS")
        ms.tm = crtTM()
        sub = _make_sys(self.stock, self.kdata)
        sub.sg = MySG()
        ms.add(sub)
        ms.run(self.kdata, True, True)
        self.assertGreater(len(ms.tm.get_trade_list()), 1)

    def test_multi_system_nested_python_subclass(self):
        # A Python MultiSystem subclass works as a nested child of another aggregate: it keeps its
        # dynamic type on the parent drive and its leaf still trades through the two levels
        class MyMS(MultiSystem):
            def __init__(self, name="PyMS"):
                super().__init__(name)

        inner_leaf = _make_sys(self.stock, self.kdata)
        inner = MyMS("py_inner")
        inner.tm = crtTM()
        inner.add(inner_leaf)

        outer = MultiSystem("outer")
        outer.tm = crtTM()
        outer.add(inner)
        outer.run(self.kdata, True, True)

        self.assertIs(type(outer.get_system_list()[0]), MyMS)
        self.assertGreater(len(outer.tm.get_trade_list()), 0)

    def test_get_funds_list_result(self):
        tm_list = [crtTM() for _ in range(4)]
        result = get_funds_list(tm_list, self.ref_dates)
        self.assertEqual(len(result), 4)
        for funds in result:
            self.assertEqual(len(funds), len(self.ref_dates))

    def test_get_funds_list_releases_gil(self):
        tm_list = [crtTM() for _ in range(50)]
        def probe(): return get_funds_list(tm_list, self.ref_dates)
        _assert_releases_gil(self, _calibrated_work(None, probe))

    def test_get_performance_list_result(self):
        tm_list = [crtTM() for _ in range(4)]
        result = get_performance_list(tm_list, Datetime(2024, 12, 31))
        self.assertEqual(len(result), 4)
        for perf in result:
            self.assertIsInstance(perf, Performance)

    def test_get_performance_list_releases_gil(self):
        tm_list = [crtTM() for _ in range(50)]
        def probe(): return get_performance_list(tm_list, Datetime(2024, 12, 31))
        _assert_releases_gil(self, _calibrated_work(None, probe))

    def test_now_default_args_not_frozen_at_import(self):
        # The "current time" defaults used to be evaluated once at import time and frozen
        # for the whole process life; they must stay None in the signatures and resolve to
        # the real current time on each call.
        tm_cls = type(crtTM())
        self.assertIn("datetime=None", tm_cls.get_performance.__doc__)
        self.assertIn("date=None", tm_cls.get_max_pull_back.__doc__)
        self.assertIn("datetime=None", tm_cls.get_profit_percent_monthly.__doc__)
        self.assertIn("datetime=None", tm_cls.get_profit_percent_yearly.__doc__)
        self.assertIn("datetime: Datetime = None", get_performance_list.__doc__)
        # Calling without the datetime argument must work (resolving to now internally)
        tm = crtTM()
        self.assertIsInstance(tm.get_performance(), Performance)
        self.assertIsInstance(tm.get_max_pull_back(), float)


def suite():
    return unittest.TestLoader().loadTestsFromTestCase(MiscTest)


if __name__ == "__main__":
    unittest.TextTestRunner(verbosity=2).run(suite())
