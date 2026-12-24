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
import mysql.connector
from pytdx.hq import TdxHq_API
from hikyuu.data.common_pytdx import apply_pytdx_setup_cmd3
from hikyuu.data.pytdx_to_h5 import import_data as h5_import_data
from hikyuu.data.pytdx_to_mysql import import_data as mysql_import_data
from hikyuu.data.pytdx_to_clickhouse import import_data as clickhouse_import_data
from hikyuu.util import capture_multiprocess_all_logger
from hikyuu.data.pytdx_bar_checks import PartialImport


class ProgressBar:
    def __init__(self, src):
        self.src = src
        self.last = -1

    def __call__(self, cur, total):
        progress = min(99, (cur + 1) * 100 // max(1, total))
        if progress == self.last:
            return
        self.last = progress
        # hku_info(f"{self.src.market} {self.src.ktype} 数据: {progress}%")
        self.src.queue.put([self.src.task_name, self.src.market, self.src.ktype, progress, 0])


class ImportPytdxToH5:
    def __init__(self, log_queue, queue, config, market, ktype, quotations, ip, port, dest_dir, start_datetime,
                 setup_cmd3_version='std'):
        self.logger = logging.getLogger(self.__class__.__name__)
        self.task_name = 'IMPORT_KDATA'
        self.queue = queue
        self.log_queue = log_queue
        self.config = config
        self.market = market
        self.ktype = ktype
        self.quotations = quotations
        self.ip = ip
        self.port = port
        self.dest_dir = dest_dir
        self.startDatetime = start_datetime
        self.setup_cmd3_version = setup_cmd3_version
        self.status = "no run"

    def _open(self):
        if self.config.getboolean('hdf5', 'enable', fallback=True):
            sqlite_file = "{}/stock.db".format(self.config['hdf5']['dir'])
            connect = sqlite3.connect(sqlite_file, timeout=1800)
            import_data = h5_import_data
            self.logger.debug('use hdf5 import kdata')
        elif self.config.getboolean('mysql', 'enable', fallback=True):
            db_config = {
                'user': self.config['mysql']['usr'],
                'password': self.config['mysql']['pwd'],
                'host': self.config['mysql']['host'],
                'port': int(self.config['mysql']['port'])
            }
            connect = mysql.connector.connect(**db_config)
            import_data = mysql_import_data
            self.logger.debug('use mysql import kdata')
        elif self.config.getboolean('clickhouse', 'enable', fallback=True):
            db_config = {
                'username': self.config['clickhouse']['usr'],
                'password': self.config['clickhouse']['pwd'],
                'host': self.config['clickhouse']['host'],
                'port': int(self.config['clickhouse']['http_port']),
                'send_receive_timeout': 60,
            }
            import clickhouse_connect
            connect = clickhouse_connect.get_client(**db_config)
            import_data = clickhouse_import_data
            self.logger.debug('use clickhouse import kdata')

        else:
            raise ValueError("未选择行情数据库")
        return connect, import_data

    def __call__(self):
        self.status = "running"
        api = connect = None
        result = dict(ok=False, written=0, detail="子进程未正常结束")
        phase = "初始化"
        try:
            capture_multiprocess_all_logger(self.log_queue)
            phase = "连接行情库"
            connect, import_data = self._open()
            phase = "连接行情服务器"
            api = TdxHq_API()
            apply_pytdx_setup_cmd3(self.setup_cmd3_version)
            if not api.connect(self.ip, self.port):
                raise ConnectionError("连接失败")
            phase = "导入与写入"
            count = import_data(
                connect, self.market, self.ktype, self.quotations, api,
                self.dest_dir, self.startDatetime, ProgressBar(self))
            if type(count) is not int or count < 0:
                raise ValueError("导入返回值无效")
            result = dict(ok=True, written=count, detail=getattr(api, "_bar_summary", ""))
        except PartialImport as exc:
            result.update(written=exc.written, detail=str(exc))
        except Exception as exc:
            result["detail"] = f"{self.market} {self.ktype} {phase}失败 {type(exc).__name__}"
        finally:
            for item in (api, connect):
                if item is not None:
                    try:
                        item.close()
                    except Exception as exc:
                        result["ok"] = False
                        result["detail"] += " 关闭连接失败 " + type(exc).__name__
            self.status = "finished" if result["ok"] else "failed"
            self.queue.put([self.task_name, self.market, self.ktype, None, result])
            if not result["ok"]:
                self.logger.error(result["detail"])
