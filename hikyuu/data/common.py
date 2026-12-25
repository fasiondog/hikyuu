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
import shutil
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


g_downloads_path = os.path.join(os.path.expanduser('~'), '.hikyuu', 'downloads')
g_default_namelist_path = os.path.join(os.path.dirname(__file__), 'default_namelist')

# 抓取数量低于基线的 80% 视为异常缩水；基线为包内默认快照时仅防严重残缺（低于 50%）
NAMELIST_SHRINK_RATIO = 0.8
NAMELIST_DEFAULT_SHRINK_RATIO = 0.5


def _save_local_cache(filepath, data):
    """保存数据到本地缓存文件（先写进程唯一的临时文件再替换，避免写入中断或并发写损坏缓存）"""
    tmp_file = f"{filepath}.{os.getpid()}.tmp"
    try:
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        with open(tmp_file, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp_file, filepath)
    except OSError as e:
        hku_warn("保存本地缓存失败! {}: {}", filepath, str(e))
        try:
            if os.path.exists(tmp_file):
                os.remove(tmp_file)
        except OSError:
            pass


def _load_local_cache(filepath):
    """读取本地缓存文件，文件不存在或内容损坏时返回 None"""
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _ensure_local_cache(cache_file):
    """本地缓存不存在或已损坏时，从安装包附带的默认列表复制一份"""
    default_file = os.path.join(g_default_namelist_path, os.path.basename(cache_file))
    if not os.path.exists(default_file):
        return
    if os.path.exists(cache_file):
        if _load_local_cache(cache_file) is not None:
            return
        hku_warn("本地缓存损坏，使用默认列表重建: {}", cache_file)
    tmp_file = f"{cache_file}.{os.getpid()}.tmp"
    try:
        os.makedirs(os.path.dirname(cache_file), exist_ok=True)
        shutil.copyfile(default_file, tmp_file)
        os.replace(tmp_file, cache_file)
        hku_info("复制默认列表到本地缓存: {}", cache_file)
    except OSError as e:
        hku_warn("复制默认列表失败! {}: {}", cache_file, str(e))
        try:
            if os.path.exists(tmp_file):
                os.remove(tmp_file)
        except OSError:
            pass


def _is_default_cache(cache_file):
    """缓存内容是否与安装包附带的默认列表一致（即基线来自默认快照而非真实抓取）"""
    default_file = os.path.join(g_default_namelist_path, os.path.basename(cache_file))
    default_data = _load_local_cache(default_file)
    if default_data is None:
        return False
    return _load_local_cache(cache_file) == default_data


@timeout(30)
def _fetch_stk_code_name_list(market: str) -> list:
    """从网络获取指定证券交易所股票代码与名称列表"""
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

    return []


@hku_catch(ret=[], trace=True)
def get_stk_code_name_list(market: str) -> list:
    """
    获取指定证券交易所股票代码与名称列表
    先尝试从网络获取并保存到本地缓存，网络异常时直接从本地缓存获取

    :return: 代码名称对组成的列表：[{'code': 'code1': 'name': 'name1'}, ...]
    """
    cache_file = os.path.join(g_downloads_path, 'namelist', f'stock_{market}.json')
    _ensure_local_cache(cache_file)
    try:
        stk_list = _fetch_stk_code_name_list(market)
    except Exception as e:
        hku_error("获取 {} 股票代码表失败! {}", market, str(e))
        stk_list = []

    if stk_list:
        baseline = _load_local_cache(cache_file)
        # 本地缓存为空（首次运行）时无基线可比，直接接受抓取结果；
        # 有基线时较上次结果缩水超过20%（数据源异常时只返回部分数据）视为异常，沿用上次结果。
        # 基线为包内默认快照时仅防严重残缺（缩水超过50%），避免快照过时误判。
        ratio = NAMELIST_DEFAULT_SHRINK_RATIO if _is_default_cache(cache_file) else NAMELIST_SHRINK_RATIO
        if baseline and len(stk_list) < len(baseline) * ratio:
            hku_warn("获取 {} 股票代码表数量异常缩水({} -> {})，疑似数据源不完整，沿用上次结果", market,
                     len(baseline), len(stk_list))
            return baseline
        _save_local_cache(cache_file, stk_list)
        return stk_list

    cached = _load_local_cache(cache_file)
    if cached:
        hku_warn("获取 {} 股票代码表失败，使用本地缓存: {}", market, cache_file)
        return cached

    return []


@timeout(60)
def _fetch_index_code_name_list() -> list:
    """从网络获取所有股票指数代码名称列表"""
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


@hku_catch(ret=[], trace=True)
def get_index_code_name_list() -> list:
    """
    获取所有股票指数代码名称列表
    先尝试从网络获取并保存到本地缓存，网络异常时直接从本地缓存获取
    从新浪获取，多次频繁调用会被封禁IP，需10分钟后再试

    :return: [{'market_code': 'SHxxx'}, ...]
    """
    cache_file = os.path.join(g_downloads_path, 'namelist', 'index.json')
    _ensure_local_cache(cache_file)
    try:
        index_list = _fetch_index_code_name_list()
    except Exception as e:
        hku_error("获取指数代码表失败! {}", str(e))
        index_list = []

    if index_list:
        _save_local_cache(cache_file, index_list)
        return index_list

    cached = _load_local_cache(cache_file)
    if cached:
        hku_warn("获取指数代码表失败，使用本地缓存: {}", cache_file)
        return cached

    return []


@timeout(30)
def _fetch_delist_stock_list(market: str) -> list:
    """从网络获取指定证券交易所退市股票代码列表"""
    de_list = []
    if market == MARKET.SH:
        df = ak.stock_info_sh_delist()
        if not df.empty:
            de_list = [str(code) for code in df['公司代码']]
    elif market == MARKET.SZ:
        for t in ['暂停上市公司', '终止上市公司']:
            df = ak.stock_info_sz_delist(t)
            if not df.empty:
                de_list.extend(str(code) for code in df['证券代码'])
    return de_list


@hku_catch(ret=set(), trace=True)
def get_delist_stock_list(market: str) -> set:
    """
    获取指定证券交易所退市股票代码集合
    先尝试从网络获取并保存到本地缓存，网络异常时直接从本地缓存获取
    """
    if market not in (MARKET.SH, MARKET.SZ):
        return set()

    cache_file = os.path.join(g_downloads_path, 'namelist', f'stock_{market}_delist.json')
    _ensure_local_cache(cache_file)
    try:
        de_list = _fetch_delist_stock_list(market)
    except Exception as e:
        hku_error("获取 {} 退市股票列表失败! {}", market, str(e))
        de_list = []

    if de_list:
        _save_local_cache(cache_file, de_list)
        return set(de_list)

    cached = _load_local_cache(cache_file)
    if cached is not None:
        hku_warn("获取 {} 退市股票列表失败，使用本地缓存: {}", market, cache_file)
        return set(cached)

    return set()


g_fund_code_name_list = {}
for market in g_market_list:
    g_fund_code_name_list[market] = []
g_last_get_fund_code_name_list_date = datetime.date(1990, 12, 9)

# 数据源漏收但仍在交易的基金，固定补入基金代码表
g_extra_fund_list = {
    'SH': {'511880': '银华日利ETF', '511990': '华宝添益ETF'}  # 沪市货币ETF，同花顺及上交所接口均未收录
}


@timeout(60)
def _fetch_fund_code_name_list() -> dict:
    """从网络获取各市场基金代码名称列表 (来源: 同花顺 ETF/LOF + 上交所 ETF + 新浪封闭式基金)"""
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
        return new_list

    # 补入数据源漏收的基金
    for m, extra in g_extra_fund_list.items():
        for code, name in extra.items():
            new_list[m].setdefault(code, name)

    return new_list


@hku_catch(ret=[], trace=True)
def get_fund_code_name_list(market: str) -> list:
    """
    获取基金代码名称列表 (来源: 同花顺 ETF/LOF + 上交所 ETF + 新浪封闭式基金)
    先尝试从网络获取并保存到本地缓存，网络异常时直接从本地缓存获取
    """
    # 保证一天只获取一次基金代码表，防止对数据源的频繁访问；
    # 内存为空时（如当日抓取仅部分市场成功）回退本地缓存
    global g_last_get_fund_code_name_list_date
    now = datetime.date.today()
    cache_file = os.path.join(g_downloads_path, 'namelist', f'fund_{market}.json')
    _ensure_local_cache(cache_file)
    if now <= g_last_get_fund_code_name_list_date:
        if g_fund_code_name_list[market]:
            return g_fund_code_name_list[market]
        cached = _load_local_cache(cache_file)
        if cached:
            hku_warn("获取 {} 基金列表失败，使用本地缓存: {}", market, cache_file)
            g_fund_code_name_list[market] = cached
            return cached
        return g_fund_code_name_list[market]

    try:
        new_list = _fetch_fund_code_name_list()
    except Exception as e:
        hku_error("获取基金列表失败! {}", str(e))
        new_list = {}

    if any(new_list.values()):
        for m in g_market_list:
            if not new_list[m]:
                continue
            m_cache_file = os.path.join(g_downloads_path, 'namelist', f'fund_{m}.json')
            _ensure_local_cache(m_cache_file)
            # 内存基线为真实抓取结果；磁盘基线若为包内默认快照，仅防严重残缺（缩水超过50%），
            # 避免快照过时误判
            baseline = g_fund_code_name_list[m]
            is_default = False
            if not baseline:
                baseline = _load_local_cache(m_cache_file)
                is_default = bool(baseline) and _is_default_cache(m_cache_file)
            # 本地缓存为空（首次运行）时无基线可比，直接接受抓取结果；
            # 有基线时较上次结果缩水超过20%（净值类数据源在未发布完成时段会只返回部分数据）视为异常，沿用上次结果
            ratio = NAMELIST_DEFAULT_SHRINK_RATIO if is_default else NAMELIST_SHRINK_RATIO
            if baseline and len(new_list[m]) < len(baseline) * ratio:
                hku_warn("获取 {} 基金列表数量异常缩水({} -> {})，疑似数据源不完整，沿用上次结果", m,
                         len(baseline), len(new_list[m]))
                if not g_fund_code_name_list[m]:
                    g_fund_code_name_list[m] = baseline
                continue
            g_fund_code_name_list[m] = [dict(code=code, name=name) for code, name in new_list[m].items()]
            _save_local_cache(m_cache_file, g_fund_code_name_list[m])
        g_last_get_fund_code_name_list_date = now

    if g_fund_code_name_list[market]:
        hku_info("获取基金列表数量: {}", len(g_fund_code_name_list[market]))
        return g_fund_code_name_list[market]

    cached = _load_local_cache(cache_file)
    if cached:
        hku_warn("获取基金列表失败，使用本地缓存: {}", cache_file)
        g_fund_code_name_list[market] = cached
        return cached

    return []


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
