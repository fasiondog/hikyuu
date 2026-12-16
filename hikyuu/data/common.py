# coding:utf-8
#
# The MIT License (MIT)
#
# Copyright (c) 2010-2019 fasiondog/hikyuu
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

import requests
import re
import akshare as ak
import pandas as pd
import datetime
import json
import os
import math
from hikyuu.util import *


class MARKET:
    SH = 'SH'
    SZ = 'SZ'
    BJ = 'BJ'


g_market_list = [MARKET.SH, MARKET.SZ, MARKET.BJ]


class MARKETID:
    SH = 1
    SZ = 2
    BJ = 3


class STOCKTYPE:
    BLOCK = 0  # 板块
    A = 1  # A股
    INDEX = 2  # 指数
    B = 3  # B股
    FUND = 4  # 基金（非ETF）
    ETF = 5  # ETF
    ND = 6  # 国债
    BOND = 7  # 其他债券
    GEM = 8  # 创业板
    START = 9  # 科创板
    A_BJ = 11  # 北交所A股


def get_a_stktype_list():
    """获取A股市场证券类型元组，含B股"""
    return (STOCKTYPE.A, STOCKTYPE.INDEX, STOCKTYPE.B, STOCKTYPE.GEM, STOCKTYPE.START, STOCKTYPE.A_BJ)


def get_stktype_list(quotations=None):
    """
    根据行情类别获取股票类别元组

    :param quotations: 'stock'（股票） | 'fund'（基金） | 'bond'（债券）
    :rtype: tuple
    :return: 股票类别元组
    """
    if not quotations:
        return (1, 2, 3, 4, 5, 6, 7, 8, 9, 11)

    result = []
    for quotation in quotations:
        new_quotation = quotation.lower()
        if new_quotation == 'stock':
            result += list(get_a_stktype_list())
        elif new_quotation == 'fund':
            result += [STOCKTYPE.FUND, STOCKTYPE.ETF]
        elif new_quotation == 'bond':
            result += [STOCKTYPE.ND, STOCKTYPE.BOND]
        else:
            print('Unknow quotation: {}'.format(quotation))

    return tuple(result)


@hku_catch(ret=[], trace=True)
@timeout(30)
def get_stk_code_name_list(market: str) -> list:
    """
    获取指定证券交易所股票代码与名称列表
    :return: 代码名称对组成的列表：[{'code': 'code1': 'name': 'name1'}, ...]
    """
    # 获取深圳股票代码表
    if market == MARKET.SZ:
        ind_list = ["A股列表", "B股列表"]
        df = None
        for ind in ind_list:
            tmp_df = ak.stock_info_sz_name_code(ind)
            tmp_df.rename(columns={'A股代码': 'code', 'A股简称': 'name'}, inplace=True)
            df = pd.concat([df, tmp_df]) if df is not None else tmp_df
        hku_info("获取深圳证券交易所股票数量: {}", len(df) if df is not None else 0)
        return df[['code', 'name']].to_dict(orient='records') if df is not None else []

    # 获取上证股票代码表
    if market == MARKET.SH:
        ind_list = ["主板A股", "主板B股", "科创板"]
        df = None
        for ind in ind_list:
            tmp_df = ak.stock_info_sh_name_code(ind)
            tmp_df.rename(columns={'证券代码': 'code', '证券简称': 'name'}, inplace=True)
            df = pd.concat([df, tmp_df]) if df is not None else tmp_df
        hku_info("获取上海证券交易所股票数量: {}", len(df) if df is not None else 0)
        return df[['code', 'name']].to_dict(orient='records') if df is not None else []

    # 获取北京股票代码表
    if market == MARKET.BJ:
        df = ak.stock_info_bj_name_code()
        df.rename(columns={'证券代码': 'code', '证券简称': 'name'}, inplace=True)
        hku_info("获取北京证券交易所股票数量: {}", len(df) if df is not None else 0)
        return df[['code', 'name']].to_dict(orient='records') if df is not None else []


@hku_catch(ret=[], trace=True)
@timeout(60)
def get_index_code_name_list() -> list:
    """
    获取所有股票指数代码名称列表
    从新浪获取，多次频繁调用会被封禁IP，需10分钟后再试

    :return: [{'market_code': 'SHxxx'}, ...]
    """
    for name in ('index_zh_spot_sina', 'stock_zh_index_spot_sina',
                 'index_zh_spot_em', 'stock_zh_index_spot_em', 'stock_zh_index_spot'):
        if hasattr(ak, name):
            df = getattr(ak, name)()
            break
    else:
        hku_error("未找到可用的 akshare 指数行情接口")
        return []
    res = [{'market_code': df.loc[i]['代码'].upper(), 'name': df.loc[i]['名称']} for i in range(len(df))]
    ret = [v for v in res if len(v['market_code']) == 8]
    return ret


g_fund_code_name_list = {}
for market in g_market_list:
    g_fund_code_name_list[market] = []
g_last_get_fund_code_name_list_date = datetime.date(1990, 12, 9)

# 基金代码表基线缓存文件：持久化上次完整抓取结果，使缩水检测跨进程、跨天生效
g_fund_code_cache_file = os.path.join(os.path.expanduser('~'), '.hikyuu', 'fund_code_name_cache.json')


def _load_fund_code_cache():
    """启动时加载上次抓取的基金代码表基线"""
    try:
        with open(g_fund_code_cache_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
        for m, items in data.items():
            if m in g_fund_code_name_list and items:
                g_fund_code_name_list[m] = [dict(code=code, name=name) for code, name in items.items()]
    except (OSError, ValueError):
        pass


def _save_fund_code_cache():
    try:
        data = {m: {v['code']: v['name'] for v in g_fund_code_name_list[m]}
                for m in g_market_list if g_fund_code_name_list[m]}
        with open(g_fund_code_cache_file, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False)
    except OSError:
        pass


_load_fund_code_cache()

# 数据源漏收但仍在交易的基金，固定补入基金代码表
g_extra_fund_list = {
    'SH': {'511880': '银华日利ETF', '511990': '华宝添益ETF'}  # 沪市货币ETF，同花顺及上交所接口均未收录
}


@hku_catch(ret=[], trace=True)
@timeout(60)
def get_fund_code_name_list(market: str) -> list:
    """
    获取基金代码名称列表 (来源: 同花顺 ETF/LOF + 上交所 ETF + 新浪封闭式基金)
    """
    # 保证一天只获取一次基金代码表，防止对数据源的频繁访问
    global g_last_get_fund_code_name_list_date
    now = datetime.date.today()
    if now <= g_last_get_fund_code_name_list_date:
        return g_fund_code_name_list[market]

    new_list = {m: {} for m in g_market_list}
    for ind in ('ETF', 'LOF'):
        try:
            df = ak.fund_etf_category_ths(symbol=ind)
        except Exception as e:
            hku_error("获取同花顺 {} 列表失败! {}", ind, str(e))
            continue
        for _, row in df.iterrows():
            code = str(row['基金代码']).strip()
            if not code or code[0] not in ('1', '5'):
                continue
            code_market = MARKET.SZ if code[0] == '1' else MARKET.SH
            new_list[code_market][code] = str(row['基金名称']).strip()

    # 上交所 ETF 补充
    try:
        df = ak.fund_etf_scale_sse()
        for _, row in df.iterrows():
            code = str(row['基金代码']).strip()
            new_list[MARKET.SH].setdefault(code, str(row['基金简称']).strip())
    except Exception as e:
        hku_error("获取上交所 ETF 列表失败! {}", str(e))

    # 新浪封闭式基金补充 REIT
    try:
        df = ak.fund_etf_category_sina('封闭式基金')
        for _, row in df.iterrows():
            code = str(row['代码']).strip()
            code_market = code[:2].upper()
            if code_market in g_market_list:
                new_list[code_market].setdefault(code[2:], str(row['名称']).strip())
    except Exception as e:
        hku_error("获取新浪封闭式基金列表失败! {}", str(e))

    if not any(new_list.values()):
        hku_error("获取基金列表失败，暂用上次结果")
        return g_fund_code_name_list[market]

    # 补入数据源漏收的基金
    for m, extra in g_extra_fund_list.items():
        for code, name in extra.items():
            new_list[m].setdefault(code, name)

    # 逐市场替换，避免某个市场的数据源失败时把原列表清空；
    # 较基线缩水过大（净值类数据源在未发布完成时段会只返回部分数据）视为异常，沿用上次结果
    for m in g_market_list:
        if not new_list[m]:
            continue
        old_list = g_fund_code_name_list[m]
        old_count = len(old_list)
        if old_count and len(new_list[m]) * 5 < old_count * 4:
            hku_warn("获取 {} 基金列表数量异常缩水({} -> {})，疑似数据源不完整，沿用上次结果", m, old_count,
                     len(new_list[m]))
            continue
        # 与基线合并补齐（部分数据源存在覆盖缺口），基金代码只增不减，避免正常交易的基金被误判退市
        for item in old_list:
            new_list[m].setdefault(item['code'], item['name'])
        g_fund_code_name_list[m] = [dict(code=code, name=name) for code, name in new_list[m].items()]
    g_last_get_fund_code_name_list_date = now
    _save_fund_code_cache()
    hku_info("获取基金列表数量: {}", len(g_fund_code_name_list[market]))
    return g_fund_code_name_list[market]


@hku_catch(ret=[], trace=True)
def get_new_holidays():
    """获取新的交易所休假日历"""
    res = requests.get('https://www.tdx.com.cn/url/holiday/', timeout=60)
    res.encoding = res.apparent_encoding
    ret = re.findall(r'<textarea id="data" style="display:none;">([\s\w\d\W]+)</textarea>', res.text, re.M)[0].strip()
    day = [d.split('|')[:4] for d in ret.split('\n')]
    return [v[0] for v in day if len(v) >= 3 and v[2] == '中国']


# Markets sharing the China trading calendar: the holiday data source covers China only;
# HK/US/FX/crypto have no holiday rows - weekdays are non-holidays, weekends by weekend rules
CN_HOLIDAY_MARKETS = ("SH", "SZ", "BJ", "SHF", "DCE", "CZC", "CFE", "GFE", "INE")


@hku_catch(ret=[], trace=True)
@timeout(60)
def get_china_bond10_rate(start_date="19901219"):
    """获取中国国债收益率10年"""
    # akshare 1.20.41 将 bond_zh_us_rate 更名为 bond_zh_us_yield_em
    ak_func = ak.bond_zh_us_yield_em if hasattr(ak, 'bond_zh_us_yield_em') else ak.bond_zh_us_rate
    bond_zh_us_rate_df = ak_func(start_date)
    df = bond_zh_us_rate_df[['中国国债收益率10年', '日期']].dropna()
    return [(v[1].strftime('%Y%m%d'), int(v[0]*10000)) for v in df.values]


def modifiy_code(code):
    if code.startswith(('0', '3', '5', '20')):
        return 'SZ' + code
    if code.startswith(('1', '4', '8', '92')):
        return 'BJ' + code
    if code.startswith(('6', '900')):
        return 'SH' + code
    else:
        hku_warn("Unknow code: {}", code)
        return None


def historyfinancialreader(filepath):
    """
    读取解析通达信目录的历史财务数据（来源: onefish, 公众号：一鱼策略）
    :param filepath: 字符串类型。传入文件路径
    :return: DataFrame格式。返回解析出的财务文件内容
    """
    import struct

    cw_file = open(filepath, 'rb')
    header_pack_format = '<1hI1H3L'
    header_size = struct.calcsize(header_pack_format)
    stock_item_size = struct.calcsize("<6s1c1L")
    data_header = cw_file.read(header_size)
    stock_header = struct.unpack(header_pack_format, data_header)
    max_count = stock_header[2]
    file_date = stock_header[1]
    # print(file_date)
    report_size = stock_header[4]
    report_fields_count = int(report_size / 4)
    report_pack_format = '<{}f'.format(report_fields_count)
    results = []
    for stock_idx in range(0, max_count):
        cw_file.seek(header_size + stock_idx * struct.calcsize("<6s1c1L"))
        si = cw_file.read(stock_item_size)
        stock_item = struct.unpack("<6s1c1L", si)
        code = stock_item[0].decode("utf-8")
        foa = stock_item[2]
        cw_file.seek(foa)
        info_data = cw_file.read(struct.calcsize(report_pack_format))
        cw_info = list(struct.unpack(report_pack_format, info_data))
        raw_date = cw_info[313]  # 财务公告日期
        if not math.isfinite(raw_date):
            hku_warn("Ignore invalid report_date: {}", raw_date)
            continue
        report_date = int(raw_date)
        report_date = 19000000 + report_date if report_date > 800000 else 20000000 + report_date
        year = report_date // 10000
        month = (report_date // 100) % 100
        day = report_date % 100
        if month == 0 and day == 0:
            report_date = year * 10000 + 101
        elif not (1 <= month <= 12 and 1 <= day <= 31):
            hku_warn("Ignore invalid report_date: {}", report_date)
            continue
        results.append((file_date, modifiy_code(code), report_date, info_data))
    cw_file.close()
    return results
