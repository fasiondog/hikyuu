# -*- coding: utf-8 -*-
# cp936

"""GUI 文本翻译：中文为源语言，英文词条由原 gui_en.ts 迁移而来。"""

import locale
import os

_EN = {'    注：HDF5存储导入时，请关闭其他 hikyuu 进程，HDF5不支持同时读写！': '    Note: When importing to HDF5 storage, please close '
       'other hikyuu processes; HDF5 does not support concurrent '
       'read and write!',
       ' 连接成功！': ' Connection succeeded!',
       '(捐赠权益)使用懒加载模式(仅对日线以下级别生效)': '(Donor benefit) Use lazy-loading mode (only effective for levels below daily)',
       '-': '-',
       '0 - 表示不限制': '0 - means unlimited',
       '10年期中国国债收益率下载完毕': '10-year Chinese government bond yield downloaded',
       '1分钟线': '1-min bars',
       '5分钟线': '5-min bars',
       'Clickhouse(捐赠权益)': 'ClickHouse (donor benefit)',
       'Clickhouse设置(捐赠权益)': 'ClickHouse Settings (donor benefit)',
       'English': 'English',
       'HDF5(推荐)': 'HDF5 (recommended)',
       'HDF5存储设置': 'HDF5 Storage Settings',
       'HTTP端口号：': 'HTTP port:',
       'Hikyuu 新版本 ({}) 已发布，建议更新': 'A new Hikyuu version ({}) has been released; updating is recommended',
       'Hikyuu 是一款': 'Hikyuu is a ',
       'MYSQL(不适合大数据)': 'MySQL (not suitable for large data)',
       'MYSQL存储设置': 'MySQL Storage Settings',
       'MYSQL密码或用户名错误！': 'Incorrect MySQL password or username!',
       'MySQL数据库不存在！': 'The MySQL database does not exist!',
       'TCP端口号': 'TCP port',
       'TextLabel': 'TextLabel',
       'clickhouse引擎': 'ClickHouse engine',
       'qmt': 'qmt',
       'qmt导入功能仅支持Windows系统！': 'The QMT import feature supports Windows only!',
       'qq': 'qq',
       '{} 新增股票数：{}': '{} new stocks: {}',
       '下载历史财务数据': 'Download historical finance data',
       '下载指数板块': 'Download index sectors',
       '下载权息数据': 'Download equity/dividend adjustment data',
       '个通达信服务器进行下载': 'TDX servers concurrently for downloading',
       '中文': '中文',
       '临本机时文件目录：': 'Local temporary file directory:',
       '为支持项目长期稳定维护、持续更新与漏洞修复，现推出自愿捐赠计划 ，为捐赠用户提供独立插件式增值功能 ，所有增值功能均不影响核心框架的使用与自由编译。': "To support the project's "
       'long-term maintenance, '
       'continuous updates and bug '
       'fixes, a voluntary donation '
       'program is now offered, '
       'providing donors with '
       'independent plug-in '
       'value-added features; none '
       'of these features affect the '
       'use or free compilation of '
       'the core framework.',
       '主机名/IP：': 'Hostname/IP:',
       '交易日8:30-15:45分之间导入数据将导致盘后数据错误，是否仍要继续执行导入?': 'Importing data between 8:30 and 15:45 on a trading day will '
       'corrupt after-hours data. Continue with the import anyway?',
       '使用 qmt 数据下载（需要 miniqmt）（屏蔽，qmt下载数据太慢，且不稳定）': 'Download via QMT data (requires miniQMT) (disabled: QMT '
       'downloads are too slow and unstable)',
       '使用Pytdx下载数据': 'Download data via Pytdx',
       '使用芝麻代理': 'Use Zhima proxy',
       '使用通达信盘后数据（不支持分笔、分时数据，需要配置安装路径）': 'Use TDX after-hours data (tick and intraday timeline not supported; '
                                   'requires configuring the installation path)',
       '保存成功': 'Saved successfully',
       '保存设置': 'Save Settings',
       '保存配置信息失败': 'Failed to save configuration',
       '保存配置信息错误': 'Error saving configuration',
       '停止定时导入': 'Stop Scheduled Import',
       '停止采集': 'Stop Collection',
       '分时': 'Timeline',
       '分笔': 'Ticks',
       '初次导入1分钟线起始日期：': 'Initial 1-min bar import start date:',
       '初次导入5分钟线起始日期：': 'Initial 5-min bar import start date:',
       '初次导入分时起始日期：': 'Initial timeline import start date:',
       '初次导入分笔起始日期：': 'Initial tick import start date:',
       '初次导入日线起始日期：': 'Initial daily-bar import start date:',
       '加入知识星球进行捐赠（可同时在3台设备上使用捐赠功能）,或者请作者喝杯☕️，谢谢': 'Join the Zhishi Xingqiu (Knowledge Planet) community to donate '
       '(donation features can be used on up to 3 devices at the same '
       'time), or buy the author a ☕️ — thank you',
       '同时使用': 'Use',
       '启动定时导入': 'Start Scheduled Import',
       '启动采集': 'Start Collection',
       '基金': 'Funds',
       '存储引擎设置': 'Storage Engine Settings',
       '存储设置': 'Storage Settings',
       '密码': 'Password',
       '导入 {} {} 记录数：{}': 'Imported {} {} records: {}',
       '导入 {} 分时记录数：{}': 'Imported {} timeline records: {}',
       '导入 {} 分笔记录数：{}': 'Imported {} tick records: {}',
       '导入 {} 记录数：{}': 'Imported {} records: {}',
       '导入1分钟线：': 'Importing 1-min bars:',
       '导入5分钟线：': 'Importing 5-min bars:',
       '导入分时数据：': 'Importing timeline data:',
       '导入分笔数据：': 'Importing tick data:',
       '导入完毕!': 'Import completed!',
       '导入完毕！': 'Import completed!',
       '导入执行时间：': 'Import execution time:',
       '导入日线：': 'Importing daily bars:',
       '导入权息数据：': 'Importing equity/dividend adjustment data:',
       '导入权息记录数：{}': 'Imported equity/dividend adjustment records: {}',
       '导入股票代码表': 'Importing the stock code list',
       '导入设置': 'Import Settings',
       '导入进展': 'Import Progress',
       '导入通达信财务记录数：{}': 'Imported TDX finance records: {}',
       '已停止': 'Stopped',
       '已启动，请在控制台日志查看是否正常运行': 'Started. Please check the console log to confirm it is running properly',
       '建议通过指定 load_hikyuu 参数的方式使用懒加载': 'It is recommended to enable lazy loading via the load_hikyuu parameter',
       '当前捐赠授权信息': 'Current Donation License Info',
       '您的授权即将到期，截止日期：{}!': 'Your license is about to expire; deadline: {}!',
       '手工执行导入': 'Run Import Manually',
       '执行导入': 'Run Import',
       '执行日志': 'Execution Log',
       '执行时间段1：': 'Execution period 1:',
       '执行时间段2：': 'Execution period 2:',
       '指定的目标数据存放目录不存在！': 'The specified target data directory does not exist!',
       ('捐赠增值功能以独立插件形式提供，与 Hikyuu 核心框架完全分离， 不修改、不侵入、不限制核心代码 ，'
        '不影响用户自行编译与二次开发。自 2.8.3 版本起，捐赠插件授权不再需要采集硬件信息，'
        '授权验证改为联网方式完成，支持最长 30 天离线宽限期，'
        '且 A 股交易时间段内不会进行联网验证，不影响盘中运行。'): 'Value-added '
       'donation '
       'features '
       'are '
       'provided '
       'as '
       'independent '
       'plug-ins, '
       'fully '
       'separated '
       'from '
       'the '
       'Hikyuu '
       'core '
       'framework '
       '— '
       'they '
       'do '
       'not '
       'modify, '
       'intrude '
       'upon '
       'or '
       'restrict '
       'the '
       'core '
       'code, '
       'and '
       'do '
       'not '
       'affect '
       "users' "
       'self-compilation '
       'and '
       'secondary '
       'development. '
       'Since '
       'version '
       '2.8.3, '
       'donation '
       'plug-in '
       'licensing '
       'no '
       'longer '
       'collects '
       'hardware '
       'information '
       'and '
       'completes '
       'verification '
       'online, '
       'supporting '
       'an '
       'offline '
       'grace '
       'period '
       'of '
       'up '
       'to '
       '30 '
       'days; '
       'online '
       'verification '
       'is '
       'not '
       'performed '
       'during '
       'A-share '
       'trading '
       'hours, '
       'so '
       'it '
       'does '
       'not '
       'affect '
       'intraday '
       'operation.',
       '捐赠权益': 'Donor benefits',
       '提示': 'Notice',
       '搜索通达信服务器': 'Searching TDX servers',
       '数据导入工具': 'Data Import Tool',
       '数据源设置': 'Data Source Settings',
       '无法连接通达信行情服务器！请检查网络设置！': 'Unable to connect to TDX quote servers! Please check your network settings!',
       '日线': 'Daily bars',
       '更新命令: pip instal hikyuu --upgrade': 'Update command: pip install hikyuu --upgrade',
       '最大缓存数量：': 'Max cache count:',
       '期货': 'Futures',
       '未选择需要导入的行情数据！': 'No market data to import has been selected!',
       '本机临时文件目录：': 'Local temporary file directory:',
       '板块信息更新完毕: {}': 'Sector info updated: {}',
       '正在启动任务....': 'Starting task....',
       '正在导入': 'Importing',
       '正在执行导入任务，请耐心等候！': 'An import task is running; please wait patiently!',
       '此处为 Hikyuu 运行时的数据预加载设置，请根据机器内存大小选择': "These are Hikyuu's runtime data preload settings; choose according "
       "to your machine's memory size",
       '测试数据库连接': 'Test Database Connection',
       '测试数据库连接失败': 'Database connection test failed',
       '测试连接': 'Test Connection',
       '用户名：': 'Username:',
       '界面语言': 'UI Language',
       '目标数据（HDF5）存放目录：': 'Target data (HDF5) storage directory:',
       '端口号：': 'Port:',
       '耗时：{:>.2f} 秒': 'Elapsed: {:>.2f} s',
       '耗时：{:>.2f} 秒 导入异常！': 'Elapsed: {:>.2f} s — import error!',
       '耗时：{:>.2f} 秒 （{:>.2f}分钟） {}': 'Elapsed: {:>.2f} s ({:>.2f} min) {}',
       '股票': 'Stocks',
       '行情数据源：': 'Market data source:',
       '行情采集服务': 'Market Data Collection Service',
       '警告': 'Warning',
       '详情参见：': 'See details: ',
       '请勿盘中导入！': 'Do not import during trading hours!',
       '请安装xtquant后再次尝试！': 'Please install xtquant and try again!',
       '请确认临时目录是否正确！': 'Please confirm that the temporary directory is correct!',
       '请确认通达信安装目录是否正确！': 'Please confirm that the TDX installation directory is correct!',
       '谨慎!!! 此处为全局设置，使用懒加载容易不小心遍历过多证券导致爆内存！！': 'Caution!!! This is a global setting; with lazy loading it is easy '
       'to inadvertently iterate over too many securities and exhaust '
       'memory!!',
       '跟随系统': 'Follow System',
       '运行中': 'Running',
       '选择': 'Browse',
       '通达信安装目录：': 'TDX installation directory:',
       '遵循Apache-2.0协议免费开源的高性能量化交易计算引擎，核心框架、回测、指标、交易模型等基础功能对所有用户完全免费、无限制。': 'free and open-source high-performance '
       'quantitative trading computing engine '
       'licensed under Apache-2.0; the core '
       'framework, backtesting, indicators, '
       'trading models and other basic '
       'features are completely free and '
       'unrestricted for all users.',
       '采集间隔（秒）：': 'Collection interval (seconds):',
       '错误': 'Error',
       '需要捐赠授权才能使用clickhouse引擎': 'A donation license is required to use the ClickHouse engine',
       '项目捐赠': 'Project Donation',
       '预加载120分钟线': 'Preload 120-min bars',
       '预加载15分钟线': 'Preload 15-min bars',
       '预加载1分钟线': 'Preload 1-min bars',
       '预加载30分钟线': 'Preload 30-min bars',
       '预加载5分钟线': 'Preload 5-min bars',
       '预加载60分钟线': 'Preload 60-min bars',
       '预加载分时线': 'Preload timeline',
       '预加载分笔': 'Preload ticks',
       '预加载半年线': 'Preload half-year bars',
       '预加载周线': 'Preload weekly bars',
       '预加载季线': 'Preload quarterly bars',
       '预加载年线': 'Preload yearly bars',
       '预加载日线': 'Preload daily bars',
       '预加载月线': 'Preload monthly bars',
       '预加载设置': 'Preload Settings',
       '（目前加载全部日线数据目前需要约需900M内存）': '(Loading all daily-bar data currently requires about 900 MB of memory)',
       '，感谢大家的支持！': '— thank you for your support!'}

_EN.update({
    '注：\n'
    '1、行情采集服务仅对预加载数据有效，在行情采集服务运行期间，hikyuu.interactive启动后，'
    '自行主动调用 start_spot_agent 函数后方自动连接采集服务获取行情数据，并更新预加载的内容数据。\n'
    '2、芝麻代理，实际已不维护，请自行实现参考代码处理。\n'
    '3、此处采集为网络采集（请勿过于频繁）。可参考安装目录下gui子目录下的 start_qmt.py'
    '（miniqmt已不可用）自行实现自有数据源的接入。':
    'Notes:\n'
    '1. The quote collection service only works with preloaded data. While the service is running, '
    'after hikyuu.interactive starts, call start_spot_agent explicitly to connect to the service, '
    'fetch quotes and update the preloaded data.\n'
    '2. The Zhima proxy is no longer maintained; implement it yourself using the reference code.\n'
    '3. Collection here is network-based (do not poll too frequently). See start_qmt.py under the '
    'gui directory (miniqmt is no longer available) to integrate your own data source.',
})

_current = 'zh'


def system_language():
    """按系统语言返回 zh / en。"""
    code = ''
    try:
        code = locale.getlocale()[0] or ''
    except Exception:
        pass
    if not code:
        try:
            code = locale.getdefaultlocale()[0] or ''
        except Exception:
            pass
    if not code:
        code = os.environ.get('LANG', '') or os.environ.get('LC_ALL', '')
    code = str(code).lower()
    # 中文 Windows 的 locale 名称为 "Chinese (Simplified)_China"，不只以 zh 开头
    return 'zh' if code.startswith(('zh', 'chinese')) else 'en'


def resolve(pref):
    """auto / zh / en -> 实际语言。"""
    if pref in ('zh', 'en'):
        return pref
    return system_language()


def set_language(pref):
    global _current
    _current = resolve(pref)
    return _current


def get_language():
    return _current


def tr(text):
    if _current == 'en':
        return _EN.get(text, text)
    return text
