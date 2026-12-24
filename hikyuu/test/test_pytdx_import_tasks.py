"""Offline integration of pytdx workers, result queue, CLI and Tk progress."""
from configparser import ConfigParser
from contextlib import redirect_stdout
import datetime
import io
import queue
import socket
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import clickhouse_connect
import pandas as pd

from hikyuu.data import common, pytdx_ch_aux as aux, pytdx_ch_funds as funds
from hikyuu.data import pytdx_ch_detail, pytdx_to_clickhouse as importer
from hikyuu.gui.data import ImportPytdxToH5Task as bars
from hikyuu.gui import importdata as cli
from hikyuu.gui.data import ImportPytdxTimeToH5Task as timeline
from hikyuu.gui.data import ImportPytdxTransToH5Task as trades
from hikyuu.gui.data import UsePytdxImportToH5Thread as parent
from hikyuu.gui.threads import drain_gui_queue

if __package__:
    from . import test_pytdx_funds as fixture
else:
    import test_pytdx_funds as fixture

try:
    import tkinter  # noqa: F401
except ImportError:
    gui = None
else:
    from hikyuu.gui import HikyuuTDX as gui


class OfflineImport(unittest.TestCase):
    def mock(self, owner, key, **kw):
        ctx = patch.object(owner, key, **kw)
        self.addCleanup(ctx.stop)
        return ctx.start()

    def setUp(self):
        self.mock(datetime, 'date', new=fixture.Day)
        self.mock(socket.socket, 'connect', side_effect=AssertionError('offline only'))
        self.mock(parent, 'Queue', new=queue.Queue)
        self.mock(parent, 'g_market_list', new=['SH'])
        if gui is None:
            return
        self.mock(gui, 'can_upgrade', return_value=False)
        self.mock(gui, 'is_valid_license', return_value=False)
        self.mock(gui, 'tr', side_effect=lambda s: s)


def config(stock=True, fund=True):
    c = ConfigParser()
    c.read_dict({'quotation': dict(stock=str(stock), fund=str(fund)),
                 'ktype': {'day': 'True', 'day_start_date': '2024-04-23'},
                 'hdf5': {'enable': 'False', 'dir': '/does-not-exist'},
                 'mysql': {'enable': 'False'}, 'pytdx': {'use_tdx_number': '2'},
                 'finance': {'enable': 'False'}, 'block': {'enable': 'False'},
                 'clickhouse': {'enable': 'True', 'host': 'offline.invalid', 'http_port': '8123',
                                'usr': '', 'pwd': ''}})
    return c


def supplemental(symbol):
    if symbol == '封闭式基金':
        return fixture.sina(symbol)
    if symbol == 'ETF基金':
        return fixture.df([dict(代码='sh511880', 名称='银华日利ETF')])
    return fixture.df([dict(代码='sh501001', 名称='场内LOF')])


def ths(symbol):
    if symbol == 'ETF':
        return fixture.ths(symbol)
    return fixture.ths(symbol).query("基金代码!='501002'")


@unittest.skipIf(gui is None, 'Tk is optional on headless builders')
class Scope(OfflineImport):
    def setUp(self):
        super().setUp()
        funds._snapshot.cache_clear()
        self.addCleanup(funds._snapshot.cache_clear)
        self.mock(parent, 'apply_pytdx_setup_cmd3')
        self.mock(parent, 'clickhouse_create_database')
        self.mock(parent, 'clickhouse_import_new_holidays')
        self.index = self.mock(parent, 'clickhouse_import_index_name', return_value=1)
        self.db = fixture.Table(fixture.seed)
        self.db.close = Mock()
        self.api = Mock()
        self.mock(parent, 'TdxHq_API', return_value=self.api)
        self.mock(clickhouse_connect, 'get_client', return_value=self.db)
        self.mock(common.ak, create=True, key='fund_etf_category_sina', side_effect=supplemental)
        self.nav = self.mock(common.ak, create=True, key='fund_etf_category_ths', side_effect=ths)
        self.sse = self.mock(common.ak, create=True, key='fund_etf_scale_sse', side_effect=fixture.sse)
        self.szse = self.mock(common.ak, create=True, key='fund_etf_scale_szse', side_effect=fixture.szse)
        self.de = self.mock(common.ak, create=True, key='stock_info_sh_delist', return_value=pd.DataFrame())
        self.mock(aux, 'get_codepre_list', return_value=fixture.rules)
        self.stocks = self.mock(aux, 'get_stk_code_name_list', return_value=[dict(code='600001', name='股票')])
        self.new = parent.UsePytdxImportToH5Thread

    def invoke(self, stock=True, fund=True, fail=False):
        p = self.new(None, config(stock, fund))
        self.p = p
        self.win = Mock(escape_time=2, import_running=True)
        self.app = cli.HKUImportDataCMD()
        self.app.import_running = True
        self.msgs = []
        p.message.connect(self.msgs.append)
        p.message.connect(self.app.on_message_from_thread)
        p.message.connect(lambda m: gui.MyMainWindow.on_message_from_thread(self.win, m), threaded=True)
        p.hosts = [(0, 0, 'offline.invalid', 1, None)]
        p.init_task = lambda: None
        if fail:
            p._drain = Mock(side_effect=RuntimeError('行情子任务故障'))
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            p.run()
            drain_gui_queue()
        self.out = stdout.getvalue()
        self.display = str(self.win.import_detail_textEdit.mock_calls)
        terminal = [m for m in self.msgs if m[1] == 'THREAD']
        self.assertEqual(len(terminal), 1)
        self.assertFalse(self.win.import_running or self.app.import_running)
        return terminal[0][2]

    def test_disabled_fund_sources_never_called(self):
        self.assertEqual(self.invoke(True, 'False'), 'FINISHED')
        self.assertFalse(self.nav.called or self.sse.called or self.szse.called)
        self.assertEqual(self.p.quotations, ['stock'])

    def test_disabled_stock_sources_never_called(self):
        self.assertEqual(self.invoke('0', True), 'FINISHED')
        self.assertFalse(self.index.called or self.stocks.called or self.de.called)
        self.assertEqual(self.p.quotations, ['fund'])

    def test_empty_selection_stops_before_discovery(self):
        p = self.new(None, config('off', 'false'))
        discovery = self.mock(parent, 'search_best_tdx', return_value=[])
        messages = []
        p.message.connect(messages.append)
        p.run()
        self.assertEqual(messages[-1][2], 'FAILURE')
        self.assertIn('股票或基金', str(messages))
        self.assertFalse(discovery.called)

    def test_actual_task_construction(self):
        self.mock(parent, 'search_best_tdx', return_value=[(0, 0, 'offline.invalid', 1, None)])
        worker = self.mock(parent, 'ImportPytdxToH5')
        self.mock(parent, 'ImportZhBond10Task')
        p = self.new(None, config(True, 'no'))
        p.init_task()
        self.assertEqual(worker.call_args.args[5], ['stock'])

    def test_normal_mixed_success(self):
        self.assertEqual(self.invoke(), 'FINISHED')
        self.assertFalse(self.app.failed)
        self.assertIn('导入完毕', self.display)
        self.assertEqual(self.nav.call_count, 2)
        self.assertEqual(self.db.writes, [])

    def test_failed_catalog_no_false_success(self):
        self.nav.side_effect = AttributeError('no attribute')
        self.sse.side_effect = AttributeError('no attribute')
        self.assertEqual(self.invoke(), 'PARTIAL')
        self.assertTrue(self.app.failed)
        for output in (self.out, self.display):
            self.assertIn('同花顺ETF', output)
            self.assertIn('上交所ETF', output)
            self.assertIn('部分完成', output)
            self.assertNotIn('导入完毕', output)
        self.assertIn('部分完成', str(self.win.hdf5_weight_label.mock_calls))
        self.assertEqual(self.db.writes, [])

    def test_source_outage_with_no_active_funds_visible(self):
        self.db.rows = {'600001': fixture.stock}
        self.nav.side_effect = TimeoutError
        self.assertEqual(self.invoke(), 'PARTIAL')
        self.assertIn('同花顺LOF', self.out)

    def test_pending_visible_without_reactivation(self):
        self.db.rows['510010'] = fixture.security('510010', '治理ETF', 5, 0)
        self.assertEqual(self.invoke(), 'PARTIAL')
        for text in (self.out, self.display):
            self.assertIn('510010', text)
            self.assertIn('待复核', text)
        self.assertEqual(self.db.writes, [])

    def test_missing_active_stays_active(self):
        self.db.rows['510020'] = fixture.security('510020', '原有基金', 5)
        self.assertEqual(self.invoke(), 'PARTIAL')
        self.assertIn('510020', self.out)
        self.assertEqual(self.db.writes, [])

    def test_empty_stock_feed_does_not_hide_funds(self):
        self.stocks.return_value = []
        self.assertEqual(self.invoke(), 'PARTIAL')
        self.assertIn('股票名单', self.out)
        self.assertEqual(self.nav.call_count, 2)
        self.assertEqual(self.db.writes, [])

    def test_missing_stock_without_delist_is_not_deleted(self):
        self.db.rows['600002'] = fixture.security('600002', '原有股票', 1)
        self.assertEqual(self.invoke(), 'PARTIAL')
        self.assertIn('600002', self.out)
        self.assertEqual(self.db.writes, [])

    def test_missing_stock_with_delist_unchanged_behavior(self):
        self.db.rows['600002'] = fixture.security('600002', '原有股票', 1)
        self.de.return_value = fixture.df([dict(公司代码='600002', 公司简称='原有股票')])
        self.assertEqual(self.invoke(), 'FINISHED')
        self.assertEqual(self.db.rows['600002'][4], 0)

    def test_index_directory_unavailable(self):
        self.index.return_value = 0
        self.assertEqual(self.invoke(), 'PARTIAL')
        self.assertIn('指数名单', self.out)

    def test_api_closed_and_database_error_propagates(self):
        self.db.query = Mock(side_effect=RuntimeError('模拟查询失败'))
        self.assertEqual(self.invoke(), 'FAILURE')
        self.db.close.assert_called_once()
        self.api.disconnect.assert_called_once()

    def test_subtask_failure_takes_precedence(self):
        self.nav.side_effect = TimeoutError
        self.assertEqual(self.invoke(fail=True), 'FAILURE')
        self.assertIn('行情子任务故障', self.out)
        self.assertIn('同花顺', self.out)

    def test_second_market_same_failed_catalog_does_not_refetch(self):
        self.nav.side_effect = TimeoutError
        self.assertEqual(self.invoke(), 'PARTIAL')
        self.assertEqual(self.invoke(), 'PARTIAL')
        self.assertEqual(self.nav.call_count, 2)

    def test_import_cli_nonzero_exit_if_partial(self):
        def emit(instance):
            instance.on_message_from_thread(['HDF5_IMPORT', 'THREAD', 'PARTIAL', '基金名单待核实'])
        self.mock(cli.HKUImportDataCMD, 'start_import_data', new=emit)
        s = io.StringIO()
        with redirect_stdout(s):
            self.assertNotEqual(cli.main(), 0)
        self.assertIn('部分完成', s.getvalue())


t0 = int(datetime.datetime(2024, 4, 24, tzinfo=datetime.timezone(datetime.timedelta(hours=8))).timestamp())
fund = ('SH', '501001', 1, 4)
stock = ('SH', '600001', 1, 1)
paused = ('SH', '600002', 0, 1)


class DetailStore:
    def __init__(self):
        self.commands = []
        self.rows = []
        self.names = [stock]
        self.volumes = [(20240424, 1200)]
        self.dups = []
        self.recheck = []
        self.last = t0-86400+54000
        self.closed = False

    def query(self, q, **kw):
        if 'stock' in q:
            out = self.names
        elif 'day_k' in q and 'toString(code)' in q:
            assert '600001' in q and kw['settings']['readonly'] == 1
            out = self.recheck
        elif 'day_k' in q:
            assert '600001' in q or '501001' in q
            out = self.volumes
        else:
            out = self.dups
        return SimpleNamespace(result_rows=out)

    def command(self, q, **kw):
        if q.startswith("select toUInt32(max(date)) from"):
            return self.last
        self.commands.append(q)

    def close(self):
        self.closed = True

    def create_insert_context(self, table, data):
        return table, list(data)

    def insert(self, context, **kw):
        self.rows += context[1]


def tl(n=240):
    return [dict(price=3.25, vol=4) for _ in range(n)]


def ts(t='15:00'):
    return dict(price=3.25, vol=3, time=t, buyorsell=1)


@unittest.skipIf(gui is None, 'Tk is optional on headless builders')
class Detail(OfflineImport):
    def setUp(self):
        super().setUp()
        self.mock(pytdx_ch_detail, "audit")
        self.db = DetailStore()
        self.api = SimpleNamespace(
            get_history_minute_time_data=Mock(return_value=tl()),
            get_history_transaction_data=Mock(side_effect=[[ts('09:25'), ts()], []]),
            connect=Mock(return_value=True), disconnect=Mock(), close=Mock(), client=Mock(),
            ip='offline.invalid', port=7709, auto_retry=False)
        self.client = self.mock(clickhouse_connect, 'get_client', return_value=self.db)
        for lib in (timeline, trades):
            self.mock(lib, 'apply_pytdx_setup_cmd3')
            self.mock(lib, 'capture_multiprocess_all_logger')
            self.mock(lib, 'TdxHq_API', return_value=self.api)

    def execute(self, k, simulate=None):
        c = parent.UsePytdxImportToH5Thread(None, config())
        worker = timeline.ImportPytdxTimeToH5 if k == 'TIME' else trades.ImportPytdxTransToH5
        self.work = worker(None, c.queue, c.config, 'SH', ['stock', 'fund'], 'offline.invalid', 7709, '', 1)
        c.tasks = [self.work]
        cmd = cli.HKUImportDataCMD()
        cmd.import_running = True
        win = Mock(escape_time=1, import_running=True)
        self.msg = []
        c.message.connect(self.msg.append)
        c.message.connect(cmd.on_message_from_thread)
        c.message.connect(lambda m: gui.MyMainWindow.on_message_from_thread(win, m), threaded=True)

        def run():
            if simulate is None:
                self.work()
            else:
                for event in simulate:
                    c.queue.put(event)
            c._drain()
        c._run = run
        c.init_task = lambda: None
        output = io.StringIO()
        with redirect_stdout(output):
            c.run()
            drain_gui_queue()
        self.text = output.getvalue()
        ends = [m for m in self.msg if m[1] == 'THREAD']
        self.assertEqual(len(ends), 1)
        self.assertFalse(cmd.import_running or win.import_running)
        failed = ends[0][2] == 'FAILURE'
        self.assertEqual(cmd.failed, failed)
        self.assertEqual(cmd.progress[k] == 100, not failed)
        if simulate is None:
            self.assertEqual(self.work.status, 'failed' if failed else 'finished')
        if failed:
            self.assertNotIn('FINISHED', str(self.msg))
            self.assertIn('导入失败', str(win.hdf5_weight_label.mock_calls))
        self.assertNotIn('SENSITIVE', self.text)
        return failed

    def fails(self, k):
        self.assertTrue(self.execute(k))
        self.assertTrue(self.db.closed)
        self.assertEqual(self.db.rows, [])
        self.assertEqual(self.db.commands, [])

    def test_time_valid(self):
        self.assertFalse(self.execute('TIME'))
        self.assertEqual(len(self.db.rows), 240)
        self.assertEqual([r[2] for r in self.db.rows], [t0+(b+i)*60 for b in (570, 780) for i in range(120)])
        self.assertEqual(self.db.commands, [])

    def test_trans_valid(self):
        self.assertFalse(self.execute('TRANS'))
        self.assertEqual(len(self.db.rows), 2)
        self.assertEqual(self.db.commands, [])

    def test_trans_transport_first(self):
        self.api.get_history_transaction_data.side_effect = [None]
        self.fails('TRANS')
        self.assertIn('600001', self.text)
        self.assertEqual(self.api.get_history_transaction_data.call_count, 1)

    def test_lost_continuation(self):
        self.api.get_history_transaction_data.side_effect = [[ts()], None]
        self.fails('TRANS')
        self.assertEqual(self.api.get_history_transaction_data.call_count, 2)

    def test_ticks_empty_day_traded(self):
        self.api.get_history_transaction_data.side_effect = [[]]
        self.fails('TRANS')
        self.assertIn('600001', self.text)
        self.assertIn('20240424', self.text)

    def test_ticks_empty_day_zero(self):
        self.db.volumes = [(20240424, 0)]
        self.api.get_history_transaction_data.side_effect = [[]]
        self.assertFalse(self.execute('TRANS'))
        self.assertIn('空返回', self.text)
        self.assertEqual(self.db.rows, [])

    def test_daily_arrives_after_trans(self):
        self.db.volumes = []
        self.db.recheck = [('600001', 1200)]
        self.api.get_history_transaction_data.side_effect = [[]]
        self.fails('TRANS')
        self.assertIn('600001', self.text)
        self.assertIn('20240424', self.text)
        self.assertEqual(self.api.get_history_transaction_data.call_count, 1)

    def test_daily_arrives_after_time(self):
        self.db.volumes = []
        self.db.recheck = [('600001', 1200)]
        self.api.get_history_minute_time_data.return_value = []
        self.fails('TIME')
        self.assertEqual(self.api.get_history_minute_time_data.call_count, 1)

    def test_late_zero(self):
        self.db.volumes = []
        self.db.recheck = [('600001', 0)]
        self.api.get_history_transaction_data.side_effect = [[]]
        self.assertFalse(self.execute('TRANS'))
        self.assertEqual(self.client.call_count, 2)

    def test_invalid_receipt(self):
        msg = dict(ok=True, written=0, pending=[(20240424, '600001 or 1=1')])
        self.assertTrue(self.execute('TRANS', [['IMPORT_TRANS', 'SH', 'TRANS', None, msg]]))
        self.assertFalse(self.client.called)

    def test_invalid_chronology(self):
        self.api.get_history_transaction_data.side_effect = [[ts('14:59')], [ts('15:00')], []]
        self.fails('TRANS')

    def test_disconnected_stream_replaced_before_next_symbol(self):
        self.db.names = [stock, fund]
        old = self.api.client

        def connected(*a):
            self.api.client = Mock()
            return True
        self.api.connect.side_effect = lambda *args: True if self.api.connect.call_count == 1 else connected(*args)
        self.api.get_history_minute_time_data.side_effect = [None, tl()]
        self.assertTrue(self.execute('TIME'))
        self.assertEqual(len(self.db.rows), 240)
        self.assertEqual({r[1] for r in self.db.rows}, {'501001'})
        self.assertEqual(self.api.connect.call_count, 2)
        old.close.assert_called_once()
        self.assertEqual(self.api.get_history_minute_time_data.call_count, 2)

    def test_no_data_nontrading_day(self):
        self.db.volumes = []
        self.api.get_history_minute_time_data.return_value = []
        self.assertFalse(self.execute('TIME'))
        self.assertIn('空返回', self.text)

    def test_time_short(self):
        self.api.get_history_minute_time_data.return_value = tl(239)
        self.fails('TIME')
        self.assertIn('239', self.text)

    def test_time_wrong_record(self):
        self.api.get_history_minute_time_data.return_value[20].pop('price')
        self.fails('TIME')

    def test_time_timeout(self):
        self.api.get_history_minute_time_data.side_effect = TimeoutError('SENSITIVE')
        self.fails('TIME')
        self.assertIn('TimeoutError', self.text)

    def test_lost_response_no_new_request(self):
        self.db.names = [stock, fund]
        self.api.get_history_minute_time_data.side_effect = [None, tl()]
        self.api.connect.side_effect = [True, False]
        self.fails('TIME')
        self.assertEqual(self.api.get_history_minute_time_data.call_count, 1)

    def test_fund_only_no_trans(self):
        self.db.names = [fund]
        self.assertFalse(self.execute('TRANS'))
        self.assertFalse(self.api.get_history_transaction_data.called)
        self.assertEqual(self.db.commands, [])

    def test_wrong_exchange(self):
        self.db.names = [('SZ', '000001', 1, 1)]
        self.fails('TIME')
        self.assertFalse(self.api.get_history_minute_time_data.called)

    def test_zero_update(self):
        self.db.last = t0+54000
        self.assertFalse(self.execute('TIME'))
        self.assertFalse(self.api.get_history_minute_time_data.called)
        self.assertEqual(self.db.commands, [])

    def test_wrong_identity(self):
        self.api.get_history_minute_time_data.return_value[3].update(code='600002')
        self.fails('TIME')

    def test_bad_trade(self):
        self.api.get_history_transaction_data.side_effect = [[ts(), dict(ts(), vol=-1)], []]
        self.fails('TRANS')

    def test_missing_first_connection(self):
        self.api.connect.return_value = False
        self.fails('TRANS')
        self.assertFalse(self.api.get_history_transaction_data.called)

    def test_bad_final_write(self):
        self.db.insert = Mock(side_effect=RuntimeError("SENSITIVE"))
        self.fails('TIME')

    def test_old_receipt_not_success(self):
        self.assertTrue(self.execute('TIME', [['IMPORT_TIME', 'SH', 'TIME', None, 0]]))

    def test_wrong_task(self):
        self.assertTrue(self.execute('TIME', [['IMPORT_TRANS', 'SH', 'TIME', None, dict(ok=True, written=0)]]))

    def test_duplicate_no_blanket_dedup(self):
        self.db.dups = [('600001', 1, 1)]
        self.assertTrue(self.execute('TIME'))
        self.assertFalse(self.db.commands)

    def test_other_duplicate_untouched(self):
        self.db.dups = [('600003', 1, 1)]
        self.assertFalse(self.execute('TIME'))
        self.assertFalse(self.db.commands)

    def test_close_failure(self):
        self.api.close.side_effect = OSError("SENSITIVE")
        self.assertTrue(self.execute('TRANS'))
        self.assertTrue(self.db.closed)

    def test_receipt_open_failure(self):
        self.client.side_effect = ConnectionError("SENSITIVE")
        self.assertTrue(self.execute('TIME'))
        self.assertIn('连接行情库', self.text)

    def test_inactive_preserved(self):
        self.db.names = [paused, stock]
        self.assertFalse(self.execute('TIME'))
        self.assertEqual(self.api.get_history_minute_time_data.call_count, 1)


class BarTask(OfflineImport):
    def setUp(self):
        super().setUp()
        self.mock(bars, 'capture_multiprocess_all_logger')
        self.mock(bars, 'apply_pytdx_setup_cmd3')
        self.mock(importer.checks, 'audit')
        self.mock(importer, 'guess_1min_n_step', return_value=(0, 800))
        self.mock(importer, 'get_stock_list', return_value=[stock])
        self.api = SimpleNamespace(connect=Mock(return_value=True), close=Mock(), disconnect=Mock(),
                                   client=Mock(), get_security_bars=Mock())
        self.mock(bars, 'TdxHq_API', return_value=self.api)
        self.db = Mock()
        self.db.query.return_value = SimpleNamespace(result_rows=[])
        self.mock(clickhouse_connect, 'get_client', return_value=self.db)
        self.thread = parent.UsePytdxImportToH5Thread(None, config())
        self.job = bars.ImportPytdxToH5(None, self.thread.queue, self.thread.config, 'SH', '1MIN', ['stock'],
                                        'offline.invalid', 7709, '', 202404230000)
        self.thread.tasks = [self.job]
        self.output = []
        self.thread.message.connect(self.output.append)
        self.cmd = cli.HKUImportDataCMD()
        self.cmd.import_running = True
        self.thread.message.connect(self.cmd.on_message_from_thread)

    def run_job(self):
        self.thread.init_task = self.job
        self.thread._run = self.thread._drain
        with redirect_stdout(io.StringIO()):
            self.thread.run()
        self.assertFalse(self.cmd.import_running)
        self.db.close.assert_called_once()
        self.api.close.assert_called_once()

    def test_rejected_page_reports_failure_without_100_percent(self):
        self.api.get_security_bars.return_value = None
        self.run_job()
        self.assertTrue(self.cmd.failed)
        self.assertEqual(self.output[-1][2], 'FAILURE')
        self.assertLess(self.cmd.progress['1MIN'], 100)
        self.db.insert.assert_not_called()

    def test_completion_is_reported_after_write_and_cleanup(self):
        self.api.get_security_bars.return_value = [
            dict(year=2024, month=4, day=24, hour=9, minute=31, open=2, high=2, low=2, close=2, amount=0, vol=0)]
        self.db.close.side_effect = lambda: self.assertLess(self.cmd.progress['1MIN'], 100)
        self.run_job()
        self.db.insert.assert_called_once()
        self.assertFalse(self.cmd.failed)
        self.assertEqual(self.output[-1][2], 'FINISHED')
        self.assertEqual(self.cmd.progress['1MIN'], 100)

    def test_close_error_cannot_pass(self):
        self.api.get_security_bars.return_value = []
        self.db.close.side_effect = OSError("private detail")
        self.run_job()
        self.assertTrue(self.cmd.failed)
        self.assertLess(self.cmd.progress['1MIN'], 100)
        self.assertNotIn('private detail', str(self.output))
