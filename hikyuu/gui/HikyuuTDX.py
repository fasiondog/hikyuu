# -*- coding: utf-8 -*-

import os
import queue
import sys
import logging
import datetime
import multiprocessing
import tkinter as tk
import tkinter.font as tkfont
from configparser import ConfigParser
from logging.handlers import QueueListener
from tkinter import filedialog, messagebox

# 优先加载，处理 VS 17.10 升级后依赖 dll 不兼容问题
import hikyuu

import mysql.connector
from mysql.connector import errorcode
from mysql.connector.locales.eng import client_error  # noqa: F401  此句仅为pyinstaller打包时能够自动引入

import clickhouse_connect

from hikyuu.gui import i18n
from hikyuu.gui.i18n import tr
from hikyuu.gui.threads import drain_gui_queue
from hikyuu.gui.import_configuration import (  # noqa: F401
    ImportConfiguration, EmittingStream, _restore_manual_hikyuu_keys, _GUI_HIKYUU_KEYS,
)
from hikyuu.gui.data.MainWindowTk import Ui_MainWindow
from hikyuu.gui.data.EscapetimeThread import EscapetimeThread
from hikyuu.gui.data.UseTdxImportToH5Thread import UseTdxImportToH5Thread
from hikyuu.gui.data.ImportTdxToH5Task import ImportTdxToH5Task
from hikyuu.gui.data.UsePytdxImportToH5Thread import UsePytdxImportToH5Thread
# from hikyuu.gui.data.CollectToMySQLThread import CollectToMySQLThread
# from hikyuu.gui.data.CollectToMemThread import CollectToMemThread
from hikyuu.gui.data.CollectSpotThread import CollectSpotThread
from hikyuu.gui.data.SchedImportThread import SchedImportThread
from hikyuu.gui.spot_server import release_nng_senders

from hikyuu import (can_upgrade, get_latest_version_info, is_valid_license,
                    get_expire_date, Datetime, TimeDelta)
from hikyuu.util import add_class_logger_handler, class_logger


def getGuiConfigDir():
    """GUI 界面配置目录（与 hikyuu.ini 数据配置分离）"""
    return os.path.expanduser('~') + '/.hikyuu'


def readIniLanguage():
    """读取 importdata-gui.ini 中的语言偏好：zh / en / auto（缺省 auto=跟随系统）。不触碰 hikyuu.ini。"""
    try:
        ini = getGuiConfigDir() + '/importdata-gui.ini'
        if os.path.exists(ini):
            cfg = ConfigParser()
            cfg.read(ini, encoding='utf-8')
            return cfg.get('gui', 'language', fallback='auto').strip().lower()
    except Exception:
        pass
    return 'auto'


class MyMainWindow(tk.Tk, Ui_MainWindow, ImportConfiguration):
    def __init__(self, parent=None, capture_output=False):
        tk.Tk.__init__(self)
        self._capture_output = capture_output  # 捕获Python stdout 输出
        self._apply_default_font()
        self.setupUi(self)
        self.initUI()
        self._tune_for_i18n()
        self.initLogger()
        self.initThreads()
        self._initLanguageSelector()
        self._auto_connect()
        self.protocol('WM_DELETE_WINDOW', self.closeEvent)
        self.after(100, self._poll_events)

    def _auto_connect(self):
        # 按 Qt 的 on_<widget>_clicked 命名约定连接按钮事件
        for name in dir(self):
            if not name.startswith('on_') or not name.endswith('_clicked'):
                continue
            widget = getattr(self, name[3:-8], None)
            if widget is not None and hasattr(widget, 'clicked'):
                widget.clicked.connect(getattr(self, name))

    def _apply_default_font(self):
        if sys.platform == 'win32':
            family = 'Microsoft YaHei' if 'Microsoft YaHei' in tkfont.families(self) else None
            size = 9
        elif sys.platform == 'darwin':
            family = None
            size = 10
        else:
            family = None
            size = 14
        for name in ('TkDefaultFont', 'TkTextFont', 'TkMenuFont', 'TkHeadingFont'):
            font = tkfont.nametofont(name)
            font.configure(size=size)
            if family:
                font.configure(family=family)

    def _tune_for_i18n(self):
        # 英文译文更长，长描述标签统一启用自动换行
        for widget in (getattr(self, name, None) for name in (
                'label_43', 'label_35', 'label_36', 'label_57', 'label_58', 'label_48', 'label_license')):
            if widget is not None:
                widget.setWordWrap(True)

    def _set_donation_text(self):
        self.label_46.set_rich_text([
            (tr('Hikyuu 是一款'), 'normal'),
            (tr('遵循Apache-2.0协议免费开源的高性能量化交易计算引擎，核心框架、回测、指标、交易模型等基础功能对所有用户完全免费、无限制。'), 'bold'),
            (tr('为支持项目长期稳定维护、持续更新与漏洞修复，现推出自愿捐赠计划 ，为捐赠用户提供独立插件式增值功能 ，所有增值功能均不影响核心框架的使用与自由编译。'), 'normal'),
            ('\n\n', 'normal'),
            (tr('捐赠增值功能以独立插件形式提供，与 Hikyuu 核心框架完全分离， 不修改、不侵入、不限制核心代码 ，'
                '不影响用户自行编译与二次开发。自 2.8.3 版本起，捐赠插件授权不再需要采集硬件信息，'
                '授权验证改为联网方式完成，支持最长 30 天离线宽限期，'
                '且 A 股交易时间段内不会进行联网验证，不影响盘中运行。'), 'normal'),
            ('\n\n', 'normal'),
            (tr('详情参见：'), 'normal'),
            (tr('捐赠权益'), 'link', 'https://hikyuu.readthedocs.io/zh-cn/latest/vip/vip-plan.html'),
            (tr('，感谢大家的支持！'), 'bold'),
        ])

    def _initLanguageSelector(self):
        combo = self.language_comboBox
        combo.setItemData(0, 'auto')
        combo.setItemData(1, 'zh')
        combo.setItemData(2, 'en')
        pref = readIniLanguage()
        combo.blockSignals(True)
        combo.setCurrentIndex({'auto': 0, 'zh': 1, 'en': 2}.get(pref, 0))
        combo.blockSignals(False)
        combo.currentIndexChanged.connect(self.on_language_changed)

    def on_language_changed(self, index):
        pref = self.language_comboBox.itemData(index) or 'auto'
        self._writeIniLanguage(pref)
        self._apply_language(pref)

    def _writeIniLanguage(self, pref):
        # read-modify-write，仅更新 [gui] language，保留其他既有配置项
        try:
            if not os.path.lexists(self.getUserConfigDir()):
                os.mkdir(self.getUserConfigDir())
            ini = self.getUserConfigDir() + '/importdata-gui.ini'
            cfg = ConfigParser()
            if os.path.exists(ini):
                cfg.read(ini, encoding='utf-8')
            if not cfg.has_section('gui'):
                cfg.add_section('gui')
            cfg.set('gui', 'language', pref)
            with open(ini, 'w', encoding='utf-8') as f:
                cfg.write(f)
        except Exception as e:
            self.logger.warning('failed to save language preference: %s', e)

    def _apply_language(self, pref):
        i18n.set_language(pref)
        self.retranslate()
        self.retranslateDynamic()
        self._tune_for_i18n()

    def retranslateDynamic(self):
        # initUI 中以 setText 覆盖的动态文案，语言切换后需重新设置
        self._set_donation_text()
        if not getattr(self, '_is_collect_running', False):
            self.collect_status_label.setText(tr("已停止"))

    def closeEvent(self, event=None):
        if self.import_running:
            messagebox.showinfo(tr('提示'), tr('正在执行导入任务，请耐心等候！'), parent=self)
            return

        if self.sched_import_thread is not None and self.sched_import_thread.isRunning():
            self.sched_import_thread.stop()

        if self.collect_spot_thread is not None and self.collect_spot_thread.isRunning():
            release_nng_senders()
            self.collect_spot_thread.terminate()
            self.collect_spot_thread.wait(timeout=5)

        self.saveConfig()

        if self.hdf5_import_thread:
            self.hdf5_import_thread.stop()
        if self.escape_time_thread:
            self.escape_time_thread.stop()
        if hasattr(self, 'mp_log_q_lisener'):
            self.mp_log_q_lisener.stop()
        self.destroy()

    def on_save_pushButton_clicked(self):
        try:
            self.saveConfig()
            messagebox.showinfo(tr("保存成功"), tr("保存成功"), parent=self)
        except Exception as e:
            messagebox.showinfo(tr("错误"), str(e), parent=self)

    def normalOutputWritten(self, text):
        """普通打印信息重定向"""
        self.log_textEdit.append_colored(text)

    def _poll_events(self):
        try:
            drain_gui_queue()
            if self._stream is not None:
                while True:
                    try:
                        text = self._stream.queue.get_nowait()
                    except queue.Empty:
                        break
                    self.normalOutputWritten(text)
        except Exception as e:
            logging.getLogger(__name__).error('GUI message dispatch failed: %s', e)
        finally:
            try:
                self.after(100, self._poll_events)
            except tk.TclError:
                pass

    def initLogger(self):
        if not self._capture_output:
            return

        # 普通日志输出控制台
        if self._stream is None:
            self._stream = EmittingStream()
        self.log_handler = logging.StreamHandler(self._stream)
        FORMAT = logging.Formatter('%(asctime)-15s [%(levelname)s] - %(message)s [%(name)s::%(funcName)s]')
        self.log_handler.setFormatter(FORMAT)
        add_class_logger_handler(
            [
                MyMainWindow,
                CollectSpotThread,  # CollectToMySQLThread, CollectToMemThread,
                UsePytdxImportToH5Thread,
                UseTdxImportToH5Thread,
                ImportTdxToH5Task,
                SchedImportThread
            ],
            logging.INFO
        )
        for name in logging.Logger.manager.loggerDict.keys():
            logger = logging.getLogger(name)
            logger.addHandler(self.log_handler)
            # logger.setLevel(logging.DEBUG)
            logger.setLevel(logging.INFO)

        # 多进程日志队列
        self.mp_log_q = multiprocessing.Queue()
        self.mp_log_q_lisener = QueueListener(self.mp_log_q, self.log_handler)
        self.mp_log_q_lisener.start()

    def initThreads(self):
        self.escape_time_thread = None
        self.hdf5_import_thread = None
        self.mysql_import_thread = None
        self.collect_spot_thread = None
        self.sched_import_thread = None

        self.import_running = False
        self.hdf5_import_progress_bar = {
            'DAY': self.hdf5_day_progressBar,
            '1MIN': self.hdf5_min_progressBar,
            '5MIN': self.hdf5_5min_progressBar
        }

    def on_pytdx_radioButton_clicked(self):
        if self.pytdx_radioButton.isChecked():
            self.tdx_radioButton.setChecked(False)
            self.use_download = 'pytdx'
        self.on_tdx_or_pytdx_toggled()

    def on_tdx_radioButton_clicked(self):
        if self.tdx_radioButton.isChecked():
            self.pytdx_radioButton.setChecked(False)
            self.use_download = 'tdx'
        self.on_tdx_or_pytdx_toggled()

    def on_tdx_or_pytdx_toggled(self):
        if self.use_download == 'tdx':
            self.tdx_dir_lineEdit.setEnabled(True)
            self.select_tdx_dir_pushButton.setEnabled(True)
            self.import_trans_checkBox.setEnabled(False)
            self.import_time_checkBox.setEnabled(False)
            self.trans_start_dateEdit.setEnabled(False)
            self.time_start_dateEdit.setEnabled(False)
            self.use_tdx_number_spinBox.setEnabled(False)
        elif self.use_download == 'pytdx':
            self.tdx_dir_lineEdit.setEnabled(False)
            self.select_tdx_dir_pushButton.setEnabled(False)
            self.import_trans_checkBox.setEnabled(True)
            self.import_time_checkBox.setEnabled(True)
            self.trans_start_dateEdit.setEnabled(True)
            self.time_start_dateEdit.setEnabled(True)
            self.use_tdx_number_spinBox.setEnabled(True)

    def _select_directory(self, initial_dir, line_edit):
        directory = filedialog.askdirectory(initialdir=initial_dir, parent=self)
        if directory:
            line_edit.setText(directory)

    def on_select_tdx_dir_pushButton_clicked(self):
        self._select_directory(self.getCurrentConfig()['tdx']['dir'], self.tdx_dir_lineEdit)

    def on_hdf5_dir_pushButton_clicked(self):
        self._select_directory(self.getCurrentConfig()['hdf5']['dir'], self.hdf5_dir_lineEdit)

    def on_enable_hdf55_radioButton_clicked(self):
        if self.enable_hdf55_radioButton.isChecked():
            self.enable_mysql_radioButton.setChecked(False)
            self.enable_clickhouse_radioButton.setChecked(False)
        self.on_enable_database_toggled(hdf5=True, mysql=False, clickhouse=False)

    def on_enable_mysql_radioButton_clicked(self):
        if self.enable_mysql_radioButton.isChecked():
            self.enable_hdf55_radioButton.setChecked(False)
            self.enable_clickhouse_radioButton.setChecked(False)
        self.on_enable_database_toggled(hdf5=False, mysql=True, clickhouse=False)

    def on_enable_clickhouse_radioButton_clicked(self):
        if self.enable_clickhouse_radioButton.isChecked():
            self.enable_hdf55_radioButton.setChecked(False)
            self.enable_mysql_radioButton.setChecked(False)
        self.on_enable_database_toggled(hdf5=False, mysql=False, clickhouse=True)

    def on_enable_database_toggled(self, hdf5, mysql, clickhouse):
        self.hdf5_dir_lineEdit.setEnabled(hdf5)
        self.mysql_ip_lineEdit.setEnabled(mysql)
        self.mysql_port_lineEdit.setEnabled(mysql)
        self.mysql_usr_lineEdit.setEnabled(mysql)
        self.mysql_pwd_lineEdit.setEnabled(mysql)
        self.mysql_test_pushButton.setEnabled(mysql)
        self.mysql_tmpdir_pushButton.setEnabled(mysql)
        self.clickhouse_ip_lineEdit.setEnabled(clickhouse)
        self.clickhouse_http_port_lineEdit.setEnabled(clickhouse)
        self.clickhouse_port_lineEdit.setEnabled(clickhouse)
        self.clickhouse_usr_lineEdit.setEnabled(clickhouse)
        self.clickhouse_pwd_lineEdit.setEnabled(clickhouse)
        self.clickhouse_test_pushButton.setEnabled(clickhouse)
        self.clickhouse_tmpdir_pushButton.setEnabled(clickhouse)

    def on_mysql_tmpdir_pushButton_clicked(self):
        self._select_directory(self.getCurrentConfig()['mysql']['tmpdir'], self.mysql_tmpdir_lineEdit)

    def on_clickhouse_tmpdir_pushButton_clicked(self):
        if not is_valid_license():
            messagebox.showerror(tr("clickhouse引擎"), tr("需要捐赠授权才能使用clickhouse引擎"), parent=self)
            return
        self._select_directory(self.getCurrentConfig()['clickhouse']['tmpdir'], self.clickhouse_tmpdir_lineEdit)

    def on_mysql_test_pushButton_clicked(self):
        """测试数据库连接"""
        db_config = {
            'user': self.mysql_usr_lineEdit.text(),
            'password': self.mysql_pwd_lineEdit.text(),
            'host': self.mysql_ip_lineEdit.text(),
            'port': self.mysql_port_lineEdit.text()
        }

        try:
            cnx = mysql.connector.connect(**db_config)
            cnx.close()
        except mysql.connector.Error as err:
            if err.errno == errorcode.ER_ACCESS_DENIED_ERROR:
                messagebox.showerror(tr("测试数据库连接"), tr("MYSQL密码或用户名错误！"), parent=self)
            elif err.errno == errorcode.ER_BAD_DB_ERROR:
                messagebox.showerror(tr("测试数据库连接"), tr("MySQL数据库不存在！"), parent=self)
            else:
                messagebox.showerror(tr("测试数据库连接"), err.msg, parent=self)
            return

        messagebox.showinfo(tr("测试数据库连接"), tr(" 连接成功！"), parent=self)

    def on_clickhouse_test_pushButton_clicked(self):
        """测试数据库连接"""
        db_config = {
            'username': self.clickhouse_usr_lineEdit.text(),
            'password': self.clickhouse_pwd_lineEdit.text(),
            'host': self.clickhouse_ip_lineEdit.text(),
            'port': self.clickhouse_http_port_lineEdit.text()
        }

        try:
            cnx = clickhouse_connect.get_client(**db_config)
            cnx.close()
        except Exception as err:
            messagebox.showerror(tr("测试数据库连接失败"), str(err), parent=self)
            return

        messagebox.showinfo(tr("测试数据库连接"), tr(" 连接成功！"), parent=self)

    def reset_progress_bar(self):
        self.hdf5_weight_label.setText('')
        self.hdf5_day_progressBar.setValue(0)
        self.hdf5_min_progressBar.setValue(0)
        self.hdf5_5min_progressBar.setValue(0)
        self.hdf5_trans_progressBar.setValue(0)
        self.hdf5_time_progressBar.setValue(0)
        # self.finance_progressBar.setValue(0)
        self.import_detail_textEdit.clear()

    def on_escapte_time(self, escape):
        self.import_status_label.setText(tr("耗时：{:>.2f} 秒").format(escape))

    def on_message_from_thread(self, msg):
        if not msg or len(msg) < 2:
            print("msg is empty!")
            return

        msg_name, msg_task_name = msg[:2]
        if msg_name == 'ESCAPE_TIME':
            if not self.import_running:
                return
            self.escape_time = msg_task_name
            self.import_status_label.setText(
                tr("耗时：{:>.2f} 秒 （{:>.2f}分钟） {}").format(
                    self.escape_time, self.escape_time / 60, datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            )

        elif msg_name == 'HDF5_IMPORT':
            if msg_task_name == 'INFO':
                self.import_detail_textEdit.append(msg[2])

            elif msg_task_name == 'THREAD':
                status = msg[2]
                if status == 'FAILURE':
                    self.import_status_label.setText(tr("耗时：{:>.2f} 秒 导入异常！").format(self.escape_time))
                    self.import_detail_textEdit.append(msg[3])
                elif status == 'PARTIAL':
                    self.import_status_label.setText(tr("耗时：{:>.2f} 秒 导入部分完成").format(self.escape_time))
                self.hdf5_import_thread.terminate()
                self.hdf5_import_thread = None
                self.escape_time_thread.stop()
                self.escape_time_thread = None
                self.start_import_pushButton.setEnabled(True)
                self.import_running = False
                outcome = tr("导入完毕！") if status == "FINISHED" else tr("导入失败，请查看详情")
                if status == 'PARTIAL':
                    outcome = tr("导入部分完成，证券名单待核实")
                self.import_detail_textEdit.append(outcome)
                self.hdf5_weight_label.setText(outcome)
                if can_upgrade():
                    release_info = get_latest_version_info()
                    self.import_detail_textEdit.append("========================================================")
                    self.import_detail_textEdit.append(
                        tr("Hikyuu 新版本 ({}) 已发布，建议更新").format(release_info['version']))
                    self.import_detail_textEdit.append(tr("更新命令: pip instal hikyuu --upgrade"))
                    self.import_detail_textEdit.append(f'{release_info["remark"]}')
                    self.import_detail_textEdit.append("========================================================")
                if is_valid_license():
                    expire_date = get_expire_date()
                    if expire_date != Datetime.min():
                        delta = expire_date - Datetime.now()
                        if delta < TimeDelta(3):
                            self.import_detail_textEdit.append(
                                "========================================================")
                            self.import_detail_textEdit.append(
                                tr("您的授权即将到期，截止日期：{}!").format(expire_date))
                            self.import_detail_textEdit.append(
                                "========================================================")

            elif msg_task_name == 'IMPORT_KDATA':
                ktype, progress = msg[2:4]
                if ktype != 'FINISHED':
                    self.hdf5_import_progress_bar[ktype].setValue(progress)
                else:
                    self.import_detail_textEdit.append(tr('导入 {} {} 记录数：{}').format(msg[3], msg[4], msg[5]))

            elif msg_task_name == 'IMPORT_TRANS':
                ktype, progress = msg[2:4]
                if ktype != 'FINISHED':
                    self.hdf5_trans_progressBar.setValue(progress)
                else:
                    self.import_detail_textEdit.append(tr('导入 {} 分笔记录数：{}').format(msg[3], msg[5]))

            elif msg_task_name == 'IMPORT_TIME':
                ktype, progress = msg[2:4]
                if ktype != 'FINISHED':
                    self.hdf5_time_progressBar.setValue(progress)
                else:
                    self.import_detail_textEdit.append(tr('导入 {} 分时记录数：{}').format(msg[3], msg[5]))

            elif msg_task_name == 'IMPORT_WEIGHT':
                if msg[2] == '导入权息数据完毕!':
                    self.import_detail_textEdit.append(tr('导入权息记录数：{}').format(msg[3]))
                elif msg[2] == '导入通达信财务信息完毕!':
                    self.import_detail_textEdit.append(tr('导入通达信财务记录数：{}').format(msg[3]))

            elif msg_task_name == 'IMPORT_FINANCE':
                # self.finance_progressBar.setValue(msg[2])
                self.logger.info(f"财务数据下载: {msg[2]}%")

            elif msg_task_name == 'IMPORT_BLOCKINFO':
                if msg[2] != 'FINISHED':
                    self.import_detail_textEdit.append(tr('板块信息更新完毕: {}').format(msg[3]))

            elif msg_task_name == 'IMPORT_ZH_BOND10':
                if msg[2] != 'FINISHED':
                    self.import_detail_textEdit.append(tr('10年期中国国债收益率下载完毕'))

    def on_start_import_pushButton_clicked(self):
        try:
            self.saveConfig()
        except Exception as e:
            messagebox.showinfo(tr("保存配置信息失败"), str(e), parent=self)
            return

        config = self.getCurrentConfig()
        try:
            if config.getboolean('hdf5', 'enable'):
                if not os.path.lexists(config['hdf5']['dir']):
                    os.makedirs(f"{config['hdf5']['dir']}/tmp")
                elif not os.path.isdir(config['hdf5']['dir']):
                    messagebox.showinfo(tr("错误"), tr('指定的目标数据存放目录不存在！'), parent=self)
                    return

            if config.getboolean('tdx', 'enable'):
                if not os.path.lexists(config['tdx']['dir']):
                    os.makedirs(f"{config['tdx']['dir']}/tmp")
                elif not os.path.isdir(config['tdx']['dir']):
                    messagebox.showinfo(tr("错误"), tr("请确认通达信安装目录是否正确！"), parent=self)
                    return

            if config.getboolean('mysql', 'enable'):
                if not os.path.lexists(config['mysql']['tmpdir']):
                    os.makedirs(config['mysql']['tmpdir'])
                elif not os.path.isdir(config['mysql']['tmpdir']):
                    messagebox.showinfo(tr("错误"), tr("请确认临时目录是否正确！"), parent=self)
                    return
        except Exception as e:
            messagebox.showinfo(tr("错误"), str(e), parent=self)
            return

        now = hikyuu.Datetime.now()
        today = hikyuu.Datetime.today()
        if now.day_of_week() not in (0, 6) and hikyuu.TimeDelta(0, 8, 30) < now - today < hikyuu.TimeDelta(0, 15, 45):
            reply = messagebox.askyesno(
                tr('警告'), tr('交易日8:30-15:45分之间导入数据将导致盘后数据错误，是否仍要继续执行导入?'), parent=self)
            if not reply:
                return

        self.import_running = True
        self.start_import_pushButton.setEnabled(False)
        self.reset_progress_bar()

        if config.getboolean('weight', 'enable', fallback=False):
            self.hdf5_weight_label.setText(tr("正在导入"))

        self.import_status_label.setText(tr("正在启动任务...."))
        self.update()

        if self.use_download == 'tdx':
            self.hdf5_import_thread = UseTdxImportToH5Thread(self, config)
        elif self.use_download == 'pytdx':
            self.hdf5_import_thread = UsePytdxImportToH5Thread(self, config)

        self.hdf5_import_thread.message.connect(self.on_message_from_thread, threaded=True)
        self.hdf5_import_thread.start()

        self.escape_time = 0.0
        self.escape_time_thread = EscapetimeThread()
        self.escape_time_thread.message.connect(self.on_message_from_thread, threaded=True)
        self.escape_time_thread.start()

    def on_sched_import_pushButton_clicked(self):
        self.sched_import_pushButton.setEnabled(False)
        if self._is_sched_import_running:
            self._is_sched_import_running = False
            self.sched_import_pushButton.setText(tr("启动定时导入"))
            self.sched_import_thread.stop()
            self.logger.info("已停止定时导入")
            self.sched_import_thread = None
            self.sched_import_pushButton.setEnabled(True)
            self.start_import_pushButton.setEnabled(True)
            return

        try:
            self.saveConfig()
        except Exception as e:
            messagebox.showinfo(tr("保存配置信息错误"), str(e), parent=self)
            return

        self.start_import_pushButton.setEnabled(False)
        self._is_sched_import_running = True
        self.sched_import_thread = SchedImportThread(self.getCurrentConfig())
        self.sched_import_thread.message.connect(self.on_start_import_pushButton_clicked, threaded=True)
        self.sched_import_thread.start()
        self.sched_import_pushButton.setText(tr("停止定时导入"))
        self.sched_import_pushButton.setEnabled(True)

    def on_collect_start_pushButton_clicked(self):
        if self._is_collect_running:
            if self.collect_spot_thread is not None and self.collect_spot_thread.isRunning():
                release_nng_senders()
                self.collect_spot_thread.terminate()
                self.collect_spot_thread.wait(timeout=5)
                self.collect_spot_thread = None
            self._is_collect_running = False
            self.logger.info("停止采集")
            self.collect_status_label.setText(tr("已停止"))
            self.collect_start_pushButton.setText(tr("启动采集"))
            messagebox.showinfo(tr('提示'), tr('已停止'), parent=self)
        else:
            if self.collect_spot_thread is None or self.collect_spot_thread.isFinished():
                self.collect_spot_thread = CollectSpotThread(
                    self.getCurrentConfig(),
                    self.getHikyuuConfigFileName(),
                )
                self.collect_spot_thread.start()
            self._is_collect_running = True
            self.collect_status_label.setText(tr("运行中"))
            self.collect_start_pushButton.setText(tr("停止采集"))
            messagebox.showinfo(tr('提示'), tr('已启动，请在控制台日志查看是否正常运行'), parent=self)


class_logger(MyMainWindow)


def _enable_dpi_awareness():
    if sys.platform != 'win32':
        return
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def start():
    logging.getLogger("requests").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    _enable_dpi_awareness()
    i18n.set_language(readIniLanguage())
    myWin = MyMainWindow(capture_output=True)
    myWin.mainloop()


if __name__ == "__main__":
    logging.getLogger("requests").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("pytdx").setLevel(logging.WARNING)

    _enable_dpi_awareness()
    i18n.set_language(readIniLanguage())

    if (len(sys.argv) > 1 and sys.argv[1] == '0'):
        FORMAT = '%(asctime)-15s [%(levelname)s]: %(message)s [%(name)s::%(funcName)s]'
        logging.basicConfig(format=FORMAT, level=logging.INFO, handlers=[
            logging.StreamHandler(),
        ])
        myWin = MyMainWindow(capture_output=False)
    else:
        myWin = MyMainWindow(capture_output=True)

    myWin.geometry('1280x720')
    myWin.mainloop()
