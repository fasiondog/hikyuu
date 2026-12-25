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

import sys
import os
import math
import datetime
from hikyuu.data import _pytdx_stream as stream
from configparser import ConfigParser

from hikyuu.util import hku_error, hku_debug

from hikyuu import Datetime, roundEx, is_valid_license, KDataToClickHouseImporter
from hikyuu.data.common import *
from hikyuu.data.common_pytdx import to_pytdx_market, pytdx_get_day_trans
from hikyuu.data.common_clickhouse import (
    create_database,
    get_codepre_list,
    get_stock_list,
    get_table,
    _update_extern_data,
    from_ch_timestamp,
)


def ProgressBar(cur, total):
    percent = "{:.0%}".format(cur / total)
    sys.stdout.write("\r")
    sys.stdout.write("[%-50s] %s" % ("=" * int(math.floor(cur * 50 / total)), percent))
    sys.stdout.flush()


@hku_catch(ret=0, trace=True)
def import_index_name(connect):
    """
    导入所有指数代码表

    :param connect: sqlite3实例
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
        market, code = market_code[:2], market_code[2:]
        if market_code in oldStockDict:
            old = oldStockDict[market_code]
            if old[4] == 0:
                # connect.command(
                #     f"alter table hku_base.stock update valid=1, name='{index['name']}' where market='{market}' and code='{code}'")
                connect.command(
                    f"delete from hku_base.stock where market='{market}' and code='{code}'")
                insert_records.append((market, code, index["name"], STOCKTYPE.INDEX, 1, today, 99999999))
        else:
            insert_records.append((market, code, index["name"], STOCKTYPE.INDEX, 1, today, 99999999))

    if insert_records:
        ic = connect.create_insert_context(table='stock', database='hku_base',
                                           column_names=['market', 'code', 'name',
                                                         'type', 'valid', 'startDate', 'endDate'],
                                           data=insert_records)
        connect.insert(context=ic)
    return len(index_list)


@hku_catch(ret=0, trace=True)
def import_stock_name(connect, api, market, quotations=None):
    """更新每只股票的名称、当前是否有效性、起始日期及结束日期
    如果导入的代码表中不存在对应的代码，则认为该股已失效

    :param connect: sqlite3实例
    :param api: pytdx接口，必须在函数外进行连接
    :param market: 'SH' | 'SZ'
    :param quotations: 待导入的行情类别，空为导入全部 'stock' | 'fund' | 'bond' | None
    """
    deSet = set()  # 记录退市证券
    if market == MARKET.SH:
        df = ak.stock_info_sh_delist()
        l = df[['公司代码', '公司简称']].to_dict(orient='records') if not df .empty else []
        for stock in l:
            code = str(stock['公司代码'])
            deSet.add(code)
    elif market == MARKET.SZ:
        for t in ['暂停上市公司', '终止上市公司']:
            df = ak.stock_info_sz_delist(t)
            l = df[['证券代码', '证券简称']].to_dict(orient='records') if not df.empty else []
            for stock in l:
                code = str(stock['证券代码'])
                deSet.add(code)

    newStockDict = {}
    stk_list = get_stk_code_name_list(market)
    if not stk_list:
        hku_error("获取 {} 股票代码表失败", market)
        return 0

    fund_requested = not quotations or "fund" in [v.lower() for v in quotations]
    fund_list = []
    if fund_requested:
        fund_list = get_fund_code_name_list(market)
        stk_list.extend(fund_list)
    for stock in stk_list:
        code = str(stock["code"])
        if code not in deSet:
            newStockDict[code] = stock["name"]

    # 基金代码表较库内有效基金数缩水过大时，视为数据源异常，库内基金不因列表缺失被误判退市
    fund_types = (STOCKTYPE.FUND, STOCKTYPE.ETF)
    if fund_requested:
        a = connect.query(
            f"select count() from hku_base.stock where market='{market}' and valid=1 and type in {fund_types}"
        )
        db_fund_count = a.result_rows[0][0]
        if len(fund_list) * 5 < db_fund_count * 4:
            hku_warn("{} 基金代码表数量异常({})，不足库内有效基金数({})的80%，本次不失效库内基金", market, len(fund_list),
                     db_fund_count)
            a = connect.query(
                f"select code, name from hku_base.stock where market='{market}' and valid=1 and type in {fund_types}"
            )
            for code, name in a.result_rows:
                newStockDict.setdefault(str(code), str(name))

    # 号码前缀
    codepre_list = get_codepre_list(connect, market, quotations)

    stktype_list = get_stktype_list(quotations)
    stktype_list = list(stktype_list)
    stktype_list.remove(STOCKTYPE.INDEX)  # 移除指数类型
    stktype_list = tuple(stktype_list)
    sql = f"select market, code, name, type, valid, startDate, endDate from hku_base.stock where market='{market}' and type in {stktype_list}"
    a = connect.query(sql)
    a = a.result_rows
    oldStockDict = {}
    insert_records = []
    for oldstock in a:
        oldcode = oldstock[1]
        oldStockDict[oldcode] = oldstock

        oldname, oldtype, oldvalid, oldstartDate, oldendDate = oldstock[2], oldstock[3], oldstock[4], oldstock[5], oldstock[6]

        # 检测是否类型发生变化
        newtype = oldtype
        for codepre in codepre_list:
            length = len(codepre[0])
            if oldcode[:length] == codepre[0]:
                if oldtype != codepre[1]:
                    newtype = codepre[1]
                break

        # 新的代码表中无此股票，则置为无效
        if (oldvalid == 1) and ((oldcode not in newStockDict) or oldcode in deSet):
            sql = f"delete from hku_base.stock where market='{market}' and code='{oldcode}'"
            connect.command(sql)
            insert_records.append((market, oldcode, oldname, newtype, 0, oldstartDate, oldendDate))

        # 股票名称发生变化，更新股票名称;如果原无效，则置为有效
        if oldcode in newStockDict:
            if oldname != newStockDict[oldcode] or oldvalid == 0 or oldtype != newtype:
                sql = f"delete from hku_base.stock where market='{market}' and code='{oldcode}'"
                connect.command(sql)
                insert_records.append((market, oldcode, newStockDict[oldcode], newtype, 1, oldstartDate, 99999999))

    # 处理新出现的股票
    today = datetime.date.today()
    today = today.year * 10000 + today.month * 100 + today.day
    count = 0
    for code in newStockDict:
        if code not in oldStockDict:
            for codepre in codepre_list:
                length = len(codepre[0])
                if code[:length] == codepre[0]:
                    count += 1
                    insert_records.append((market, code, newStockDict[code], codepre[1], 1, today, 99999999))
                    break

    if insert_records:
        ic = connect.create_insert_context(table='stock', database='hku_base',
                                           column_names=['market', 'code', 'name',
                                                         'type', 'valid', 'startDate', 'endDate'],
                                           data=insert_records)
        connect.insert(context=ic)
    # print('%s新增股票数：%i' % (market.upper(), count))
    return count


def guess_day_n_step(last_datetime):
    last_date = int(last_datetime // 10000)
    today = datetime.date.today()

    last_y = last_date // 10000
    n = int((today.year - last_y + 1) * 250 // 800)

    step = 800
    if n < 1:
        last_m = last_date // 100 - last_y * 100
        last_d = last_date - (last_y * 10000 + last_m * 100)
        step = (today - datetime.date(last_y, last_m, last_d)).days + 1
        if step > 800:
            n = 1
            step = 800
    return (n, step)


def guess_1min_n_step(last_datetime):
    last_date = int(last_datetime // 10000)
    today = datetime.date.today()

    last_y = last_date // 10000
    last_m = last_date // 100 - last_y * 100
    last_d = last_date - (last_y * 10000 + last_m * 100)

    n = int(((today - datetime.date(last_y, last_m, last_d)).days * 240 + 1) // 800)
    step = 800
    if n < 1:
        step = (today - datetime.date(last_y, last_m, last_d)).days * 240 + 1
    elif n > 99:
        n = 99

    return (n, step)


def guess_5min_n_step(last_datetime):
    last_date = int(last_datetime // 10000)
    today = datetime.date.today()

    last_y = last_date // 10000
    last_m = last_date // 100 - last_y * 100
    last_d = last_date - (last_y * 10000 + last_m * 100)

    n = int(((today - datetime.date(last_y, last_m, last_d)).days * 48 + 1) // 800)
    step = 800
    if n < 1:
        step = (today - datetime.date(last_y, last_m, last_d)).days * 48 + 1
    elif n > 99:
        n = 99

    return (n, step)


def import_one_stock_data(
    connect, api, market, ktype, stock_record, startDate=199012191500
):
    return stream.bars(connect, api, market.upper(), ktype, stock_record, startDate)


def update_stock_info(connect, market):
    sql = f"SELECT a.code, a.valid, a.startDate, a.endDate, b.min_date, b.max_date FROM hku_base.stock a JOIN (SELECT market, code, toInt32(min(date)) AS min_date, toInt32(max(date)) AS max_date FROM hku_data.day_k WHERE market = '{market}' GROUP BY market, code) b ON a.market = b.market AND a.code = b.code"
    # hku_info(sql)
    a = connect.query(sql)
    a = a.result_rows
    for v in a:
        code, valid, startDate, endDate, min_date, max_date = v
        now_start = from_ch_timestamp(min_date).ymd
        now_end = from_ch_timestamp(max_date).ymd
        if valid == 1 and now_start != startDate:
            sql = f"alter table hku_base.stock update startDate={now_start}, endDate=99999999 where market='{market}' and code='{code}'"
            connect.command(sql)
        elif valid == 0 and now_end != endDate:
            sql = f"alter table hku_base.stock update startDate={now_start}, endDate={now_end} where market='{market}' and code='{code}'"
            connect.command(sql)
        if ((code == "000001" and market == MARKET.SH)
            or (code == "399001" and market == MARKET.SZ)
                or (code == "830799" and market == MARKET.BJ)):
            sql = f"alter table hku_base.market update lastDate={now_end} where market='{market}'"
            connect.command(sql)


def clear_extern_data(connect, market, data_type):
    """Kept for callers using the old API. The importer now refreshes only affected tails."""
    hku_warn("保留 {} {} 原扩展数据，由导入任务逐只更新", market, data_type)


@hku_catch(ret=None)
def get_clickhouse_importer():
    filename = os.path.expanduser('~') + '/.hikyuu/hikyuu.ini'
    config = ConfigParser()
    config.read(filename, encoding='utf-8')
    importer = KDataToClickHouseImporter()
    return importer if importer.set_config(config.get("kdata", "host"), config.getint("kdata", "port", fallback=9000),
                                           config.get("kdata", "usr"), config.get("kdata", "pwd")) else None


def import_data(
    connect,
    market,
    ktype,
    quotations,
    api,
    dest_dir,
    startDate=199012190000,
    progress=ProgressBar,
):
    """Append verified pages without deleting the previous record on failure."""
    market = market.upper()
    stocks = get_stock_list(connect, market, quotations)
    duplicates = stream.check_list(market, stocks)
    issues = sorted(duplicates)
    add_record_count = 0
    for i, stock in enumerate(stocks):
        if stock[2] and stock[1] not in duplicates:
            count, success, last = import_one_stock_data(connect, api, market, ktype, stock, startDate)
            add_record_count += count
            if not success:
                issues.append(f'{market}{stock[1]} {ktype} {last}')
            elif ktype in ('DAY', '5MIN'):
                updates = _update_extern_data(connect, market, stock[1], ktype, stream.refresh_tail)
                for period, rows in updates.items():
                    if rows:
                        connect.insert(get_table(connect, market, stock[1], period)[0], rows)
        if progress:
            progress(i, len(stocks))

    stream.finish(issues, add_record_count)

    # 导入完成后检查重复数据（仅警告，不删除）- 在 OPTIMIZE 之前执行
    try:
        table_info = get_table(connect, market, '000001', ktype)
        full_table_name = table_info[0]  # 完整表名，如 'hku_data.day_k'

        # 只检查当前 market 和 ktype 的股票是否有重复（仅检查最近 5 天）
        check_sql = f"""
            SELECT
                code,
                count(distinct_dates) as duplicate_date_count,
                sum(dup_count) as total_duplicate_records
            FROM (
                SELECT
                    code,
                    `date` as distinct_dates,
                    count(*) as dup_count
                FROM {full_table_name}
                WHERE market = '{market}'
                  AND `date` >= toInt32(toUnixTimestamp(now() - INTERVAL 5 DAY))
                GROUP BY code, `date`
                HAVING count() > 1
            )
            GROUP BY code
            ORDER BY duplicate_date_count DESC, total_duplicate_records DESC
        """

        result = connect.query(check_sql)
        dup_list = result.result_rows

        if len(dup_list) > 0:
            total_dups = sum(row[2] for row in dup_list)
            hku_warn(f"\n{'='*80}")
            hku_warn(f"【重复数据警告】{market}市场 {ktype}K 线存在重复数据！（近 5 天）")
            hku_warn(f"共发现 {len(dup_list)} 只股票存在重复")
            hku_warn(f"总计 {total_dups} 条重复记录")
            hku_warn(f"\n前 20 只重复股票列表:")
            for i, row in enumerate(dup_list[:20], 1):
                hku_warn(f"  {i:2d}. {market}{row[0]}: {row[1]}个重复日期，{row[2]}条记录")
            if len(dup_list) > 20:
                hku_warn(f"  ... 还有 {len(dup_list) - 20} 只股票未显示")
            hku_warn(f"{'='*80}\n")
        else:
            hku_debug(f"{market}市场 {ktype}K 线近 5 天未发现重复数据")

    except Exception as e:
        hku_error(f"检查重复数据失败：{e}")

    if ktype == "DAY":
        update_stock_info(connect, market)

    return add_record_count


@hku_catch(trace=True, re_raise=True)
def get_trans_table(connect, market, code):
    return get_table(connect, market, code, 'transdata')


def import_on_stock_trans(connect, api, market, stock_record, max_days):
    return [r for page in stream.days(connect, api, market.upper(), stock_record, 'transdata', max_days) for r in page]


def import_trans(
    connect, market, quotations, api, dest_dir, max_days=30, progress=ProgressBar
):
    market = market.upper()
    add_record_count = stream.details(connect, api, market, get_stock_list(connect, market, quotations),
                                      'transdata', max_days, progress)

    # 导入完成后检查重复数据（仅警告，不删除）- 在 OPTIMIZE 之前执行
    try:
        table_info = get_trans_table(connect, market, '000001')
        full_table_name = table_info[0]  # 完整表名，如 'hku_data.transdata'

        # 只检查当前 market 的股票是否有重复（仅检查最近 5 天）
        check_sql = f"""
            SELECT
                code,
                count(distinct_dates) as duplicate_datetime_count,
                sum(dup_count) as total_duplicate_records
            FROM (
                SELECT
                    code,
                    `date` as distinct_dates,
                    count(*) as dup_count
                FROM {full_table_name}
                WHERE market = '{market}'
                  AND `date` >= toInt32(toUnixTimestamp(now() - INTERVAL 5 DAY))
                GROUP BY code, `date`
                HAVING count() > 1
            )
            GROUP BY code
            ORDER BY duplicate_datetime_count DESC, total_duplicate_records DESC
        """

        result = connect.query(check_sql)
        dup_list = result.result_rows

        if len(dup_list) > 0:
            total_dups = sum(row[2] for row in dup_list)
            hku_warn(f"\n{'='*80}")
            hku_warn(f"【重复数据警告】{market}市场 分笔数据存在重复数据！（近 5 天）")
            hku_warn(f"共发现 {len(dup_list)} 只股票存在重复")
            hku_warn(f"总计 {total_dups} 条重复记录")
            hku_warn(f"\n前 20 只重复股票列表:")
            for i, row in enumerate(dup_list[:20], 1):
                hku_warn(f"  {i:2d}. {market}{row[0]}: {row[1]}个重复时间点，{row[2]}条记录")
            if len(dup_list) > 20:
                hku_warn(f"  ... 还有 {len(dup_list) - 20} 只股票未显示")
            hku_warn(f"{'='*80}\n")
        else:
            hku_debug(f"{market}市场 分笔数据近 5 天未发现重复数据")

    except Exception as e:
        hku_error(f"检查重复数据失败：{e}")

    return add_record_count


def get_time_table(connect, market, code):
    return get_table(connect, market, code, 'timeline')


def import_on_stock_time(connect, api, market, stock_record, max_days):
    return [r for page in stream.days(connect, api, market.upper(), stock_record, 'timeline', max_days) for r in page]


def import_time(connect, market, quotations, api, dest_dir, max_days=9000, progress=ProgressBar):
    market = market.upper()
    add_record_count = stream.details(connect, api, market, get_stock_list(connect, market, quotations),
                                      'timeline', max_days, progress)

    # 导入完成后检查重复数据（仅警告，不删除）- 在 OPTIMIZE 之前执行
    try:
        table_info = get_time_table(connect, market, '000001')
        full_table_name = table_info[0]  # 完整表名，如 'hku_data.timeline'

        check_sql = f"""
            SELECT 
                code, 
                count(distinct_dates) as duplicate_datetime_count,
                sum(dup_count) as total_duplicate_records
            FROM (
                SELECT 
                    code, 
                    `date` as distinct_dates,
                    count(*) as dup_count
                FROM {full_table_name}
                WHERE market = '{market}'
                  AND `date` >= toInt32(toUnixTimestamp(now() - INTERVAL 5 DAY))
                GROUP BY code, `date`
                HAVING count() > 1
            )
            GROUP BY code
            ORDER BY duplicate_datetime_count DESC, total_duplicate_records DESC
        """

        result = connect.query(check_sql)
        dup_list = result.result_rows

        if len(dup_list) > 0:
            total_dups = sum(row[2] for row in dup_list)
            hku_warn(f"\n{'='*80}")
            hku_warn(f"【重复数据警告】{market}市场 分时数据存在重复数据！（近 5 天）")
            hku_warn(f"共发现 {len(dup_list)} 只股票存在重复")
            hku_warn(f"总计 {total_dups} 条重复记录")
            hku_warn(f"\n前 20 只重复股票列表:")
            for i, row in enumerate(dup_list[:20], 1):
                hku_warn(f"  {i:2d}. {market}{row[0]}: {row[1]}个重复时间点，{row[2]}条记录")
            if len(dup_list) > 20:
                hku_warn(f"  ... 还有 {len(dup_list) - 20} 只股票未显示")
            hku_warn(f"{'='*80}\n")
        else:
            hku_debug(f"{market}市场 分时数据近 5 天未发现重复数据")

    except Exception as e:
        hku_error(f"检查重复数据失败：{e}")

    return add_record_count


if __name__ == "__main__":
    import os
    from configparser import ConfigParser
    dev_config = ConfigParser()
    dev_config.read(os.path.expanduser("~") + '/workspace/dev.ini')
    db = 'clickhouse54-http'
    user = dev_config.get(db, 'user')
    password = dev_config.get(db, 'pwd')
    host = dev_config.get(db, 'host')
    port = dev_config.getint(db, 'port')

    import clickhouse_connect
    client = clickhouse_connect.get_client(
        host=host, username=user, password=password)

    tdx_server = "180.101.48.170"
    tdx_port = 7709
    quotations = ["stock", "fund"]

    create_database(client)

    from pytdx.hq import TdxHq_API, TDXParams

    api = TdxHq_API()
    api.connect(tdx_server, tdx_port)

    import time
    starttime = time.time()

    add_count = 0

    # print("导入股票代码表")
    # # add_count = import_index_name(client)
    # add_count = import_stock_name(client, api, 'SH', quotations)
    # add_count += import_stock_name(client, api, 'SZ', quotations)
    # add_count += import_stock_name(client, api, 'BJ', quotations)
    # print("新增股票数：", add_count)

    print("\n导入上证日线数据")
    # add_count = import_data(client, "SH", "DAY", quotations, api, "", progress=ProgressBar)
    print("\n导入数量：", add_count)
    """
    print("\n导入深证日线数据")
    add_count = import_data(connect, 'SZ', 'DAY', quotations, api, dest_dir, progress=ProgressBar)
    print("\n导入数量：", add_count)

    print("\n导入上证5分钟线数据")
    add_count = import_data(connect, 'SH', '5MIN', quotations, api, dest_dir, progress=ProgressBar)
    print("\n导入数量：", add_count)

    print("\n导入深证5分钟线数据")
    add_count = import_data(connect, 'SZ', '5MIN', quotations, api, dest_dir, progress=ProgressBar)
    print("\n导入数量：", add_count)

    print("\n导入上证分钟线数据")
    add_count = import_data(connect, 'SH', '1MIN', quotations, api, dest_dir, progress=ProgressBar)
    print("\n导入数量：", add_count)

    print("\n导入深证分钟线数据")
    add_count = import_data(connect, 'SZ', '1MIN', quotations, api, dest_dir, progress=ProgressBar)
    print("\n导入数量：", add_count)

    print("\n导入权息数据")
    print("正在下载权息数据...")
    import urllib.request
    net_file = urllib.request.urlopen('http://www.qianlong.com.cn/download/history/weight.rar', timeout=60)
    dest_filename = dest_dir + '/weight.rar'
    with open(dest_filename, 'wb') as file:
        file.write(net_file.read())

    print("下载完成，正在解压...")
    os.system('unrar x -o+ -inul {} {}'.format(dest_filename, dest_dir))

    print("解压完成，正在导入...")
    add_count = qianlong_import_weight(connect, dest_dir + '/weight', 'SH')
    add_count += qianlong_import_weight(connect, dest_dir + '/weight', 'SZ')
    print("导入数量：", add_count)
    """

    # for i in range(10):
    #    x = api.get_history_transaction_data(TDXParams.MARKET_SZ, '000001', (9-i)*2000, 2000, 20181112)
    # x = api.get_transaction_data(TDXParams.MARKET_SZ, '000001', (9-i)*800, 800)
    #    if x is not None and len(x) > 0:
    #        print(i, len(x), x[0], x[-1])

    api.disconnect()
    client.close()

    endtime = time.time()
    print("\nTotal time:")
    print("%.2fs" % (endtime - starttime))
    print("%.2fm" % ((endtime - starttime) / 60))
