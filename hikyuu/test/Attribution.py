#!/usr/bin/python
# -*- coding: utf-8 -*-

import copy
import json
import math
import os
import pickle
import shutil
import struct
import tempfile
import unittest

from hikyuu.analysis.attribution import _engine_available
from hikyuu.core import is_valid_license, run_stock_codes
from hikyuu.test.attribution_fixture import (
    CHUNK_HEADER_FMT,
    HEADER_SIZE,
    write_factor_input,
    write_run,
)

# The python layer ships with hikyuu, but running it needs the engine plugin and a valid
# license. The bindings resolve the plugin on call, so probe the engine: a licensed
# install can predate the plugin dll.
_ATTRIBUTION_AVAILABLE = is_valid_license() and _engine_available()

if _ATTRIBUTION_AVAILABLE:
    from hikyuu.analysis.attribution import (
        AttributionOptions,
        AttributionResult,
        DrillFilter,
        build_evidence_pack,
        build_evidence_pack_from_canonical,
        build_factor_input,
        compose_narrative_prompt,
        compute_attribution,
        diff_runs,
        drill,
        factor_input_main,
        publish_narrative,
        render_personal_report,
        render_report,
        run_attribution,
        validate_narrative,
        write_evidence_pack,
        write_personal_report,
        write_report,
    )


FIXTURE = os.path.join("test_data", "attribution", "basic")
# The header field holding the chunk count, right after total_record_count
HEADER_CHUNK_COUNT_OFFSET = 175


def append_empty_chunk(run_dir):
    """Append the empty chunk a rollover at the record limit leaves behind.

    Only the chunk sequence advances here, not the record offset, which is the case that
    a single counter cannot tell apart.
    """
    path = os.path.join(run_dir, "decision_ledger.w0.000.chunk")
    with open(path, "rb") as f:
        raw = f.read()
    _, writer_id, _, _, count, _ = struct.unpack_from(CHUNK_HEADER_FMT, raw, 0)
    with open(os.path.join(run_dir, "decision_ledger.w0.001.chunk"), "wb") as f:
        f.write(struct.pack(CHUNK_HEADER_FMT, b"HKUDLCHK", writer_id, 1, count, 0, 0))
    with open(os.path.join(run_dir, "decision_ledger.header"), "r+b") as f:
        header = bytearray(f.read(HEADER_SIZE))
        struct.pack_into("<Q", header, HEADER_CHUNK_COUNT_OFFSET, 2)
        f.seek(0)
        f.write(header)


def make_run(path, records, targets, trades, prices, nav, events=None):
    write_run(path, records, targets, trades, prices, nav, events=events)
    return AttributionOptions(path, os.path.join(path, "market"))


@unittest.skipUnless(_ATTRIBUTION_AVAILABLE,
                     "attribution plugin is not installed or license is invalid")
class AttributionTestCase(unittest.TestCase):
    def test_basic_execution_attribution(self):
        options = AttributionOptions(FIXTURE, os.path.join(FIXTURE, "market"))
        result = compute_attribution(options)

        self.assertEqual("fixture-run", result.run_id)
        self.assertTrue(result.gates["G1"].passed)
        self.assertTrue(result.gates["G2a"].passed)
        self.assertFalse(result.gates["G2b"].passed)
        self.assertAlmostEqual(-100.0 / 99950.0 - 50.0 / 100000.0, result.execution_loss,
                               places=15)
        self.assertEqual(3, len(result.exec_rows))
        self.assertEqual((1, "SH600000"), (result.exec_rows[0].stock_id,
                                           result.exec_rows[0].market_code))
        self.assertEqual(1, result.exec_rows[0].node_id)
        self.assertEqual(["unallocated_gap", "gap_attribution=cause_chain",
                          "factor_segment=unavailable"], result.caveats)
        # The 200 shares the cut withheld stay missing on both later days, so the second period
        # follows the first onto the cut row instead of turning unallocated
        cut_rows = [row for row in result.exec_rows if (row.part, row.event) == (5, 2)]
        self.assertEqual(1, len(cut_rows))
        self.assertAlmostEqual(-100.0 / 99950.0, cut_rows[0].loss, places=15)
        # The factor segment is unavailable, so its numbers stay None instead of 0.0
        self.assertIsNone(result.factor_contribution)
        self.assertIsNone(result.residual)
        self.assertIsNone(result.factor_diagnostics)

        with tempfile.TemporaryDirectory() as out_dir:
            compute_attribution(options, out_dir)
            with open(os.path.join(out_dir, "summary.json"), encoding="utf-8") as f:
                actual = f.read()
            # The canonical directory carries one file per matrix (exec, factor, specific)
            # plus the gate and caveat detail
            for name in ("exec_rows.csv", "factor_rows.csv", "specific_rows.csv",
                         "gates.json", "caveats.json"):
                self.assertTrue(os.path.exists(os.path.join(out_dir, name)), name)
            with open(os.path.join(out_dir, "gates.json"), encoding="utf-8") as f:
                self.assertFalse(json.load(f)["G2b"]["passed"])
        with open(os.path.join(FIXTURE, "golden", "summary.json"), encoding="utf-8") as f:
            golden = f.read()
        self.assertEqual(golden, actual)

    def test_run_attribution_delivers_everything(self):
        options = AttributionOptions(FIXTURE, os.path.join(FIXTURE, "market"))
        with tempfile.TemporaryDirectory() as out_dir:
            result = run_attribution(options, out_dir, personal=True, evidence=True)
            # One call: the canonical archive, the human report and the optional deliverables
            for name in ("summary.json", "exec_rows.csv", "report.txt", "report_personal.txt",
                         "evidence_pack.json"):
                self.assertTrue(os.path.exists(os.path.join(out_dir, name)), name)
            # The report reads the same canonical text as the archived summary
            self.assertEqual(render_report(result),
                             render_report(os.path.join(out_dir, "summary.json")))
            self.assertEqual(3, len(result.exec_rows))

    def test_run_attribution_requires_out_dir_for_deliverables(self):
        options = AttributionOptions(FIXTURE, os.path.join(FIXTURE, "market"))
        # Without out_dir the call only computes; asking for a file is an error, not a no-op
        self.assertIsNotNone(run_attribution(options).run_id)
        for kwargs in ({"report": True}, {"personal": True}, {"evidence": True}):
            with self.assertRaises(ValueError):
                run_attribution(options, **kwargs)

    def test_run_attribution_keyword_entry(self):
        """The run described by name: positional or keyword, no options object needed"""
        market = os.path.join(FIXTURE, "market")
        with tempfile.TemporaryDirectory() as out_dir:
            positional = run_attribution(FIXTURE, market, out_dir=out_dir, personal=True)
            self.assertTrue(os.path.exists(os.path.join(out_dir, "report_personal.txt")))
        with tempfile.TemporaryDirectory() as out_dir:
            keyword = run_attribution(run_dir=FIXTURE, market_data_dir=market, out_dir=out_dir)
            self.assertEqual(render_report(positional), render_report(keyword))

    def test_kdata_price_source_without_prices_csv(self):
        from hikyuu import Datetime, Query
        from hikyuu.test.test_init import sm

        stock = sm["sh000001"]
        query = Query(Datetime(20110104), Datetime(20110112), Query.DAY, Query.FORWARD)
        kdata = stock.get_kdata(query)
        self.assertGreaterEqual(len(kdata), 3)
        dates = [int(kdata[i].datetime.ymd) for i in range(3)]
        ticks = [math.floor(float(kdata[i].close) * 10000 + 0.5) for i in range(3)]
        closes = [tick / 10000.0 for tick in ticks]

        with tempfile.TemporaryDirectory() as tmp:
            run_dir = os.path.join(tmp, "run")
            market_dir = os.path.join(run_dir, "market")
            records = [(dates[0], 1, 1, 1000, 800, ticks[0], ticks[0], 2, 2, 0, 1, 5, 0, 1),
                       (dates[1], 1, 1, 800, 800, ticks[1], ticks[1], 5, 0, 0, 1, 7, 0, 1)]
            targets = [(dates[0], 1, 1, 1000, 0, 1, 1, 2, 0)]
            trades = [{"date": dates[1], "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
                       "qty": 800, "price": closes[1], "cost": 10.0}]
            prices = [{"date": day, "stock_id": 1, "price": close}
                      for day, close in zip(dates, closes)]
            nav = [(dates[0], 100000.0), (dates[1], 99990.0),
                   (dates[2], 99990.0 + 800.0 * (closes[2] - closes[1]))]
            write_run(run_dir, records, targets, trades, prices, nav,
                      stock_codes={1: str(stock.market_code).upper()})
            os.remove(os.path.join(market_dir, "prices.csv"))

            options = AttributionOptions(run_dir, "", price_source="kdata")
            result = compute_attribution(options)
            self.assertTrue(result.gates["G1"].passed, result.gates["G1"].reason)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            self.assertEqual(0.0, result.price_gap_share)
            self.assertTrue(all(row.market_code == str(stock.market_code).upper()
                                for row in result.exec_rows))
            self.assertTrue(abs(result.execution_loss) < 1.0)

    def test_csv_prices_quantize_to_the_same_fixed_point(self):
        # prices.csv keeps raw closes (6 decimals); the reader must land them on the same x1e4
        # fixed point as the KData path, otherwise auto(csv) and kdata disagree on the same run
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = os.path.join(tmp, "run")
            market_dir = os.path.join(run_dir, "market")
            records = [(1, 1, 1, 1000, 800, 100000, 100000, 2, 2, 0, 1, 5, 0, 1),
                       (2, 1, 1, 800, 800, 100556, 100556, 5, 0, 0, 1, 7, 0, 1)]
            targets = [(1, 1, 1, 1000, 0, 1, 1, 2, 0)]
            trades = [{"date": 2, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
                       "qty": 800, "price": 10.0556, "cost": 10.0}]
            prices = [{"date": 1, "stock_id": 1, "price": 10.0},
                      {"date": 2, "stock_id": 1, "price": 10.055555},
                      {"date": 3, "stock_id": 1, "price": 10.555555}]
            nav = [(1, 100000.0), (2, 99990.0), (3, 100390.0)]
            write_run(run_dir, records, targets, trades, prices, nav)

            options = AttributionOptions(run_dir, market_dir, price_source="csv")
            result = compute_attribution(options)
            self.assertTrue(result.gates["G1"].passed, result.gates["G1"].reason)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            # day-1 gap 1000 x (10.0556 - 10.0) / 100000, the fee 10 / 100000, and the day-2
            # gap 200 x 0.5 / 99990; the raw close would give 55.555 instead of 55.6. The
            # execution_loss is a return delta, so the loss comes out negative
            expected = -(55.6 / 100000.0 + 10.0 / 100000.0 + 100.0 / 99990.0)
            self.assertAlmostEqual(expected, result.execution_loss, places=15)

    def test_options_positional_field_order_stays_compatible(self):
        options = AttributionOptions("run", "market", 20260101, 20260102)
        self.assertEqual("auto", options.price_source)
        self.assertEqual(20260101, options.start_date)
        self.assertEqual(20260102, options.end_date)

    def test_multi_chunk_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = os.path.join(tmp, "basic")
            shutil.copytree(FIXTURE, run_dir)
            append_empty_chunk(run_dir)
            options = AttributionOptions(run_dir, os.path.join(run_dir, "market"))
            result = compute_attribution(options)
            self.assertTrue(result.gates["G1"].passed)
            self.assertTrue(result.gates["G2a"].passed)
            with tempfile.TemporaryDirectory() as out_dir:
                compute_attribution(options, out_dir)
                with open(os.path.join(out_dir, "summary.json"), encoding="utf-8") as f:
                    actual = f.read()
            with open(os.path.join(FIXTURE, "golden", "summary.json"), encoding="utf-8") as f:
                golden = f.read()
            self.assertEqual(golden, actual)

    def test_chain_golden_pass_pack(self):
        # The third golden: a PASS pack whose part_stability and loss_tiers are non-null, so the
        # report's stability and tier sections have a regression anchor of their own
        fixture = os.path.join("test_data", "attribution", "chain")
        options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                     factor_input_dir=os.path.join(fixture, "factor_input"))
        result = compute_attribution(options)
        for name in ("G1", "G2a", "G2b", "G3"):
            self.assertTrue(result.gates[name].passed, result.gates[name].reason)
        self.assertTrue(result.closed)

        with tempfile.TemporaryDirectory() as out_dir:
            compute_attribution(options, out_dir)
            with open(os.path.join(out_dir, "summary.json"), encoding="utf-8") as f:
                actual = f.read()
            with open(os.path.join(fixture, "golden", "summary.json"),
                      encoding="utf-8") as f:
                self.assertEqual(f.read(), actual)

        pack = build_evidence_pack(options)
        self.assertEqual("PASS", pack["gates"]["verdict"])
        self.assertIsNotNone(pack["part_stability"])
        self.assertIsNotNone(pack["loss_tiers"])
        self.assertEqual(1, pack["part_stability"]["excluded_chains"])
        self.assertEqual(0, pack["part_stability"]["untried_chains"])

    def test_window_keeps_pre_window_positions(self):
        # Only the (2, 3] period is attributed, but the position opened on date 2 must
        # still be visible: the target is 1000 while the actual holding stays 800
        options = AttributionOptions(FIXTURE, os.path.join(FIXTURE, "market"),
                                     start_date=2, end_date=3)
        result = compute_attribution(options)
        self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
        self.assertAlmostEqual(-100.0 / 99950.0, result.execution_loss, places=15)
        self.assertEqual(1, len(result.exec_rows))
        row = result.exec_rows[0]
        # The window starts after the gap appeared: the in-run cause of the day-2 state is
        # the date-1 cut, but the gap shrank since then (1000 -> 200), so the lookback
        # refuses to guess and the row stays unallocated with its caveat
        self.assertEqual((1, 1, 12, 2, 0),
                         (row.sys_sn, row.node_id, row.part, row.event, row.side))
        self.assertIn("unallocated_before_window", result.caveats)

    def test_short_leg_nav_identity(self):
        # A short sale on date 2 fills at the 9.0 close while the 100-share short target
        # was set on date 1: the trade term must flip the sign of the short leg (G2a),
        # the one-day gap of the late fill follows the price fall, and the short
        # slippage gain row reads positive
        with tempfile.TemporaryDirectory() as tmp:
            records = [(2, 1, 1, 100, 100, 100000, 90000, 5, 0, 1, 1, 7, 0, 1)]
            targets = [(1, 1, 1, 0, 100, 1, 1, 2, 0)]
            trades = [{"date": 2, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 1,
                       "qty": 100, "price": 9.0, "cost": 0.0}]
            prices = [{"date": 1, "stock_id": 1, "price": 10.0},
                      {"date": 2, "stock_id": 1, "price": 9.0}]
            nav = [(1, 100000.0), (2, 100000.0)]
            options = make_run(os.path.join(tmp, "short"), records, targets, trades,
                               prices, nav)
            result = compute_attribution(options)
            self.assertTrue(result.gates["G1"].passed, result.gates["G1"].reason)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            # target 100 short vs nothing held over a 1.0 fall loses 100 on 100000
            self.assertAlmostEqual(-100.0 / 100000.0, result.execution_loss, places=15)
            rows = {(row.part, row.event): row.loss for row in result.exec_rows}
            self.assertAlmostEqual(-100.0 / 100000.0, rows[(12, 2)], places=15)
            self.assertNotIn((7, 5), rows)

    def test_rows_are_split_per_stock(self):
        # Two instruments held on date 1 while the targets differ: the gap of each must
        # stay on its own row, and the rows must be readable through the header stock table
        with tempfile.TemporaryDirectory() as tmp:
            records = [(1, 1, 1, 100, 100, 100000, 100000, 5, 0, 0, 1, 7, 0, 1),
                       (1, 2, 1, 100, 100, 200000, 200000, 5, 0, 0, 1, 7, 0, 2)]
            targets = [(1, 1, 1, 200, 0, 1, 1, 2, 0)]
            trades = [{"date": 1, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
                       "qty": 100, "price": 10.0, "cost": 0.0},
                      {"date": 1, "sys_sn": 1, "node_id": 1, "stock_id": 2, "side": 0,
                       "qty": 100, "price": 20.0, "cost": 0.0}]
            prices = [{"date": 1, "stock_id": 1, "price": 10.0},
                      {"date": 2, "stock_id": 1, "price": 10.5},
                      {"date": 1, "stock_id": 2, "price": 20.0},
                      {"date": 2, "stock_id": 2, "price": 19.0}]
            nav = [(1, 100000.0), (2, 99950.0)]
            options = make_run(os.path.join(tmp, "two_stocks"), records, targets, trades,
                               prices, nav)
            result = compute_attribution(options)
            self.assertTrue(result.gates["G1"].passed, result.gates["G1"].reason)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            # stock 1 is 100 short of its target over a 0.5 rise (+50), stock 2 is 100 over
            # its target over a 1.0 fall (+100): the two gaps must not be netted together
            self.assertAlmostEqual(-150.0 / 100000.0, result.execution_loss, places=15)
            self.assertEqual([(1, "SH600000", -50.0 / 100000.0),
                              (2, "SH600001", -100.0 / 100000.0)],
                             [(row.stock_id, row.market_code, round(row.loss, 15))
                              for row in result.exec_rows])

    def test_slippage_is_measured_against_the_close(self):
        # The fill is 10.05 on date 2 while the close is 10.0 and the planned price was
        # 9.8: the slippage must follow the marking close (40), not the plan (200), and
        # the fee from trade_list is added on top instead of being netted out
        with tempfile.TemporaryDirectory() as tmp:
            records = [(2, 1, 1, 800, 800, 98000, 100500, 5, 0, 0, 1, 7, 0, 1)]
            targets = [(1, 1, 1, 800, 0, 1, 1, 2, 0)]
            trades = [{"date": 2, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
                       "qty": 800, "price": 10.05, "cost": 10.0}]
            prices = [{"date": 1, "stock_id": 1, "price": 10.0},
                      {"date": 2, "stock_id": 1, "price": 10.0}]
            nav = [(1, 100000.0), (2, 99950.0)]
            options = make_run(os.path.join(tmp, "slippage"), records, targets, trades,
                               prices, nav)
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            # Vpre is the post-close nav itself; the costs stay a term of L, not of the divisor
            denom = 100000.0
            self.assertAlmostEqual(-50.0 / denom, result.execution_loss, places=15)
            rows = {(row.part, row.event, row.reason): row.loss for row in result.exec_rows}
            self.assertAlmostEqual(-40.0 / denom, rows[(7, 5, 14)], places=15)
            self.assertAlmostEqual(-10.0 / denom, rows[(7, 5, 15)], places=15)

    def test_delay_cost_follows_the_delayed_request(self):
        # A stop-loss decides to sell on date 2 and the fill only comes on date 3: the cost of
        # still holding the shares over that day belongs to the stop-loss which asked, through
        # the delay record, and not to the unallocated bucket
        with tempfile.TemporaryDirectory() as tmp:
            records = [(1, 1, 1, 800, 800, 100000, 100000, 5, 0, 0, 1, 7, 0, 1),
                       (2, 1, 1, -800, -800, 100000, 100000, 4, 12, 0, 1, 3, 0, 1),
                       (3, 1, 1, -800, -800, 100000, 95000, 5, 0, 0, 1, 7, 0, 1)]
            targets = [(1, 1, 1, 800, 0, 1, 1, 2, 0), (2, 1, 1, 0, 0, 1, 5, 2, 0)]
            trades = [{"date": 1, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
                       "qty": 800, "price": 10.0, "cost": 0.0},
                      {"date": 3, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
                       "qty": -800, "price": 9.5, "cost": 0.0}]
            prices = [{"date": 1, "stock_id": 1, "price": 10.0},
                      {"date": 2, "stock_id": 1, "price": 10.0},
                      {"date": 3, "stock_id": 1, "price": 9.5}]
            nav = [(1, 100000.0), (2, 100000.0), (3, 99600.0)]
            options = make_run(os.path.join(tmp, "delayed"), records, targets, trades,
                               prices, nav)
            result = compute_attribution(options)
            self.assertTrue(result.gates["G1"].passed, result.gates["G1"].reason)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            # 800 shares the target had already given up, over a 0.5 fall: a negative contribution
            self.assertAlmostEqual(-400.0 / 100000.0, result.execution_loss, places=15)
            self.assertEqual([(3, 4, 0, -400.0 / 100000.0)],
                             [(row.part, row.event, row.side, round(row.loss, 15))
                              for row in result.exec_rows])
            self.assertNotIn("unallocated_gap", result.caveats)

    def test_grown_gap_is_split_between_its_causes(self):
        # A sell of 800 is cut to 500 by the T+1 lock and the rest is delayed: the gap which
        # appears is split between the two causes by what each of them withheld. Once the
        # delayed part fills, the gap shrinks back and takes the newest cause with it, so the
        # 300 shares the lock still holds are charged to the cut alone
        with tempfile.TemporaryDirectory() as tmp:
            records = [(1, 1, 1, 800, 800, 100000, 100000, 5, 0, 0, 1, 7, 0, 1),
                       (2, 1, 1, -800, -500, 100000, 100000, 2, 7, 0, 1, 5, 0, 1),
                       (2, 1, 1, -500, -500, 100000, 100000, 4, 12, 0, 1, 3, 0, 1),
                       (3, 1, 1, -500, -500, 90000, 90000, 5, 0, 0, 1, 7, 0, 1)]
            targets = [(1, 1, 1, 800, 0, 1, 1, 2, 0), (2, 1, 1, 0, 0, 1, 5, 2, 0)]
            trades = [{"date": 1, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
                       "qty": 800, "price": 10.0, "cost": 0.0},
                      {"date": 3, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
                       "qty": -500, "price": 9.0, "cost": 0.0}]
            prices = [{"date": 1, "stock_id": 1, "price": 10.0},
                      {"date": 2, "stock_id": 1, "price": 10.0},
                      {"date": 3, "stock_id": 1, "price": 9.0},
                      {"date": 4, "stock_id": 1, "price": 9.5}]
            nav = [(1, 100000.0), (2, 100000.0), (3, 99200.0), (4, 99350.0)]
            options = make_run(os.path.join(tmp, "grown"), records, targets, trades,
                               prices, nav)
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            rows = {(row.part, row.event): row.loss for row in result.exec_rows}
            # 800 shares over a 1.0 fall, then the 300 left over a 0.5 rise
            self.assertAlmostEqual(-300.0 / 100000.0 + 150.0 / 99200.0, rows[(5, 2)], places=15)
            self.assertAlmostEqual(-500.0 / 100000.0, rows[(3, 4)], places=15)
            self.assertNotIn("unallocated_gap", result.caveats)

    def test_unexplained_gap_stays_unallocated(self):
        # A gap no record explains has to stay visible in its own bucket
        with tempfile.TemporaryDirectory() as tmp:
            records = [(1, 1, 1, 1000, 800, 100000, 100000, 5, 0, 0, 1, 7, 0, 1)]
            targets = [(1, 1, 1, 1000, 0, 1, 1, 2, 0)]
            trades = [{"date": 1, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
                       "qty": 800, "price": 10.0, "cost": 0.0}]
            prices = [{"date": 1, "stock_id": 1, "price": 10.0},
                      {"date": 2, "stock_id": 1, "price": 10.5},
                      {"date": 3, "stock_id": 1, "price": 10.2}]
            nav = [(1, 100000.0), (2, 100400.0), (3, 100160.0)]
            options = make_run(os.path.join(tmp, "unexplained"), records, targets, trades,
                               prices, nav)
            result = compute_attribution(options)
            self.assertIn("unallocated_gap", result.caveats)
            self.assertEqual({12}, {row.part for row in result.exec_rows})
            # The 200 missing shares are charged on both days: 100 missed on the rise, 60
            # avoided on the fall, each over the net assets of its own day
            self.assertAlmostEqual(-100.0 / 100000.0 + 60.0 / 100400.0,
                                   result.execution_loss, places=15)

    def test_loss_tiers_split_the_loss_by_knob(self):
        # The lower bound is the rule/market tier only, and the split reads the reason: a lot clip
        # or a suspension stays rule given wherever it is booked (the node layer included), a cut
        # with no reason belongs to the node knobs, a cash refusal to the gate refusals
        with tempfile.TemporaryDirectory() as tmp:
            prices = [{"date": 1, "stock_id": 1, "price": 10.0},
                      {"date": 2, "stock_id": 1, "price": 10.5}]
            nav = [(1, 100000.0), (2, 100000.0)]
            # (name, part, layer, event, reason, in_qty, out_qty, target, bucket)
            cases = [
                ("node", 10, 3, 6, 0, 1000, 0, 1000, "node_adjustable"),
                ("node_lot", 10, 3, 2, 3, 1000, 0, 1000, "rule_given"),
                ("min_trade", 11, 0, 6, 8, 1000, 0, 1000, "rule_given"),
                ("lot_round", 11, 0, 3, 3, 1050, 1000, 1050, "rule_given"),
                ("suspended", 11, 0, 6, 4, 1000, 0, 1000, "rule_given"),
                ("cash_reject", 11, 0, 6, 1, 1000, 0, 1000, "gate_reject"),
            ]
            for name, part, layer, event, reason, qty_in, qty_out, target, bucket in cases:
                records = [(1, 1, 1, qty_in, qty_out, 100000, 100000, event, reason, 0, 1,
                            part, layer, 1)]
                case_targets = [(1, 1, 1, target, 0, 1, 1, 2, 0)]
                path = os.path.join(tmp, name)
                write_run(path, records, case_targets, [], prices, nav)
                result = compute_attribution(
                    AttributionOptions(path, os.path.join(path, "market")))
                self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
                tiers = result.loss_tiers
                self.assertIsNotNone(tiers)
                # The withheld shares miss a 0.5 rise; the rest of the target has no cause and
                # stays in the unallocated bucket
                withheld = qty_in - qty_out
                self.assertAlmostEqual(-target * 0.5 / 100000.0, result.execution_loss,
                                       places=15)
                self.assertAlmostEqual(-withheld * 0.5 / 100000.0, getattr(tiers, bucket),
                                       places=15)
                self.assertAlmostEqual(-(target - withheld) * 0.5 / 100000.0,
                                       tiers.unallocated, places=15)
                others = [key for key in ("rule_given", "node_adjustable", "part_adjustable",
                                          "gate_reject", "unallocated", "account_cost")
                          if key not in (bucket, "unallocated")]
                for key in others:
                    self.assertEqual(0.0, getattr(tiers, key), key)
                self.assertAlmostEqual(1.0, tiers.rule_given_share
                                       + tiers.node_adjustable_share
                                       + tiers.part_adjustable_share
                                       + tiers.gate_reject_share
                                       + tiers.unallocated_share
                                       + tiers.account_cost_share, places=15)

    def test_run_diff_points_the_changed_parameter_at_trades(self):
        # The hash can only tell two runs apart: the structured graph names the changed knob, and a
        # single changed node/part points at that system's changed trades
        def write_row(path, loss, with_graph):
            graph = {
                "nest_mode": "A",
                "nodes": [{
                    "node_id": 1, "parent": 0, "sys_sn": 1, "label": "SYS:main",
                    "kind": "sys", "mode": "A", "init_cash": 8500.0,
                    "sys": {"name": "SYS_Simple", "params": {"max_delay_count": "3"}},
                    "parts": {
                        "mm": {"name": "MM_FixedPercent", "params": {"max_loss": loss}},
                        "st": None,
                        "tm": {"name": "TC_Zero", "params": {}},
                    },
                }],
            }
            params = {"hash": "aaaa" if loss == "0.02" else "bbbb",
                      "params": "mm:max_loss=" + loss}
            if with_graph:
                params["graph"] = graph
            with open(os.path.join(path, "params.json"), "w", encoding="utf-8") as f:
                json.dump(params, f)
            qty = 1000 if loss == "0.02" else 800
            with open(os.path.join(path, "trade_list.csv"), "w", encoding="utf-8") as f:
                f.write("date,sys_sn,node_id,stock_id,side,qty,price,cost\n")
                f.write(f"20240102,1,1,1,0,{qty}.000000,10.000000,0.000000\n")

        with tempfile.TemporaryDirectory() as tmp:
            a = os.path.join(tmp, "a")
            b = os.path.join(tmp, "b")
            os.makedirs(a)
            os.makedirs(b)
            write_row(a, "0.02", True)
            write_row(b, "0.01", True)
            diff = diff_runs(a, b, os.path.join(tmp, "out"))
            self.assertFalse(diff.params_hash_equal)
            self.assertEqual(1, len(diff.param_changes))
            change = diff.param_changes[0]
            self.assertEqual(("mm", "max_loss", "0.02", "0.01"),
                             (change.part, change.key, change.old_value, change.new_value))
            # The single changed knob points at the changed trade of the same system
            self.assertTrue(diff.pointer_available)
            self.assertEqual((1, 1), (len(diff.trade_changes), len(diff.pointer_trades)))
            self.assertEqual(("changed", 1000.0, 800.0),
                             (diff.trade_changes[0].kind, diff.trade_changes[0].old_qty,
                              diff.trade_changes[0].new_qty))
            self.assertEqual(0.0, diff.trade_changes[0].old_cost)
            text = diff.text
            self.assertIn("mm.max_loss: 0.02 -> 0.01", text)
            self.assertIn("唯一变化", text)
            with open(os.path.join(tmp, "out", "run_diff.json"), encoding="utf-8") as f:
                written = json.load(f)
            self.assertEqual("attribution.run_diff/v1", written["schema"])
            self.assertTrue(written["pointer"]["available"])
            self.assertEqual("mm", written["pointer"]["part"])

            # Two changed parts cannot be pinned on one system's trades
            with open(os.path.join(b, "params.json"), encoding="utf-8") as f:
                params = json.load(f)
            params["graph"]["nodes"][0]["parts"]["st"] = {
                "name": "ST_FixedPercent", "params": {"n": "3"}}
            with open(os.path.join(b, "params.json"), "w", encoding="utf-8") as f:
                json.dump(params, f)
            ambiguous = diff_runs(a, b)
            # The mm value plus the added st component (its name and its parameter)
            self.assertEqual(3, len(ambiguous.param_changes))
            self.assertFalse(ambiguous.pointer_available)
            self.assertTrue(ambiguous.pointer_ambiguous)

            # An old snapshot without the graph falls back to its text
            write_row(a, "0.02", False)
            write_row(b, "0.01", False)
            legacy = diff_runs(a, b)
            self.assertFalse(legacy.graph_available)
            self.assertEqual(1, len(legacy.param_changes))
            self.assertFalse(legacy.pointer_available)
            self.assertTrue(legacy.pointer_ambiguous)

    def test_rejected_request_is_charged_to_the_rejecting_part(self):
        # The money manager asks for 1000 shares and the trade is refused before any fill: the
        # withheld quantity is the reject's own, so the gap belongs to that part instead of the
        # unallocated bucket
        with tempfile.TemporaryDirectory() as tmp:
            records = [(1, 1, 1, 1000, 0, 100000, 100000, 6, 8, 0, 1, 11, 0, 1)]
            targets = [(1, 1, 1, 1000, 0, 1, 1, 2, 0)]
            prices = [{"date": 1, "stock_id": 1, "price": 10.0},
                      {"date": 2, "stock_id": 1, "price": 10.5}]
            nav = [(1, 100000.0), (2, 100000.0)]
            path = os.path.join(tmp, "rejected")
            write_run(path, records, targets, [], prices, nav)
            result = compute_attribution(AttributionOptions(path, os.path.join(path, "market")))
            self.assertTrue(result.gates["G1"].passed, result.gates["G1"].reason)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            self.assertNotIn("unallocated_gap", result.caveats)
            self.assertEqual([(11, 6)], [(row.part, row.event) for row in result.exec_rows])
            # 1000 shares missed over a 0.5 rise
            self.assertAlmostEqual(-500.0 / 100000.0, result.execution_loss, places=15)

    def test_account_events_close_nav_and_rescale_the_target(self):
        # A dividend moves the cash and a share gift moves the holding without any trade: the
        # recursion needs both, and the target of a position which grew has to grow with it
        with tempfile.TemporaryDirectory() as tmp:
            records = [(1, 1, 1, 100, 100, 100000, 100000, 5, 0, 0, 1, 7, 0, 1)]
            targets = [(1, 1, 1, 100, 0, 1, 1, 2, 0)]
            trades = [{"date": 1, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
                       "qty": 100, "price": 10.0, "cost": 0.0}]
            prices = [{"date": 1, "stock_id": 1, "price": 10.0},
                      {"date": 2, "stock_id": 1, "price": 10.0},
                      {"date": 3, "stock_id": 1, "price": 9.0},
                      {"date": 4, "stock_id": 1, "price": 9.0}]
            # date 2 pays 1.0 per share; date 3 gives one new share per ten held
            nav = [(1, 100000.0), (2, 100100.0), (3, 100090.0), (4, 100090.0)]
            events = [{"date": 2, "stock_id": 1, "side": 0, "qty_change": 0.0, "cash": 100.0},
                      {"date": 3, "stock_id": 1, "side": 0, "qty_change": 10.0, "cash": 0.0}]
            options = make_run(os.path.join(tmp, "events"), records, targets, trades, prices, nav,
                               events)
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            # The target follows the holding through the gift: no phantom gap on dates 3 and 4
            self.assertEqual([], result.exec_rows)
            self.assertEqual(0.0, result.execution_loss)

            # Without the events the same run cannot close onto nav.csv: the dividend and the
            # gifted shares are missing from the recursion
            write_run(os.path.join(tmp, "no_events"), records, targets, trades, prices, nav)
            options = AttributionOptions(os.path.join(tmp, "no_events"),
                                         os.path.join(tmp, "no_events", "market"))
            result = compute_attribution(options)
            self.assertFalse(result.gates["G2a"].passed)
            self.assertIn("nav recursion error", result.gates["G2a"].reason)

    def test_unallocated_gap_before_the_window_is_flagged(self):
        # The cut of date 1 withholds 200 shares and a later buy fills 100 of them, so the gap
        # moves. A window which starts afterwards has a cause outside it but cannot carry the
        # attribution over: the run must blame the window, not a recording gap
        with tempfile.TemporaryDirectory() as tmp:
            records = [(1, 1, 1, 1000, 800, 100000, 100000, 2, 2, 0, 1, 5, 0, 1),
                       (1, 1, 1, 800, 800, 100000, 100000, 5, 0, 0, 1, 7, 0, 1),
                       (2, 1, 1, 100, 100, 105000, 105000, 5, 0, 0, 1, 7, 0, 2)]
            targets = [(1, 1, 1, 1000, 0, 1, 1, 2, 0)]
            trades = [{"date": 1, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
                       "qty": 800, "price": 10.0, "cost": 0.0},
                      {"date": 2, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
                       "qty": 100, "price": 10.5, "cost": 0.0}]
            prices = [{"date": 1, "stock_id": 1, "price": 10.0},
                      {"date": 2, "stock_id": 1, "price": 10.5},
                      {"date": 3, "stock_id": 1, "price": 10.2},
                      {"date": 4, "stock_id": 1, "price": 10.4}]
            nav = [(1, 100000.0), (2, 100400.0), (3, 100130.0), (4, 100310.0)]
            path = os.path.join(tmp, "late_window")
            write_run(path, records, targets, trades, prices, nav)
            options = AttributionOptions(path, os.path.join(path, "market"), start_date=3)
            result = compute_attribution(options)
            self.assertTrue(result.gates["G1"].passed, result.gates["G1"].reason)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            self.assertEqual(["unallocated_gap", "unallocated_before_window",
                              "gap_attribution=cause_chain", "factor_segment=unavailable"],
                             result.caveats)
            # The 100 shares still missing have no cause inside the window
            self.assertEqual([12], [row.part for row in result.exec_rows])

    def test_multi_system_events_are_reported_as_unscaled(self):
        # One account, two systems: an account event names no system, so the targets cannot be
        # rescaled per system. The run must report it instead of silently leaving the gap open
        with tempfile.TemporaryDirectory() as tmp:
            records = [(1, 1, 1, 1000, 1000, 100000, 100000, 5, 0, 0, 1, 7, 0, 1),
                       (1, 1, 2, 500, 500, 100000, 100000, 5, 0, 0, 1, 7, 0, 2)]
            targets = [(1, 1, 1, 1000, 0, 1, 1, 2, 0),
                       (1, 1, 2, 500, 0, 1, 1, 2, 0)]
            trades = [{"date": 1, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
                       "qty": 1000, "price": 10.0, "cost": 0.0},
                      {"date": 1, "sys_sn": 2, "node_id": 1, "stock_id": 1, "side": 0,
                       "qty": 500, "price": 10.0, "cost": 0.0}]
            prices = [{"date": 1, "stock_id": 1, "price": 10.0},
                      {"date": 2, "stock_id": 1, "price": 10.5}]
            nav = [(1, 100000.0), (2, 100750.0)]
            events = [{"date": 2, "stock_id": 1, "side": 0, "qty_change": 100.0, "cash": 0.0}]
            path = os.path.join(tmp, "nested")
            write_run(path, records, targets, trades, prices, nav, events=events)
            options = AttributionOptions(
                path, os.path.join(path, "market"),
                factor_input_dir=os.path.join("test_data", "attribution", "factor",
                                              "factor_input"))
            result = compute_attribution(options)
            self.assertTrue(result.gates["G1"].passed, result.gates["G1"].reason)
            self.assertIn("multi_sys_unaggregated", result.caveats)
            self.assertIn("multi_sys_events_unscaled", result.caveats)
            # The factor segment defaults to the intent caliber for several systems, but the
            # unsatisfied gates keep the headline closed: the detail is reported, not the verdict
            self.assertFalse(result.closed)
            self.assertFalse(result.gates["G3"].passed)
            intent_options = AttributionOptions(
                path, os.path.join(path, "market"),
                factor_input_dir=os.path.join("test_data", "attribution", "factor",
                                              "factor_input"),
                allow_intent_weight=True)
            intent_result = compute_attribution(intent_options)
            self.assertEqual("intent", intent_result.weight_basis)
            self.assertNotIn("allow_intent_weight", intent_result.gates["G2b"].reason)

    def test_multi_sys_short_adjust_is_skipped_from_income(self):
        # A short adjust is income in a single-system run; with several systems sharing one
        # account the quantity event has no owner, so the income is skipped and the interval
        # stays open instead of booking a value no target book saw
        with tempfile.TemporaryDirectory() as tmp:
            records = [(1, 1, 1, 1000, 1000, 100000, 100000, 5, 0, 0, 1, 7, 0, 1),
                       (1, 1, 2, 500, 500, 100000, 100000, 5, 0, 0, 1, 7, 0, 2)]
            targets = [(1, 1, 1, 1000, 0, 1, 1, 2, 0),
                       (1, 1, 2, 500, 0, 1, 1, 2, 0)]
            trades = [{"date": 1, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
                       "qty": 1000, "price": 10.0, "cost": 0.0},
                      {"date": 1, "sys_sn": 2, "node_id": 1, "stock_id": 1, "side": 0,
                       "qty": 500, "price": 10.0, "cost": 0.0}]
            prices = [{"date": 1, "stock_id": 1, "price": 10.0},
                      {"date": 2, "stock_id": 1, "price": 10.5}]
            nav = [(1, 100000.0), (2, 100645.0)]
            events = [{"date": 2, "stock_id": 1, "side": 1, "qty_change": 10.0, "cash": 0.0,
                       "kind": "short_adjust"}]
            path = os.path.join(tmp, "nested_short_adjust")
            write_run(path, records, targets, trades, prices, nav, events=events)
            options = AttributionOptions(
                path, os.path.join(path, "market"),
                factor_input_dir=os.path.join("test_data", "attribution", "factor",
                                              "factor_input"),
                allow_intent_weight=True)
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            self.assertIn("multi_sys_events_unscaled", result.caveats)
            self.assertFalse(result.gates["G3"].passed)
            self.assertFalse(result.closed)
            self.assertNotIn("account_bridge=legacy_assumed_external", result.caveats)

    def test_suspended_holding_and_gap_use_last_close(self):
        # A missing bar between two closes is a suspension, not a missing valuation.
        with tempfile.TemporaryDirectory() as tmp:
            records = [(1, 1, 1, 200, 100, 100000, 100000, 2, 2, 0, 1, 5, 0, 1),
                       (1, 1, 1, 100, 100, 100000, 100000, 5, 0, 0, 1, 7, 0, 1)]
            targets = [(1, 1, 1, 200, 0, 1, 1, 2, 0)]
            trades = [{"date": 1, "sys_sn": 1, "node_id": 1, "stock_id": 1,
                       "side": 0, "qty": 100, "price": 10.0, "cost": 0.0}]
            prices = [{"date": 1, "stock_id": 1, "price": 10.0},
                      {"date": 3, "stock_id": 1, "price": 10.5}]
            nav = [(1, 100000.0), (2, 100000.0), (3, 100050.0)]
            options = make_run(os.path.join(tmp, "suspended"), records, targets, trades,
                               prices, nav)
            result = compute_attribution(options)
            self.assertTrue(result.gates["G1"].passed)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            self.assertNotIn("price_missing", result.caveats)
            self.assertEqual(1, len(result.exec_rows))
            self.assertEqual((5, 2), (result.exec_rows[0].part, result.exec_rows[0].event))
            # Day 2 contributes zero; the 100-share gap costs 50 on the resumed day.
            self.assertAlmostEqual(-50.0 / 100000.0, result.execution_loss, places=15)
            self.assertAlmostEqual(result.execution_loss, result.exec_rows[0].loss, places=15)

    def test_suspended_stock_is_excluded_from_regression_not_valuation(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "factor")
            shutil.copytree(os.path.join("test_data", "attribution", "factor"), fixture)
            price_file = os.path.join(fixture, "market", "prices.csv")
            with open(price_file, encoding="utf-8") as f:
                rows = f.readlines()
            with open(price_file, "w", encoding="utf-8") as f:
                f.writelines(row for row in rows if not row.startswith("2,1,"))
            with open(os.path.join(fixture, "market", "nav.csv"), "w", encoding="utf-8") as f:
                f.write("date,nav\n1,100000\n2,100000\n3,100200\n")
            options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                         factor_input_dir=os.path.join(fixture, "factor_input"))
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            self.assertTrue(result.gates["G2b"].passed, result.gates["G2b"].reason)
            self.assertTrue(result.gates["G3"].passed, result.gates["G3"].reason)
            self.assertTrue(result.closed)
            self.assertNotIn("price_missing", result.caveats)
            self.assertEqual([], result.exec_rows)

    def test_zero_price_bar_is_not_a_valid_suspension_mark(self):
        with tempfile.TemporaryDirectory() as tmp:
            records = [(1, 1, 1, 200, 100, 100000, 100000, 2, 2, 0, 1, 5, 0, 1),
                       (1, 1, 1, 100, 100, 100000, 100000, 5, 0, 0, 1, 7, 0, 1)]
            targets = [(1, 1, 1, 200, 0, 1, 1, 2, 0)]
            trades = [{"date": 1, "sys_sn": 1, "node_id": 1, "stock_id": 1,
                       "side": 0, "qty": 100, "price": 10.0, "cost": 0.0}]
            prices = [{"date": 1, "stock_id": 1, "price": 10.0},
                      {"date": 2, "stock_id": 1, "price": 0.0},
                      {"date": 3, "stock_id": 1, "price": 10.5}]
            options = make_run(os.path.join(tmp, "zero_bar"), records, targets, trades,
                               prices, [(1, 100000.0), (2, 100000.0), (3, 100050.0)])
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2a"].passed)
            self.assertNotIn("price_missing", result.caveats)
            self.assertAlmostEqual(-50.0 / 100000.0, result.execution_loss, places=15)

    def test_nonfinite_nav_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "basic")
            shutil.copytree(FIXTURE, fixture)
            with open(os.path.join(fixture, "market", "nav.csv"), "w", encoding="utf-8") as f:
                f.write("date,nav\n1,100000\n2,nan\n3,100160\n")
            options = AttributionOptions(fixture, os.path.join(fixture, "market"))
            with self.assertRaisesRegex(RuntimeError, "non-finite nav"):
                compute_attribution(options)

    def test_nonfinite_price_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "basic")
            shutil.copytree(FIXTURE, fixture)
            with open(os.path.join(fixture, "market", "prices.csv"), "w", encoding="utf-8") as f:
                f.write("date,stock_id,price\n1,1,nan\n")
            options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                         price_source="csv")
            with self.assertRaisesRegex(RuntimeError, "non-finite price"):
                compute_attribution(options)

    def test_kdata_price_source_backfills_before_the_run_start(self):
        from hikyuu import Datetime, Query
        from hikyuu.test.test_init import sm

        stock = sm["sh000001"]
        kdata = stock.get_kdata(
            Query(Datetime(20101220), Datetime(20110106), Query.DAY, Query.NO_RECOVER))
        closes = {int(k.datetime.ymd): math.floor(float(k.close) * 10000 + 0.5) / 10000.0
                  for k in kdata}
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = os.path.join(tmp, "run")
            records = [(20110104, 1, 1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0)]
            targets = [(20110101, 1, 1, 1000, 0, 1, 1, 2, 0)]
            nav = [(20110101, 100000.0), (20110104, 100000.0)]
            write_run(run_dir, records, targets, [], [], nav,
                      stock_codes={1: str(stock.market_code).upper()})
            os.remove(os.path.join(run_dir, "market", "prices.csv"))

            # 20110101 is a market holiday: no bar on the first run day, so the last close before
            # the window has to be fetched or the Jan-1 mark has no price. A gap of 1000 shares
            # over Jan-1 -> Jan-4 must then use that Dec-31 close, not the Jan-4 one
            result = compute_attribution(
                AttributionOptions(run_dir, "", price_source="kdata"))
            self.assertTrue(result.gates["G1"].passed, result.gates["G1"].reason)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            self.assertEqual(0.0, result.price_gap_share)
            expected = -1000.0 * (closes[20110104] - closes[20101231]) / 100000.0
            self.assertAlmostEqual(expected, result.execution_loss, places=15)

    def test_kdata_price_source_marks_a_stock_suspended_at_the_run_start(self):
        from hikyuu import Datetime, Query
        from hikyuu.test.test_init import sm

        # SZ000004 is suspended from 20060724 to 20060817 in the test data; a run starting on
        # 20060731 has no bar inside the window, so the mark must come from the pre-gap close
        stock = sm["sz000004"]
        before = stock.get_kdata(
            Query(Datetime(20060701), Datetime(20060724), Query.DAY, Query.NO_RECOVER))
        self.assertGreater(len(before), 0)
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = os.path.join(tmp, "run")
            dates = [20060731, 20060801, 20060802]
            records = [(dates[-1], 1, 1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0)]
            targets = [(dates[0], 1, 1, 1000, 0, 1, 1, 2, 0)]
            nav = [(day, 100000.0) for day in dates]
            write_run(run_dir, records, targets, [], [], nav,
                      stock_codes={1: str(stock.market_code).upper()})
            os.remove(os.path.join(run_dir, "market", "prices.csv"))

            result = compute_attribution(
                AttributionOptions(run_dir, "", price_source="kdata"))
            self.assertTrue(result.gates["G1"].passed, result.gates["G1"].reason)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            self.assertEqual(0.0, result.price_gap_share)
            self.assertAlmostEqual(0.0, result.execution_loss, places=15)

    def test_price_before_first_bar_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            records = [(1, 1, 1, 100, 100, 100000, 100000, 5, 0, 0, 1, 7, 0, 1)]
            targets = [(1, 1, 1, 200, 0, 1, 1, 2, 0)]
            trades = [{"date": 1, "sys_sn": 1, "node_id": 1, "stock_id": 1,
                       "side": 0, "qty": 100, "price": 10.0, "cost": 0.0}]
            prices = [{"date": 2, "stock_id": 1, "price": 10.5}]
            options = make_run(os.path.join(tmp, "unpriced"), records, targets, trades,
                               prices, [(1, 100000.0), (2, 100050.0)])
            result = compute_attribution(options)
            self.assertFalse(result.gates["G2a"].passed)
            self.assertIn("price missing", result.gates["G2a"].reason)
            self.assertIn("price_missing", result.caveats)
            self.assertEqual("price_missing: undecidable", result.gates["G3"].reason)

    def test_typed_account_events_keep_nav_and_do_not_invent_a_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            records = [(1, 1, 1, 100, 100, 100000, 100000, 5, 0, 0, 1, 7, 0, 1)]
            targets = [(1, 1, 1, 100, 0, 1, 1, 2, 0)]
            trades = [{"date": 1, "sys_sn": 1, "node_id": 1, "stock_id": 1,
                       "side": 0, "qty": 100, "price": 10.0, "cost": 0.0}]
            prices = [{"date": date, "stock_id": 1, "price": price}
                      for date, price in [(1, 10.0), (2, 10.0), (3, 10.0), (4, 11.0)]]
            nav = [(1, 100000.0), (2, 100098.0), (3, 99998.0), (4, 100098.0)]
            events = [{"date": 2, "stock_id": 0, "side": -1, "qty_change": 0.0,
                       "cash": -2.0, "kind": "interest"},
                      {"date": 2, "stock_id": 1, "side": 0, "qty_change": 10.0,
                       "cash": 0.0, "kind": "checkin_stock"},
                      {"date": 3, "stock_id": 1, "side": 0, "qty_change": -10.0,
                       "cash": 0.0, "kind": "checkout_stock"}]
            options = make_run(os.path.join(tmp, "typed_events"), records, targets,
                               trades, prices, nav, events)
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            # A transfer is not a gift: the existing target stays at 100 rather than
            # silently rescaling to 110, leaving a visible temporary gap.
            self.assertIn("unallocated_gap", result.caveats)
            self.assertAlmostEqual(-2.0 / 100000.0, result.execution_loss, places=15)
            self.assertFalse(result.closed)

    def test_financing_cost_is_account_row_not_stock_gap(self):
        with tempfile.TemporaryDirectory() as tmp:
            records = [(1, 1, 1, 100, 100, 100000, 100000, 5, 0, 0, 1, 7, 0, 1)]
            targets = [(1, 1, 1, 100, 0, 1, 1, 2, 0)]
            trades = [{"date": 1, "sys_sn": 1, "node_id": 1, "stock_id": 1,
                       "side": 0, "qty": 100, "price": 10.0, "cost": 0.0}]
            prices = [{"date": 1, "stock_id": 1, "price": 10.0},
                      {"date": 2, "stock_id": 1, "price": 10.0}]
            events = [{"date": 2, "stock_id": 0, "side": -1, "qty_change": 0.0,
                       "cash": -10.0, "kind": "interest"}]
            options = make_run(os.path.join(tmp, "finance"), records, targets, trades,
                               prices, [(1, 100000.0), (2, 99990.0)], events)
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            self.assertEqual(1, len(result.exec_rows))
            row = result.exec_rows[0]
            self.assertEqual((0, "ACCOUNT", 7), (row.stock_id, row.market_code, row.event))
            self.assertAlmostEqual(-10.0 / 100000.0, row.loss, places=15)
            self.assertAlmostEqual(row.loss, result.execution_loss, places=15)
            self.assertNotIn("unallocated_gap", result.caveats)
            # The financing row is booked from its event first: it must not inflate the bound
            tiers = result.loss_tiers
            self.assertIsNotNone(tiers)
            self.assertAlmostEqual(row.loss, tiers.account_cost, places=15)
            self.assertEqual(0.0, tiers.rule_given)
            self.assertEqual(0.0, tiers.gate_reject)

    def test_financing_cost_closes_with_factor_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "factor")
            shutil.copytree(os.path.join("test_data", "attribution", "factor"), fixture)
            event_file = os.path.join(fixture, "market", "account_events.csv")
            with open(event_file, "w", encoding="utf-8") as f:
                f.write("date,stock_id,side,qty_change,cash,kind\n"
                        "2,0,-1,0,-10,interest\n")
            nav_file = os.path.join(fixture, "market", "nav.csv")
            with open(nav_file, "w", encoding="utf-8") as f:
                f.write("date,nav\n1,100000\n2,100490\n3,100190\n")
            options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                         factor_input_dir=os.path.join(fixture, "factor_input"))
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            self.assertTrue(result.gates["G2b"].passed, result.gates["G2b"].reason)
            self.assertTrue(result.gates["G3"].passed, result.gates["G3"].reason)
            self.assertTrue(result.closed)
            self.assertEqual([(0, "ACCOUNT", 7)],
                             [(row.stock_id, row.market_code, row.event)
                              for row in result.exec_rows])
            self.assertLess(result.exec_rows[0].loss, 0.0)
            self.assertAlmostEqual(result.execution_loss, result.exec_rows[0].loss, places=15)
            self.assertLess(abs(result.residual), 1e-5)

    def test_all_cash_run_marks_node_rows_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "cash")
            stocks = [1, 2, 3, 4, 5]
            dates = [1, 2, 3]
            prices = [{"date": date, "stock_id": stock, "price": 10.0 + stock + 0.1 * i}
                      for i, date in enumerate(dates) for stock in stocks]
            nav = [(1, 100000.0), (2, 100000.0), (3, 100000.0)]
            # A zero-quantity intent keeps the run readable without creating a position: the
            # engine refuses a ledger with no record at all
            records = [(1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 5, 0, 1)]
            targets = [(1, 1, 1, 0, 0, 0, 1, 2, 0)]
            write_run(path, records, targets, [], prices, nav, run_id="fixture-cash")
            exposures = {1: {1: 1.0, 2: 0.0, 3: 1.0, 4: -1.0, 5: 0.0},
                         2: {1: 0.0, 2: 1.0, 3: 1.0, 4: 0.0, 5: -1.0}}
            write_factor_input(os.path.join(path, "factor_input"), dates, stocks, exposures,
                               {stock: 0.2 for stock in stocks})
            options = AttributionOptions(path, os.path.join(path, "market"),
                                         factor_input_dir=os.path.join(path, "factor_input"))
            result = compute_attribution(options)
            # The root closes against the benchmark even with no holdings...
            self.assertTrue(result.gates["G3"].passed, result.gates["G3"].reason)
            self.assertTrue(result.closed)
            # ...but no node owns the benchmark leg, so the node column cannot add up
            self.assertIn("node_rows_mismatch", result.caveats)
            self.assertEqual({0.0}, {row.contribution for row in result.factor_rows})

    def test_financing_cost_between_nav_dates_is_counted_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            records = [(1, 1, 1, 100, 100, 100000, 100000, 5, 0, 0, 1, 7, 0, 1)]
            targets = [(1, 1, 1, 100, 0, 1, 1, 2, 0)]
            trades = [{"date": 1, "sys_sn": 1, "node_id": 1, "stock_id": 1,
                       "side": 0, "qty": 100, "price": 10.0, "cost": 0.0}]
            prices = [{"date": 1, "stock_id": 1, "price": 10.0},
                      {"date": 3, "stock_id": 1, "price": 10.0}]
            events = [{"date": 2, "stock_id": 0, "side": -1, "qty_change": 0.0,
                       "cash": -10.0, "kind": "interest"}]
            options = make_run(os.path.join(tmp, "between"), records, targets, trades,
                               prices, [(1, 100000.0), (3, 99990.0)], events)
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            self.assertAlmostEqual(-10.0 / 100000.0, result.execution_loss, places=15)
            self.assertEqual([(0, 7)], [(row.stock_id, row.event) for row in result.exec_rows])

    def test_legacy_cash_event_bridges_with_visible_assumption(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "factor")
            shutil.copytree(os.path.join("test_data", "attribution", "factor"), fixture)
            with open(os.path.join(fixture, "market", "account_events.csv"), "w",
                      encoding="utf-8") as f:
                f.write("date,stock_id,side,qty_change,cash\n2,0,-1,0,100\n")
            with open(os.path.join(fixture, "market", "nav.csv"), "w", encoding="utf-8") as f:
                f.write("date,nav\n1,100000\n2,100600\n3,100300\n")
            options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                         factor_input_dir=os.path.join(fixture, "factor_input"))
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2a"].passed)
            self.assertTrue(result.gates["G2b"].passed)
            self.assertTrue(result.gates["G3"].passed, result.gates["G3"].reason)
            self.assertTrue(result.closed)
            self.assertIn("account_bridge=legacy_assumed_external", result.caveats)
            self.assertNotIn("account_bridge=unavailable", result.caveats)
            out_dir = os.path.join(tmp, "canonical")
            compute_attribution(options, out_dir)
            self.assertIn("历史未分类事件按外部流量处理", render_report(out_dir))

    def test_external_events_are_removed_from_actual_return(self):
        cases = [
            ("checkin", 0, -1, 0.0, 100.0, 100600.0, 100300.0),
            ("checkout", 0, -1, 0.0, -100.0, 100400.0, 100100.0),
            ("checkin_stock", 1, 0, 100.0, 0.0, 101550.0, 101220.0),
            ("checkout_stock", 1, 0, -100.0, 0.0, 99450.0, 99180.0),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for idx, (kind, stock_id, side, qty_change, cash, nav2, nav3) in enumerate(cases):
                with self.subTest(kind=kind):
                    fixture = os.path.join(tmp, f"external_{idx}")
                    shutil.copytree(os.path.join("test_data", "attribution", "factor"), fixture)
                    with open(os.path.join(fixture, "market", "account_events.csv"), "w",
                              encoding="utf-8") as f:
                        f.write("date,stock_id,side,qty_change,cash,kind\n"
                                f"2,{stock_id},{side},{qty_change},{cash},{kind}\n")
                    with open(os.path.join(fixture, "market", "nav.csv"), "w",
                              encoding="utf-8") as f:
                        f.write(f"date,nav\n1,100000\n2,{nav2}\n3,{nav3}\n")
                    options = AttributionOptions(
                        fixture, os.path.join(fixture, "market"),
                        factor_input_dir=os.path.join(fixture, "factor_input"))
                    result = compute_attribution(options)
                    self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
                    self.assertTrue(result.gates["G3"].passed, result.gates["G3"].reason)
                    self.assertTrue(result.closed)
                    self.assertNotIn("account_bridge=unavailable", result.caveats)
                    self.assertNotIn("account_bridge=legacy_assumed_external", result.caveats)

    def test_zero_net_transfer_without_price_keeps_factor_bridge(self):
        # A deposit and a withdrawal of the same stock cancel: G2a nets the leg before it prices
        # anything, so the bridge must not demand a close for a flow which is not there
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "factor")
            shutil.copytree(os.path.join("test_data", "attribution", "factor"), fixture)
            with open(os.path.join(fixture, "market", "account_events.csv"), "w",
                      encoding="utf-8") as f:
                f.write("date,stock_id,side,qty_change,cash,kind\n"
                        "2,99,0,10,0,checkin_stock\n"
                        "2,99,0,-10,0,checkout_stock\n")
            options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                         factor_input_dir=os.path.join(fixture, "factor_input"))
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            self.assertTrue(result.gates["G3"].passed, result.gates["G3"].reason)
            self.assertTrue(result.closed)
            self.assertNotIn("account_bridge=unavailable", result.caveats)

    def test_zero_value_legacy_row_does_not_claim_assumption(self):
        # Nothing was removed from `ra`, so the informational assumption must not be reported
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "factor")
            shutil.copytree(os.path.join("test_data", "attribution", "factor"), fixture)
            with open(os.path.join(fixture, "market", "account_events.csv"), "w",
                      encoding="utf-8") as f:
                f.write("date,stock_id,side,qty_change,cash\n2,0,-1,0,0\n")
            options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                         factor_input_dir=os.path.join(fixture, "factor_input"))
            result = compute_attribution(options)
            self.assertTrue(result.gates["G3"].passed, result.gates["G3"].reason)
            self.assertTrue(result.closed)
            self.assertNotIn("account_bridge=legacy_assumed_external", result.caveats)

    def test_gift_cash_part_is_income(self):
        # A cash component does not depend on a close, so it is income whatever the corporate
        # action kind; dropping it would leave an unexplained identity residual
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "factor")
            shutil.copytree(os.path.join("test_data", "attribution", "factor"), fixture)
            with open(os.path.join(fixture, "market", "account_events.csv"), "w",
                      encoding="utf-8") as f:
                f.write("date,stock_id,side,qty_change,cash,kind\n2,1,0,0,100,gift\n")
            with open(os.path.join(fixture, "market", "nav.csv"), "w", encoding="utf-8") as f:
                f.write("date,nav\n1,100000\n2,100600\n3,100300\n")
            options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                         factor_input_dir=os.path.join(fixture, "factor_input"))
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            self.assertTrue(result.gates["G3"].passed, result.gates["G3"].reason)
            self.assertTrue(result.closed)
            self.assertLess(abs(result.residual), 1e-9)

    def test_short_adjust_is_corporate_action_income(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "factor")
            shutil.copytree(os.path.join("test_data", "attribution", "factor"), fixture)
            with open(os.path.join(fixture, "market", "account_events.csv"), "w",
                      encoding="utf-8") as f:
                f.write("date,stock_id,side,qty_change,cash,kind\n2,1,1,10,0,short_adjust\n")
            with open(os.path.join(fixture, "market", "nav.csv"), "w", encoding="utf-8") as f:
                f.write("date,nav\n1,100000\n2,100395\n3,100098\n")
            options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                         factor_input_dir=os.path.join(fixture, "factor_input"))
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            self.assertTrue(result.gates["G3"].passed, result.gates["G3"].reason)
            self.assertTrue(result.closed)
            # The ex-rights change of the short shares is income, not an external flow: the
            # closure must come from the identity itself, not from dropping the value
            self.assertIsNotNone(result.residual)
            self.assertLess(abs(result.residual), 1e-9)
            self.assertNotIn("account_bridge=unavailable", result.caveats)
            self.assertNotIn("account_bridge=legacy_assumed_external", result.caveats)

    def test_mid_interval_transfer_uses_period_end_valuation(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "factor")
            shutil.copytree(os.path.join("test_data", "attribution", "factor"), fixture)
            with open(os.path.join(fixture, "market", "account_events.csv"), "w",
                      encoding="utf-8") as f:
                f.write("date,stock_id,side,qty_change,cash,kind\n"
                        "2,1,0,100,0,checkin_stock\n")
            with open(os.path.join(fixture, "market", "nav.csv"), "w", encoding="utf-8") as f:
                f.write("date,nav\n1,100000\n3,101220\n")
            options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                         factor_input_dir=os.path.join(fixture, "factor_input"))
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            self.assertTrue(result.gates["G3"].passed, result.gates["G3"].reason)
            self.assertTrue(result.closed)

    def test_bridge_price_missing_rejects_factor_closure(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "factor")
            shutil.copytree(os.path.join("test_data", "attribution", "factor"), fixture)
            with open(os.path.join(fixture, "market", "account_events.csv"), "w",
                      encoding="utf-8") as f:
                f.write("date,stock_id,side,qty_change,cash,kind\n"
                        "2,99,0,10,0,checkin_stock\n")
            options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                         factor_input_dir=os.path.join(fixture, "factor_input"))
            result = compute_attribution(options)
            self.assertFalse(result.gates["G2a"].passed)
            self.assertFalse(result.gates["G3"].passed)
            self.assertIn("account_bridge=unavailable", result.caveats)
            self.assertFalse(result.closed)

    def test_large_financing_cost_keeps_carino_bridge_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "factor")
            shutil.copytree(os.path.join("test_data", "attribution", "factor"), fixture)
            with open(os.path.join(fixture, "market", "account_events.csv"), "w",
                      encoding="utf-8") as f:
                f.write("date,stock_id,side,qty_change,cash,kind\n"
                        "2,0,-1,0,-10000,interest\n")
            with open(os.path.join(fixture, "market", "nav.csv"), "w", encoding="utf-8") as f:
                f.write("date,nav\n1,100000\n2,90500\n3,90200\n")
            options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                         factor_input_dir=os.path.join(fixture, "factor_input"))
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2a"].passed)
            self.assertTrue(result.gates["G2b"].passed)
            self.assertTrue(result.gates["G3"].passed, result.gates["G3"].reason)
            self.assertTrue(result.closed)

    def test_same_day_gift_and_transfer_use_pre_event_holding(self):
        records = [(1, 1, 1, 100, 100, 100000, 100000, 5, 0, 0, 1, 7, 0, 1)]
        targets = [(1, 1, 1, 100, 0, 1, 1, 2, 0)]
        trades = [{"date": 1, "sys_sn": 1, "node_id": 1, "stock_id": 1,
                   "side": 0, "qty": 100, "price": 10.0, "cost": 0.0}]
        prices = [{"date": d, "stock_id": 1, "price": p}
                  for d, p in [(1, 10.0), (2, 10.0), (3, 11.0)]]
        cases = [
            ([("gift", 10.0), ("checkin_stock", 10.0)], 120, 10),
            ([("checkin_stock", 10.0), ("gift", 11.0)], 121, 11),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for idx, (changes, holding, gap) in enumerate(cases):
                with self.subTest(order=idx):
                    events = [{"date": 2, "stock_id": 1, "side": 0,
                               "qty_change": qty, "cash": 0.0, "kind": kind}
                              for kind, qty in changes]
                    day_two_nav = 100000.0 + (holding - 100) * 10.0
                    options = make_run(os.path.join(tmp, f"ordered_{idx}"), records,
                                       targets, trades, prices,
                                       [(1, 100000.0), (2, day_two_nav),
                                        (3, day_two_nav + holding)], events)
                    result = compute_attribution(options)
                    self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
                    # Only the transferred shares are a gap; the gift rescales the target.
                    self.assertAlmostEqual(gap / day_two_nav, result.execution_loss, places=15)
                    self.assertEqual([12], [row.part for row in result.exec_rows])

    def test_nonfinite_account_event_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "basic")
            shutil.copytree(FIXTURE, fixture)
            path = os.path.join(fixture, "market", "account_events.csv")
            for field in ("nan", "inf"):
                with self.subTest(value=field):
                    with open(path, "w", encoding="utf-8") as f:
                        f.write("date,stock_id,side,qty_change,cash,kind\n"
                                f"2,0,-1,0,{field},interest\n")
                    options = AttributionOptions(fixture, os.path.join(fixture, "market"))
                    with self.assertRaisesRegex(RuntimeError, "non-finite account event"):
                        compute_attribution(options)

    def test_dividend_cannot_claim_unbridged_factor_closure(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "factor")
            shutil.copytree(os.path.join("test_data", "attribution", "factor"), fixture)
            with open(os.path.join(fixture, "market", "account_events.csv"), "w",
                      encoding="utf-8") as f:
                f.write("date,stock_id,side,qty_change,cash,kind\n"
                        "2,1,0,0,100,bonus\n")
            with open(os.path.join(fixture, "market", "nav.csv"), "w", encoding="utf-8") as f:
                f.write("date,nav\n1,100000\n2,100600\n3,100300\n")
            options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                         factor_input_dir=os.path.join(fixture, "factor_input"))
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2a"].passed)
            self.assertTrue(result.gates["G2b"].passed)
            self.assertTrue(result.gates["G3"].passed, result.gates["G3"].reason)
            self.assertTrue(result.closed)
            self.assertIsNotNone(result.residual)

    def test_zero_net_events_without_price_do_not_fail_nav(self):
        with tempfile.TemporaryDirectory() as tmp:
            records = [(1, 1, 1, 0, 0, 100000, 100000, 0, 0, 0, 1, 5, 0, 1)]
            targets = [(1, 1, 1, 0, 0, 1, 1, 2, 0)]
            events = [{"date": 2, "stock_id": 2, "side": 0, "qty_change": 10,
                       "cash": 0.0, "kind": "checkin_stock"},
                      {"date": 2, "stock_id": 2, "side": 0, "qty_change": -10,
                       "cash": 0.0, "kind": "checkout_stock"}]
            prices = [{"date": 1, "stock_id": 1, "price": 10.0},
                      {"date": 2, "stock_id": 1, "price": 10.0}]
            options = make_run(os.path.join(tmp, "net_zero"), records, targets, [], prices,
                               [(1, 100000.0), (2, 100000.0)], events)
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            self.assertNotIn("price_missing", result.caveats)

    def test_nonfinite_factor_input_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "factor")
            shutil.copytree(os.path.join("test_data", "attribution", "factor"), fixture)
            path = os.path.join(fixture, "factor_input", "benchmark_weights.bin")
            with open(path, "r+b") as f:
                f.seek(8)
                f.write(struct.pack("<d", float("nan")))
            options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                         factor_input_dir=os.path.join(fixture, "factor_input"))
            with self.assertRaisesRegex(RuntimeError, "non-finite benchmark weight"):
                compute_attribution(options)

    def test_nav_missing_field_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "basic")
            shutil.copytree(FIXTURE, fixture)
            with open(os.path.join(fixture, "market", "nav.csv"), "w", encoding="utf-8") as f:
                f.write("date,nav\n1,100000\n2\n3,100160\n")
            options = AttributionOptions(fixture, os.path.join(fixture, "market"))
            with self.assertRaisesRegex(RuntimeError, "bad nav.csv row"):
                compute_attribution(options)

    def test_missing_target_even_without_trade_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            records = [(1, 1, 1, 100, 0, 100000, 100000, 6, 8, 0, 1, 11, 0, 1)]
            prices = [{"date": 1, "stock_id": 1, "price": 10.0},
                      {"date": 2, "stock_id": 1, "price": 11.0}]
            path = os.path.join(tmp, "missing_target")
            write_run(path, records, [(1, 1, 1, 100, 0, 1, 1, 2, 0)], [], prices,
                      [(1, 100000.0), (2, 100000.0)])
            os.remove(os.path.join(path, "target_position.w0.bin"))
            with self.assertRaisesRegex(RuntimeError, "target_unavailable"):
                compute_attribution(AttributionOptions(path, os.path.join(path, "market")))

    def test_window_lookback_is_stock_specific_with_cash_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            records = [(1, 1, 1, 100, 80, 100000, 100000, 2, 2, 0, 1, 5, 0, 1),
                       (1, 1, 1, 80, 80, 100000, 100000, 5, 0, 0, 1, 7, 0, 1)]
            targets = [(1, 1, 1, 100, 0, 1, 1, 2, 0),
                       (1, 2, 1, 50, 0, 1, 1, 2, 0)]
            trades = [{"date": 1, "sys_sn": 1, "node_id": 1, "stock_id": 1,
                       "side": 0, "qty": 80, "price": 10.0, "cost": 0.0}]
            prices = [{"date": day, "stock_id": 1, "price": price}
                      for day, price in [(1, 10.0), (2, 10.0), (3, 11.0)]]
            prices += [{"date": day, "stock_id": 2, "price": 10.0} for day in (1, 2, 3)]
            events = [{"date": 2, "stock_id": 0, "side": -1, "qty_change": 0,
                       "cash": -1.0, "kind": "interest"}]
            base = make_run(os.path.join(tmp, "window_cash"), records, targets, trades,
                            prices, [(1, 100000.0), (2, 99999.0), (3, 100079.0)], events)
            options = AttributionOptions(base.run_dir, base.market_data_dir, start_date=2)
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
            # The zero-loss day-1 gap keeps the unallocated row: with the window starting
            # on date 2, the lookback pulls the cut cause forward and the unallocated
            # share disappears
            self.assertEqual([5], sorted({row.part for row in result.exec_rows}))
            cut_rows = [row for row in result.exec_rows if row.stock_id == 1]
            self.assertEqual([5], [row.part for row in cut_rows])
            self.assertNotIn("unallocated_before_window", result.caveats)

    def test_corporate_action_cannot_claim_unbridged_factor_closure(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "factor")
            shutil.copytree(os.path.join("test_data", "attribution", "factor"), fixture)
            with open(os.path.join(fixture, "market", "account_events.csv"), "w",
                      encoding="utf-8") as f:
                f.write("date,stock_id,side,qty_change,cash,kind\n"
                        "2,1,0,10,0,gift\n")
            with open(os.path.join(fixture, "market", "nav.csv"), "w", encoding="utf-8") as f:
                f.write("date,nav\n1,100000\n2,100605\n3,100302\n")
            options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                         factor_input_dir=os.path.join(fixture, "factor_input"))
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2a"].passed)
            self.assertTrue(result.gates["G3"].passed, result.gates["G3"].reason)
            self.assertTrue(result.closed)

    def test_nonfinite_trade_cost_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "basic")
            shutil.copytree(FIXTURE, fixture)
            path = os.path.join(fixture, "trade_list.csv")
            with open(path, encoding="utf-8") as f:
                rows = f.read()
            with open(path, "w", encoding="utf-8") as f:
                f.write(rows.replace("10.05,10.0", "10.05,nan"))
            # The explicit non-finite cell must fail before any canonical result is emitted.
            with open(path, encoding="utf-8") as f:
                self.assertIn("nan", f.read())
            options = AttributionOptions(fixture, os.path.join(fixture, "market"))
            with self.assertRaisesRegex(RuntimeError, "non-finite trade"):
                compute_attribution(options)

    def test_final_day_fill_and_favorable_price_close_interval(self):
        factor_input = os.path.join("test_data", "attribution", "factor", "factor_input")
        flat_prices = [{"date": day, "stock_id": stock, "price": price}
                       for day in (1, 2)
                       for stock, price in ((1, 10.0), (2, 20.0), (3, 40.0),
                                            (4, 5.0), (5, 8.0))]
        with tempfile.TemporaryDirectory() as tmp:
            for name, fill_price, fee, expected in (("fee", 10.0, 100.0, -0.001),
                                                    ("better_fill", 9.0, 0.0, 0.001)):
                with self.subTest(case=name):
                    records = [(2, 1, 1, 100, 100, 100000, int(fill_price * 10000),
                                5, 0, 0, 1, 7, 0, 1)]
                    targets = [(1, 1, 1, 0, 0, 1, 1, 2, 0),
                               (2, 1, 1, 100, 0, 1, 1, 2, 0)]
                    trades = [{"date": 2, "sys_sn": 1, "node_id": 1,
                               "stock_id": 1, "side": 0, "qty": 100,
                               "price": fill_price, "cost": fee}]
                    path = os.path.join(tmp, name)
                    write_run(path, records, targets, trades, flat_prices,
                              [(1, 100000.0), (2, 100000.0 + expected * 100000.0)])
                    options = AttributionOptions(path, os.path.join(path, "market"),
                                                 factor_input_dir=factor_input)
                    result = compute_attribution(options)
                    self.assertTrue(result.gates["G1"].passed)
                    self.assertTrue(result.gates["G2a"].passed, result.gates["G2a"].reason)
                    self.assertTrue(result.gates["G2b"].passed, result.gates["G2b"].reason)
                    self.assertTrue(result.gates["G3"].passed, result.gates["G3"].reason)
                    self.assertTrue(result.closed)
                    self.assertAlmostEqual(expected, result.execution_loss, places=12)
                    self.assertAlmostEqual(expected, sum(row.loss for row in result.exec_rows),
                                           places=12)

    def test_factor_segment_matches_independent_golden(self):
        # The factor path runs on target weights through Carino linking; the golden comes from
        # an independent numpy computation, so a drift in either implementation shows up
        fixture = os.path.join("test_data", "attribution", "factor")
        options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                     factor_input_dir=os.path.join(fixture, "factor_input"))
        result = compute_attribution(options)
        with open(os.path.join(fixture, "golden", "summary.json"), encoding="utf-8") as f:
            golden = json.load(f)

        self.assertTrue(result.gates["G2b"].passed, result.gates["G2b"].reason)
        self.assertTrue(result.gates["G3"].passed, result.gates["G3"].reason)
        self.assertTrue(result.closed)
        self.assertEqual(golden["run_id"], result.run_id)
        self.assertAlmostEqual(golden["actual_excess"], result.actual_excess, places=12)
        self.assertAlmostEqual(golden["factor_contribution"], result.factor_contribution,
                               places=12)
        self.assertAlmostEqual(golden["specific_return"], result.specific_return, places=12)
        self.assertAlmostEqual(golden["residual"], result.residual, places=12)
        self.assertEqual(3, len(result.factor_rows))
        self.assertEqual({1}, {row.node_id for row in result.factor_rows})
        # The fixture carries market_cap.bin, so the regression is the weighted one
        self.assertEqual(["gap_attribution=cause_chain"], result.caveats)
        for actual, expected in zip(result.factor_rows, golden["factor_rows"]):
            self.assertEqual(expected["factor_name"], actual.factor_name)
            self.assertAlmostEqual(expected["exposure"], actual.exposure, places=12)
            self.assertAlmostEqual(expected["contribution"], actual.contribution, places=12)
        # The batch on the window edge has a target change but no trade: the golden must say so
        self.assertEqual(len(golden["rebalance"]["rows"]), len(result.rebalance_rows))
        for actual, expected in zip(result.rebalance_rows, golden["rebalance"]["rows"]):
            self.assertEqual(expected["trades"], actual.trades)
            self.assertAlmostEqual(expected["target_change"], actual.target_change, places=12)

        diagnostics = result.factor_diagnostics
        expected_diagnostics = golden["factor_diagnostics"]
        self.assertEqual(expected_diagnostics["factor_names"], diagnostics.factor_names)
        self.assertEqual(expected_diagnostics["weighting"], diagnostics.weighting)
        self.assertAlmostEqual(expected_diagnostics["vif_max"], diagnostics.vif_max, places=12)
        self.assertEqual(expected_diagnostics["collinear"], diagnostics.collinear)
        for actual_vif, expected_vif in zip(diagnostics.vif, expected_diagnostics["vif"]):
            self.assertAlmostEqual(expected_vif, actual_vif, places=12)
        for actual_row, expected_row in zip(diagnostics.correlation,
                                            expected_diagnostics["correlation"]):
            for actual_value, expected_value in zip(actual_row, expected_row):
                self.assertAlmostEqual(expected_value, actual_value, places=12)
        for actual_row, expected_row in zip(diagnostics.correlation_raw,
                                            expected_diagnostics["correlation_raw"]):
            for actual_value, expected_value in zip(actual_row, expected_row):
                self.assertAlmostEqual(expected_value, actual_value, places=12)

    def test_factor_rows_split_by_node_and_sum_to_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = os.path.join(tmp, "run")
            dates = [1, 2, 3]
            stocks = [1, 2, 3, 4, 5]
            price = {1: [10.0, 10.5, 10.2], 2: [20.0, 20.4, 20.6],
                     3: [40.0, 40.8, 41.2], 4: [5.0, 5.05, 5.1], 5: [8.0, 8.16, 8.08]}
            nodes = [(1, 0, 1, 0, 100000.0, 0, b"PF:main", 0),
                     (2, 1, 1, 0, 50000.0, 0, b"SYS:mom", 1),
                     (3, 1, 1, 0, 50000.0, 0, b"SYS:value", 2)]
            records = [(1, 1, 1, 600, 600, 100000, 100000, 5, 0, 0, 2, 7, 0, 1),
                       (1, 1, 2, 400, 400, 100000, 100000, 5, 0, 0, 3, 7, 0, 1)]
            targets = [(1, 1, 1, 600, 0, 2, 1, 2, 0),
                       (1, 1, 2, 400, 0, 3, 1, 2, 0)]
            trades = [{"date": 1, "sys_sn": 1, "node_id": 2, "stock_id": 1, "side": 0,
                       "qty": 600, "price": 10.0, "cost": 0.0},
                      {"date": 1, "sys_sn": 2, "node_id": 3, "stock_id": 1, "side": 0,
                       "qty": 400, "price": 10.0, "cost": 0.0}]
            prices = [{"date": day, "stock_id": stock, "price": price[stock][index]}
                      for index, day in enumerate(dates) for stock in stocks]
            nav = [(1, 100000.0), (2, 100500.0), (3, 100200.0)]
            write_run(run_dir, records, targets, trades, prices, nav, nodes=nodes)

            exposures = {1: {1: 1.0, 2: 0.0, 3: 1.0, 4: -1.0, 5: 0.0},
                         2: {1: 0.0, 2: 1.0, 3: 1.0, 4: 0.0, 5: -1.0}}
            factor_dir = os.path.join(run_dir, "factor_input")
            write_factor_input(factor_dir, dates, stocks, exposures,
                               {stock: 0.2 for stock in stocks})
            result = compute_attribution(AttributionOptions(
                run_dir, os.path.join(run_dir, "market"), factor_input_dir=factor_dir))
            self.assertTrue(result.gates["G2b"].passed, result.gates["G2b"].reason)
            self.assertEqual({2, 3}, {row.node_id for row in result.factor_rows})
            self.assertAlmostEqual(result.factor_contribution,
                                   sum(row.contribution for row in result.factor_rows), places=12)
            self.assertEqual({2, 3}, {row.node_id for row in result.specific_rows})
            self.assertAlmostEqual(result.specific_return,
                                   sum(row.contribution for row in result.specific_rows),
                                   places=12)
            for factor_id in (0, 1, 2):
                rows = [row for row in result.factor_rows if row.factor_id == factor_id]
                self.assertEqual(2, len(rows))
                self.assertAlmostEqual(sum(row.contribution for row in rows),
                                       sum(row.static_contribution + row.timing_contribution
                                           for row in rows), places=12)

    def test_factor_segment_falls_back_to_ols(self):
        # Without market_cap.bin the regression must degrade to equal weights and say so
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "factor")
            shutil.copytree(os.path.join("test_data", "attribution", "factor"), fixture)
            os.remove(os.path.join(fixture, "factor_input", "market_cap.bin"))
            options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                         factor_input_dir=os.path.join(fixture, "factor_input"))
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2b"].passed, result.gates["G2b"].reason)
            self.assertIn("factor_regression_ols", result.caveats)
            # Equal weights collapse the gate matrix onto the raw one, and the basis says so
            diagnostics = result.factor_diagnostics
            self.assertEqual("ols", diagnostics.weighting)
            self.assertEqual(diagnostics.correlation_raw, diagnostics.correlation)

    def test_factor_partial_market_cap_marks_mixed_weighting(self):
        # One period without a complete cap column leaves the fit only partly weighted, so the
        # basis must say "mixed" instead of pretending the whole run is OLS
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "factor")
            shutil.copytree(os.path.join("test_data", "attribution", "factor"), fixture)
            cap_path = os.path.join(fixture, "factor_input", "market_cap.bin")
            with open(cap_path, "rb") as f:
                raw = f.read()
            kept = b"".join(raw[i:i + 16] for i in range(0, len(raw), 16)
                            if struct.unpack_from("<I", raw, i)[0] != 2)
            with open(cap_path, "wb") as f:
                f.write(kept)
            options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                         factor_input_dir=os.path.join(fixture, "factor_input"))
            result = compute_attribution(options)

            self.assertIn("factor_regression_ols", result.caveats)
            self.assertEqual("mixed", result.factor_diagnostics.weighting)
            self.assertTrue(result.gates["G2b"].passed, result.gates["G2b"].reason)

    def test_factor_zero_variance_exposure_leaves_diagnostics_uncomputable(self):
        # A factor with no exposure variance is collinear with the intercept: VIF is infinite,
        # so it must be reported as not computable instead of looking like an independent factor
        with tempfile.TemporaryDirectory() as tmp:
            fixture = os.path.join(tmp, "factor")
            shutil.copytree(os.path.join("test_data", "attribution", "factor"), fixture)
            stocks = [1, 2, 3, 4, 5]
            exposures = {
                1: {stock: 0.1 * stock for stock in stocks},
                2: {stock: 0.5 for stock in stocks},
            }
            write_factor_input(os.path.join(fixture, "factor_input"), [1, 2, 3], stocks,
                               exposures, {stock: 0.2 for stock in stocks})
            options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                         factor_input_dir=os.path.join(fixture, "factor_input"))
            result = compute_attribution(options)

            diagnostics = result.factor_diagnostics
            self.assertEqual(["A", "B"], diagnostics.factor_names)
            self.assertEqual([-1.0, -1.0], diagnostics.vif)
            self.assertEqual(-1.0, diagnostics.vif_max)
            self.assertTrue(diagnostics.collinear)
            # The zero-variance column also kills the raw matrix, so both stay empty: that says
            # "not computable", an identity matrix would claim independence
            self.assertEqual("wls", diagnostics.weighting)
            self.assertEqual([], diagnostics.correlation)
            self.assertEqual([], diagnostics.correlation_raw)
            self.assertIn("factor_collinear", result.caveats)
            self.assertIn("factor_rank_deficient", result.caveats)


def _real_mf_context():
    from hikyuu import CLOSE, MA, Datetime, MF_EqualWeight, Query
    from hikyuu.test.test_init import sm

    stocks = [sm["sh000001"], sm["sz000001"]]
    query = Query(Datetime(20110104), Datetime(20111206), Query.DAY, Query.FORWARD)
    indicators = [MA(CLOSE(), n=5), MA(CLOSE(), n=10)]
    return stocks, query, indicators, MF_EqualWeight


def _real_mf_factory():
    stocks, query, indicators, mf_type = _real_mf_context()
    return mf_type(indicators, stocks, query, stocks[0])


def _real_mf_dates():
    """The first dates the real MF scores both stocks with finite, priced data."""
    stocks, query, _, _ = _real_mf_context()
    codes = [str(stock.market_code).upper() for stock in stocks]
    mf = _real_mf_factory()
    mf.get_all_scores()
    price_by_code = {
        code: {int(kdata[i].datetime.ymd) for i in range(len(kdata))}
        for code, stock in zip(codes, stocks)
        for kdata in [stock.get_kdata(query)]
    }
    all_dates = mf.get_datetime_list()
    src = mf.get_all_src_factors()
    date_index = {day: index for index, day in enumerate(all_dates)}

    def usable(day):
        index = date_index[day]
        return all(math.isfinite(float(src[si][fi][index]))
                   for si in range(len(codes)) for fi in range(len(src[si])))

    return [int(day.ymd) for day in all_dates
            if all(int(day.ymd) in price_by_code[code] for code in codes) and usable(day)][:3]


def _cli_mf_factory():
    """CLI test factory: its universe covers the run table plus the registered benchmark codes."""
    return _FakeMultiFactor(["SH000001", "SZ000001", "SH600059", "SH600616"], _real_mf_dates(),
                            {1: {1: 1.0, 2: -1.0, 3: 0.5, 4: 0.5},
                             2: {1: 0.5, 2: 1.0, 3: -0.5, 4: 1.0}})


class _FakeStock:
    def __init__(self, market_code):
        self.market_code = market_code


class _FakeBlock:
    def __init__(self, codes):
        self._stocks = [_FakeStock(code) for code in codes]

    def get_stock_list(self):
        return self._stocks


class _FakeFactor:
    def __init__(self, name):
        self.name = name


class _FakeFactorSet:
    def get_factors(self):
        return [_FakeFactor("A"), _FakeFactor("B")]


class _FakeMultiFactor:
    """The public surface build_factor_input consumes, without a KData calculation."""

    def __init__(self, codes, dates, exposures):
        self._stocks = [_FakeStock(code) for code in codes]
        self._dates = dates
        self._exposures = exposures

    def get_all_scores(self):
        return []

    def get_datetime_list(self):
        return self._dates

    def get_stock_list(self):
        return self._stocks

    def get_ref_factorset(self):
        return _FakeFactorSet()

    def get_all_src_factors(self):
        # stock -> factor -> date, mirroring MultiFactorBase::getAllSrcFactors
        return [[[float(self._exposures[fi + 1].get(stock_id, 0.0))
                  for di in range(len(self._dates))] for fi in range(2)]
                for stock_id in range(1, len(self._stocks) + 1)]


@unittest.skipUnless(_ATTRIBUTION_AVAILABLE,
                     "attribution plugin is not installed or license is invalid")
class AttributionFactorInputTestCase(unittest.TestCase):
    def _make_run(self, path):
        dates = [1, 2, 3]
        stocks = [1, 2, 3, 4, 5]
        price = {1: [10.0, 10.5, 10.2], 2: [20.0, 20.4, 20.6], 3: [40.0, 40.8, 41.2],
                 4: [5.0, 5.05, 5.1], 5: [8.0, 8.16, 8.08]}
        records = [(1, 1, 1, 1000, 1000, 100000, 100000, 5, 0, 0, 1, 7, 0, 1)]
        targets = [(1, 1, 1, 1000, 0, 1, 1, 2, 0)]
        trades = [{"date": 1, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
                   "qty": 1000, "price": 10.0, "cost": 0.0}]
        prices = [{"date": dates[i], "stock_id": stock, "price": price[stock][i]}
                  for i in range(len(dates)) for stock in stocks]
        nav = [(1, 100000.0), (2, 100500.0), (3, 100200.0)]
        write_run(path, records, targets, trades, prices, nav, run_id="builder-run")
        return dates, stocks

    def test_block_benchmark_registers_constituents_and_marks_caveats(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = os.path.join(tmp, "run")
            out_dir = os.path.join(tmp, "factor_input")
            dates, stocks = self._make_run(run_dir)
            codes = ["SH%06d" % (599999 + stock) for stock in stocks] + ["SH600005"]
            exposures = {1: {s: 0.1 * s for s in stocks},
                         2: {s: 0.2 * s for s in stocks}}
            mf = _FakeMultiFactor(codes, dates, exposures)

            build_factor_input(mf, run_dir, out_dir, benchmark_block=_FakeBlock(codes))
            self.assertEqual(codes, [run_stock_codes(run_dir)[sid]
                                     for sid in sorted(run_stock_codes(run_dir))])
            with open(os.path.join(run_dir, "market", "prices.csv"), "a", encoding="utf-8") as f:
                f.write("1,6,8.0\n2,6,8.16\n3,6,8.08\n")

            result = compute_attribution(AttributionOptions(
                run_dir, os.path.join(run_dir, "market"), factor_input_dir=out_dir,
                price_source="csv"))
            self.assertTrue(result.gates["G2b"].passed, result.gates["G2b"].reason)
            self.assertTrue(result.gates["G3"].passed, result.gates["G3"].reason)
            self.assertIn("benchmark_static_current", result.caveats)
            self.assertIn("benchmark_lookahead", result.caveats)
            self.assertIn("benchmark_weighting=equal", result.caveats)
            self.assertTrue(result.factor_rows)

    def test_block_benchmark_uses_kdata_prices_for_registered_constituents(self):
        from hikyuu import Datetime, Query
        from hikyuu.test.test_init import sm

        portfolio = sm["sh000001"]
        factor_stock = sm["sz000004"]
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = os.path.join(tmp, "run")
            kdata = portfolio.get_kdata(
                Query(Datetime(20110104), Datetime(20110112), Query.DAY, Query.FORWARD))
            dates = [int(kdata[i].datetime.ymd) for i in range(3)]
            ticks = [math.floor(float(kdata[i].close) * 10000 + 0.5) for i in range(3)]
            closes = [tick / 10000.0 for tick in ticks]
            records = [(dates[0], 1, 1, 1000, 800, ticks[0], ticks[0], 2, 2, 0, 1, 5, 0, 1),
                       (dates[1], 1, 1, 800, 800, ticks[1], ticks[1], 5, 0, 0, 1, 7, 0, 1)]
            targets = [(dates[0], 1, 1, 1000, 0, 1, 1, 2, 0),
                       (dates[0], 2, 1, 0, 0, 1, 1, 2, 0)]
            trades = [{"date": dates[1], "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
                       "qty": 800, "price": closes[1], "cost": 10.0}]
            nav = [(dates[0], 100000.0), (dates[1], 99990.0),
                   (dates[2], 99990.0 + 800.0 * (closes[2] - closes[1]))]
            write_run(run_dir, records, targets, trades, [], nav,
                      stock_codes={1: "SH000001", 2: "SZ000004"})
            os.remove(os.path.join(run_dir, "market", "prices.csv"))

            codes = ["SH000001", "SZ000004", "SZ000002"]
            exposures = {1: {1: 1.0, 2: -1.0, 3: 0.5},
                         2: {1: 0.5, 2: 1.0, 3: -0.5}}
            out_dir = os.path.join(run_dir, "factor_input")
            build_factor_input(_FakeMultiFactor(codes, dates, exposures), run_dir, out_dir,
                               benchmark_block=_FakeBlock(codes))
            self.assertIn("SZ000002", set(run_stock_codes(run_dir).values()))

            result = compute_attribution(AttributionOptions(
                run_dir, "", factor_input_dir=out_dir, price_source="kdata"))
            for gate in ("G1", "G2a", "G2b", "G3"):
                self.assertTrue(result.gates[gate].passed, result.gates[gate].reason)
            self.assertIn("benchmark_static_current", result.caveats)
            self.assertIn("benchmark_lookahead", result.caveats)
            self.assertIn("benchmark_weighting=equal", result.caveats)

    def test_run_stock_codes_truncates_long_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = os.path.join(tmp, "run")
            self._make_run(run_dir)
            registered = run_stock_codes(run_dir, ["X" * 20])
            self.assertEqual("X" * 16, list(registered.values())[-1])
            self.assertEqual("X" * 16, list(run_stock_codes(run_dir).values())[-1])

    def test_factor_input_cli_accepts_config_and_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = os.path.join(tmp, "run")
            out_dir = os.path.join(tmp, "factor_input")
            dates, _, _ = self._prepare_real_mf_run(run_dir)
            weights_path = os.path.join(tmp, "weights.json")
            with open(weights_path, "w", encoding="utf-8") as f:
                json.dump({"SH000001": 0.25, "SZ000001": 0.25, "SH600059": 0.25, "SH600616": 0.25}, f)
            self.assertEqual(0, factor_input_main([
                "--run-dir", run_dir, "--out", out_dir,
                "--mf-factory", "hikyuu.test.Attribution:_cli_mf_factory",
                "--benchmark-block", "行业板块:黄酒",
                "--benchmark-weights", weights_path,
                "--dates", ",".join(str(day) for day in dates),
                "--config", "test_data/hikyuu_linux.ini",
            ]))
            with open(os.path.join(out_dir, "benchmark_meta.txt"), encoding="utf-8") as f:
                meta = f.read()
            self.assertIn("static_current=1", meta)
            self.assertIn("weighting=provided", meta)
            registered = set(run_stock_codes(run_dir).values())
            self.assertTrue(registered.issuperset({"SH000001", "SZ000001", "SH600059",
                                                   "SH600616"}))

    def _prepare_real_mf_run(self, path):
        stocks, query, _, _ = _real_mf_context()
        codes = [str(stock.market_code).upper() for stock in stocks]
        price_by_code = {
            code: {int(kdata[i].datetime.ymd): kdata[i].close
                   for i in range(len(kdata))}
            for code, stock in zip(codes, stocks)
            for kdata in [stock.get_kdata(query)]
        }
        dates = _real_mf_dates()
        self.assertGreaterEqual(len(dates), 3)
        prices = [{"date": day, "stock_id": stock_id, "price": price_by_code[code][day]}
                  for day in dates for stock_id, code in enumerate(codes, 1)]
        records = [(dates[0], 1, 1, 100, 100, 0, 0, 5, 0, 0, 1, 7, 0, 1)]
        targets = [(dates[0], 1, 1, 100, 0, 1, 1, 2, 0)]
        trades = [{"date": dates[0], "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
                   "qty": 100, "price": price_by_code[codes[0]][dates[0]], "cost": 0.0}]
        nav = [(day, 100000.0 + index * 10.0) for index, day in enumerate(dates)]
        write_run(path, records, targets, trades, prices, nav, run_id="real-mf-run",
                  stock_codes={index: code for index, code in enumerate(codes, 1)})
        return dates, codes, _real_mf_factory()

    def test_build_factor_input_from_real_mf(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = os.path.join(tmp, "run")
            out_dir = os.path.join(tmp, "factor_input")
            dates, codes, mf = self._prepare_real_mf_run(run_dir)
            summary = build_factor_input(mf, run_dir, out_dir,
                                         benchmark_weights={code: 0.5 for code in codes},
                                         dates=dates, factor_names=["F1", "F2"])
            self.assertEqual(dates, summary["dates"])
            self.assertEqual(len(codes), summary["stocks"])
            self.assertEqual(2, summary["factors"])
            self.assertEqual({index: code for index, code in enumerate(codes, 1)},
                             run_stock_codes(run_dir))
            for name in ("factors.csv", "exposures.bin", "benchmark_weights.bin"):
                self.assertTrue(os.path.getsize(os.path.join(out_dir, name)) > 0)

    def test_factor_input_cli_from_real_mf(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = os.path.join(tmp, "run")
            out_dir = os.path.join(tmp, "factor_input")
            dates, codes, _ = self._prepare_real_mf_run(run_dir)
            weights_path = os.path.join(tmp, "weights.json")
            with open(weights_path, "w", encoding="utf-8") as f:
                json.dump({code: 0.5 for code in codes}, f)
            self.assertEqual(0, factor_input_main([
                "--run-dir", run_dir, "--out", out_dir,
                "--mf-factory", "hikyuu.test.Attribution:_real_mf_factory",
                "--dates", ",".join(str(day) for day in dates),
                "--factor-names", "F1,F2",
                "--benchmark-weights", weights_path,
            ]))
            self.assertTrue(os.path.getsize(os.path.join(out_dir, "exposures.bin")) > 0)

    def test_build_factor_input_from_mf(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = os.path.join(tmp, "run")
            out_dir = os.path.join(tmp, "factor_input")
            dates, stocks = self._make_run(run_dir)
            codes = {stock_id: "SH%06d" % (599999 + stock_id) for stock_id in stocks}
            exposures = {
                1: {1: 1.0, 2: 0.0, 3: 1.0, 4: -1.0, 5: 0.0},
                2: {1: 0.0, 2: 1.0, 3: 1.0, 4: 0.0, 5: -1.0},
            }
            mf = _FakeMultiFactor([codes[stock_id] for stock_id in stocks], dates, exposures)

            summary = build_factor_input(
                mf, run_dir, out_dir,
                benchmark_weights={codes[stock_id]: 0.2 for stock_id in stocks},
                market_cap={codes[stock_id]: float(stock_id * stock_id * 100) for stock_id in stocks})
            self.assertEqual([1, 2, 3], summary["dates"])
            self.assertEqual(5, summary["stocks"])
            self.assertEqual(2, summary["factors"])
            self.assertEqual(codes, run_stock_codes(run_dir))

            with open(os.path.join(out_dir, "factors.csv"), encoding="utf-8") as f:
                self.assertEqual(["factor_id,name", "1,A", "2,B"], f.read().splitlines())
            self.assertEqual(3 * 5 * 2 * 24, os.path.getsize(os.path.join(out_dir, "exposures.bin")))
            self.assertEqual(3 * 5 * 16,
                             os.path.getsize(os.path.join(out_dir, "benchmark_weights.bin")))

            with open(os.path.join(out_dir, "exposures.bin"), "rb") as f:
                first = struct.unpack("<IIHHId", f.read(24))
            self.assertEqual((1, 1, 1, 1.0), (first[0], first[1], first[2], first[5]))

            options = AttributionOptions(run_dir, os.path.join(run_dir, "market"),
                                         factor_input_dir=out_dir)
            result = compute_attribution(options)
            self.assertTrue(result.gates["G2b"].passed, result.gates["G2b"].reason)
            self.assertTrue(result.gates["G3"].passed, result.gates["G3"].reason)
            self.assertTrue(result.closed)
            self.assertGreater(len(result.factor_rows), 0)

    def test_build_factor_input_dated_weights_with_int_dates(self):
        # The documented dated form {date: {code: weight}} with integer yyyymmdd keys must be
        # read as a dated cross-section, not mistaken for a constant one
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = os.path.join(tmp, "run")
            out_dir = os.path.join(tmp, "factor_input")
            dates, stocks = self._make_run(run_dir)
            codes = {stock_id: "SH%06d" % (599999 + stock_id) for stock_id in stocks}
            exposures = {1: {stock_id: 1.0 for stock_id in stocks},
                         2: {stock_id: 0.5 for stock_id in stocks},
                         3: {stock_id: 0.0 for stock_id in stocks}}
            mf = _FakeMultiFactor([codes[stock_id] for stock_id in stocks], dates, exposures)
            benchmark = {date: {codes[stock_id]: 1.0 / len(stocks) for stock_id in stocks}
                         for date in dates}
            build_factor_input(mf, run_dir, out_dir, benchmark)
            self.assertEqual(3 * 5 * 16,
                             os.path.getsize(os.path.join(out_dir, "benchmark_weights.bin")))
            with open(os.path.join(out_dir, "benchmark_weights.bin"), "rb") as f:
                first = struct.unpack("<IId", f.read(16))
            self.assertEqual((1, 1, 0.2), (first[0], first[1], round(first[2], 12)))

    def test_build_factor_input_rejects_benchmark_outside_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = os.path.join(tmp, "run")
            dates, stocks = self._make_run(run_dir)
            codes = {stock_id: "SH%06d" % (599999 + stock_id) for stock_id in stocks}
            exposures = {1: {stock_id: 1.0 for stock_id in stocks},
                         2: {stock_id: 0.5 for stock_id in stocks}}
            mf = _FakeMultiFactor([codes[stock_id] for stock_id in stocks] + ["SZ000001"],
                                  dates, exposures)
            with self.assertRaises(ValueError) as ctx:
                build_factor_input(mf, run_dir, os.path.join(tmp, "out"),
                                   benchmark_weights={"SZ000001": 0.1})
            self.assertIn("not a run stock", str(ctx.exception))


@unittest.skipUnless(_ATTRIBUTION_AVAILABLE,
                     "attribution plugin is not installed or license is invalid")
class AttributionReportTestCase(unittest.TestCase):
    def test_render_report_rejects_a_non_path_source(self):
        # A wrong type is reported as such, not as a missing summary file
        with self.assertRaises(TypeError):
            render_report(None)

    def test_render_factor_report_from_canonical_dir(self):
        fixture = os.path.join("test_data", "attribution", "factor")
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out")
            options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                         factor_input_dir=os.path.join(fixture, "factor_input"))
            compute_attribution(options, out)
            text = render_report(out)
            self.assertIn("归因报表", text)
            self.assertIn("超额", text)
            self.assertIn("因子", text)
            self.assertIn("残差", text)
            self.assertIn("G3 ✓", text)
            self.assertNotIn("归因不成立", text)
            self.assertNotIn("nan", text.lower())

    def test_render_failed_report_hides_pnl(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out")
            options = AttributionOptions(FIXTURE, os.path.join(FIXTURE, "market"))
            compute_attribution(options, out)
            text = render_report(out)
            self.assertIn("归因不成立", text)
            self.assertIn("G2b ✗", text)
            self.assertNotIn("超额", text)
            self.assertIn("处理:", text)

    def test_render_report_prefers_failed_gate_over_closed(self):
        summary = {
            "run_id": "closed-with-failed-gate",
            "closed": True,
            "actual_excess": 0.02,
            "factor_contribution": 0.03,
            "specific_return": -0.005,
            "execution_loss": -0.005,
            "residual": 0.0,
            "gates": {"G1": True, "G2a": True, "G2b": True, "G3": False},
            "caveats": [],
        }
        text = render_report(summary)
        self.assertIn("归因不成立", text)
        self.assertIn("G3 ✗", text)
        self.assertNotIn("超额", text)
        self.assertIn("处理:", text)

    def test_render_nested_node_table_and_write_file(self):
        summary = {
            "run_id": "nested-report",
            "closed": True,
            "actual_excess": 0.021682,
            "factor_contribution": 0.046754,
            "specific_return": -0.006214,
            "execution_loss": -0.018858,
            "residual": 0.0,
            "weight_basis": "target",
            "price_gap_share": 0.0,
            "quality": {"actual_excess": "M", "factor_contribution": "M",
                        "specific_return": "M", "execution_loss": "M",
                        "risk_total": "E", "node_rows": "A"},
            "node_parts": [
                {"node_id": 0, "parent_id": 0, "mode": 2, "part": 5, "loss": -0.012},
                {"node_id": 2, "parent_id": 0, "mode": 2, "part": 5, "loss": -0.006858},
            ],
            "exec_rows": [
                {"node_id": 2, "part": 5, "reason": 1, "loss": -0.006858},
            ],
            "factor_rows": [
                {"node_id": 0, "factor_id": 1, "factor_name": "MOM20",
                 "exposure": 0.4, "contribution": 0.046754,
                 "static_contribution": 0.03, "timing_contribution": 0.016754},
            ],
            "gates": {"G1": True, "G2a": True, "G2b": True, "G3": True},
            "caveats": [],
        }
        text = render_report(summary)
        self.assertIn("【节点 × 执行】", text)
        self.assertIn("node 2", text)
        self.assertIn("该节点在目标流水中没有因子暴露", text)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "report.txt")
            write_report(summary, path)
            with open(path, encoding="utf-8") as f:
                self.assertEqual(text, f.read())

    def test_personal_report_blocks_and_write(self):
        summary = {
            "run_id": "personal-page",
            "closed": True,
            "actual_excess": 0.0806,
            "factor_contribution": 0.061,
            "specific_return": 0.023,
            "execution_loss": -0.0034,
            "residual": 0.0,
            "quality": {"actual_excess": "M", "factor_contribution": "M",
                        "specific_return": "M", "execution_loss": "M"},
            "gates": {"G1": True, "G2a": True, "G2b": True, "G3": True},
            "factor_rows": [
                {"node_id": 1, "factor_name": "EP", "contribution": 0.061},
            ],
            "loss_tiers": {"rule_given": -0.0003, "node_adjustable": -0.0014,
                           "part_adjustable": -0.0002, "gate_reject": -0.0011,
                           "unallocated": 0.0, "account_cost": -0.0004},
            "rebalance": {"trading_days": 3, "rows": [
                {"date": 1, "trigger": 0, "trades": 1, "cost_pp": 0.0004,
                 "gap_loss": 0.0030, "l5_effect": -0.0040},
            ]},
            "exec_rows": [
                {"node_id": 1, "sys_sn": 1, "part": 5, "reason": 1, "event": 2,
                 "side": 0, "market_code": "SH600000", "loss": -0.0014},
            ],
            "caveats": [],
        }
        text = render_personal_report(summary)
        self.assertIn("归因报告 · 个人版", text)
        self.assertIn("【想自己复核】", text)
        self.assertIn("trade_list 应逐笔一致", text)
        self.assertIn("用 drill 按日期与标的下钻", text)
        self.assertIn("多赚 8.06 个百分点", text)
        self.assertIn("来自你偏好的风格", text)
        self.assertIn("钱不够 / 风控上限，少买了 -0.14pp", text)
        self.assertIn("两栏不能相加", text)
        self.assertIn("最大项是 -0.14pp（node_adjustable，负 = 少赚）", text)
        self.assertNotIn("【节点 × 执行】", text)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "report_personal.txt")
            write_personal_report(summary, path)
            with open(path, encoding="utf-8") as f:
                self.assertEqual(text, f.read())

    def test_personal_report_reuses_the_canonical_numbers(self):
        fixture = os.path.join("test_data", "attribution", "factor")
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out")
            options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                         factor_input_dir=os.path.join(fixture, "factor_input"))
            compute_attribution(options, out)
            personal = render_personal_report(out)
            self.assertIn("归因报告 · 个人版", personal)
            self.assertIn("少赚 2.02 个百分点", personal)
            self.assertIn("其中 -2.01pp 来自你偏好的风格，-0.01pp 来自选股", personal)
            self.assertNotIn("【节点 × 执行】", personal)
            self.assertNotIn("【风险", personal)


@unittest.skipUnless(_ATTRIBUTION_AVAILABLE,
                     "attribution plugin is not installed or license is invalid")
class AttributionDrillTestCase(unittest.TestCase):
    """O4: drill query and E6: path-type basic coverage."""

    def setUp(self):
        options = AttributionOptions(FIXTURE, os.path.join(FIXTURE, "market"))
        self.result = compute_attribution(options)

    def test_drill_exec_by_part(self):
        """drill filters exec_rows by part: one MM cut row, two slippage rows"""
        r = drill(self.result, DrillFilter(segment="exec", part=5, reason=0xFFFF))
        self.assertEqual(r.rows, 1)
        self.assertAlmostEqual(r.sum_pp, -100.0 / 99950.0, places=12)
        r7 = drill(self.result, DrillFilter(segment="exec", part=7, reason=0xFFFF))
        self.assertEqual(r7.rows, 2)
        self.assertAlmostEqual(r7.sum_pp, -50.0 / 100000.0, places=12)

    def test_drill_exec_by_reason(self):
        """reason splits the cost rows: slippage and fee are one row each"""
        r14 = drill(self.result, DrillFilter(segment="exec", part=0xFFFF, reason=14))
        self.assertEqual(r14.rows, 1)
        self.assertAlmostEqual(r14.sum_pp, -40.0 / 100000.0, places=12)
        r15 = drill(self.result, DrillFilter(segment="exec", part=0xFFFF, reason=15))
        self.assertEqual(r15.rows, 1)
        self.assertAlmostEqual(r15.sum_pp, -10.0 / 100000.0, places=12)

    def test_drill_factor_segment(self):
        """drill on factor segment returns rows if factor_input available"""
        f = DrillFilter(segment="factor", factor_name="")
        r = drill(self.result, f)
        # basic fixture has no factor_input, so factor_rows is empty
        self.assertEqual(r.rows, 0)

    def test_drill_path_segment_empty(self):
        """drill on path segment with no path exits returns empty"""
        f = DrillFilter(segment="path")
        r = drill(self.result, f)
        self.assertEqual(r.rows, 0)
        self.assertEqual(r.q, "S")
        self.assertEqual(r.sum_pp, 0.0)

    def test_path_rows_empty_for_basic_fixture(self):
        """E6: basic fixture has no DL_T_PATH_EXIT targets, path_rows stays empty"""
        self.assertEqual(len(self.result.path_rows), 0)
        self.assertEqual(self.result.path_exit_total, 0)

    def test_options_path_defaults(self):
        """E6: AttributionOptions has path_hold_days and path_top_n"""
        opts = AttributionOptions(FIXTURE)
        self.assertEqual(opts.path_hold_days, 10)
        self.assertEqual(opts.path_top_n, 50)

    def test_drill_forwards_to_engine(self):
        """drill filters in C++; rows is the full count and detail is the capped sample"""
        r = drill(self.result, DrillFilter(segment="exec", max_rows=1))
        self.assertEqual(r.rows, len(self.result.exec_rows))
        self.assertEqual(len(r.detail), 1)
        self.assertEqual(r.q, "M")

        with self.assertRaises(ValueError):
            drill(AttributionResult(run_id="manual"), DrillFilter(segment="exec"))

    def test_result_pickle_and_deepcopy(self):
        """pickle round-trips the result rows; drill keeps working on the restored copy"""
        restored = pickle.loads(pickle.dumps(self.result))
        self.assertEqual(restored.summary_json, self.result.summary_json)
        self.assertEqual(restored.run_dir, self.result.run_dir)
        self.assertEqual(len(restored.exec_rows), len(self.result.exec_rows))
        if self.result.exec_rows:
            first = self.result.exec_rows[0]
            back = restored.exec_rows[0]
            self.assertEqual((back.stock_id, back.market_code, back.sys_sn, back.loss),
                             (first.stock_id, first.market_code, first.sys_sn, first.loss))
        self.assertEqual(drill(restored, DrillFilter(segment="exec")).rows,
                         len(self.result.exec_rows))

        cloned = copy.deepcopy(self.result)
        self.assertEqual(len(cloned.exec_rows), len(self.result.exec_rows))
        self.assertEqual(drill(cloned, DrillFilter(segment="exec")).rows,
                         len(self.result.exec_rows))


@unittest.skipUnless(_ATTRIBUTION_AVAILABLE,
                     "attribution plugin is not installed or license is invalid")
class AttributionPathExitTestCase(unittest.TestCase):
    """E6 positive path: a stop-loss exit and its shadow holding to T+n."""

    def _make_run(self, path):
        """Buy 1000 on date 2, a partial stop-loss sells 500 on date 3, prices rise after."""
        dates = list(range(1, 14))
        records = [
            # buy fill on date 2 (+1000)
            (2, 1, 1, 1000, 1000, 100000, 100000, 5, 0, 0, 1, 7, 0, 1),
            # stop-loss fill on date 3 (-500, the locked remainder stays)
            (3, 1, 1, -500, -500, 100000, 100000, 5, 0, 0, 1, 7, 0, 1),
        ]
        targets = [
            (1, 1, 1, 1000, 0, 1, 4, 2, 0),    # signal target
            (3, 1, 1, 500, 0, 1, 7, 2, 0x10),  # path exit (ST in the flags upper nibble)
        ]
        trades = [
            {"date": 2, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
             "qty": 1000, "price": 10.0, "cost": 0.0},
            {"date": 3, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
             "qty": -500, "price": 10.0, "cost": 0.0},
        ]
        prices = [{"date": d, "stock_id": 1,
                   "price": 10.0 if d <= 3 else 10.0 + (d - 3) * 0.1} for d in dates]
        nav = [(d, 100000.0) for d in dates]
        return write_run(path, records, targets, trades, prices, nav, run_id="fixture-path")

    def test_path_exit_opportunity_sign_part_and_horizon(self):
        """opportunity reads negative when the price rose after the exit; part comes from flags"""
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = self._make_run(tmp)
            options = AttributionOptions(run_dir, os.path.join(run_dir, "market"))
            result = compute_attribution(options)

        self.assertEqual(result.path_exit_total, 1)
        self.assertEqual(len(result.path_rows), 1)
        row = result.path_rows[0]
        # T+10 from the date-3 exit lands on date 13, priced 11.0
        self.assertEqual(row.horizon_date, 13)
        self.assertAlmostEqual(row.horizon_price, 11.0, places=9)
        self.assertEqual(row.exit_qty, 500)
        self.assertEqual(row.part, 3)  # PART_STOPLOSS decoded from the flags
        # the price rose after the exit: exiting early was bad, opportunity is negative
        self.assertAlmostEqual(row.opportunity, 500 * (10.0 - 11.0), places=9)
        self.assertAlmostEqual(row.notional, 5000.0, places=9)
        self.assertIn("path_hold_days=10", result.caveats)

    def test_path_exit_target_keeps_out_of_gap_chain(self):
        """the post-exit holdings gap must survive: path targets are evidence, not intents"""
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = self._make_run(tmp)
            options = AttributionOptions(run_dir, os.path.join(run_dir, "market"))
            result = compute_attribution(options)

        # target stays 1000 while actual drops to 500: the 500-share gap marks to market
        # against the rising price, so a real gap loss remains after the path exit
        self.assertLess(result.execution_loss, 0.0)

    def test_drill_path_segment_positive(self):
        """drill aggregates the positive path rows with q=S"""
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = self._make_run(tmp)
            options = AttributionOptions(run_dir, os.path.join(run_dir, "market"))
            result = compute_attribution(options)

        r = drill(result, DrillFilter(segment="path"))
        self.assertEqual(r.rows, 1)
        self.assertEqual(r.q, "S")
        self.assertAlmostEqual(r.sum_pp, -500.0, places=9)
        self.assertAlmostEqual(r.share_of_item, 1.0, places=9)

        # part filter must not be ignored: the single row is a stop-loss
        r_st = drill(result, DrillFilter(segment="path", part=3))
        self.assertEqual(r_st.rows, 1)
        r_tp = drill(result, DrillFilter(segment="path", part=4))
        self.assertEqual(r_tp.rows, 0)

    def test_same_day_two_path_exits_match_by_holdings(self):
        """two exits on one day are told apart by their distinct post-fill holdings"""
        dates = list(range(1, 14))
        records = [
            (2, 1, 1, 1000, 1000, 100000, 100000, 5, 0, 0, 1, 7, 0, 1),
            (3, 1, 1, -300, -300, 100000, 100000, 5, 0, 0, 1, 7, 0, 1),
            (3, 1, 1, -200, -200, 100000, 100000, 5, 0, 0, 1, 7, 0, 1),
        ]
        targets = [
            (1, 1, 1, 1000, 0, 1, 4, 2, 0),
            # file order equals the writer sort (ST 0x10 before PG 0x30), while the fills
            # run the other way round: only post-fill holdings tell the exits apart
            (3, 1, 1, 500, 0, 1, 7, 2, 0x10),  # ST exits second, leaves 500
            (3, 1, 1, 700, 0, 1, 7, 2, 0x30),  # PG exits first, leaves 700
        ]
        trades = [
            {"date": 2, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
             "qty": 1000, "price": 10.0, "cost": 0.0},
            {"date": 3, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
             "qty": -300, "price": 10.0, "cost": 0.0},
            {"date": 3, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
             "qty": -200, "price": 10.0, "cost": 0.0},
        ]
        prices = [{"date": d, "stock_id": 1,
                   "price": 10.0 if d <= 3 else 10.0 + (d - 3) * 0.1} for d in dates]
        nav = [(d, 100000.0) for d in dates]
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = write_run(tmp, records, targets, trades, prices, nav,
                                run_id="fixture-path2")
            options = AttributionOptions(run_dir, os.path.join(run_dir, "market"))
            result = compute_attribution(options)

        self.assertEqual(result.path_exit_total, 2)
        self.assertEqual(len(result.path_rows), 2)
        by_qty = {row.exit_qty: row for row in result.path_rows}
        self.assertAlmostEqual(by_qty[300].opportunity, -300.0, places=9)
        self.assertAlmostEqual(by_qty[200].opportunity, -200.0, places=9)
        self.assertEqual(by_qty[300].part, 6)  # the fill that leaves 700 is the profit goal
        self.assertEqual(by_qty[200].part, 3)  # the fill that leaves 500 is the stop-loss

    def test_path_rows_respect_window(self):
        """the path segment follows start_date/end_date like the execution segment"""
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = self._make_run(tmp)
            options = AttributionOptions(run_dir, os.path.join(run_dir, "market"), start_date=4)
            result = compute_attribution(options)

        self.assertEqual(result.path_exit_total, 0)
        self.assertEqual(len(result.path_rows), 0)

    def test_path_hold_days_clamped(self):
        """hold_days below one is clamped to one trading day instead of wrapping"""
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = self._make_run(tmp)
            options = AttributionOptions(run_dir, os.path.join(run_dir, "market"),
                                         path_hold_days=0)
            result = compute_attribution(options)

        self.assertEqual(len(result.path_rows), 1)
        self.assertEqual(result.path_rows[0].horizon_date, 4)
        self.assertAlmostEqual(result.path_rows[0].opportunity, 500 * (10.0 - 10.1), places=9)
        self.assertIn("path_hold_days=1", result.caveats)

    def test_canonical_carries_path_segment(self):
        """the canonical output carries the shadow rows and their quality"""
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = self._make_run(tmp)
            options = AttributionOptions(run_dir, os.path.join(run_dir, "market"))
            out_dir = os.path.join(run_dir, "out")
            compute_attribution(options, out_dir)
            with open(os.path.join(out_dir, "summary.json"), encoding="utf-8") as f:
                summary = json.load(f)
            with open(os.path.join(out_dir, "path_rows.csv"), encoding="utf-8") as f:
                csv_lines = f.read().strip().splitlines()
            with open(os.path.join(out_dir, "caveats.json"), encoding="utf-8") as f:
                caveats = json.load(f)

        self.assertEqual(summary["path_exit_total"], 1)
        self.assertEqual(summary["path_fill_unavailable"], 0)
        self.assertEqual(summary["path_horizon_unavailable"], 0)
        self.assertEqual(summary["quality"]["path_rows"], "S")
        self.assertEqual(len(summary["path_rows"]), 1)
        self.assertEqual(summary["path_rows"][0]["part"], 3)
        self.assertAlmostEqual(summary["path_rows"][0]["opportunity"], -500.0, places=9)
        self.assertEqual(len(csv_lines), 2)
        self.assertTrue(csv_lines[1].endswith(",S"))
        self.assertIn("path_hold_days=10", caveats)

    def test_path_only_targets_refused(self):
        """a run whose targets are all evidence has no intent book and is refused"""
        dates = list(range(1, 14))
        records = [
            (2, 1, 1, 1000, 1000, 100000, 100000, 5, 0, 0, 1, 7, 0, 1),
            (3, 1, 1, -500, -500, 100000, 100000, 5, 0, 0, 1, 7, 0, 1),
        ]
        targets = [(3, 1, 1, 500, 0, 1, 7, 2, 0x10)]
        trades = [
            {"date": 2, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
             "qty": 1000, "price": 10.0, "cost": 0.0},
            {"date": 3, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
             "qty": -500, "price": 10.0, "cost": 0.0},
        ]
        prices = [{"date": d, "stock_id": 1, "price": 10.0} for d in dates]
        nav = [(d, 100000.0) for d in dates]
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = write_run(tmp, records, targets, trades, prices, nav,
                                run_id="fixture-pathonly")
            options = AttributionOptions(run_dir, os.path.join(run_dir, "market"))
            with self.assertRaises(RuntimeError) as ctx:
                compute_attribution(options)

        self.assertIn("target_unavailable", str(ctx.exception))


@unittest.skipUnless(_ATTRIBUTION_AVAILABLE,
                     "attribution plugin is not installed or license is invalid")
class AttributionRebalanceTestCase(unittest.TestCase):
    """P1: rebalance batches keyed (date, node, trigger) with measured costs and the L5 effect."""

    def setUp(self):
        options = AttributionOptions(FIXTURE, os.path.join(FIXTURE, "market"))
        self.result = compute_attribution(options)

    def test_batches_from_fixture(self):
        """date=1 is a threshold target change without fills; date=2 is a passive fill"""
        rows = self.result.rebalance_rows
        self.assertEqual(len(rows), 2)
        first, second = rows
        self.assertEqual((first.date, first.node_id, first.trigger, first.trades), (1, 1, 1, 0))
        self.assertEqual(first.source, 2)
        self.assertAlmostEqual(first.unfinished, 1.0)
        self.assertIsNone(first.l5_effect)
        self.assertIsNone(first.net_effect)
        self.assertEqual((second.date, second.trigger, second.trades), (2, 3, 1))
        self.assertEqual(second.source, 255)
        self.assertAlmostEqual(second.cost_bp, second.cost / second.turnover * 1e4)
        self.assertEqual(self.result.trading_days, 3)

    def test_pack_hides_rebalance_when_gates_fail(self):
        """an unusable run carries no rebalance numbers either"""
        pack = build_evidence_pack(AttributionOptions(FIXTURE, os.path.join(FIXTURE, "market")))
        self.assertIsNone(pack["rebalance"])

    def test_pack_rebalance_numbers_on_pass(self):
        """a passing pack carries the batch aggregates with unique refs and the right q"""
        fixture = os.path.join("test_data", "attribution", "factor")
        options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                     factor_input_dir=os.path.join(fixture, "factor_input"))
        result = compute_attribution(options)
        pack = build_evidence_pack(options)
        rebalance = pack["rebalance"]
        self.assertEqual(rebalance["batches"], len(result.rebalance_rows))
        self.assertEqual(rebalance["cost_pp"]["q"], "M")
        self.assertEqual(rebalance["gap_loss_pp"]["q"], "M")
        self.assertEqual(rebalance["l5_pp"]["q"], "E")
        self.assertEqual(rebalance["net_pp"]["q"], "E")
        refs = [rebalance["cost_pp"]["ref"], rebalance["gap_loss_pp"]["ref"],
                rebalance["l5_pp"]["ref"], rebalance["net_pp"]["ref"]]
        self.assertEqual(len(refs), len(set(refs)))
        # the four numbers close: net = l5 - cost - gap
        self.assertAlmostEqual(rebalance["net_pp"]["pp"],
                               rebalance["l5_pp"]["pp"] - rebalance["cost_pp"]["pp"]
                               - rebalance["gap_loss_pp"]["pp"], places=12)

    def test_report_signed_consumption_and_excluded_batches(self):
        """consumption keeps the gap sign; batches without a timing period stay out of the net"""
        summary = {
            "run_id": "rebalance-report",
            "closed": True,
            "actual_excess": 0.02,
            "factor_contribution": 0.03,
            "specific_return": -0.005,
            "execution_loss": -0.005,
            "residual": 0.0,
            "gates": {"G1": True, "G2a": True, "G2b": True, "G3": True},
            "caveats": [],
            "rebalance": {
                "trading_days": 4,
                "rows": [
                    {"date": 1, "trigger": 0, "trades": 2, "cost_pp": 0.01,
                     "gap_loss": -0.005, "l5_effect": 0.02, "net_effect": 0.015},
                    {"date": 4, "trigger": 0, "trades": 1, "cost_pp": 0.003,
                     "gap_loss": 0.001, "l5_effect": None, "net_effect": None},
                ],
            },
        }
        text = render_report(summary)
        self.assertIn("消耗 +0.50pp = 缺口 -0.50pp", text)
        self.assertIn("滑点费用 +1.00pp", text)
        self.assertIn("净效果 = +2.00pp − +0.50pp = +1.50pp", text)
        self.assertIn("1 个批次位于窗口末日", text)

        summary["rebalance"]["rows"][0]["gap_loss"] = -0.011
        text = render_report(summary)
        self.assertIn("消耗 -0.10pp", text)

    def test_report_rebalance_block(self):
        """the factor report renders the rebalance block; the failed one hides it"""
        fixture = os.path.join("test_data", "attribution", "factor")
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out")
            options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                         factor_input_dir=os.path.join(fixture, "factor_input"))
            compute_attribution(options, out)
            text = render_report(out)
            self.assertIn("【再平衡】", text)
            self.assertIn("触发 1 次", text)
            self.assertIn("按 trigger_reason", text)
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out")
            options = AttributionOptions(FIXTURE, os.path.join(FIXTURE, "market"))
            compute_attribution(options, out)
            self.assertNotIn("【再平衡】", render_report(out))

    def test_window_bounds_exclude_early_rows(self):
        """start_date=2: the date-1 target lands on the walk date, no row before the window"""
        options = AttributionOptions(FIXTURE, os.path.join(FIXTURE, "market"), start_date=2)
        result = compute_attribution(options)
        self.assertEqual(result.trading_days, 2)
        self.assertEqual(len(result.rebalance_rows), 1)
        row = result.rebalance_rows[0]
        self.assertEqual(row.date, 2)
        self.assertEqual(row.trigger, 1)
        # right-open window: the first date's fills carry no period cost and stay out
        self.assertEqual(row.trades, 0)
        self.assertEqual(row.turnover, 0.0)
        self.assertEqual(row.cost, 0.0)
        self.assertEqual(row.cost_pp, 0.0)
        self.assertGreater(row.unfinished, 0.0)
        self.assertLess(row.unfinished, 1.0)
        self.assertGreater(row.gap_loss, 0.0)

    def test_gap_loss_positive_when_price_rises(self):
        """an unfilled buy in a rising market is a positive loss (the documented sign)"""
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = os.path.join(tmp, "run")
            shutil.copytree(FIXTURE, run_dir)
            prices_path = os.path.join(run_dir, "market", "prices.csv")
            lines = open(prices_path, encoding="utf-8").read().splitlines(keepends=True)
            lines[2] = "2,1,11.0\n"
            open(prices_path, "w", encoding="utf-8").writelines(lines)
            options = AttributionOptions(run_dir, os.path.join(run_dir, "market"))
            result = compute_attribution(options)
            first = result.rebalance_rows[0]
            self.assertEqual(first.date, 1)
            self.assertAlmostEqual(first.gap_loss, 0.01, places=12)

    def test_zero_net_target_change_keeps_leftover_gap_out(self):
        """a same-day offsetting target pair does not pull the leftover gap into the batch"""
        dates = list(range(1, 5))
        records = [(1, 1, 1, 0, 0, 0, 0, 6, 0, 0, 1, 0, 0, 1)]
        targets = [
            (1, 1, 1, 1000, 0, 1, 1, 2, 0),
            # the stock-1 pair nets to zero; stock 2 keeps the date-2 batch alive
            (2, 1, 1, 1500, 0, 1, 1, 2, 0),
            (2, 1, 1, 1000, 0, 1, 1, 2, 0),
            (2, 2, 1, 500, 0, 1, 1, 2, 0),
        ]
        prices = []
        for date in dates:
            prices.append({"date": date, "stock_id": 1, "price": 9.0 + date})
            prices.append({"date": date, "stock_id": 2, "price": 20.0})
        nav = [(date, 100000.0) for date in dates]
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = write_run(tmp, records, targets, [], prices, nav,
                                run_id="fixture-net-zero")
            options = AttributionOptions(run_dir, os.path.join(run_dir, "market"))
            result = compute_attribution(options)

        self.assertEqual(len(result.rebalance_rows), 2)
        first, second = result.rebalance_rows
        self.assertEqual(first.date, 1)
        self.assertAlmostEqual(first.gap_loss, 0.01, places=12)  # 1000 * (11 - 10) / 1e5
        self.assertAlmostEqual(first.unfinished, 1.0, places=12)
        self.assertEqual(second.date, 2)
        # stock 1 nets to zero: its leftover gap stays exec-segment only
        self.assertAlmostEqual(second.gap_loss, 0.0, places=12)
        self.assertAlmostEqual(second.unfinished, 1.0, places=12)

    def test_report_all_batches_without_l5(self):
        """a run factor segment still reports the exclusion when no batch carries an L5 term"""
        summary = {
            "run_id": "rebalance-report",
            "closed": True,
            "actual_excess": 0.02,
            "factor_contribution": 0.03,
            "specific_return": -0.005,
            "execution_loss": -0.005,
            "residual": 0.0,
            "gates": {"G1": True, "G2a": True, "G2b": True, "G3": True},
            "caveats": [],
            "rebalance": {
                "trading_days": 4,
                "rows": [
                    {"date": 2, "trigger": 0, "trades": 1, "cost_pp": 0.005,
                     "gap_loss": 0.002, "l5_effect": None, "net_effect": None},
                    {"date": 4, "trigger": 0, "trades": 1, "cost_pp": 0.003,
                     "gap_loss": 0.001, "l5_effect": None, "net_effect": None},
                ],
            },
        }
        summary["factor_diagnostics"] = {"collinear": False}
        text = render_report(summary)
        self.assertIn("2 个批次无 L5 择时项，未计入净效果对比", text)
        self.assertNotIn("因子段不可用", text)

        del summary["factor_diagnostics"]
        text = render_report(summary)
        self.assertIn("因子段不可用", text)
        self.assertNotIn("个批次无 L5", text)


@unittest.skipUnless(_ATTRIBUTION_AVAILABLE,
                     "attribution plugin is not installed or license is invalid")
class AttributionEvidencePackTestCase(unittest.TestCase):
    """The evidence pack: gated numbers with q/ref, built from the result or from canonical."""

    def test_fail_pack_has_no_numbers(self):
        """an unusable run carries no conclusion area but keeps a drill handle"""
        options = AttributionOptions(FIXTURE, os.path.join(FIXTURE, "market"))
        pack = build_evidence_pack(options)

        self.assertEqual(pack["schema"], "attribution.evidence_pack/v1")
        self.assertEqual(pack["gates"]["verdict"], "UNUSABLE")
        self.assertIsNone(pack["headline"])
        self.assertIsNone(pack["breakdown"])
        self.assertIsNone(pack["anomalies"])
        self.assertGreaterEqual(len(pack["drill"]), 1)
        self.assertNotIn("sum_pp", pack["drill"][0]["result"])
        self.assertFalse(pack["basis"]["weight_basis"])

    def test_pass_pack_matches_engine(self):
        """a passing pack carries the engine numbers with q/ref, not a recomputation"""
        fixture = os.path.join("test_data", "attribution", "factor")
        options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                     factor_input_dir=os.path.join(fixture, "factor_input"))
        result = compute_attribution(options)
        pack = build_evidence_pack(options)

        self.assertEqual(pack["gates"]["verdict"], "PASS")
        self.assertAlmostEqual(pack["headline"]["pp"], result.actual_excess, places=12)
        self.assertAlmostEqual(pack["breakdown"]["factor"]["pp"],
                               result.factor_contribution, places=12)
        self.assertAlmostEqual(pack["breakdown"]["exec"]["pp"], result.execution_loss,
                               places=12)
        refs = [pack["headline"]["ref"], pack["breakdown"]["factor"]["ref"],
                pack["breakdown"]["specific"]["ref"], pack["breakdown"]["exec"]["ref"]]
        refs += [item["ref"] for item in pack["breakdown"]["factor_items"]]
        self.assertEqual(len(refs), len(set(refs)))
        for item in pack["breakdown"]["factor_items"]:
            self.assertIn(item["q"], ("M", "A", "E", "S"))
        self.assertTrue(pack["drill"])

    def test_canonical_entry_matches_result_entry(self):
        """both entries produce the same pack, equal to the frozen golden"""
        options = AttributionOptions(FIXTURE, os.path.join(FIXTURE, "market"))
        with tempfile.TemporaryDirectory() as tmp:
            compute_attribution(options, tmp)
            from_result = build_evidence_pack(options)
            from_canonical = build_evidence_pack_from_canonical(options.run_dir, tmp)

        self.assertEqual(from_result, from_canonical)
        with open(os.path.join(FIXTURE, "golden", "evidence_pack.json"), encoding="utf-8") as f:
            golden = json.load(f)
        self.assertEqual(golden, from_canonical)

        # A passing pack carries full-precision numbers: the two entries must still agree
        fixture = os.path.join("test_data", "attribution", "factor")
        options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                     factor_input_dir=os.path.join(fixture, "factor_input"))
        with tempfile.TemporaryDirectory() as tmp:
            compute_attribution(options, tmp)
            self.assertEqual(build_evidence_pack(options),
                             build_evidence_pack_from_canonical(options.run_dir, tmp))

    def test_write_evidence_pack(self):
        """write_evidence_pack writes evidence_pack.json and returns its path"""
        options = AttributionOptions(FIXTURE, os.path.join(FIXTURE, "market"))
        with tempfile.TemporaryDirectory() as tmp:
            path = write_evidence_pack(options, tmp)
            self.assertEqual(os.path.basename(path), "evidence_pack.json")
            with open(path, encoding="utf-8") as f:
                data = json.load(f)

        self.assertEqual(data["gates"]["verdict"], "UNUSABLE")


NARR7_TEXT = '【一句话】\n你比基准多赚 8.06 个百分点 [h1]。主要靠持仓风格，选股本身也有贡献；交易拖了一点后腿。\n\n【钱从哪来】\n1. 最大一块是持仓风格：你偏“便宜、好公司”，这类股票这段时间整体跑赢，\n   带来 6.10 个百分点，是估算 [h2]。\n2. 同样风格下，你挑的具体股票比同类多赚 2.30 个百分点，也是估算；\n   这部分才算选股本身 [h3]。\n\n【交易拖后腿了吗】\n交易拖累 -0.34 个百分点（负数是少赚）[h4]。主要拖累是“钱不够”-0.14 [e1]\n和“买不进”-0.11 [e4]；整手取整、资金分配、价差和费用这几项较小，明细见附录。\n\n【最值得先查】\n“钱不够”里最集中的一批在 2026 年 3 月，有 12 笔，合计 0.08 个百分点 [d1]。\n先看这 12 笔：多数是资金不足后上涨，还是撞上涨停/停牌。\n没有这批明细之前，不要动资金或仓位参数。\n\n【现在不能给的建议】\n资金分配那一项是估算 [e3]，不够支撑“改分配比例”；\n共享账户模式下，交易损耗可能被低估 [c1]。\n\n【证据附录】\n| 数字 | 含义 | q | ref |\n|---|---|---|---|\n| 8.06 | 总超额（个百分点） | M | h1 |\n| 6.10 | 持仓风格贡献 | E | h2 |\n| 2.30 | 同风格下选股贡献 | E | h3 |\n| -0.34 | 交易损耗 | M | h4 |\n| -0.14 | 钱不够 | M | e1 |\n| -0.03 | 整手取整 | M | e2 |\n| -0.02 | 资金分配 | E | e3 |\n| -0.11 | 买不进 | M | e4 |\n| -0.04 | 价差与费用 | M | e5 |\n| 12 | 调仓次数 | M | r1 |\n| 1.80 | 换手 | M | r2 |\n| 0.34 | 调仓总消耗 | M | r3 |\n| 0.30 / 0.04 | 数量缺口 / 价差费用 | M | r4 |\n| 0.08 | 调仓带来的漂移收益 | E | r5 |\n| -0.26 | 调仓净效果 | E | r6 |\n| 12 笔 / 0.08 / 0.57 | 3 月“钱不够”批次、合计损耗、占该项比例 | M | d1 |\n| — | 共享账户模式，目标取意图，执行损耗可能被低估 | — | c1 |\n| — | 价格真缺失 0%，停牌 11 个持仓日按 Δp=0 处理 | — | c2 |\n'  # noqa: E501
PACK7_JSON = '{\n  "schema": "attribution.evidence_pack/v1",\n  "basis": {\n    "period": ["2026-01-01", "2026-10-27"],\n    "right_open": true,\n    "portfolio": "PF:main",\n    "benchmark": "CSI300",\n    "run_id": "9f2c-demo",\n    "nest_mode": "C",\n    "weight_basis": "intent",\n    "allow_intent_weight": true,\n    "exec_basis": {"method": "gap_accrual", "gap_alloc": "chain_cut_ratio",\n                   "price_gap_share": 0.0, "suspended_days": 11}\n  },\n  "gates": {"G1": "pass", "G2a": "pass", "G2b": "pass",\n            "G3": {"status": "pass", "residual_pp": 0.0000000000001},\n            "verdict": "PASS", "reason": ""},\n  "headline": {"pp": 8.06, "q": "M", "ref": "h1"},\n  "breakdown": {\n    "factor": {"pp": 6.10, "q": "E", "ref": "h2", "items": [\n      {"name": "EP", "pp": 3.10, "q": "E", "ref": "f1"},\n      {"name": "ROE", "pp": 1.80, "q": "E", "ref": "f2"},\n      {"name": "MOM20", "pp": -0.40, "q": "E", "ref": "f3"},\n      {"name": "OTHER", "pp": 1.60, "q": "E", "ref": "f4"}]},\n    "specific": {"pp": 2.30, "q": "E", "ref": "h3"},\n    "exec": {"pp": -0.34, "q": "M", "ref": "h4", "items": [\n      {"part": "MM", "reason": "CASH_INSUFFICIENT", "pp": -0.14, "q": "M", "ref": "e1"},\n      {"part": "MM", "reason": "LOT_SIZE", "pp": -0.03, "q": "M", "ref": "e2"},\n      {"part": "AF", "reason": "AF_REJECT", "pp": -0.02, "q": "E", "ref": "e3"},\n      {"part": "INVALID", "reason": "SUSPENDED_OR_LIMIT", "pp": -0.11, "q": "M", "ref": "e4"},\n      {"part": "SP", "reason": "SLIPPAGE_AND_FEE", "pp": -0.04, "q": "M", "ref": "e5"}]}\n  },\n  "rebalance": {\n    "triggers": {"total": 12, "periodic": 8, "threshold": 3, "cash_flow": 1,\n                 "q": "M", "ref": "r1"},\n    "turnover": {"value": 1.80, "q": "M", "ref": "r2"},\n    "loss_pp": {"value": 0.34, "q": "M", "ref": "r3"},\n    "loss_split": {"gap_pp": 0.30, "cost_pp": 0.04, "q": "M", "ref": "r4"},\n    "l5_effect_pp": {"value": 0.08, "q": "E", "ref": "r5"},\n    "net_pp": {"value": -0.26, "q": "E", "ref": "r6"}\n  },\n  "anomalies": [],\n  "caveats": [\n    {"id": "c1", "kind": "mode_c_intent_weight",\n     "detail": "共享账户模式，目标数量取意图，执行损耗可能被低估",\n     "affects": ["exec.*"]},\n    {"id": "c2", "kind": "price_missing",\n     "detail": "价格真缺失 0%；停牌 11 个持仓日按 Δp=0 处理，不构成假设",\n     "affects": ["exec.*"]}\n  ],\n  "drill": [\n    {"id": "d1",\n     "query": "attrib.query(segment=\'exec\', part=\'MM\', reason=\'CASH_INSUFFICIENT\', window=\'2026-03\')",\n     "result": {"rows": 12, "sum_pp": 0.08, "share_of_item": 0.57, "q": "M"}}\n  ]\n}'  # noqa: E501
NARR8_TEXT = '这次不能做收益复盘。\n\n原因：因子数据没给全，没法把收益拆开（factor_input 缺失）；另有几笔交易记录\n对不上，找不到原因 [c1][c2]。\n\n能做的：补上 factor_input 后重跑；或者先看“找不到原因”的那几笔交易 [d1]。\n（技术原因：G2b、G3 未通过；闸门与字段名见附录。）\n'  # noqa: E501
PACK8_JSON = '{\n  "schema": "attribution.evidence_pack/v1",\n  "basis": {"period": ["2026-01-01", "2026-10-27"], "run_id": "basic-demo",\n            "nest_mode": "A", "weight_basis": "target",\n            "exec_basis": {"method": "gap_accrual", "gap_alloc": "chain_cut_ratio",\n                           "price_gap_share": 0.0, "suspended_days": 0}},\n  "gates": {"G1": "pass", "G2a": "pass", "G2b": "fail", "G3": "fail",\n            "verdict": "UNUSABLE",\n            "reason": "factor segment unavailable; G2b not passed"},\n  "headline": null,\n  "breakdown": null,\n  "anomalies": null,\n  "caveats": [\n    {"id": "c1", "kind": "factor_segment_unavailable",\n     "detail": "缺少 factor_input，因子段未运行", "affects": ["breakdown.*"]},\n    {"id": "c2", "kind": "unallocated_gap",\n     "detail": "存在找不到原因记录的缺口", "affects": ["exec.*"]}\n  ],\n  "drill": [\n    {"id": "d1", "query": "attrib.query(segment=\'exec\', part=\'UNALLOCATED\')",\n     "result": {"rows": 3, "q": "M"}}\n  ]\n}'  # noqa: E501


class _NarrativeFixtureMixin:
    """demo pack and sample texts shared by the narrative and publisher tests"""

    def _demo_pack(self):
        return {
            "schema": "attribution.evidence_pack/v1",
            "basis": {"period": ["2026-01-01", "2026-10-27"], "right_open": True,
                      "run_id": "demo", "nest_mode": "C", "weight_basis": "intent",
                      "exec_basis": {"method": "gap_accrual", "gap_alloc": "chain_cut_ratio",
                                     "price_gap_share": 0.0}},
            "gates": {"G1": {"passed": True, "reason": ""}, "verdict": "PASS", "reason": ""},
            "headline": {"pp": 8.06, "q": "M", "ref": "h1"},
            "breakdown": {
                "factor": {"pp": 6.10, "q": "E", "ref": "h2"},
                "specific": {"pp": 2.30, "q": "E", "ref": "h3"},
                "exec": {"pp": -0.34, "q": "M", "ref": "h4"},
                "exec_items": [
                    {"part": "MM", "reason": "CASH_INSUFFICIENT", "pp": -0.14, "q": "M",
                     "ref": "e1"},
                    {"part": "MM", "reason": "LOT_SIZE", "pp": -0.03, "q": "M", "ref": "e2"},
                    {"part": "AF", "reason": "AF_REJECT", "pp": -0.02, "q": "E", "ref": "e3"},
                ],
            },
            "anomalies": [],
            "caveats": [{"id": "c1", "kind": "mode_c_intent_weight",
                         "detail": "共享账户模式，目标数量取意图，执行损耗可能被低估",
                         "affects": ["exec.*"]}],
            "drill": [{"id": "d1", "query": "attrib.query(segment='exec', part='MM')",
                       "result": {"rows": 12, "sum_pp": 0.08, "q": "M"}}],
        }

    def _zh_pass_text(self):
        return (
            "【一句话】\n"
            "你比基准多赚 8.06 个百分点 [h1]。主要靠持仓风格，选股也有贡献；交易拖了一点后腿。\n\n"
            "【钱从哪来】\n"
            "1. 最大一块是持仓风格：带来 6.10 个百分点，是估算 [h2]。\n"
            "2. 同风格下选股多赚 2.30 个百分点，也是估算 [h3]。\n\n"
            "【交易拖后腿了吗】\n"
            "交易拖累 -0.34 个百分点（负数是少赚）[h4]。主要拖累是“钱不够”-0.14 [e1]。\n\n"
            "【最值得先查】\n"
            "“钱不够”最集中的一批有 12 笔，合计 0.08 个百分点 [d1]。\n\n"
            "【现在不能给的建议】\n"
            "资金分配是估算 [e3]，不够支撑改参数；交易损耗可能被低估 [c1]。\n"
        )

    def _checks(self, verdict):
        return {reason["check"] for reason in verdict["reasons"]}


@unittest.skipUnless(_ATTRIBUTION_AVAILABLE,
                     "attribution plugin is not installed or license is invalid")
class AttributionNarrativeTestCase(_NarrativeFixtureMixin, unittest.TestCase):
    """validate_narrative: PASS or REJECT only, every number traceable to the pack."""

    def test_pass_zh_and_en(self):
        """a compliant narrative passes in both languages"""
        zh = validate_narrative(self._zh_pass_text(), self._demo_pack())
        self.assertEqual(zh["verdict"], "PASS")
        self.assertEqual(zh["lang"], "zh")
        self.assertEqual(zh["reasons"], [])

        en = validate_narrative(
            "You beat the benchmark by 8.06 points [h1]. Style carried 6.10 points, "
            "an estimate [h2]. Trading cost -0.34 points [h4]; cash was short, "
            "-0.14 points [e1]. The most concentrated batch had 12 orders, "
            "0.08 points [d1]. No advice yet: allocation is an estimate [e3], "
            "the drag may be understated [c1].\n"
            "Evidence appendix\n"
            "| number | q | ref |\n|---|---|---|\n| 8.06 | M | h1 |\n",
            self._demo_pack())
        self.assertEqual(en["verdict"], "PASS")
        self.assertEqual(en["lang"], "en")

    def test_rejects_design_samples(self):
        """the design rejection samples are all caught"""
        pack = self._demo_pack()

        checks = self._checks(validate_narrative("资金不够造成 2.4 个百分点损耗 [d1]。", pack))
        self.assertIn(1, checks)

        checks = self._checks(validate_narrative("你选股很厉害，贡献 +2.30。", pack))
        self.assertIn(2, checks)

        checks = self._checks(
            validate_narrative("持仓风格带来的收益精确为 6.10 个百分点 [h2]。", pack))
        self.assertIn(5, checks)

        checks = self._checks(
            validate_narrative("你比基准多赚 8.06 个百分点 [h1]。建议把资金上限调高 [c1]。", pack))
        self.assertIn(8, checks)

        failed = self._demo_pack()
        failed["gates"] = {"verdict": "UNUSABLE", "reason": "factor segment unavailable"}
        failed["headline"] = None
        failed["breakdown"] = None
        failed["anomalies"] = None
        checks = self._checks(
            validate_narrative("交易损耗 -0.34，但结论不可用 [c1][d1]。", failed))
        self.assertIn(6, checks)

        checks = self._checks(validate_narrative("这 -0.03 就是整手取整造成的 [e2]。", pack))
        self.assertIn(5, checks)

        checks = self._checks(validate_narrative(
            "你比基准多赚 8.06 个百分点 [h1]。正文满篇 pp、因子、特质 [c1] [d1]。", pack))
        self.assertIn(10, checks)

        checks = self._checks(
            validate_narrative("你比基准多赚 8.06% 个百分点 [h1]，明细 [c1] [d1]。", pack))
        self.assertIn(4, checks)

        checks = self._checks(validate_narrative(
            "你比基准多赚 ８.０６ 个百分点 [h1]，明细 [c1] [d1]。", pack))
        self.assertNotIn(1, checks)

        checks = self._checks(validate_narrative(
            "你比基准多赚 ９.９９ 个百分点 [h1]，明细 [c1] [d1]。", pack))
        self.assertIn(1, checks)

        checks = self._checks(validate_narrative(
            "你比基准多赚 8.06 个百分点 [h1]，其中 suspended_days 是 11，明细 [c1] [d1]。", pack))
        self.assertIn(9, checks)

        checks = self._checks(validate_narrative(
            "你 [c1]\n附录见下\n你比基准多赚 9.99 个百分点 [h1] [d1]。", pack))
        self.assertIn(1, checks)

        checks = self._checks(validate_narrative(
            "你比基准多赚 8.06 个百分点 [h1]（注 [c1]。\n选股白送 2.30 个百分点 [h3]，很厉害。",
            pack))
        self.assertIn(2, checks)

        checks = self._checks(validate_narrative(
            "你比基准多赚 8.06 个百分点 [h1]。\n3.12 个百分点，明细 [c1] [d1]。", pack))
        self.assertIn(1, checks)

        minus = validate_narrative("你交易拖累 －0.34 [h4]，明细 [c1] [d1]。", pack, "zh")
        self.assertEqual(minus["verdict"], "PASS", minus["reasons"])

        appendix_colon = validate_narrative(
            "你比基准多赚 8.06 个百分点 [h1]，明细 [c1] [d1]。\n【证据附录】：\n| 9.99 | x | M | h1 |\n",
            pack)
        self.assertEqual(appendix_colon["verdict"], "PASS", appendix_colon["reasons"])

        checks = self._checks(validate_narrative(
            "你交易拖累 –12 个百分点 [h4]，明细 [c1] [d1]。", pack, "zh"))
        self.assertIn(1, checks)

        checks = self._checks(validate_narrative(
            "你交易拖累 —12 个百分点 [h4]，明细 [c1] [d1]。", pack, "zh"))
        self.assertIn(1, checks)

        checks = self._checks(validate_narrative(
            "你在 2025 年 12 月大赚 8.06 个百分点 [h1]，明细 [c1] [d1]。", pack))
        self.assertIn(1, checks)

        valid_date = validate_narrative(
            "你查“钱不够”最集中的一批在 2026 年 3 月，合计 0.08 个百分点 [d1]，明细 [c1]。", pack)
        self.assertEqual(valid_date["verdict"], "PASS", valid_date["reasons"])

        checks = self._checks(validate_narrative(
            "本报告显示你多赚 8.06 个百分点 [h1]。综上所述，明细 [c1] [d1]。", pack))
        self.assertIn(10, checks)

        honorific = validate_narrative(
            "您比基准多赚 8.06 个百分点 [h1]，明细 [c1] [d1]。", pack, "zh")
        self.assertEqual(honorific["verdict"], "PASS", honorific["reasons"])

        head_number = validate_narrative(
            "你比基准多赚 8.06 个百分点 [h1]，明细 [c1] [d1]。\n【下期重点 9.99】\n", pack)
        self.assertEqual(head_number["verdict"], "PASS", head_number["reasons"])

        checks = self._checks(validate_narrative(
            "你比基准多赚 8.06 个百分点 [h1]。\n【现在不能给的建议】\n必须马上把仓位降下来 [c1]。", pack))
        self.assertIn(8, checks)

        with self.assertRaises(Exception):
            validate_narrative("你比基准多赚 8.06 个百分点 [h1]。", pack, "fr")

    def test_failed_pack_narrative(self):
        """a failed pack may only explain, quoting no number"""
        options = AttributionOptions(FIXTURE, os.path.join(FIXTURE, "market"))
        pack = build_evidence_pack(options)
        self.assertEqual(pack["gates"]["verdict"], "UNUSABLE")

        ok = validate_narrative(
            "这次不能做收益复盘。\n\n"
            "原因：部分数据没给全，没法把收益拆开；另有几笔交易对不上，找不到原因 [c1]。\n\n"
            "能做的：先看对不上的那几笔 [d1]。\n", pack)
        self.assertEqual(ok["verdict"], "PASS", ok["reasons"])

        bad = validate_narrative(
            "这次不能做收益复盘。涉及 {} 条写入 [c1][d1]。".format(
                pack["basis"]["writer_count"]), pack)
        self.assertIn(6, self._checks(bad))

    def test_design_samples_verbatim(self):
        """the design sample outputs and answers pass verbatim"""
        verdict = validate_narrative(NARR7_TEXT, json.loads(PACK7_JSON))
        self.assertEqual(verdict["verdict"], "PASS", verdict["reasons"])

        verdict = validate_narrative(NARR8_TEXT, json.loads(PACK8_JSON))
        self.assertEqual(verdict["verdict"], "PASS", verdict["reasons"])

    def test_engine_pack_integration(self):
        """a narrative built from real pack numbers passes; a fabricated one rejects"""
        fixture = os.path.join("test_data", "attribution", "factor")
        options = AttributionOptions(fixture, os.path.join(fixture, "market"),
                                     factor_input_dir=os.path.join(fixture, "factor_input"))
        pack = build_evidence_pack(options)
        h1 = repr(pack["headline"]["pp"])
        h4 = repr(pack["breakdown"]["exec"]["pp"])
        f1 = pack["breakdown"]["factor_items"][0]
        d1 = pack["drill"][0]

        text = (
            "你比基准多赚 {h1} 个百分点 [h1]。主要靠持仓风格；"
            "交易拖累 {h4} （负数是少赚）[h4]；最大因子贡献 {fpp} [{fref}]。\n"
            "最集中的一批有 {rows} 笔，合计 {spp} 个百分点 [d1]。\n"
            "不能给的建议：先按提示复核，损耗可能被低估 [c1]。\n"
        ).format(h1=h1, h4=h4, fpp=repr(f1["pp"]), fref=f1["ref"],
                 rows=d1["result"]["rows"], spp=repr(d1["result"]["sum_pp"]))
        verdict = validate_narrative(text, pack)
        self.assertEqual(verdict["verdict"], "PASS", verdict["reasons"])

        fabricated = text.replace(h1, repr(pack["headline"]["pp"] * 2))
        self.assertIn(1, self._checks(validate_narrative(fabricated, pack)))


@unittest.skipUnless(_ATTRIBUTION_AVAILABLE,
                     "attribution plugin is not installed or license is invalid")
class AttributionPublisherTestCase(_NarrativeFixtureMixin, unittest.TestCase):
    """publish_narrative: only a PASS verdict gets published, else fall back"""

    def test_prompt(self):
        """the prompt carries the rules first, gates and numbers last"""
        pack = self._demo_pack()
        prompt = compose_narrative_prompt(pack, "zh")
        self.assertIn("只写六节", prompt)
        self.assertIn("首次引用", prompt)
        pack_json = json.dumps(pack, ensure_ascii=False, indent=2)
        self.assertNotIn("{{PACK_JSON}}", prompt)
        self.assertLess(prompt.index("规则"), prompt.index(pack_json))

        en = compose_narrative_prompt(pack, "en")
        self.assertIn("six sections", en)
        self.assertIn(pack_json, en)

        with self.assertRaises(ValueError):
            compose_narrative_prompt(pack, "fr")

    def test_publish_direct_narrative(self):
        """a ready narrative is validated as-is"""
        pack = self._demo_pack()
        ok = publish_narrative(pack, narrative=self._zh_pass_text())
        self.assertTrue(ok["published"], ok["reasons"])
        self.assertEqual(ok["verdict"], "PASS")
        self.assertEqual(ok["fallback"], "human_report")

        bad = publish_narrative(pack, narrative="你比基准多赚 9.99 个百分点 [h1]，明细 [c1] [d1]。")
        self.assertFalse(bad["published"])
        self.assertEqual(bad["verdict"], "REJECT")
        self.assertIn(1, self._checks(bad))

        with self.assertRaises(ValueError):
            publish_narrative(pack, narrative="你比基准多赚 8.06 个百分点 [h1]。", lang="fr")

        non_str = publish_narrative(pack, narrative=42)
        self.assertEqual(non_str["verdict"], "ERROR")
        self.assertIn("narrative is not a string", non_str["reasons"][0]["detail"])

        # narrative wins over narrator when both are given
        both = publish_narrative(pack, narrative=self._zh_pass_text(),
                                 narrator=lambda received: "你比基准多赚 9.99 个百分点 [h1]。")
        self.assertTrue(both["published"], both["reasons"])

    def test_publish_narrator_hook(self):
        """the narrator callable receives the pack; any failure falls back"""
        pack = self._demo_pack()
        seen = []

        def narrator(received):
            seen.append(received)
            return self._zh_pass_text()

        ok = publish_narrative(pack, narrator=narrator)
        self.assertTrue(ok["published"], ok["reasons"])
        self.assertIs(seen[0], pack)

        def broken(received):
            raise RuntimeError("llm offline")

        error = publish_narrative(pack, narrator=broken)
        self.assertFalse(error["published"])
        self.assertEqual(error["verdict"], "ERROR")
        self.assertIn("llm offline", error["reasons"][0]["detail"])

        wrong = publish_narrative(pack, narrator=lambda received: 42)
        self.assertEqual(wrong["verdict"], "ERROR")

    def test_publish_no_narrative(self):
        """without a narrator the result carries the prompt for external use"""
        pack = self._demo_pack()
        pending = publish_narrative(pack)
        self.assertFalse(pending["published"])
        self.assertEqual(pending["verdict"], "NO_NARRATIVE")
        self.assertIn("只写六节", pending["prompt"])

        with self.assertRaises(RuntimeError):
            publish_narrative({"schema": "attribution.evidence_pack/v1"})


def suite():
    suite = unittest.TestSuite()
    suite.addTests(unittest.TestLoader().loadTestsFromTestCase(AttributionTestCase))
    suite.addTests(unittest.TestLoader().loadTestsFromTestCase(AttributionFactorInputTestCase))
    suite.addTests(unittest.TestLoader().loadTestsFromTestCase(AttributionReportTestCase))
    suite.addTests(unittest.TestLoader().loadTestsFromTestCase(AttributionDrillTestCase))
    suite.addTests(unittest.TestLoader().loadTestsFromTestCase(AttributionPathExitTestCase))
    suite.addTests(unittest.TestLoader().loadTestsFromTestCase(AttributionRebalanceTestCase))
    suite.addTests(unittest.TestLoader().loadTestsFromTestCase(AttributionEvidencePackTestCase))
    suite.addTests(unittest.TestLoader().loadTestsFromTestCase(AttributionNarrativeTestCase))
    suite.addTests(unittest.TestLoader().loadTestsFromTestCase(AttributionPublisherTestCase))
    return suite


if __name__ == "__main__":
    unittest.TextTestRunner(verbosity=2).run(suite())
