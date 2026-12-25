"""ClickHouse metadata regressions. No exchange or database access."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from hikyuu.data import pytdx_to_clickhouse as ch
from hikyuu.data import _pytdx_listings as listings


def stock(code, name='old', kind=1, valid=1):
    return ('SH', code, name, kind, valid, 20010101, 99999999 if valid else 20190101)


class Client:
    def __init__(self, *rows):
        self.rows = list(rows)
        self.changes = []
        self.apply = True

    def query(self, sql, parameters=None):
        if parameters:
            rows = [s for s in self.rows if s[:2] == (parameters['market'], parameters['code'])]
        else:
            rows = list(self.rows)
        return SimpleNamespace(result_rows=rows)

    def command(self, sql, parameters, settings):
        assert 'ALTER TABLE' in sql and 'DELETE' not in sql.upper()
        assert settings['mutations_sync'] == 1
        p = parameters
        before = tuple(p[k] for k in ('market', 'code', 'old_name', 'old_type', 'old_valid', 'old_start', 'old_end'))
        self.changes.append(before[1])
        if self.apply:
            self.rows[self.rows.index(before)] = tuple(p[k] for k in listings.COLUMNS)

    def insert(self, table, data, column_names):
        assert table == 'hku_base.stock' and tuple(column_names) == listings.COLUMNS
        self.rows.extend(data)


class ListingTests(unittest.TestCase):
    def setUp(self):
        self.stocks = self.mock('get_stk_code_name_list', [])
        self.funds = self.mock('get_fund_code_name_list', [])
        self.indices = self.mock('get_index_code_name_list', [])
        self.delisted = self.mock('_delisted', set())
        self.mock('get_codepre_list', [('60', 1), ('51', 5)])
        self.warn = self.mock('hku_warn', None)

    def mock(self, name, result):
        p = patch.object(listings, name, return_value=result)
        self.addCleanup(p.stop)
        return p.start()

    def test_unavailable_and_partial_feeds(self):
        initial = (stock('600000'), stock('510050', kind=5))
        db = Client(*initial)
        self.delisted.return_value = {'600000'}
        ch.import_stock_name(db, None, 'SH')
        self.stocks.return_value = [dict(code='600001', name='new')]
        self.delisted.side_effect = TimeoutError
        self.funds.side_effect = TimeoutError
        self.assertEqual(ch.import_stock_name(db, None, 'SH'), 1)
        self.assertEqual(db.rows[:2], list(initial))
        self.assertEqual(db.rows[2][1:5], ('600001', 'new', 1, 1))

    def test_only_confirmed_delisting(self):
        db = Client(stock('600000'), stock('600002'), stock('600003', valid=0))
        self.stocks.return_value = [dict(code='600003', name="O'Brien")]
        self.delisted.return_value = {'600000'}
        ch.import_stock_name(db, None, 'SH', ['stock'])
        self.funds.assert_not_called()
        self.assertEqual(db.rows[0][4:6], (0, 20010101))
        self.assertEqual(db.rows[1], stock('600002'))
        self.assertEqual(db.rows[2], stock('600003', "O'Brien"))

    def test_fund_only_and_conflicting_input(self):
        db = Client(stock('600000'), stock('510050', kind=5))
        self.funds.return_value = [dict(code='510050', name=name) for name in ['a', 'b', 'a']]
        self.funds.return_value.extend([dict(code='510501', name='x')] * 2)
        self.assertEqual(ch.import_stock_name(db, None, 'SH', ['fund']), 1)
        self.stocks.assert_not_called()
        self.assertEqual(db.changes, [])
        self.assertEqual(len(db.rows), 3)

    def test_duplicates_are_untouched_before_other_updates(self):
        old = stock('600000')
        db = Client(old, old, stock('600001'), stock('600001', kind=2), stock('600002'))
        self.stocks.return_value = [dict(code=row[1], name='changed') for row in db.rows]
        ch.import_stock_name(db, None, 'SH')
        self.assertEqual(db.changes, ['600002'])
        self.assertGreaterEqual(self.warn.call_count, 2)

    def test_index_reactivation_keeps_start_and_skips_duplicates(self):
        old = stock('000001', kind=2, valid=0)
        db = Client(old, old, stock('000002', kind=2, valid=0), stock('600000'))
        self.indices.return_value = [dict(market_code='SH' + code, name='index')
                                     for code in ['000001', '000002', '000003', '600000']]
        ch.import_index_name(db)
        self.assertEqual(db.changes, ['000002'])
        self.assertEqual(db.rows[2], stock('000002', 'index', 2))
        self.assertEqual(db.rows[-1][1], '000003')

    def test_update_not_applied(self):
        db = Client(stock('600000'))
        db.apply = False
        self.stocks.return_value = [dict(code='600000', name='new')]
        with self.assertRaises(RuntimeError):
            ch.import_stock_name(db, None, 'SH')


if __name__ == '__main__':
    unittest.main()
