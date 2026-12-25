"""Offline bar and intraday import tests."""
import datetime as dt
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from hikyuu import Datetime
from hikyuu.data import pytdx_to_clickhouse as ch
from hikyuu.data import _pytdx_stream as stream
from hikyuu.data.common_clickhouse import to_ch_timestamp


STOCK = ('SZ', '000001', 1, 1)


def bar(minute=35, **kwargs):
    fields = dict(market=0, code='000001', year=2025, month=1, day=2, hour=9, minute=minute,
                  open=2.01, high=2.03, low=2.0, close=2.03, vol=20, amount=4020)
    fields.update(kwargs)
    return fields


class Client:
    def __init__(self):
        self.rows = []
        self.tables = []

    def query(self, sql, **kwargs):
        assert 'hku_data.min' in sql
        return SimpleNamespace(result_rows=[x[2:] for x in self.rows[-2:][::-1]])

    def insert(self, table, rows, **kwargs):
        self.tables.append(table)
        self.rows.extend(rows)


class StreamTests(unittest.TestCase):
    def setUp(self):
        self.db, self.api = Client(), Mock()

    def run_pages(self, pages, kind='5MIN'):
        self.api.get_security_bars.side_effect = pages
        with patch.object(stream, '_plan', return_value=(len(pages) - 1, 2)):
            return ch.import_one_stock_data(self.db, self.api, 'SZ', kind, STOCK)

    def test_cold_start_no_dependencies(self):
        for kind in ['1MIN', '5MIN']:
            self.db = Client()
            self.assertEqual(self.run_pages([[bar()]], kind)[:2], (1, True))
            self.assertEqual(self.db.rows[0][3], 2010)

    def test_exact_prices_and_only_reproducible_legacy_anchors(self):
        for price, expected in [(2.01, 2010), (2.03, 2030), (4.02, 4020), (8.03, 8030), (1.001, 1001)]:
            self.db = Client()
            first = bar(open=price, high=price, low=price, close=price)
            self.run_pages([[first]])
            self.assertEqual(self.db.rows[0][3:7], (expected,) * 4)
            old = self.db.rows[0]
            self.db.rows[0] = (*old[:3], *((expected + 1,) * 4), *old[-2:])
            self.assertFalse(self.run_pages([[first, bar(40)]])[1])
            legacy = (*old[:3], *((int(price*1000),) * 4), *old[-2:])
            self.db.rows[0] = legacy
            self.assertEqual(self.run_pages([[first, bar(40)]])[:2], (1, True))
            self.assertEqual(self.db.rows[0], legacy)

    def test_reject_fractional_milli(self):
        self.assertFalse(self.run_pages([[bar(open=2.0011)]])[1])
        self.assertEqual(self.db.rows, [])

    def test_page_overlap_and_bounded_writes(self):
        def pages():
            yield [bar(35), bar(40)]
            self.assertEqual(len(self.db.rows), 2)
            yield [bar(40), bar(45), bar(50)]
        self.api.get_security_bars.side_effect = pages()
        with patch.object(stream, '_plan', return_value=(1, 2)):
            self.assertEqual(ch.import_one_stock_data(self.db, self.api, 'SZ', '5MIN', STOCK)[:2], (4, True))
        self.assertEqual(len(self.db.tables), 2)

    def test_broken_page_never_deletes_prefix(self):
        for bad in [None, [], [bar(40)], [bar(35), bar(45), bar(50)],
                    [bar(40, vol=4000), bar(45), bar(50)], OSError()]:
            self.db = Client()
            with self.subTest(bad=bad):
                self.assertEqual(self.run_pages([[bar(35), bar(40)], bad])[:2], (2, False))
                self.assertEqual(len(self.db.rows), 2)

    def test_reject_whole_invalid_page(self):
        for item in [bar(), bar(30), bar(36), bar(40, code='000002'), bar(40, market=1),
                     bar(40, high=1), bar(40, amount=float('nan')), bar(40, vol=-1),
                     bar(40, year=2107), bar(40, open=2**32, high=2**32), bar(40, month=13)]:
            with self.subTest(item=item):
                self.assertFalse(self.run_pages([[bar(), item]])[1])
                self.assertEqual(self.db.rows, [])

    def test_storage_error_is_not_empty_history(self):
        self.db.query = Mock(side_effect=TimeoutError)
        with self.assertRaises(TimeoutError):
            self.run_pages([[bar()]])
        self.api.get_security_bars.assert_not_called()

    def test_existing_anchor_must_match(self):
        self.run_pages([[bar()]])
        self.assertFalse(self.run_pages([[bar(40)]])[1])
        self.assertFalse(self.run_pages([[bar(high=3), bar(40)]])[1])
        self.assertTrue(self.run_pages([[bar(), bar(40)]])[1])
        self.assertEqual(len(self.db.rows), 2)
        self.db.rows.append(self.db.rows[-1])
        with self.assertRaises(ValueError):
            self.run_pages([[bar(40)]])

    def test_sessions_do_not_depend_on_the_current_wall_clock(self):
        before = to_ch_timestamp(Datetime(202501010000))
        self.db.command = Mock(return_value=before)
        self.api.get_history_minute_time_data.side_effect = [
            [dict(price=2.01, vol=0)] * 240, [dict(price=2., vol=5)] * 239]
        with patch.object(stream, '_today', return_value=dt.date(2025, 1, 3)):
            with self.assertRaisesRegex(RuntimeError, '20250103'):
                stream.details(self.db, self.api, 'SZ', [STOCK], 'timeline', 2, None)
        self.assertEqual(len(self.db.rows), 240)
        self.assertEqual(self.db.rows[0][2:4], (to_ch_timestamp(Datetime(202501020930)), 2010))
        self.assertEqual(self.db.rows[-1][2], to_ch_timestamp(Datetime(202501021459)))

    def test_trade_overflow_and_lost_reply(self):
        self.db.command = Mock(return_value=0)
        self.api.get_history_transaction_data.side_effect = [
            [dict(time='09:32', price=2., vol=1, buyorsell=1)] * 21, None]
        with patch.object(stream, '_today', return_value=dt.date(2025, 1, 3)):
            for _ in range(2):
                with self.assertRaisesRegex(RuntimeError, '20250103'):
                    stream.details(self.db, self.api, 'SZ', [STOCK], 'transdata', 1, None)
        self.assertEqual(self.db.rows, [])

    def test_tail_update_never_clears_a_partition(self):
        old = (1000, 2000, 950, 1200, 200, 300)
        new = (1000, 2050, 950, 1450, 350, 320)
        db = Mock()
        db.query.side_effect = [SimpleNamespace(result_rows=[row]) for row in (old, new)]
        stream.refresh_tail(db, 'hku_data.week_k', ('SZ', '000001', 1700000000, *new))
        command = db.command.call_args
        self.assertIn('UPDATE', command.args[0])
        self.assertIn('old_close', command.args[0])
        self.assertEqual(command.kwargs['settings'], {'mutations_sync': 1})
        self.assertEqual(db.query.call_count, 2)

    def test_duplicate_and_shrinking_tails_blocked(self):
        old = (1000, 2000, 950, 1200, 200, 300)
        for rows in [[], [old, old], [old]]:
            db = Mock()
            db.query.return_value.result_rows = rows
            with self.assertRaises(ValueError):
                stream.refresh_tail(db, 'hku_data.week_k', ('SZ', '000001', 1700000000, *old[:-1], 299))
            db.command.assert_not_called()

    def test_holiday_and_bad_code(self):
        self.db.command = Mock(return_value=0)
        self.api.get_history_minute_time_data.return_value = []
        with patch.object(stream, '_today', return_value=dt.date(2025, 1, 3)):
            self.assertEqual(stream.details(self.db, self.api, 'SZ', [STOCK], 'timeline', 1, None), 0)
        with self.assertRaises(ValueError):
            ch.import_one_stock_data(self.db, self.api, 'SH', '1MIN', STOCK)

    def test_duplicate_master_rows_do_not_send_requests(self):
        with patch.object(ch, 'get_stock_list', return_value=[STOCK, STOCK]):
            with self.assertRaisesRegex(RuntimeError, '000001'):
                ch.import_data(self.db, 'SZ', '1MIN', ['stock'], self.api, '', progress=None)
        self.api.get_security_bars.assert_not_called()


if __name__ == '__main__':
    unittest.main()
