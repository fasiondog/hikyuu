# -*- coding: utf-8 -*-
# cp936

"""HikyuuTDX 的 tkinter 界面布局（替代原 Qt Designer 生成的 MainWindow.py）。"""

import os
import tkinter as tk
from tkinter import ttk

from hikyuu.gui.data.tk_widgets import (
    CheckBox, ComboBox, DateEdit, GroupBox, Label, Line, LineEdit, ProgressBar, PushButton,
    RadioButton, RichTextLabel, SpinBox, TabWidget, TextEdit, TimeEdit)
from hikyuu.gui.i18n import tr

_COLLECT_NOTES = (
    '注：\n'
    '1、行情采集服务仅对预加载数据有效，在行情采集服务运行期间，hikyuu.interactive启动后，'
    '自行主动调用 start_spot_agent 函数后方自动连接采集服务获取行情数据，并更新预加载的内容数据。\n'
    '2、芝麻代理，实际已不维护，请自行实现参考代码处理。\n'
    '3、此处采集为网络采集（请勿过于频繁）。可参考安装目录下gui子目录下的 start_qmt.py'
    '（miniqmt已不可用）自行实现自有数据源的接入。'
)

_PRELOAD_ITEMS = (
    ('preload_day_checkBox', 'preload_day_spinBox', '预加载日线', 100000),
    ('preload_week_checkBox', 'preload_week_spinBox', '预加载周线', 100000),
    ('preload_month_checkBox', 'preload_month_spinBox', '预加载月线', 100000),
    ('preload_quarter_checkBox', 'preload_quarter_spinBox', '预加载季线', 100000),
    ('preload_halfyear_checkBox', 'preload_halfyear_spinBox', '预加载半年线', 100000),
    ('preload_year_checkBox', 'preload_year_spinBox', '预加载年线', 100000),
    ('preload_min1_checkBox', 'preload_min1_spinBox', '预加载1分钟线', 5120),
    ('preload_min5_checkBox', 'preload_min5_spinBox', '预加载5分钟线', 5120),
    ('preload_min15_checkBox', 'preload_min15_spinBox', '预加载15分钟线', 5120),
    ('preload_min30_checkBox', 'preload_min30_spinBox', '预加载30分钟线', 5120),
    ('preload_min60_checkBox', 'preload_min60_spinBox', '预加载60分钟线', 5120),
    ('preload_hour2_checkBox', 'preload_hour2_spinBox', '预加载120分钟线', 5120),
    ('preload_timeline_checkBox', 'preload_timeline_spinBox', '预加载分时线', 5120),
    ('preload_trans_checkBox', 'preload_trans_spinBox', '预加载分笔', 5120),
)


class Ui_MainWindow:
    def setupUi(self, window):
        self._i18n_funcs = []
        self._source_var = tk.StringVar(master=window, value='pytdx')
        self._db_var = tk.StringVar(master=window, value='hdf5')

        window.title(tr('数据导入工具'))
        window.geometry('1200x720')
        window.minsize(1000, 520)
        self._i18n_funcs.append(lambda: window.title(tr('数据导入工具')))

        container = ttk.Frame(window, padding=8)
        container.pack(fill='both', expand=True)
        container.columnconfigure(0, weight=3)
        container.columnconfigure(1, weight=2)
        container.rowconfigure(0, weight=1)

        self.tabWidget = TabWidget(container)
        self.tabWidget.grid(row=0, column=0, sticky='nsew', padx=(0, 8))

        log_frame = ttk.Frame(container)
        log_frame.grid(row=0, column=1, sticky='nsew')
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(1, weight=1)
        self.label_41 = self._label(log_frame, '执行日志')
        self.label_41.grid(row=0, column=0, sticky='w', pady=(0, 4))
        self.log_textEdit = TextEdit(log_frame, read_only=True, height=20)
        self.log_textEdit.grid(row=1, column=0, sticky='nsew')

        self._build_import_page()
        self._build_storage_page()
        self._build_execute_page()
        self._build_preload_page()
        self._build_collect_page()
        self._build_donation_page(window)

    def retranslate(self):
        for func in self._i18n_funcs:
            func()

    def _label(self, parent, text, **kw):
        widget = Label(parent, text=tr(text), **kw)
        self._i18n_funcs.append(lambda w=widget, t=text: w.setText(tr(t)))
        return widget

    def _button(self, parent, text):
        widget = PushButton(parent, text=tr(text))
        self._i18n_funcs.append(lambda w=widget, t=text: w.setText(tr(t)))
        return widget

    def _check(self, parent, text):
        widget = CheckBox(parent, text=tr(text))
        self._i18n_funcs.append(lambda w=widget, t=text: w.setText(tr(t)))
        return widget

    def _radio(self, parent, variable, value, text):
        widget = RadioButton(parent, variable, value, text=tr(text))
        self._i18n_funcs.append(lambda w=widget, t=text: w.setText(tr(t)))
        return widget

    def _group(self, parent, text):
        widget = GroupBox(parent, text=tr(text), padding=8)
        self._i18n_funcs.append(lambda w=widget, t=text: w.setTitle(tr(t)))
        return widget

    def _page(self, text):
        page = ttk.Frame(self.tabWidget, padding=8)
        self.tabWidget.addTab(page, tr(text))
        index = self.tabWidget.indexOf(page)
        self._i18n_funcs.append(lambda i=index, t=text: self.tabWidget.setTabText(i, tr(t)))
        return page

    def _set_combo_values(self, combo, values):
        index = combo.currentIndex()
        combo.configure(values=values)
        if index >= 0:
            combo.current(index)

    def _build_import_page(self):
        page = self._page('导入设置')
        page.columnconfigure(0, weight=1)
        page.rowconfigure(2, weight=1)

        lang_row = ttk.Frame(page)
        lang_row.grid(row=0, column=0, sticky='w', pady=(0, 6))
        self.label_language = self._label(lang_row, '界面语言')
        self.label_language.pack(side='left', padx=(0, 6))
        self.language_comboBox = ComboBox(lang_row, values=[tr('跟随系统'), tr('中文'), tr('English')])
        self.language_comboBox.pack(side='left')
        self._i18n_funcs.append(
            lambda: self._set_combo_values(self.language_comboBox, [tr('跟随系统'), tr('中文'), tr('English')]))

        source_group = self._group(page, '数据源设置')
        source_group.grid(row=1, column=0, sticky='ew', pady=4)
        source_group.columnconfigure(0, weight=1)

        row = ttk.Frame(source_group)
        row.grid(row=0, column=0, sticky='w', pady=2)
        self.pytdx_radioButton = self._radio(row, self._source_var, 'pytdx', '使用Pytdx下载数据')
        self.pytdx_radioButton.pack(side='left')
        self.label_16 = self._label(row, '同时使用')
        self.label_16.pack(side='left', padx=(8, 4))
        self.use_tdx_number_spinBox = SpinBox(row, 1, 20, 10)
        self.use_tdx_number_spinBox.pack(side='left')
        self.label_17 = self._label(row, '个通达信服务器进行下载')
        self.label_17.pack(side='left', padx=(4, 0))

        self.tdx_radioButton = self._radio(source_group, self._source_var, 'tdx',
                                           '使用通达信盘后数据（不支持分笔、分时数据，需要配置安装路径）')
        self.tdx_radioButton.grid(row=1, column=0, sticky='w', pady=2)

        dir_row = ttk.Frame(source_group)
        dir_row.grid(row=2, column=0, sticky='ew', pady=2)
        dir_row.columnconfigure(1, weight=1)
        self.label_2 = self._label(dir_row, '通达信安装目录：')
        self.label_2.grid(row=0, column=0, sticky='w', padx=(0, 4))
        self.tdx_dir_lineEdit = LineEdit(dir_row)
        self.tdx_dir_lineEdit.grid(row=0, column=1, sticky='ew')
        self.select_tdx_dir_pushButton = self._button(dir_row, '选择')
        self.select_tdx_dir_pushButton.grid(row=0, column=2, padx=(4, 0))

        self.qmt_radioButton = self._radio(source_group, self._source_var, 'qmt',
                                           '使用 qmt 数据下载（需要 miniqmt）（屏蔽，qmt下载数据太慢，且不稳定）')
        self.qmt_radioButton.grid(row=3, column=0, sticky='w', pady=2)
        self.qmt_radioButton.setEnabled(False)

        import_group = self._group(page, '导入设置')
        import_group.grid(row=2, column=0, sticky='nsew', pady=4)
        import_group.columnconfigure(0, weight=1)

        row = ttk.Frame(import_group)
        row.grid(row=0, column=0, sticky='w', pady=2)
        self.import_weight_checkBox = self._check(row, '下载权息数据')
        self.import_weight_checkBox.pack(side='left', padx=(0, 12))
        self.import_history_finance_checkBox = self._check(row, '下载历史财务数据')
        self.import_history_finance_checkBox.pack(side='left', padx=(0, 12))
        self.import_block_checkBox = self._check(row, '下载指数板块')
        self.import_block_checkBox.pack(side='left')

        row = ttk.Frame(import_group)
        row.grid(row=1, column=0, sticky='w', pady=2)
        self.import_stock_checkBox = self._check(row, '股票')
        self.import_stock_checkBox.pack(side='left', padx=(0, 12))
        self.import_fund_checkBox = self._check(row, '基金')
        self.import_fund_checkBox.pack(side='left', padx=(0, 12))
        self.import_future_checkBox = self._check(row, '期货')
        self.import_future_checkBox.pack(side='left')
        self.import_future_checkBox.setEnabled(False)

        row = ttk.Frame(import_group)
        row.grid(row=2, column=0, sticky='w', pady=2)
        self.import_day_checkBox = self._check(row, '日线')
        self.import_day_checkBox.pack(side='left', padx=(0, 12))
        self.import_min5_checkBox = self._check(row, '5分钟线')
        self.import_min5_checkBox.pack(side='left', padx=(0, 12))
        self.import_min_checkBox = self._check(row, '1分钟线')
        self.import_min_checkBox.pack(side='left', padx=(0, 12))
        self.import_trans_checkBox = self._check(row, '分笔')
        self.import_trans_checkBox.pack(side='left', padx=(0, 12))
        self.import_time_checkBox = self._check(row, '分时')
        self.import_time_checkBox.pack(side='left')

        self.line = Line(import_group)
        self.line.grid(row=3, column=0, sticky='ew', pady=6)

        date_grid = ttk.Frame(import_group)
        date_grid.grid(row=4, column=0, sticky='ew')
        date_grid.columnconfigure(1, weight=1)
        self.label_3 = self._label(date_grid, '初次导入日线起始日期：')
        self.label_3.grid(row=0, column=0, sticky='w', pady=2)
        self.day_start_dateEdit = DateEdit(date_grid)
        self.day_start_dateEdit.grid(row=0, column=1, sticky='w', padx=(4, 24))
        self.label_10 = self._label(date_grid, '初次导入5分钟线起始日期：')
        self.label_10.grid(row=0, column=2, sticky='w', pady=2)
        self.min5_start_dateEdit = DateEdit(date_grid)
        self.min5_start_dateEdit.grid(row=0, column=3, sticky='w', padx=(4, 0))

        self.label_15 = self._label(date_grid, '初次导入1分钟线起始日期：')
        self.label_15.grid(row=1, column=0, sticky='w', pady=2)
        self.min_start_dateEdit = DateEdit(date_grid)
        self.min_start_dateEdit.grid(row=1, column=1, sticky='w', padx=(4, 24))
        self.label_6 = self._label(date_grid, '初次导入分笔起始日期：')
        self.label_6.grid(row=1, column=2, sticky='w', pady=2)
        self.trans_start_dateEdit = DateEdit(date_grid)
        self.trans_start_dateEdit.grid(row=1, column=3, sticky='w', padx=(4, 0))

        self.label_7 = self._label(date_grid, '初次导入分时起始日期：')
        self.label_7.grid(row=2, column=0, sticky='w', pady=2)
        self.time_start_dateEdit = DateEdit(date_grid)
        self.time_start_dateEdit.grid(row=2, column=1, sticky='w', padx=(4, 24))

    def _build_storage_page(self):
        page = self._page('存储设置')
        page.columnconfigure(0, weight=1)

        engine_group = self._group(page, '存储引擎设置')
        engine_group.grid(row=0, column=0, sticky='ew', pady=(0, 6))
        self.enable_hdf55_radioButton = self._radio(engine_group, self._db_var, 'hdf5', 'HDF5(推荐)')
        self.enable_hdf55_radioButton.pack(side='left', padx=(0, 12))
        self.enable_mysql_radioButton = self._radio(engine_group, self._db_var, 'mysql', 'MYSQL(不适合大数据)')
        self.enable_mysql_radioButton.pack(side='left', padx=(0, 12))
        self.enable_clickhouse_radioButton = self._radio(engine_group, self._db_var, 'clickhouse',
                                                         'Clickhouse(捐赠权益)')
        self.enable_clickhouse_radioButton.pack(side='left')

        hdf5_group = self._group(page, 'HDF5存储设置')
        hdf5_group.grid(row=1, column=0, sticky='ew', pady=4)
        hdf5_group.columnconfigure(1, weight=1)
        self.label = self._label(hdf5_group, '目标数据（HDF5）存放目录：')
        self.label.grid(row=0, column=0, sticky='w', pady=2)
        self.hdf5_dir_lineEdit = LineEdit(hdf5_group)
        self.hdf5_dir_lineEdit.grid(row=0, column=1, sticky='ew', padx=4)
        self.hdf5_dir_pushButton = self._button(hdf5_group, '选择')
        self.hdf5_dir_pushButton.grid(row=0, column=2)

        mysql_group = self._group(page, 'MYSQL存储设置')
        mysql_group.grid(row=2, column=0, sticky='ew', pady=4)
        mysql_group.columnconfigure(1, weight=1)
        mysql_group.columnconfigure(3, weight=1)

        self.label_20 = self._label(mysql_group, '临本机时文件目录：')
        self.label_20.grid(row=0, column=0, sticky='w', pady=2)
        self.mysql_tmpdir_lineEdit = LineEdit(mysql_group)
        self.mysql_tmpdir_lineEdit.grid(row=0, column=1, sticky='ew', padx=4)
        self.mysql_tmpdir_pushButton = self._button(mysql_group, '选择')
        self.mysql_tmpdir_pushButton.grid(row=0, column=2, padx=(0, 8))
        self.mysql_test_pushButton = self._button(mysql_group, '测试连接')
        self.mysql_test_pushButton.grid(row=0, column=3, sticky='e')

        self.label_18 = self._label(mysql_group, '主机名/IP：')
        self.label_18.grid(row=1, column=0, sticky='w', pady=2)
        self.mysql_ip_lineEdit = LineEdit(mysql_group)
        self.mysql_ip_lineEdit.grid(row=1, column=1, sticky='ew', padx=4)
        self.label_19 = self._label(mysql_group, '端口号：')
        self.label_19.grid(row=1, column=2, sticky='e', padx=(0, 4))
        self.mysql_port_lineEdit = LineEdit(mysql_group)
        self.mysql_port_lineEdit.grid(row=1, column=3, sticky='ew')

        self.label_11 = self._label(mysql_group, '用户名：')
        self.label_11.grid(row=2, column=0, sticky='w', pady=2)
        self.mysql_usr_lineEdit = LineEdit(mysql_group)
        self.mysql_usr_lineEdit.grid(row=2, column=1, sticky='ew', padx=4)
        self.label_13 = self._label(mysql_group, '密码')
        self.label_13.grid(row=2, column=2, sticky='e', padx=(0, 4))
        self.mysql_pwd_lineEdit = LineEdit(mysql_group, show='*')
        self.mysql_pwd_lineEdit.grid(row=2, column=3, sticky='ew')

        clickhouse_group = self._group(page, 'Clickhouse设置(捐赠权益)')
        clickhouse_group.grid(row=3, column=0, sticky='ew', pady=4)
        clickhouse_group.columnconfigure(1, weight=1)
        clickhouse_group.columnconfigure(3, weight=1)

        self.label_53 = self._label(clickhouse_group, '本机临时文件目录：')
        self.label_53.grid(row=0, column=0, sticky='w', pady=2)
        self.clickhouse_tmpdir_lineEdit = LineEdit(clickhouse_group)
        self.clickhouse_tmpdir_lineEdit.grid(row=0, column=1, sticky='ew', padx=4)
        self.clickhouse_tmpdir_pushButton = self._button(clickhouse_group, '选择')
        self.clickhouse_tmpdir_pushButton.grid(row=0, column=2, padx=(0, 8))
        self.clickhouse_test_pushButton = self._button(clickhouse_group, '测试连接')
        self.clickhouse_test_pushButton.grid(row=0, column=3, sticky='e')

        self.label_54 = self._label(clickhouse_group, '主机名/IP：')
        self.label_54.grid(row=1, column=0, sticky='w', pady=2)
        self.clickhouse_ip_lineEdit = LineEdit(clickhouse_group)
        self.clickhouse_ip_lineEdit.grid(row=1, column=1, sticky='ew', padx=4)
        self.label_55 = self._label(clickhouse_group, 'TCP端口号')
        self.label_55.grid(row=1, column=2, sticky='e', padx=(0, 4))
        self.clickhouse_port_lineEdit = LineEdit(clickhouse_group)
        self.clickhouse_port_lineEdit.grid(row=1, column=3, sticky='ew')

        self.label_50 = self._label(clickhouse_group, '用户名：')
        self.label_50.grid(row=2, column=0, sticky='w', pady=2)
        self.clickhouse_usr_lineEdit = LineEdit(clickhouse_group)
        self.clickhouse_usr_lineEdit.grid(row=2, column=1, sticky='ew', padx=4)
        self.label_51 = self._label(clickhouse_group, 'HTTP端口号：')
        self.label_51.grid(row=2, column=2, sticky='e', padx=(0, 4))
        self.clickhouse_http_port_lineEdit = LineEdit(clickhouse_group)
        self.clickhouse_http_port_lineEdit.grid(row=2, column=3, sticky='ew')

        self.label_52 = self._label(clickhouse_group, '密码')
        self.label_52.grid(row=3, column=0, sticky='w', pady=2)
        self.clickhouse_pwd_lineEdit = LineEdit(clickhouse_group, show='*')
        self.clickhouse_pwd_lineEdit.grid(row=3, column=1, sticky='ew', padx=4)

    def _build_execute_page(self):
        page = self._page('执行导入')
        page.columnconfigure(0, weight=1)
        page.rowconfigure(3, weight=1)

        self.label_43 = self._label(
            page, '    注：HDF5存储导入时，请关闭其他 hikyuu 进程，HDF5不支持同时读写！', wraplength=900)
        self.label_43.grid(row=0, column=0, sticky='w', pady=(0, 6))

        sched_row = ttk.Frame(page)
        sched_row.grid(row=1, column=0, sticky='w', pady=2)
        self.sched_import_pushButton = self._button(sched_row, '启动定时导入')
        self.sched_import_pushButton.pack(side='left', padx=(0, 16))
        self.label_40 = self._label(sched_row, '导入执行时间：')
        self.label_40.pack(side='left', padx=(0, 4))
        self.sched_import_timeEdit = TimeEdit(sched_row)
        self.sched_import_timeEdit.pack(side='left')

        start_row = ttk.Frame(page)
        start_row.grid(row=2, column=0, sticky='w', pady=2)
        self.start_import_pushButton = self._button(start_row, '手工执行导入')
        self.start_import_pushButton.pack(side='left', padx=(0, 16))
        self.import_status_label = self._label(start_row, '请勿盘中导入！')
        self.import_status_label.pack(side='left')

        progress_group = self._group(page, '导入进展')
        progress_group.grid(row=3, column=0, sticky='nsew', pady=(6, 0))
        progress_group.columnconfigure(1, weight=1)
        progress_group.rowconfigure(6, weight=1)

        self.label_9 = self._label(progress_group, '导入权息数据：')
        self.label_9.grid(row=0, column=0, sticky='w', pady=2)
        self.hdf5_weight_label = self._label(progress_group, '')
        self.hdf5_weight_label.grid(row=0, column=1, sticky='w', padx=4)

        self.label_8 = self._label(progress_group, '导入日线：')
        self.label_8.grid(row=1, column=0, sticky='w', pady=2)
        self.hdf5_day_progressBar = ProgressBar(progress_group)
        self.hdf5_day_progressBar.grid(row=1, column=1, sticky='ew', padx=4)

        self.label_12 = self._label(progress_group, '导入5分钟线：')
        self.label_12.grid(row=2, column=0, sticky='w', pady=2)
        self.hdf5_5min_progressBar = ProgressBar(progress_group)
        self.hdf5_5min_progressBar.grid(row=2, column=1, sticky='ew', padx=4)

        self.label_14 = self._label(progress_group, '导入1分钟线：')
        self.label_14.grid(row=3, column=0, sticky='w', pady=2)
        self.hdf5_min_progressBar = ProgressBar(progress_group)
        self.hdf5_min_progressBar.grid(row=3, column=1, sticky='ew', padx=4)

        self.label_4 = self._label(progress_group, '导入分笔数据：')
        self.label_4.grid(row=4, column=0, sticky='w', pady=2)
        self.hdf5_trans_progressBar = ProgressBar(progress_group)
        self.hdf5_trans_progressBar.grid(row=4, column=1, sticky='ew', padx=4)

        self.label_5 = self._label(progress_group, '导入分时数据：')
        self.label_5.grid(row=5, column=0, sticky='w', pady=2)
        self.hdf5_time_progressBar = ProgressBar(progress_group)
        self.hdf5_time_progressBar.grid(row=5, column=1, sticky='ew', padx=4)

        self.import_detail_textEdit = TextEdit(progress_group, read_only=True, height=8)
        self.import_detail_textEdit.grid(row=6, column=0, columnspan=2, sticky='nsew', pady=(6, 0))

    def _build_preload_page(self):
        page = self._page('预加载设置')
        page.columnconfigure(0, weight=1)
        page.rowconfigure(0, weight=1)

        group = self._group(page, '预加载设置')
        group.grid(row=0, column=0, sticky='nsew')
        group.columnconfigure(0, weight=1)
        group.columnconfigure(2, weight=1)

        self.label_35 = self._label(group, '此处为 Hikyuu 运行时的数据预加载设置，请根据机器内存大小选择')
        self.label_35.grid(row=0, column=0, columnspan=3, sticky='w')
        self.label_36 = self._label(group, '（目前加载全部日线数据目前需要约需900M内存）')
        self.label_36.grid(row=1, column=0, columnspan=3, sticky='w')

        self.lazy_checkBox = self._check(group, '(捐赠权益)使用懒加载模式(仅对日线以下级别生效)')
        self.lazy_checkBox.grid(row=2, column=0, columnspan=3, sticky='w', pady=(4, 0))
        self.label_57 = self._label(group, '谨慎!!! 此处为全局设置，使用懒加载容易不小心遍历过多证券导致爆内存！！')
        self.label_57.grid(row=3, column=0, columnspan=3, sticky='w')
        self.label_58 = self._label(group, '建议通过指定 load_hikyuu 参数的方式使用懒加载')
        self.label_58.grid(row=4, column=0, columnspan=3, sticky='w', pady=(0, 6))

        for row, (check_name, spin_name, text, default) in enumerate(_PRELOAD_ITEMS, start=5):
            check = self._check(group, text)
            check.grid(row=row, column=0, sticky='w', pady=2)
            label = self._label(group, '最大缓存数量：')
            label.grid(row=row, column=1, sticky='e', padx=(8, 4))
            spin = SpinBox(group, 0, 999999, default, width=10)
            spin.grid(row=row, column=2, sticky='w')
            setattr(self, check_name, check)
            setattr(self, spin_name, spin)

        last_row = 5 + len(_PRELOAD_ITEMS)
        self.label_59 = self._label(group, '0 - 表示不限制')
        self.label_59.grid(row=last_row, column=0, columnspan=3, sticky='w', pady=(4, 0))
        self.save_pushButton = self._button(group, '保存设置')
        self.save_pushButton.grid(row=last_row + 1, column=2, sticky='e', pady=(6, 0))

    def _build_collect_page(self):
        page = self._page('行情采集服务')
        page.columnconfigure(0, weight=1)
        page.rowconfigure(6, weight=1)

        row = ttk.Frame(page)
        row.grid(row=0, column=0, sticky='w', pady=2)
        self.collect_start_pushButton = self._button(row, '启动采集')
        self.collect_start_pushButton.pack(side='left', padx=(0, 16))
        self.collect_status_label = self._label(row, '已停止')
        self.collect_status_label.pack(side='left')

        row = ttk.Frame(page)
        row.grid(row=1, column=0, sticky='w', pady=2)
        self.label_39 = self._label(row, '行情数据源：')
        self.label_39.pack(side='left', padx=(0, 4))
        self.collect_source_comboBox = ComboBox(row, values=['qq', 'qmt'], width=8)
        self.collect_source_comboBox.pack(side='left')

        row = ttk.Frame(page)
        row.grid(row=2, column=0, sticky='w', pady=2)
        self.label_23 = self._label(row, '采集间隔（秒）：')
        self.label_23.pack(side='left', padx=(0, 4))
        self.collect_sample_spinBox = SpinBox(row, 0, 86400, 3600)
        self.collect_sample_spinBox.pack(side='left')

        row = ttk.Frame(page)
        row.grid(row=3, column=0, sticky='w', pady=2)
        self.label_21 = self._label(row, '执行时间段1：')
        self.label_21.pack(side='left', padx=(0, 4))
        self.collect_phase1_start_timeEdit = TimeEdit(row)
        self.collect_phase1_start_timeEdit.pack(side='left')
        self.label_22 = self._label(row, '-')
        self.label_22.pack(side='left', padx=4)
        self.collect_phase1_last_timeEdit = TimeEdit(row)
        self.collect_phase1_last_timeEdit.pack(side='left')

        row = ttk.Frame(page)
        row.grid(row=4, column=0, sticky='w', pady=2)
        self.label_37 = self._label(row, '执行时间段2：')
        self.label_37.pack(side='left', padx=(0, 4))
        self.collect_phase2_start_timeEdit = TimeEdit(row)
        self.collect_phase2_start_timeEdit.pack(side='left')
        self.label_38 = self._label(row, '-')
        self.label_38.pack(side='left', padx=4)
        self.collect_phase2_last_timeEdit = TimeEdit(row)
        self.collect_phase2_last_timeEdit.pack(side='left')

        self.collect_use_zhima_checkBox = self._check(page, '使用芝麻代理')
        self.collect_use_zhima_checkBox.grid(row=5, column=0, sticky='w', pady=2)

        self.textBrowser = TextEdit(page, read_only=True, height=8)
        self.textBrowser.grid(row=6, column=0, sticky='nsew', pady=(6, 0))
        self._i18n_funcs.append(lambda: self.textBrowser.setText(tr(_COLLECT_NOTES)))
        self.textBrowser.setText(tr(_COLLECT_NOTES))

    def _build_donation_page(self, window):
        page = self._page('项目捐赠')
        page.columnconfigure(0, weight=1)
        page.rowconfigure(0, weight=1)

        background = ttk.Style().lookup('TFrame', 'background') or window.cget('background')
        self.label_46 = RichTextLabel(page, height=7, background=background)
        self.label_46.grid(row=0, column=0, sticky='nsew')

        self.line_2 = Line(page)
        self.line_2.grid(row=1, column=0, sticky='ew', pady=6)

        self.label_48 = self._label(page, '加入知识星球进行捐赠（可同时在3台设备上使用捐赠功能）,或者请作者喝杯☕️，谢谢')
        self.label_48.grid(row=2, column=0, sticky='w')

        images_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'images')
        image_row = ttk.Frame(page)
        image_row.grid(row=3, column=0, sticky='w', pady=4)
        self.label_44 = Label(image_row)
        self.label_44.pack(side='left', padx=(0, 16))
        self.label_56 = Label(image_row)
        self.label_56.pack(side='left')
        try:
            self._img_star = self._load_image(os.path.join(images_dir, 'star.png'), 140)
            self.label_44.setPixmap(self._img_star)
        except Exception:
            pass
        try:
            self._img_liandong = self._load_image(os.path.join(images_dir, 'liandongxiaopu.png'), 140)
            self.label_56.setPixmap(self._img_liandong)
        except Exception:
            pass

        self.line_4 = Line(page)
        self.line_4.grid(row=4, column=0, sticky='ew', pady=6)

        self.label_49 = self._label(page, '当前捐赠授权信息')
        self.label_49.grid(row=5, column=0, sticky='w')
        self.label_license = self._label(page, '', wraplength=900, justify='left')
        self.label_license.grid(row=6, column=0, sticky='w', pady=(4, 0))

        try:
            self._img_icon = tk.PhotoImage(file=os.path.join(images_dir, 'hikyuu_small.png'))
            window.iconphoto(True, self._img_icon)
        except Exception:
            pass

    @staticmethod
    def _load_image(path, max_height=200):
        image = tk.PhotoImage(file=path)
        step = max(1, (image.height() + max_height - 1) // max_height)
        return image.subsample(step, step) if step > 1 else image
