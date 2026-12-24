# coding:utf-8
#
# The MIT License (MIT)
#
# Copyright (c) 2010-2017 fasiondog/hikyuu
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

import sqlite3
import datetime
import mysql.connector
import queue
from multiprocessing import Queue, Process
from hikyuu.gui.threads import HkuThread, MessageSignal
from hikyuu.gui.i18n import tr
from hikyuu.gui.data.ImportWeightToSqliteTask import ImportWeightToSqliteTask
from hikyuu.gui.data.ImportPytdxToH5Task import ImportPytdxToH5
from hikyuu.gui.data.ImportPytdxTransToH5Task import ImportPytdxTransToH5
from hikyuu.gui.data.ImportPytdxTimeToH5Task import ImportPytdxTimeToH5
from hikyuu.gui.data.ImportHistoryFinanceTask import ImportHistoryFinanceTask
from hikyuu.gui.data.ImportBlockInfoTask import ImportBlockInfoTask
from hikyuu.gui.data.ImportZhBond10Task import ImportZhBond10Task
from pytdx.hq import TdxHq_API
from hikyuu.data.common_pytdx import search_best_tdx, apply_pytdx_setup_cmd3

from hikyuu.data.common import MARKET, g_market_list
from hikyuu.util import hku_catch, hku_check
from hikyuu.data.common_sqlite3 import import_new_holidays as sqlite_import_new_holidays
from hikyuu.data.common_sqlite3 import create_database as sqlite_create_database
from hikyuu.data.pytdx_to_h5 import import_index_name as sqlite_import_index_name
from hikyuu.data.pytdx_to_h5 import import_stock_name as sqlite_import_stock_name
from hikyuu.data.common_mysql import create_database as mysql_create_database
from hikyuu.data.common_mysql import import_new_holidays as mysql_import_new_holidays
from hikyuu.data.pytdx_to_mysql import import_index_name as mysql_import_index_name
from hikyuu.data.pytdx_to_mysql import import_stock_name as mysql_import_stock_name

from hikyuu.data.common_clickhouse import create_database as clickhouse_create_database
from hikyuu.data.common_clickhouse import import_new_holidays as clickhouse_import_new_holidays
from hikyuu.data.pytdx_to_clickhouse import import_index_name as clickhouse_import_index_name
from hikyuu.data.pytdx_to_clickhouse import import_stock_name as clickhouse_import_stock_name

from hikyuu.util.mylog import class_logger


class UsePytdxImportToH5Thread(HkuThread):
    def __init__(self, parent, config):
        super().__init__()
        self.message = MessageSignal()
        self.parent = parent
        self.log_queue = parent.mp_log_q if parent is not None else None
        self.config = config
        self.msg_name = 'HDF5_IMPORT'

        self.process_list = []
        self.hosts = []
        self.tasks = []

        self.quotations = [kind for kind in ('stock', 'fund')
                           if self.config.getboolean('quotation', kind, fallback=False)]
        self.directory_issues = []

        self.queue = Queue()

    def __del__(self):
        self._terminate_processes()

    def _on_terminate(self):
        self._terminate_processes()

    def _terminate_processes(self):
        for p in getattr(self, 'process_list', []):
            if p.is_alive():
                p.terminate()

    def send_message(self, msg):
        self.message.emit([self.msg_name] + msg)

    def init_task(self):
        config = self.config
        # An empty scope means every category to get_stktype_list. Do not
        # hand it to a quotation task if both boxes were explicitly disabled.
        if not self.quotations and any(config.getboolean('ktype', key, fallback=False)
                                       for key in ('day', 'min', 'min5', 'time', 'trans')):
            raise ValueError("请至少选择股票或基金，未发起行情请求")
        dest_dir = config['hdf5']['dir']

        self.tasks = []
        if self.config.getboolean('finance', 'enable', fallback=True):
            self.tasks.append(
                ImportHistoryFinanceTask(self.log_queue, self.queue, self.config, dest_dir))

        if self.config.getboolean('block', 'enable', fallback=True):
            self.tasks.append(ImportBlockInfoTask(self.log_queue, self.queue,
                                                  self.config))  # '概念板块', '地域板块',

        self.tasks.append(ImportZhBond10Task(self.log_queue, self.queue, self.config))

        task_count = 0
        market_count = len(g_market_list)
        if self.config.getboolean('ktype', 'day', fallback=False):
            task_count += market_count
        if self.config.getboolean('ktype', 'min5', fallback=False):
            task_count += market_count
        if self.config.getboolean('ktype', 'min', fallback=False):
            task_count += market_count
        if self.config.getboolean('ktype', 'trans', fallback=False):
            task_count += market_count
        if self.config.getboolean('ktype', 'time', fallback=False):
            task_count += market_count
        if self.config.getboolean('weight', 'enable', fallback=False):
            task_count += (market_count*2)

        self.logger.info('搜索通达信服务器')
        self.send_message(['INFO', tr('搜索通达信服务器')])
        self.hosts = search_best_tdx()
        hku_check(self.hosts, tr('无法连接通达信行情服务器！请检查网络设置！'))

        if task_count == 0:
            self.send_message(['INFO', tr('未选择需要导入的行情数据！')])
            return

        use_tdx_number = min(
            task_count, len(self.hosts),
            self.config.getint('pytdx', 'use_tdx_number', fallback=10))
        split = task_count // use_tdx_number
        use_hosts = []
        for i in range(use_tdx_number):
            for j in range(split):
                use_hosts.append((self.hosts[i][2], self.hosts[i][3], self.hosts[i][4]))
        if len(use_hosts) < task_count:
            for i in range(task_count - len(use_hosts)):
                use_hosts.insert(0, (self.hosts[0][2], self.hosts[0][3], self.hosts[0][4]))
        # for i in range(len(use_hosts)):
        #     print(i, use_hosts[i])

        cur_host = 0

        # 以下按数据量从大到小依次使用速度从高到低的TDX服务器
        if self.config.getboolean('ktype', 'min5', fallback=False):
            start_date = datetime.datetime.strptime(
                config['ktype']['min5_start_date'], '%Y-%m-%d').date()
            for market in g_market_list:
                self.tasks.append(
                    ImportPytdxToH5(
                        self.log_queue, self.queue, self.config, market,
                        '5MIN', self.quotations, use_hosts[cur_host][0],
                        use_hosts[cur_host][1], dest_dir,
                        start_date.year * 100000000 +
                        start_date.month * 1000000 + start_date.day * 10000,
                        use_hosts[cur_host][2]))
                cur_host += 1

        if self.config.getboolean('ktype', 'day', fallback=False):
            start_date = datetime.datetime.strptime(
                config['ktype']['day_start_date'], '%Y-%m-%d').date()
            for market in g_market_list:
                self.tasks.append(
                    ImportPytdxToH5(
                        self.log_queue, self.queue, self.config, market, 'DAY',
                        self.quotations, use_hosts[cur_host][0],
                        use_hosts[cur_host][1], dest_dir,
                        start_date.year * 100000000 +
                        start_date.month * 1000000 + start_date.day * 10000,
                        use_hosts[cur_host][2]))
                cur_host += 1

        if self.config.getboolean('ktype', 'trans', fallback=False):
            today = datetime.date.today()
            trans_start_date = datetime.datetime.strptime(
                config['ktype']['trans_start_date'], '%Y-%m-%d').date()
            trans_max_days = (today - trans_start_date).days + 1
            for market in g_market_list:
                self.tasks.append(
                    ImportPytdxTransToH5(self.log_queue, self.queue,
                                         self.config, market, self.quotations,
                                         use_hosts[cur_host][0],
                                         use_hosts[cur_host][1], dest_dir,
                                         trans_max_days, use_hosts[cur_host][2]))
                cur_host += 1

        if self.config.getboolean('ktype', 'min', fallback=False):
            start_date = datetime.datetime.strptime(
                config['ktype']['min_start_date'], '%Y-%m-%d').date()
            for market in g_market_list:
                self.tasks.append(
                    ImportPytdxToH5(
                        self.log_queue, self.queue, self.config, market,
                        '1MIN', self.quotations, use_hosts[cur_host][0],
                        use_hosts[cur_host][1], dest_dir,
                        start_date.year * 100000000 +
                        start_date.month * 1000000 + start_date.day * 10000,
                        use_hosts[cur_host][2]))
                cur_host += 1

        if self.config.getboolean('ktype', 'time', fallback=False):
            today = datetime.date.today()
            time_start_date = datetime.datetime.strptime(
                config['ktype']['time_start_date'], '%Y-%m-%d').date()
            time_max_days = (today - time_start_date).days + 1
            for market in g_market_list:
                self.tasks.append(
                    ImportPytdxTimeToH5(self.log_queue, self.queue,
                                        self.config, market,
                                        self.quotations,
                                        use_hosts[cur_host][0],
                                        use_hosts[cur_host][1], dest_dir,
                                        time_max_days, use_hosts[cur_host][2]))
                cur_host += 1

        if self.config.getboolean('weight', 'enable', fallback=False):
            for market in g_market_list:
                self.tasks.append(
                    ImportWeightToSqliteTask(self.log_queue, self.queue,
                                             self.config, dest_dir, market, 'weight', use_hosts[cur_host][0],
                                             use_hosts[cur_host][1], use_hosts[cur_host][2]))
                cur_host += 1
                self.tasks.append(
                    ImportWeightToSqliteTask(self.log_queue, self.queue,
                                             self.config, dest_dir, market, 'finance', use_hosts[cur_host][0],
                                             use_hosts[cur_host][1], use_hosts[cur_host][2]))
                cur_host += 1

    def run(self):
        self.directory_issues = []
        try:
            self.init_task()
            self._run()
        except Exception as e:
            self.logger.error(str(e))
            self.send_message(['THREAD', 'FAILURE', str(e)])
        else:
            if self.directory_issues:
                detail = '\n'.join(self.directory_issues)
                self.logger.warning('导入部分完成，证券名单待核实\n%s', detail)
                self.send_message(['THREAD', 'PARTIAL', detail])
            else:
                self.logger.info('导入完毕')
                self.send_message(['THREAD', 'FINISHED'])

    @hku_catch(trace=True, re_raise=True)
    def _run(self):
        # 正在导入代码表
        self.logger.info('导入股票代码表')
        self.send_message(['INFO', tr('导入股票代码表')])

        if self.config.getboolean('hdf5', 'enable', fallback=True):
            connect = sqlite3.connect("{}/stock.db".format(
                self.config['hdf5']['dir']))
            create_database = sqlite_create_database
            import_new_holidays = sqlite_import_new_holidays
            import_index_name = sqlite_import_index_name
            import_stock_name = sqlite_import_stock_name
        elif self.config.getboolean('mysql', 'enable', fallback=True):
            db_config = {
                'user': self.config['mysql']['usr'],
                'password': self.config['mysql']['pwd'],
                'host': self.config['mysql']['host'],
                'port': self.config['mysql']['port']
            }
            connect = mysql.connector.connect(**db_config)
            create_database = mysql_create_database
            import_new_holidays = mysql_import_new_holidays
            import_index_name = mysql_import_index_name
            import_stock_name = mysql_import_stock_name
        elif self.config.getboolean('clickhouse', 'enable', fallback=True):
            db_config = {
                'username': self.config['clickhouse']['usr'],
                'password': self.config['clickhouse']['pwd'],
                'host': self.config['clickhouse']['host'],
                'port': self.config['clickhouse']['http_port']
            }
            import clickhouse_connect
            connect = clickhouse_connect.get_client(**db_config)
            create_database = clickhouse_create_database
            import_new_holidays = clickhouse_import_new_holidays
            import_index_name = clickhouse_import_index_name
            import_stock_name = clickhouse_import_stock_name

        pytdx_api = None
        try:
            create_database(connect)
            apply_pytdx_setup_cmd3(self.hosts[0][4])
            pytdx_api = TdxHq_API()
            hku_check(pytdx_api.connect(self.hosts[0][2], self.hosts[0][3]),
                      "failed connect pytdx {}:{}", self.hosts[0][2], self.hosts[0][3])
            self.logger.info("导入交易所休假日历")
            import_new_holidays(connect)
            is_clickhouse = import_stock_name is clickhouse_import_stock_name
            if 'stock' in self.quotations:
                count = import_index_name(connect)
                self.logger.info("指数数量: {}".format(count))
                if is_clickhouse and not count:
                    self.directory_issues.append("指数名单不可用，保留原状态")

            for market in g_market_list:
                if not self.quotations or ('stock' not in self.quotations and market == MARKET.BJ):
                    continue
                opts = {'issues': self.directory_issues} if is_clickhouse else {}
                count = import_stock_name(connect, pytdx_api, market, self.quotations, **opts)
                if count > 0:
                    self.logger.info("{} 新增证券数: {}".format(market, count))
                    self.send_message(['INFO', tr("{} 新增证券数：{}").format(market, count)])
        finally:
            try:
                if pytdx_api is not None:
                    pytdx_api.disconnect()
            finally:
                connect.close()

        for issue in self.directory_issues:
            self.send_message(['INFO', issue])

        self.process_list.clear()
        for task in self.tasks:
            p = Process(target=task)
            self.process_list.append(p)
            p.start()

        self._drain()

    def _drain(self):
        hdf5_import_progress = {}
        trans_progress = {}
        time_progress = {}
        for market in g_market_list:
            hdf5_import_progress[market] = {'DAY': 0, '1MIN': 0, '5MIN': 0}
            trans_progress[market] = 0
            time_progress[market] = 0

        failures = []
        deferred = []
        received = set()
        data_types = (ImportPytdxToH5, ImportPytdxTimeToH5, ImportPytdxTransToH5)
        data_tasks = [t for t in self.tasks if isinstance(t, data_types)]
        tasks_by_key = {(t.task_name, t.market, t.ktype): t for t in data_tasks}
        expected = set(tasks_by_key)
        if len(expected) != len(data_tasks):
            raise RuntimeError("行情子任务重复")
        detail_progress = {'IMPORT_TIME': time_progress, 'IMPORT_TRANS': trans_progress}
        finished_count = len(self.tasks)
        market_count = len(g_market_list)

        def advance(taskname, market, kind, value):
            if taskname == 'IMPORT_KDATA':
                hdf5_import_progress[market][kind] = value
                current = sum(v[kind] for v in hdf5_import_progress.values())
            else:
                detail_progress[taskname][market] = value
                current = sum(detail_progress[taskname].values())
            self.send_message([taskname, kind, current // market_count])

        while finished_count > 0 and not self._stop_event.is_set():
            try:
                message = self.queue.get(timeout=10)
                taskname, market, ktype, progress, total = message
                quote = taskname in ('IMPORT_KDATA', 'IMPORT_TRANS', 'IMPORT_TIME')
                if quote:
                    key = taskname, market, ktype
                    if key not in expected or key in received:
                        raise RuntimeError(f"{market} {ktype} 收到重复或不匹配的回执")
                if progress is None:
                    if quote:
                        if (not isinstance(total, dict) or type(total.get("ok")) is not bool
                                or type(total.get("written")) is not int or total["written"] < 0
                                or not isinstance(total.get("detail", ""), str)):
                            raise RuntimeError(f"{market} {ktype} 收到无效回执")
                        received.add(key)
                        if total.get("ok") is not True:
                            tasks_by_key[key].status = 'failed'
                            failures.append(total.get("detail") or f"{market} {ktype} 导入失败")
                            self.send_message(["INFO", failures[-1]])
                            finished_count -= 1
                            continue
                        if total.get("detail"):
                            self.send_message(["INFO", total["detail"]])
                        if total.get("pending"):
                            tasks_by_key[key].status = 'pending'
                            deferred.append((taskname, market, ktype, total))
                            finished_count -= 1
                            continue
                        tasks_by_key[key].status = 'finished'
                        total = total["written"]
                        advance(taskname, market, ktype, 100)
                    finished_count -= 1
                    if taskname in ('IMPORT_KDATA', 'IMPORT_TRANS',
                                    'IMPORT_TIME'):
                        self.send_message(
                            [taskname, 'FINISHED', market, ktype, total])
                    elif taskname == 'IMPORT_BLOCKINFO':
                        self.send_message([taskname, ktype, total])
                    elif taskname == 'IMPORT_ZH_BOND10':
                        self.send_message([taskname, ktype])
                    elif taskname == 'IMPORT_WEIGHT':
                        pass
                    else:
                        self.send_message([taskname, 'FINISHED'])
                    continue

                if taskname == 'IMPORT_WEIGHT':
                    if market == 'INFO':
                        self.send_message(['INFO', ktype])
                    self.send_message([taskname, market, total])
                elif taskname == 'IMPORT_FINANCE':
                    self.send_message([taskname, progress])
                elif quote:
                    advance(taskname, market, ktype, max(0, min(99, progress)))
                elif taskname == 'IMPORT_BLOCKINFO':
                    self.send_message([taskname, market, ktype])
                else:
                    self.logger.error("Unknow task: {}".format(taskname))
            except queue.Empty:
                if finished_count > 0:
                    ok = False
                    for p in self.process_list:
                        if p.is_alive():
                            ok = True
                            break
                    if not ok:
                        raise RuntimeError(f"导入子进程已退出，缺少 {finished_count} 份回执")
        if finished_count or expected != received:
            raise RuntimeError("导入中断，回执未收齐")
        for taskname, market, ktype, receipt in deferred:
            from hikyuu.data.pytdx_ch_detail import late_check
            task = tasks_by_key[taskname, market, ktype]
            try:
                late_check(self.config, market, ktype, receipt["pending"])
            except Exception as exc:
                task.status = 'failed'
                failures.append(str(exc))
                self.send_message(["INFO", failures[-1]])
            else:
                task.status = 'finished'
                advance(taskname, market, ktype, 100)
                self.send_message([taskname, 'FINISHED', market, ktype, receipt['written']])
        if failures:
            raise RuntimeError("部分导入失败 " + " | ".join(failures))


class_logger(UsePytdxImportToH5Thread)
