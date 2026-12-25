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

import logging
import sqlite3
from hikyuu.gui.data._pytdx_status import run_worker
import mysql.connector
from pytdx.hq import TdxHq_API
from hikyuu.data.common_pytdx import apply_pytdx_setup_cmd3
from hikyuu.data.pytdx_to_h5 import import_trans as h5_import_trans
from hikyuu.data.pytdx_to_mysql import import_trans as mysql_import_trans
from hikyuu.data.pytdx_to_clickhouse import import_trans as clickhouse_import_trans
from hikyuu.util import capture_multiprocess_all_logger, hku_check, hku_info


class ProgressBar:
    def __init__(self, src):
        self.src = src

    def __call__(self, cur, total):
        progress = max(0, min(99, (cur + 1) * 100 // total)) if total else 0
        self.src.queue.put([self.src.task_name, self.src.market, 'TRANS', progress, 0])


class ImportPytdxTransToH5:
    def __init__(self, log_queue, queue, config, market, quotations, ip, port, dest_dir, max_days,
                 setup_cmd3_version='std'):
        self.logger = logging.getLogger(self.__class__.__name__)
        self.task_name = 'IMPORT_TRANS'
        self.log_queue = log_queue
        self.queue = queue
        self.config = config
        self.market = market
        self.ktype = 'TRANS'
        self.quotations = quotations
        self.ip = ip
        self.port = port
        self.dest_dir = dest_dir
        self.max_days = int(max_days)
        self.setup_cmd3_version = setup_cmd3_version
        self.status = "no run"

    def __call__(self):
        run_worker(self)

    def _import(self):
        capture_multiprocess_all_logger(self.log_queue)
        if self.config.getboolean('hdf5', 'enable', fallback=True):
            sqlite_file = "{}/stock.db".format(self.config['hdf5']['dir'])
            connect = sqlite3.connect(sqlite_file, timeout=1800)
            import_trans = h5_import_trans
        elif self.config.getboolean('mysql', 'enable', fallback=True):
            db_config = {
                'user': self.config['mysql']['usr'],
                'password': self.config['mysql']['pwd'],
                'host': self.config['mysql']['host'],
                'port': self.config['mysql']['port']
            }
            connect = mysql.connector.connect(**db_config)
            import_trans = mysql_import_trans
        elif self.config.getboolean('clickhouse', 'enable', fallback=True):
            db_config = {
                'username': self.config['clickhouse']['usr'],
                'password': self.config['clickhouse']['pwd'],
                'host': self.config['clickhouse']['host'],
                'port': self.config['clickhouse']['http_port']
            }
            import clickhouse_connect
            connect = clickhouse_connect.get_client(**db_config)
            import_trans = clickhouse_import_trans

        api = None
        try:
            progress = ProgressBar(self)
            api = TdxHq_API()
            hku_info("导入 {} 分笔数据 from {}", self.market, self.ip)
            apply_pytdx_setup_cmd3(self.setup_cmd3_version)
            hku_check(api.connect(self.ip, self.port), "failed connect pytdx {}:{}", self.ip, self.port)
            count = import_trans(
                connect, self.market, self.quotations, api, self.dest_dir, max_days=self.max_days, progress=progress
            )
            self.logger.info("导入 {} 分笔记录数: {}".format(self.market, count))
            api.disconnect()
            return count
        finally:
            try:
                if api is not None:
                    api.close()
            finally:
                connect.close()
