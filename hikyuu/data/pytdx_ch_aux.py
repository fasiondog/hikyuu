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

import datetime
import math
import re
import sys

import akshare as ak

from hikyuu.data.common import (
    MARKET, STOCKTYPE, get_a_stktype_list, get_index_code_name_list,
    get_stk_code_name_list, get_stktype_list,
)
from hikyuu.data.common_clickhouse import get_codepre_list, get_stock_list, get_table
from hikyuu.data.pytdx_ch_detail import import_details, read_symbol
from hikyuu.data.pytdx_ch_funds import get_listed_funds
from hikyuu.util import hku_catch, hku_error, hku_warn


def ProgressBar(cur, total):
    percent = "{:.0%}".format(cur / total)
    sys.stdout.write("\r")
    sys.stdout.write("[%-50s] %s" % ("=" * int(math.floor(cur * 50 / total)), percent))
    sys.stdout.flush()


def _update_security(connect, old, name, kind, valid, end_date):
    """Never delete a security before its replacement has been written."""
    market, code, old_name, old_type, old_valid, start, old_end = old
    params = dict(market=market, code=code, name=name, kind=kind, valid=valid, end=end_date,
                  old_name=old_name, old_type=old_type, old_valid=old_valid, start=start, old_end=old_end)
    connect.command(
        "ALTER TABLE hku_base.stock UPDATE name=%(name)s, type=%(kind)s, valid=%(valid)s, endDate=%(end)s "
        "WHERE market=%(market)s AND code=%(code)s AND name=%(old_name)s AND type=%(old_type)s "
        "AND valid=%(old_valid)s AND startDate=%(start)s AND endDate=%(old_end)s",
        parameters=params, settings={"mutations_sync": 1})
    rows = connect.query(
        "SELECT name,type,valid,startDate,endDate FROM hku_base.stock "
        "WHERE market=%(market)s AND code=%(code)s LIMIT 2",
        parameters={'market': market, 'code': code}).result_rows
    if len(rows) != 1 or tuple(rows[0]) != (name, kind, valid, start, end_date):
        raise RuntimeError(f"{market}{code} 证券信息更新后核对不符")


@hku_catch(trace=True, re_raise=True)
def import_index_name(connect):
    """
    导入所有指数代码表

    :param connect: ClickHouse 客户端
    :return: 指数个数
    """
    index_list = get_index_code_name_list()
    if not index_list:
        return 0

    sql = f"select market, code, name, type, valid, startDate, endDate from hku_base.stock where type={STOCKTYPE.INDEX}"
    a = connect.query(sql)
    a = a.result_rows
    oldStockDict = {}
    for oldstock in a:
        oldcode = f"{oldstock[0]}{oldstock[1]}"
        oldStockDict[oldcode] = oldstock

    today = datetime.date.today()
    today = today.year * 10000 + today.month * 100 + today.day
    insert_records = []
    for index in index_list:
        market_code = index["market_code"]
        if not re.fullmatch(r'(?:SH|SZ|BJ)[0-9]{6}', market_code):
            continue
        market, code = market_code[:2], market_code[2:]
        if market_code in oldStockDict:
            old = oldStockDict[market_code]
            if old[4] == 0:
                _update_security(connect, old, index["name"], STOCKTYPE.INDEX, 1, 99999999)
        else:
            insert_records.append((market, code, index["name"], STOCKTYPE.INDEX, 1, today, 99999999))

    if insert_records:
        ic = connect.create_insert_context(table='stock', database='hku_base',
                                           column_names=['market', 'code', 'name',
                                                         'type', 'valid', 'startDate', 'endDate'],
                                           data=insert_records)
        connect.insert(context=ic)
    return len(index_list)


def _delisted_codes(market):
    if market == MARKET.SH:
        frame = ak.stock_info_sh_delist()
        column = '公司代码'
    elif market == MARKET.SZ:
        frame = ak.stock_info_sz_delist('终止上市公司')
        column = '证券代码'
    else:
        return set()
    if frame.empty:
        return set()
    codes = {str(v).strip() for v in frame[column].dropna()}
    return {code for code in codes if re.fullmatch('[0-9]{6}', code)}


@hku_catch(trace=True, re_raise=True)
def import_stock_name(connect, api, market, quotations=None, *, issues=None):
    """更新每只股票的名称、当前是否有效性、起始日期及结束日期
    基金目录可能不完整，未出现的基金保留原状态。

    :param connect: ClickHouse 客户端
    :param api: pytdx接口，必须在函数外进行连接
    :param market: 'SH' | 'SZ'
    :param quotations: 待导入的行情类别，空为导入全部 'stock' | 'fund' | 'bond' | None
    """
    if market not in (MARKET.SH, MARKET.SZ, MARKET.BJ):
        raise ValueError("未知市场")
    stktype_list = tuple(t for t in get_stktype_list(quotations) if t != STOCKTYPE.INDEX)
    funds = (STOCKTYPE.ETF, STOCKTYPE.FUND)
    with_stock = any(t in stktype_list for t in get_a_stktype_list())
    with_funds = any(t in stktype_list for t in funds)
    if issues is None:
        issues = []
    deSet, stk_list = set(), []
    if with_stock:
        try:
            deSet = _delisted_codes(market)
            stk_list = get_stk_code_name_list(market)
        except Exception as exc:
            hku_warn("{} 股票名单读取异常 {}", market, type(exc).__name__)
        if not stk_list:
            issues.append(f"{market} 股票名单不可用，保留原状态")
            hku_error("获取 {} 股票代码表失败", market)
    newStockDict = {}
    for stock in stk_list:
        code, name = str(stock["code"]).strip(), str(stock["name"]).strip()
        if not re.fullmatch('[0-9]{6}', code) or name.lower() in ('', 'nan', 'none', 'null', '--'):
            continue
        if code not in deSet:
            newStockDict[code] = name

    if stk_list and not newStockDict:
        issues.append(f"{market} 股票名单没有有效代码，保留原状态")
    if not newStockDict:
        stktype_list = tuple(t for t in stktype_list if t not in get_a_stktype_list())
        if not stktype_list:
            return 0

    fund_names = {}
    if with_funds and market in (MARKET.SH, MARKET.SZ):
        rows = get_listed_funds(market, issues)
        fund_names = {r['code']: r['name'] for r in rows}
        if not fund_names:
            issues.append(f"{market} 无可核实的场内基金名单，保留原状态")

    # 号码前缀
    codepre_list = get_codepre_list(connect, market, quotations)

    sql = ("select market, code, name, type, valid, startDate, endDate from hku_base.stock "
           f"where market='{market}' and type in {stktype_list}")
    a = connect.query(sql)
    a = a.result_rows
    oldStockDict = {}
    insert_records = []
    unconfirmed, recheck, missing_stocks = [], [], []
    for oldstock in a:
        oldcode = oldstock[1]
        oldStockDict[oldcode] = oldstock

        oldname, oldtype, oldvalid, _, oldendDate = oldstock[2:]

        # A missing code is not evidence of delisting. A NAV entry alone
        # cannot reverse a historical delisting either. Preserve the original
        # exchange short name and dates until a status change is verified.
        if oldtype in funds:
            if oldvalid and oldcode not in fund_names:
                unconfirmed.append(oldcode)
            elif not oldvalid and oldcode in fund_names:
                recheck.append(oldcode)
            continue

        if oldcode not in newStockDict and oldcode not in deSet:
            if oldvalid and oldtype in get_a_stktype_list():
                missing_stocks.append(oldcode)
            continue

        if oldtype not in get_a_stktype_list():
            continue

        # 检测是否类型发生变化
        newtype = oldtype
        for codepre in codepre_list:
            length = len(codepre[0])
            if oldcode[:length] == codepre[0]:
                if codepre[1] in stktype_list and codepre[1] in get_a_stktype_list():
                    newtype = codepre[1]
                break

        # 名单遗漏、临时停牌不表示退市。仅处理交易所明确列出的退市代码。
        if oldvalid and oldcode in deSet:
            _update_security(connect, oldstock, oldname, newtype, 0, oldendDate)
        elif oldcode in newStockDict:
            name = newStockDict[oldcode]
            if name != oldname or not oldvalid or oldtype != newtype:
                _update_security(connect, oldstock, name, newtype, 1, 99999999)

    for codes, label in ((missing_stocks, '股票名单缺项，保留原状态'),
                         (unconfirmed, '基金名单缺项，保留原状态'),
                         (recheck, '已停用基金待复核，未自动恢复')):
        if codes:
            sample = '、'.join(sorted(codes)[:5])
            summary = f"{market} {label}，共 {len(codes)} 只，示例 {sample}"
            issues.append(summary)
            hku_warn("{}", summary)
    newStockDict.update(fund_names)
    # 处理新出现的股票
    today = datetime.date.today()
    today = today.year * 10000 + today.month * 100 + today.day
    count = 0
    for code in newStockDict:
        if code not in oldStockDict:
            for codepre in codepre_list:
                length = len(codepre[0])
                if code[:length] == codepre[0]:
                    if codepre[1] not in stktype_list or (codepre[1] in funds) != (code in fund_names):
                        break
                    count += 1
                    insert_records.append((market, code, newStockDict[code], codepre[1], 1, today, 99999999))
                    break

    if insert_records:
        ic = connect.create_insert_context(table='stock', database='hku_base',
                                           column_names=['market', 'code', 'name',
                                                         'type', 'valid', 'startDate', 'endDate'],
                                           data=insert_records)
        connect.insert(context=ic)
    return count


def get_trans_table(connect, market, code):
    return get_table(connect, market, code, 'transdata')


def get_time_table(connect, market, code):
    return get_table(connect, market, code, 'timeline')


def import_on_stock_trans(connect, api, market, stock_record, max_days):
    return read_symbol(connect, api, market, stock_record, max_days, 'TRANS')


def import_on_stock_time(connect, api, market, stock_record, max_days):
    return read_symbol(connect, api, market, stock_record, max_days, 'TIME')


def import_trans(connect, market, quotations, api, dest_dir, max_days=30, progress=ProgressBar):
    stocks = get_stock_list(connect, market.upper(), quotations)
    return import_details(connect, market, quotations, api, max_days, progress, 'TRANS', stocks)


def import_time(connect, market, quotations, api, dest_dir, max_days=9000, progress=ProgressBar):
    stocks = get_stock_list(connect, market.upper(), quotations)
    return import_details(connect, market, quotations, api, max_days, progress, 'TIME', stocks)
