"""Offline directory reconciliation with partial AKShare responses."""
import datetime
import re
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import pandas as pd

from hikyuu.data import common, pytdx_ch_aux as aux, pytdx_ch_funds as funds
from hikyuu.data import pytdx_to_clickhouse as importer


class Day(datetime.date):
    @classmethod
    def today(cls):
        return cls(2024, 4, 24)


def security(code, name, kind, valid=1):
    return ("SH", code, name, kind, valid, 20180315, 99999999 if valid else 20240101)


def df(rows):
    return pd.DataFrame.from_records(rows)


stock = security("600001", "股票", 1)
etf = security("510010", "治理ETF", 5)
lof = security("501001", "场内LOF", 4)
closed = security("508610", "产业园REIT", 4)
inactive = security("501002", "历史基金", 4, 0)
seed = [stock, etf, lof, closed, inactive]
rules = [('51', 5), ('53', 5), ('50', 4), ('60', 1)]
day23 = Day(2024, 4, 23)


class Table:
    def __init__(self, rows):
        self.rows = {r[1]: r for r in rows}
        self.writes = []

    def query(self, sql, parameters=None):
        if parameters:
            return SimpleNamespace(result_rows=[self.rows[parameters['code']][2:]])
        assert "hku_base.stock" in sql and "market='SH'" in sql, sql
        types = [int(k) for k in re.findall(r'\d+', sql.split('type in ')[-1])]
        return SimpleNamespace(result_rows=[r for r in self.rows.values() if r[3] in types])

    def command(self, sql, parameters, settings):
        assert sql.startswith("ALTER TABLE hku_base.stock UPDATE")
        assert settings['mutations_sync'] == 1
        code = parameters['code']
        self.writes.append(('update', code))
        self.rows[code] = tuple(parameters[k] for k in ('market', 'code', 'name', 'kind', 'valid', 'start', 'end'))

    def create_insert_context(self, **kw):
        assert (kw['database'], kw['table']) == ('hku_base', 'stock')
        return kw['data']

    def insert(self, context):
        for r in context:
            assert r[1] not in self.rows, r
            self.writes.append(('insert', r[1]))
            self.rows[r[1]] = tuple(r)


def ths(symbol):
    codes = [('510010', '股票指数基金'), ('159001', '深ETF')] if symbol == 'ETF' else [
        ('501001', '基金LOF'), ('501002', '已停止上市的净值'), ('160001', '深LOF')]
    return df([{'基金代码': k, '基金名称': n, '最新-交易日': day23} for k, n in codes])


def sse(date='20250115'):
    return df([{'基金代码': '510010', '基金简称': '治理ETF', '统计日期': day23}])


def sina(symbol):
    if symbol == '封闭式基金':
        return df([{'代码': 'sh508610', '名称': '产业园REIT'}, {'代码': 'sz180101', '名称': '深REIT'}])
    return pd.DataFrame()


def szse():
    return df([{'基金代码': '159001', '基金简称': '深ETF', '上市日期': day23, '基金类别': 'ETF'},
               {'基金代码': '160001', '基金简称': '深LOF', '上市日期': day23, '基金类别': 'LOF'}])


class FundDirectory(unittest.TestCase):
    def mock(self, obj, attr, **kw):
        p = patch.object(obj, attr, create=True, **kw)
        self.addCleanup(p.stop)
        return p.start()

    def setUp(self):
        funds._snapshot.cache_clear()
        self.addCleanup(funds._snapshot.cache_clear)
        self.mock(datetime, 'date', new=Day)
        self.db = Table(seed)
        self.sse = self.mock(common.ak, 'fund_etf_scale_sse', side_effect=sse)
        self.ths = self.mock(common.ak, 'fund_etf_category_ths', side_effect=ths)
        self.sina = self.mock(common.ak, 'fund_etf_category_sina', side_effect=sina)
        self.szse = self.mock(common.ak, 'fund_etf_scale_szse', side_effect=szse)
        self.mock(common.ak, 'stock_info_sh_delist', return_value=pd.DataFrame())
        self.mock(aux, 'get_codepre_list', return_value=rules)
        self.stocks = self.mock(aux, 'get_stk_code_name_list', side_effect=lambda market: [
                                dict(code='600001', name='股票')])
        self.warn = self.mock(aux, 'hku_warn')
        self.errors = self.mock(aux, 'hku_error')

    def run_case(self, scope=None):
        return importer.import_stock_name(self.db, None, 'SH', scope or ['stock', 'fund'])

    def test_existing_funds_survive_missing_endpoints(self):
        self.ths.side_effect = AttributeError("fund_etf_category_ths")
        self.sse.side_effect = AttributeError("fund_etf_scale_sse")
        self.run_case()
        self.assertTrue(self.errors.called or self.warn.called)
        self.assertEqual(self.db.writes, [])

    def test_complete_outage(self):
        for f in (self.ths, self.sse, self.szse, self.sina):
            f.side_effect = TimeoutError()
        self.run_case()
        self.assertEqual(self.db.writes, [])

    def test_all_empty(self):
        for f in (self.ths, self.sse, self.szse, self.sina):
            f.side_effect = lambda *a, **k: pd.DataFrame()
        self.run_case()
        self.assertEqual(self.db.writes, [])

    def test_failed_lof_is_not_delisting(self):
        self.ths.side_effect = lambda symbol: ths(symbol) if symbol == 'ETF' else df([{'字段已变': 1}])
        self.run_case()
        self.assertEqual(self.db.rows[lof[1]], lof)
        self.assertEqual(self.db.rows[inactive[1]], inactive)

    def test_short_complete_looking_list_cannot_remove_existing(self):
        more = security('510021', '保留', 5)
        self.db = Table(seed+[more])
        self.run_case()
        self.assertEqual(self.db.rows[more[1]], more)
        self.assertTrue(self.warn.called)

    def test_unlisted_nav_does_not_reactivate_or_create(self):
        self.db = Table(seed)
        self.ths.side_effect = lambda symbol: pd.concat([ths(symbol), df([{
            '基金代码': '501078', '基金名称': '未上市仅有净值', '最新-交易日': day23}])], ignore_index=True)
        self.run_case()
        self.assertEqual(self.db.rows[inactive[1]], inactive)
        self.assertNotIn("501078", self.db.rows)

    def test_unavailable_fund_sources_do_not_block_stock_name(self):
        self.stocks.side_effect = lambda m: [dict(code='600001', name='更名')]
        self.ths.side_effect = TimeoutError()
        self.sse.side_effect = TimeoutError()
        self.run_case()
        self.assertEqual(self.db.rows['600001'][2], '更名')
        self.assertEqual(set(k for _, k in self.db.writes), {'600001'})

    def test_stock_only(self):
        self.run_case(['stock'])
        self.assertFalse(self.ths.called or self.sse.called)
        self.assertEqual(self.db.writes, [])

    def test_fund_only(self):
        self.run_case(['fund'])
        self.assertIn(etf[1], self.db.rows)
        self.assertFalse(self.stocks.called)
        self.assertNotIn('600001', [k for _, k in self.db.writes])

    def test_date_and_cache(self):
        funds.get_listed_funds("SH")
        funds.get_listed_funds("SZ")
        funds.get_listed_funds("SH")
        self.sse.assert_called_once_with(date="20240423")
        self.assertEqual(self.ths.call_count, 2)

    def test_stale_sse_does_not_add(self):
        self.sse.side_effect = lambda **kw: df([dict(基金代码='510999', 基金简称='旧数据', 统计日期=Day(2023, 1, 15))])
        self.run_case()
        self.assertNotIn('510999', self.db.rows)

    def test_positive_listing_new_etf(self):
        self.sse.side_effect = lambda **kw: df([dict(基金代码='510999', 基金简称='交易所ETF', 统计日期=day23)])
        self.ths.side_effect = lambda symbol: pd.concat([ths(symbol), df([{
            '基金代码': '510999', '基金名称': '交易所ETF', '最新-交易日': day23}])], ignore_index=True)
        self.assertEqual(self.run_case(), 1)
        self.assertEqual(self.db.rows['510999'][2:5], ('交易所ETF', 5, 1))

    def test_suspended_scale_only_is_not_a_new_listing(self):
        self.sse.side_effect = lambda **kw: df([dict(基金代码='530080', 基金简称='停牌ETF', 统计日期=day23)])
        self.run_case()
        self.assertNotIn('530080', self.db.rows)

    def test_suspension_and_old_directory_are_not_eligibility(self):
        self.sse.side_effect = lambda **kw: df([dict(基金代码='512970', 基金简称='测试ETF', 统计日期=day23)])
        rows = funds.get_listed_funds('SH')
        self.assertNotIn('512970', [r['code'] for r in rows])

    def test_future_sz_listing_excluded(self):
        self.szse.side_effect = lambda: df([dict(基金代码='159001', 基金简称='未上市', 上市日期=Day(2025, 1, 4), 基金类别='ETF')])
        self.assertNotIn('159001', [r['code'] for r in funds.get_listed_funds('SZ')])

    def test_unsafe_rows(self):
        self.sse.side_effect = lambda **kw: df([dict(基金代码=code, 基金简称=name, 统计日期=day23) for code, name in [
            ('159003', '错市场'), ('51000', '错代码'), ('510098', None), ('510099', ' '), ('600001', '错误的股票名称'),
            ("510'88", '错代码'), ('510097', '冲突甲'), ('510097', '冲突乙')]])
        self.run_case()
        self.assertEqual(set(self.db.rows), set(r[1] for r in seed))
        self.assertEqual(self.db.rows['600001'], stock)

    def test_not_using_delisted_stock_filter_for_funds(self):
        self.mock(common.ak, 'stock_info_sh_delist', return_value=df([{'公司代码': etf[1], '公司简称': etf[2]}]))
        self.run_case()
        self.assertEqual(self.db.rows[etf[1]], etf)

    def test_failed_update_never_deletes_a_security(self):
        self.stocks.side_effect = lambda market: [dict(code=stock[1], name="updated")]
        with patch.object(self.db, 'command', side_effect=RuntimeError("interrupted")) as update:
            # hku_catch(re_raise=True) wraps the original failure in Exception.
            with self.assertRaisesRegex(Exception, "RuntimeError: interrupted"):
                self.run_case()
            self.assertTrue(update.call_args.args[0].startswith('ALTER TABLE'))
        self.assertEqual(self.db.rows[stock[1]], stock)
        self.assertEqual(self.db.writes, [])

    def test_existing_index_preserves_start_date(self):
        index = security("000001", "old", 2, 0)
        self.db = Table([index])
        self.mock(aux, 'get_index_code_name_list', return_value=[dict(market_code='SH000001', name="new")])
        replies = [SimpleNamespace(result_rows=[index]),
                   SimpleNamespace(result_rows=[("new", 2, 1, index[5], 99999999)])]
        with patch.object(self.db, 'query', side_effect=replies):
            self.assertEqual(importer.import_index_name(self.db), 1)
        self.assertEqual(self.db.rows[index[1]][5], index[5])
        self.assertEqual(self.db.writes, [('update', index[1])])
