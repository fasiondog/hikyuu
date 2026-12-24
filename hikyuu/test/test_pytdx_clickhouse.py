"""Offline ClickHouse importer regression tests. No credentials or market data required."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from hikyuu import Datetime
from hikyuu.data import common_clickhouse as ch
from hikyuu.data import pytdx_to_clickhouse as importer


def bar(hour, minute, price=2.125, **changes):
    row = dict(year=2024, month=3, day=5, hour=hour, minute=minute, open=price, high=price,
               low=price, close=price, vol=0, amount=0)
    row.update(changes)
    return row


def result(*rows):
    return SimpleNamespace(result_rows=list(rows))


class ClickHouseBars(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        self.db.query.return_value = result()
        self.api = Mock()
        self.api._bar_stream_invalid = False
        self.api._can_defer = False
        self.stock = ('SH', '600001', 1, 1)
        self.start = 202403040000
        self.stamp = ch.to_ch_timestamp(Datetime(202403050000))
        self.guess_1min = importer.guess_1min_n_step
        self.patches = []
        for name in ('guess_1min_n_step', 'guess_5min_n_step'):
            ctx = patch.object(importer, name, return_value=(0, 800))
            self.patches.append(ctx.start())
            self.addCleanup(ctx.stop)
        # Never write an import audit log in the developer's home directory.
        ctx = patch.object(importer.checks, 'audit')
        self.addCleanup(ctx.stop)
        self.audit = ctx.start()

    def fetch(self, rows, interval=1):
        self.api.get_security_bars.return_value = rows
        return importer.import_one_stock_data(
            self.db, self.api, self.stock[0], f'{interval}MIN', self.stock, self.start)

    def test_wrong_identity_aborts_entire_page(self):
        for changes in ({'code': '600002'}, {'market': 0}, {'vol': -1}, {'low': float('nan')},
                        {'hour': 12}, {'minute': 31}):
            with self.subTest(changes=changes):
                self.api.client = Mock()
                sock = self.api.client
                row = bar(9, 32)
                row.update(changes)
                self.assertFalse(self.fetch([bar(9, 31), row])[1])
                sock.close.assert_called_once()
                self.db.insert.assert_not_called()
                self.api._bar_stream_invalid = False

    def test_missing_second_page_cannot_commit_the_first(self):
        self.patches[0].return_value = (1, 800)
        self.api.get_security_bars.side_effect = [[bar(9, 31)], None]
        self.assertFalse(self.fetch([])[1])
        self.db.insert.assert_not_called()
        self.api.disconnect.assert_called_once()

    def test_mismatched_anchor_rejects_following_bar(self):
        self.db.query.return_value = result((self.stamp + 571 * 60, 1000, 1000, 1000, 1000, 0, 0))
        self.assertFalse(self.fetch([bar(9, 31), bar(9, 32)])[1])
        self.db.insert.assert_not_called()

    def test_duplicate_anchor_blocks_the_next_request(self):
        row = (self.stamp + 571 * 60, 1000, 1000, 1000, 1000, 0, 0)
        self.db.query.return_value = result(row, row)
        with self.assertRaises(ValueError):
            self.fetch([bar(9, 32)])
        self.api.get_security_bars.assert_not_called()
        self.db.insert.assert_not_called()

    def test_lookup_failure_is_not_an_empty_table(self):
        self.db.query.side_effect = RuntimeError('read failed')
        with self.assertRaises(RuntimeError):
            self.fetch([bar(9, 31)])
        self.api.get_security_bars.assert_not_called()

    def test_first_index_page_empty_with_daily_data(self):
        self.stock = ('SH', '000001', 1, 2)
        self.api.get_index_bars.return_value = []
        self.patches[0].return_value = (5, 800)
        self.db.query.side_effect = [result(), result((1,))]
        self.assertFalse(self.fetch([])[1])
        self.api.get_index_bars.assert_called_once()
        self.assertEqual(self.api.get_index_bars.call_args.args[-2], 0)
        self.db.insert.assert_not_called()

    def test_long_history_starts_with_an_encodable_offset(self):
        self.patches[0].side_effect = self.guess_1min
        self.api.get_security_bars.return_value = []
        importer.import_one_stock_data(self.db, self.api, 'SH', '1MIN', self.stock, 199012190000)
        offsets = [c.args[-2] for c in self.api.get_security_bars.call_args_list]
        self.assertEqual(len(offsets), 82)
        self.assertEqual(offsets, sorted(set(offsets), reverse=True))
        self.assertLessEqual(max(offsets), 65535)

    def test_index_close_requires_both_sources_and_a_single_tick(self):
        checks = importer.checks
        day = (2000, 2160, 1900, 2130, 1000, 200)
        row = bar(15, 0, 2.12, close=2.13, amount=30, vol=2)
        for kind in ('1MIN', '5MIN'):
            with patch.object(checks, 'facts', return_value=(day, [(0, 2130, 2)])):
                rows, changes = checks.checked(self.db, 'SH', '000001', 2, kind, [row])
                self.assertEqual(rows[0]['high'], 2.13)
                self.assertEqual(row['high'], 2.12)
                self.assertEqual(len(changes), 1)
                for bad in (dict(row, close=2.14), dict(row, hour=14), dict(row, vol=0)):
                    with self.assertRaises(checks.Rejected):
                        checks.checked(self.db, 'SH', '000001', 2, kind, [bad])
                with self.assertRaises(checks.Rejected):
                    checks.checked(self.db, 'SH', '600001', 1, kind, [row])
            with patch.object(checks, 'facts', return_value=(day, [(0, 2120, 2)])):
                with self.assertRaises(checks.Rejected):
                    checks.checked(self.db, 'SH', '000001', 2, kind, [row])

    def zero_session(self, interval, factor=1):
        closes = [start + offset for start in (570, 780) for offset in range(interval, 121, interval)]
        self.grid = [self.stamp + minute * 60 for minute in closes]
        self.daily = (self.stamp, 2125, 2125, 2125, 2125, 0, 0)
        self.line = [(self.stamp + (start + i) * 60, 2125 * factor, 0)
                     for start in (570, 780) for i in range(120)]

        def query(sql, **kwargs):
            if 'day_k' in sql:
                return result(self.daily)
            if 'timeline' in sql:
                return result(*self.line)
            return result()

        self.db.query.side_effect = query
        return [bar(*divmod(780 if minute == 690 else minute, 60)) for minute in closes]

    def test_normalize_only_with_matching_daily_and_timeline(self):
        for market, code, kind, factor in [('SH', '600001', 1, 1), ('SH', '502001', 4, 10),
                                           ('SZ', '159001', 5, 10), ('SZ', '160001', 4, 10)]:
            self.stock = market, code, 1, kind
            for step in (1, 5):
                with self.subTest(stock=self.stock, step=step):
                    raw = self.zero_session(step, factor)
                    n, ok, _ = self.fetch(raw, step)
                    self.assertTrue(ok)
                    self.assertEqual(n, 240 // step)
                    data = self.db.create_insert_context.call_args.kwargs['data']
                    self.assertEqual([row[2] for row in data], self.grid)
                    self.assertEqual(raw[n // 2 - 1]['hour'], 13)

    def test_delayed_timeline_reuses_the_original_pages(self):
        raw = self.zero_session(1)
        line = self.line
        self.line = []
        self.api._can_defer = True
        with self.assertRaises(importer.checks.WaitForFacts) as caught:
            self.fetch(raw)
        self.db.insert.assert_not_called()
        self.line = line
        replay = caught.exception.replay
        count, success, _ = importer.import_one_stock_data(self.db, replay, 'SH', '1MIN', self.stock, self.start)
        self.assertTrue(success)
        self.assertEqual(count, 240)
        self.api.get_security_bars.assert_called_once()
        self.db.insert.assert_called_once()

    def test_replay_rejects_changed_anchor(self):
        raw = self.zero_session(1)
        self.line = []
        self.api._can_defer = True
        with self.assertRaises(importer.checks.WaitForFacts) as caught:
            self.fetch(raw)
        self.db.query.side_effect = None
        self.db.query.return_value = result((self.stamp + 571 * 60, 2125, 2125, 2125, 2125, 0, 0))
        replay = caught.exception.replay
        _, success, _ = importer.import_one_stock_data(self.db, replay, 'SH', '1MIN', self.stock, self.start)
        self.assertFalse(success)
        self.api.get_security_bars.assert_called_once()
        self.db.insert.assert_not_called()

    def test_do_not_move_traded_or_incomplete_sessions(self):
        for invalid in ('short', 'volume', 'price', 'timeline', 'day', 'extra'):
            with self.subTest(invalid=invalid):
                self.api._bar_stream_invalid = False
                raw = self.zero_session(1)
                if invalid == 'short':
                    raw.pop()
                elif invalid == 'volume':
                    raw[0]['vol'] = 1
                elif invalid == 'price':
                    raw[0]['low'] = 1.0
                elif invalid == 'timeline':
                    self.line.pop()
                elif invalid == 'day':
                    self.daily = (*self.daily[:-1], 1)
                else:
                    raw.insert(119, bar(11, 30))
                self.assertFalse(self.fetch(raw)[1])
                self.db.insert.assert_not_called()


class ClickHouseRefresh(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        self.db.query.return_value = result()
        self.stock = ('SH', '600001', 1, 1)
        self.api = SimpleNamespace()

    def test_no_delete_on_failed_symbol(self):
        rows = [self.stock, ('SH', '600002', 0, 1)]
        with patch.object(importer, 'get_stock_list', return_value=rows), \
                patch.object(importer, 'import_one_stock_data', return_value=(0, False, Datetime(202403050000))), \
                patch.object(importer, 'update_extern_data') as update:
            progress = Mock()
            with self.assertRaises(RuntimeError):
                importer.import_data(self.db, 'SH', '5MIN', ['stock'], self.api, '', progress=progress)
            update.assert_not_called()
            self.db.command.assert_not_called()
            self.assertTrue(all(cur < total for (cur, total), _ in progress.call_args_list))

    def test_no_delete_on_empty_scope(self):
        with patch.object(importer, 'get_stock_list', return_value=[]):
            self.assertEqual(importer.import_data(self.db, 'SH', 'DAY', ['stock'], self.api, ''), 0)
        self.db.command.assert_not_called()

    def test_only_selected_symbols_can_update_a_period(self):
        for rows in [[self.stock, self.stock], [('SZ', '000001', 1, 1)], [('SH', '510001', 1, 5)]]:
            with self.subTest(rows=rows), patch.object(importer, 'get_stock_list', return_value=rows), \
                    patch.object(importer, 'import_one_stock_data') as load:
                with self.assertRaises(ValueError):
                    importer.import_data(self.db, 'SH', '5MIN', ['stock'], self.api, '')
                load.assert_not_called()
                self.db.command.assert_not_called()

    def test_duplicate_directory_entries(self):
        self.db.query.return_value = result(self.stock, self.stock, ('SH', '600001', 0, 1))
        self.assertEqual(ch.get_stock_list(self.db, 'SH', ['stock']), [self.stock])
        self.db.query.return_value = result(self.stock, ('SH', '600001', 1, 8))
        with self.assertRaises(ValueError):
            ch.get_stock_list(self.db, 'SH', ['stock'])

    def test_duplicate_volume_is_not_counted_twice(self):
        stamp = ch.to_ch_timestamp(Datetime(202403050000))
        row = (stamp, 10, 12, 9, 11, 100, 3)
        self.db.query.return_value = result(row, row)
        with patch.object(ch, 'get_lastdatetime', side_effect=[Datetime(202403050000)] + [None] * 5):
            month = ch.update_extern_data(self.db, 'SH', '600001', 'DAY')['month']
        self.assertEqual(month[0][-2:], (100, 3))
        self.db.query.return_value = result(row, (*row[:-1], 2))
        with patch.object(ch, 'get_lastdatetime', side_effect=[Datetime(202403050000), None]):
            with self.assertRaises(ValueError):
                ch.update_extern_data(self.db, 'SH', '600001', 'DAY')

    def test_lunch_placeholder_cannot_consume_afternoon_bars(self):
        def stamp(time):
            return ch.to_ch_timestamp(Datetime(202403050000 + time))

        rows = [(stamp(1130), 1100, 1100, 1100, 1100, 10, 1),
                (stamp(1300), 1100, 1100, 1100, 1100, 0, 0),
                (stamp(1305), 1200, 1200, 1200, 1200, 20, 2),
                (stamp(1320), 1300, 1300, 1300, 1300, 30, 3)]
        self.db.query.return_value = result(*rows)
        with patch.object(ch, 'get_lastdatetime', side_effect=[Datetime(202403051320)] + [None] * 4):
            periods = ch.update_extern_data(self.db, 'SH', '600001', '5MIN')
        self.assertEqual([(r[2], r[6], r[7]) for r in periods['min15']],
                         [(stamp(1130), 1100, 10), (stamp(1315), 1200, 20), (stamp(1330), 1300, 30)])
        for kind in ('min30', 'min60', 'hour2'):
            self.assertEqual([r[-1] for r in periods[kind]], [1, 5])

    def test_tail_write_uses_original_values_and_reads_back(self):
        from hikyuu.data import pytdx_ch_periods as periods
        stamp = ch.to_ch_timestamp(Datetime(202403310000))
        old = ('600001', 10, 11, 9, 11, 100, 3)
        new = ('600001', 10, 12, 9, 11, 110, 4)
        self.db.query.side_effect = [result(old), result(new), result(new)]
        with patch.object(periods, 'audit') as audit:
            for count in (1, 0):
                batch = periods.PeriodRefresh('SH')
                batch.track('month', ('SH', new[0], stamp, *new[1:]))
                self.assertEqual(batch.flush(self.db, 'month'), count)
            audit.assert_called_once()
        self.db.command.assert_called_once()
        sql = self.db.command.call_args.args[0]
        self.assertIn("market='SH'", sql)
        self.assertIn(str(old), sql)
        self.assertIn(str(stamp), sql)

    def test_refuse_shrinking_period_or_changed_readback(self):
        from hikyuu.data import pytdx_ch_periods as periods
        stamp = ch.to_ch_timestamp(Datetime(202403310000))
        row = ('600001', 10, 11, 9, 11, 100, 3)
        self.db.query.return_value = result(row)
        with patch.object(periods, 'audit'):
            for lots, error in [(1, ValueError), (5, RuntimeError)]:
                batch = periods.PeriodRefresh('SH')
                batch.track('month', ('SH', row[0], stamp, *row[1:-1], lots))
                with self.assertRaises(error):
                    batch.flush(self.db, 'month')


if __name__ == '__main__':
    unittest.main()
