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
from pytdx.hq import TDXParams
from configparser import ConfigParser

from hikyuu.util import hku_error, hku_debug, hku_run_ignore_exception

from hikyuu import Datetime, is_valid_license, KDataToClickHouseImporter
from hikyuu.data._pytdx_listings import (
    import_index_name, import_stock_name, update_stock_info,
)
from hikyuu.data._pytdx_duplicates import warn_duplicate_dates
from hikyuu.data.common import STOCKTYPE, get_a_stktype_list
from hikyuu.util import hku_catch, hku_info, hku_warn
from hikyuu.data.common_pytdx import to_pytdx_market, pytdx_get_day_trans
from hikyuu.data.common_clickhouse import (
    get_stock_list,
    get_table,
    get_lastdatetime,
    get_last_krecord,
    update_extern_data,
    to_ch_timestamp,
    from_ch_timestamp,
)


__all__ = [
    'import_index_name', 'import_stock_name', 'update_stock_info', 'ProgressBar', 'guess_day_n_step',
    'guess_1min_n_step', 'guess_5min_n_step', 'import_one_stock_data', 'get_clickhouse_importer',
    'import_data', 'get_trans_table', 'import_on_stock_trans', 'import_trans', 'get_time_table',
    'import_on_stock_time', 'import_time', 'clear_extern_data',
]


def ProgressBar(cur, total):
    percent = "{:.0%}".format(cur / total)
    sys.stdout.write("\r")
    sys.stdout.write("[%-50s] %s" % ("=" * int(math.floor(cur * 50 / total)), percent))
    sys.stdout.flush()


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
    market = market.upper()
    pytdx_market = to_pytdx_market(market)

    market, code, valid, stktype = stock_record[:5]
    hku_debug("{}{}".format(market, code))
    table = get_table(connect, market, code, ktype)
    last_krecord = get_last_krecord(connect, table)
    last_datetime = startDate if last_krecord is None else last_krecord[0]

    today = datetime.date.today()
    if ktype == "DAY":
        n, step = guess_day_n_step(last_datetime)
        pytdx_kline_type = TDXParams.KLINE_TYPE_RI_K
        today_datetime = (today.year * 10000 + today.month * 100 + today.day) * 10000

    elif ktype == "1MIN":
        n, step = guess_1min_n_step(last_datetime)
        pytdx_kline_type = TDXParams.KLINE_TYPE_1MIN
        today_datetime = (
            today.year * 10000 + today.month * 100 + today.day
        ) * 10000 + 1500

    elif ktype == "5MIN":
        n, step = guess_5min_n_step(last_datetime)
        pytdx_kline_type = TDXParams.KLINE_TYPE_5MIN
        today_datetime = (
            today.year * 10000 + today.month * 100 + today.day
        ) * 10000 + 1500
    else:
        return (0, True, Datetime(last_datetime))

    if today_datetime <= last_datetime:
        return (0, True, Datetime(last_datetime))

    get_bars = (
        api.get_index_bars if stktype == STOCKTYPE.INDEX else api.get_security_bars
    )

    buf = []
    # 用于去重的集合，记录已处理的 (market, code, date) 组合
    seen_keys = set()

    while n >= 0:
        bar_list = get_bars(pytdx_kline_type, pytdx_market, code, n * 800, step)
        n -= 1
        if bar_list is None:
            # print(code, "invalid!!")
            continue

        for bar in bar_list:
            try:
                if ktype == "DAY":
                    tmp = datetime.date(bar["year"], bar["month"], bar["day"])
                    bar_datetime = (tmp.year * 10000 + tmp.month * 100 + tmp.day) * 10000
                else:
                    tmp = datetime.datetime(bar["year"], bar["month"], bar["day"], bar['hour'], bar['minute'])
                    bar_datetime = (tmp.year * 10000 + tmp.month * 100 + tmp.day) * \
                        10000 + bar["hour"] * 100 + bar["minute"]
            except Exception as e:
                hku_error("Failed translate datetime: {}, from {}! {}".format(bar, api.ip, e))
                continue

            if 'open' not in bar or 'high' not in bar or 'low' not in bar or 'close' not in bar or 'vol' not in bar or 'amount' not in bar:
                hku_warn(f"Ignore invalid bar: {bar_datetime}, missing fields!")
                continue

            if last_krecord is not None and bar_datetime == last_datetime:
                if abs(last_krecord[1] - bar["open"]) / last_krecord[1] > 0.01:
                    hku_error(
                        f"fetch data from tdx error! {bar_datetime} {ktype} {market}{code} last_krecord open: {last_krecord[1]}, bar: {bar['open']}")
                    return (0, False, Datetime(last_datetime))
                if abs(last_krecord[2] - bar["high"]) / last_krecord[2] > 0.01:
                    hku_error(
                        f"fetch data from tdx error! {bar_datetime} {ktype} {market}{code} last_krecord high: {last_krecord[2]}, bar: {bar['high']}")
                    return (0, False,  Datetime(last_datetime))
                if abs(last_krecord[3] - bar["low"]) / last_krecord[3] > 0.01 and abs(last_krecord[3] - bar["low"]) > 0.01:
                    hku_error(
                        f"fetch data from tdx error! {bar_datetime} {ktype} {market}{code} last_krecord low: {last_krecord[3]}, bar: {bar['low']}")
                    return (0, False, Datetime(last_datetime))
                if abs(last_krecord[4] - bar["close"]) / last_krecord[4] > 0.01:
                    hku_error(
                        f"fetch data from tdx error! {bar_datetime} {ktype} {market}{code} last_krecord close: {last_krecord[4]}, bar: {bar['close']}")
                    return (0, False, Datetime(last_datetime))
                if ktype == 'DAY' and last_krecord[5] != 0.0:
                    # 成交额检查：根据数值大小分档次进行相对百分比比较
                    amount_diff_ratio = abs(last_krecord[5] - bar["amount"]) / last_krecord[5]
                    amount_threshold = 0.5 if last_krecord[5] >= 1e8 else (0.8 if last_krecord[5] >= 1e6 else 1.0)
                    if amount_diff_ratio > amount_threshold:
                        hku_error(
                            f"fetch data from tdx error! {bar_datetime} {ktype} {market}{code} last_krecord amount: {last_krecord[5]}, bar: {bar['amount']}, diff_ratio: {amount_diff_ratio:.4f}")
                        return (0, False, Datetime(last_datetime))
                if ktype == 'DAY' and last_krecord[6] != 0.0:
                    # 成交量检查：根据数值大小分档次进行相对百分比比较
                    vol_diff_ratio = abs(last_krecord[6] - bar["vol"]) / last_krecord[6]
                    vol_threshold = 0.5 if last_krecord[6] >= 1e7 else (0.8 if last_krecord[6] >= 1e5 else 1.0)
                    if vol_diff_ratio > vol_threshold:
                        hku_error(
                            f"fetch data from tdx error! {bar_datetime} {ktype} {market}{code} last_krecord count: {last_krecord[6]}, bar: {bar['vol']}, diff_ratio: {vol_diff_ratio:.4f}")
                        return (0, False, Datetime(last_datetime))
                continue

            # 保留停牌数据
            if (
                bar_datetime not in seen_keys
                    and today_datetime >= bar_datetime > last_datetime
                    and bar["high"] >= bar["open"] >= bar["low"] > 0
                    and bar["high"] >= bar["close"] >= bar["low"] > 0
                    and bar["vol"] >= 0
                    and bar["amount"] >= 0
            ):
                try:
                    buf.append(
                        (
                            table[1], table[2],
                            to_ch_timestamp(Datetime(bar_datetime)),
                            int(bar["open"]*1000),
                            int(bar["high"]*1000),
                            int(bar["low"]*1000),
                            int(bar["close"]*1000),
                            int(bar["amount"]),
                            int(bar["vol"]*1000)
                            # bar['vol'] if stktype == 2 else round(bar['vol'] * 0.01)
                        )
                    )
                    # 标记为已处理
                    seen_keys.add(bar_datetime)
                except Exception as e:
                    hku_error("Can't trans record({}), {}".format(bar, e))
                last_datetime = bar_datetime

    if len(buf) > 0:
        ic = connect.create_insert_context(table=table[0],
                                           data=buf)
        connect.insert(context=ic, settings={"prefer_warmed_unmerged_parts_seconds": 86400})

    return (len(buf), True, Datetime(last_datetime))


def clear_extern_data(connect, market, data_type):
    if data_type == 'DAY':
        index_list = ('week', 'month', 'quarter', 'halfyear', 'year')
        lastdate = connect.command(
            f"select toInt32(max(date)) from hku_data.day_k where market='SH' and code='000001'")
        for index_type in index_list:
            sql = f"delete from hku_data.{index_type}_k where market='{market}' and date>={lastdate}"
            # hku_info(
            #     f"delete from hku_data.{index_type}_k where market='{market}' and date>={from_ch_timestamp(lastdate)}")
            connect.command(sql, settings={"mutations_sync": 0})
            # hku_run_ignore_exception(connect.command, f"OPTIMIZE TABLE hku_data.{index_type}_k", settings={
            #                          "mutations_sync": 0})
        hku_info(f"清理 {market} {data_type} 线扩展数据完毕")

    else:
        index_list = ('min15', 'min30', 'min60', 'hour2')
        lastdate = connect.command(
            f"select toInt32(max(date)) from hku_data.min5_k where market='SH' and code='000001'")
        lastdate = from_ch_timestamp(int(lastdate)).start_of_day()
        last_timestamp = to_ch_timestamp(Datetime(lastdate))
        for index_type in index_list:
            sql = f"delete from hku_data.{index_type}_k where market='{market}' and date>={last_timestamp}"
            # hku_info(f"delete from hku_data.{index_type}_k where market='{market}' and date>={lastdate}")
            connect.command(sql, settings={"mutations_sync": 0})
            # hku_run_ignore_exception(connect.command, f"OPTIMIZE TABLE hku_data.{index_type}_k", settings={
            #                          "mutations_sync": 0})
        hku_info(f"清理 {market} {data_type} 线扩展数据完毕")


@hku_catch(ret=None)
def get_clickhouse_importer():
    filename = os.path.expanduser('~') + '/.hikyuu/hikyuu.ini'
    config = ConfigParser()
    config.read(filename, encoding='utf-8')
    importer = KDataToClickHouseImporter()
    return importer if importer.set_config(config.get("kdata", "host"), config.getint("kdata", "port", fallback=9000),
                                           config.get("kdata", "usr"), config.get("kdata", "pwd")) else None


@hku_catch(trace=True, re_raise=True)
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
    """导入通达信指定盘后数据路径中的K线数据。注：只导入基础信息数据库中存在的股票。

    :param connect   : sqlit3链接
    :param market    : 'SH' | 'SZ'
    :param ktype     : 'DAY' | '1MIN' | '5MIN'
    :param quotations: 'stock' | 'fund' | 'bond'
    :param src_dir   : 盘后K线数据路径，如上证5分钟线：D:\\Tdx\\vipdoc\\sh\\fzline
    :param dest_dir  : HDF5数据文件所在目录
    :param progress  : 进度显示函数
    :return: 导入记录数
    """
    add_record_count = 0
    market = market.upper()

    stock_list = get_stock_list(connect, market, quotations)

    if ktype in ("DAY", "5MIN"):
        clear_extern_data(connect, market, ktype)
        if ktype == "DAY":
            index_list = ('week', 'month', 'quarter', 'halfyear', 'year')
            update_data = {}
            for index_type in index_list:
                update_data[index_type] = []
        elif ktype == "5MIN":
            index_list = ('min15', 'min30', 'min60', 'hour2')
            update_data = {}
            for index_type in index_list:
                update_data[index_type] = []

    failed_limit = 20
    failed_count = 0
    failed_list = []
    total = len(stock_list)
    # market, code, valid, type
    for i, stock in enumerate(stock_list):
        if stock[2] == 0 or len(stock[1]) != 6:
            if progress:
                progress(i, total)
            continue

        this_count, success, lastdate = import_one_stock_data(
            connect, api, market, ktype, stock, startDate
        )
        if not success:
            failed_count += 1
            failed_list.append((market, stock[1], lastdate))
        if failed_count >= failed_limit:
            # hku_error(f"{market} {ktype} 连续失败20个股票，已停止导入, 建议重新导入")
            break
        add_record_count += this_count
        if ktype in ("DAY", "5MIN"):
            if ktype == "DAY":
                index_data = update_extern_data(connect, market, stock[1], "DAY")
            elif ktype == "5MIN":
                index_data = update_extern_data(connect, market, stock[1], "5MIN")
            for index_type in index_list:
                update_data[index_type].extend(index_data[index_type])
                if len(update_data[index_type]) > 200000:
                    index_table = get_table(connect, market, stock[1], index_type)
                    # hku_info(f"写入 {market} {index_table[0]} 扩展数据: {len(update_data[index_type])} ...")
                    ic = connect.create_insert_context(table=index_table[0],
                                                       data=update_data[index_type])
                    connect.insert(context=ic, settings={"prefer_warmed_unmerged_parts_seconds": 86400})
                    update_data[index_type].clear()

        if progress:
            progress(i, total)

    if total > 0 and progress:
        progress(total, total)

    if ktype in ("DAY", "5MIN"):
        for index_type in index_list:
            if len(update_data[index_type]) > 0:
                index_table = get_table(connect, market, stock[1], index_type)
                # hku_info(f"写入 {market} {index_table[0]} 扩展数据: {len(update_data[index_type])} ...")
                ic = connect.create_insert_context(table=index_table[0],
                                                   data=update_data[index_type])
                connect.insert(context=ic, settings={"prefer_warmed_unmerged_parts_seconds": 86400})
                update_data[index_type].clear()
        update_data.clear()

    if 0 < failed_count < failed_limit and is_valid_license():
        # 删除最后记录
        ktype_dict = {
            'DAY': 'DAY',
            '1MIN': 'MIN',
            '5MIN': 'MIN5'
        }
        nktype = ktype_dict[ktype]
        ch_importer = get_clickhouse_importer()
        if ch_importer is not None:
            for r in failed_list:
                hku_warn(f"清理 {r[0]} {r[1]} {nktype} {r[2].start_of_day()}")
                ch_importer.remove(r[0], r[1], nktype, r[2].start_of_day())
            hku_warn(f"已清理 {market} {failed_count} 个失败股票的最后记录，建议重新导入")

    if failed_count >= failed_limit:
        hku_error(f"{market} {ktype} 连续失败20个股票，已停止导入, 建议重新导入")
        return add_record_count

    warn_duplicate_dates(connect, market, ktype)

    cur_year = Datetime.today().year
    if ktype == "DAY":
        update_stock_info(connect, market)
        hku_info(f"更新 {market} 股票信息完毕")
        connect.command(f"OPTIMIZE TABLE hku_data.year_k PARTITION '{market}' FINAL DEDUPLICATE BY market, code, date", settings={
                        "mutations_sync": 0})
        connect.command(f"OPTIMIZE TABLE hku_data.halfyear_k PARTITION '{market}' FINAL DEDUPLICATE BY market, code, date", settings={
                        "mutations_sync": 0})
        connect.command(f"OPTIMIZE TABLE hku_data.quarter_k PARTITION '{market}' FINAL DEDUPLICATE BY market, code, date", settings={
                        "mutations_sync": 0})
        connect.command(f"OPTIMIZE TABLE hku_data.month_k PARTITION '{market}' FINAL DEDUPLICATE BY market, code, date", settings={
                        "mutations_sync": 0})
        connect.command(f"OPTIMIZE TABLE hku_data.week_k PARTITION '{market}' FINAL DEDUPLICATE BY market, code, date", settings={
                        "mutations_sync": 0})
        connect.command(f"OPTIMIZE TABLE hku_data.day_k PARTITION '{market}' FINAL DEDUPLICATE BY market, code, date", settings={
                        "mutations_sync": 0})
        hku_info(f"优化 {market} 日线及扩展表数据完毕")
    if ktype == "5MIN":
        hku_run_ignore_exception(connect.command, f"OPTIMIZE TABLE hku_data.hour2_k PARTITION '{market}' FINAL DEDUPLICATE BY market, code, date", settings={
            "mutations_sync": 0})
        hku_run_ignore_exception(connect.command,
                                 f"OPTIMIZE TABLE hku_data.min30_k PARTITION ('{market}', {cur_year - cur_year % 10}) FINAL DEDUPLICATE BY market, code, date", settings={"mutations_sync": 0})
        hku_run_ignore_exception(connect.command,
                                 f"OPTIMIZE TABLE hku_data.min15_k PARTITION ('{market}', {cur_year - cur_year % 10}) FINAL DEDUPLICATE BY market, code, date", settings={"mutations_sync": 0})
        hku_run_ignore_exception(connect.command,
                                 f"OPTIMIZE TABLE hku_data.min5_k PARTITION ('{market}', {cur_year - cur_year % 10}) FINAL DEDUPLICATE BY market, code, date", settings={"mutations_sync": 0})
        hku_run_ignore_exception(connect.command, f"OPTIMIZE TABLE hku_data.min60_k PARTITION '{market}' FINAL DEDUPLICATE BY market, code, date", settings={
            "mutations_sync": 0})
        hku_info(f"优化 {market} 5分钟线及扩展表完毕")
    if ktype == "1MIN":
        hku_run_ignore_exception(connect.command,
                                 f"OPTIMIZE TABLE hku_data.min_k PARTITION ('{market}', {cur_year - cur_year % 10}) FINAL DEDUPLICATE BY market, code, date", settings={"mutations_sync": 0})
        hku_info(f"优化 {market} 1 分钟线表数据完毕")

    return add_record_count


@hku_catch(trace=True, re_raise=True)
def get_trans_table(connect, market, code):
    return get_table(connect, market, code, 'transdata')


@hku_catch(ret=[], trace=True)
def import_on_stock_trans(connect, api, market, stock_record, max_days):
    market = market.upper()
    pytdx_market = to_pytdx_market(market)

    market, code, valid, stktype = stock_record
    hku_debug("{}{}".format(market, code))
    table = get_trans_table(connect, market, code)
    last_datetime = get_lastdatetime(connect, table)

    today = datetime.date.today()
    if last_datetime is not None:
        # yyyymmddHHMMSS
        last_y = last_datetime.year
        last_m = last_datetime.month
        last_d = last_datetime.day
        last_date = datetime.date(last_y, last_m, last_d)
        need_days = (today - last_date).days
    else:
        need_days = max_days

    date_list = []
    for i in range(need_days):
        cur_date = today - datetime.timedelta(i)
        if cur_date.weekday() not in (5, 6):
            date_list.append(
                cur_date.year * 10000 + cur_date.month * 100 + cur_date.day
            )
    date_list.reverse()

    trans_buf = []
    # 用于去重的集合，记录已处理的 datetime
    seen_datetimes = set()

    for cur_date in date_list:
        buf = pytdx_get_day_trans(api, pytdx_market, code, cur_date)
        if not buf:
            continue

        second = 2
        pre_minute = 900

        for record in buf:
            try:
                minute = int(record["time"][0:2]) * 100 + int(record["time"][3:])
                if minute != pre_minute:
                    second = 0 if minute == 1500 else 2
                    pre_minute = minute
                else:
                    second += 3
                if second > 59:
                    continue

                # 构建完整的 datetime 值作为去重键值
                bar_datetime = cur_date * 1000000 + minute * 100 + second

                if bar_datetime not in seen_datetimes and record['price'] > 0.0 and record['vol'] >= 0.0:
                    trans_buf.append(
                        (
                            market, code,
                            to_ch_timestamp(Datetime(bar_datetime)),
                            int(record["price"]*1000),
                            int(record["vol"]),
                            record["buyorsell"],
                        )
                    )
                    # 标记为已处理
                    seen_datetimes.add(bar_datetime)
            except Exception as e:
                hku_error("Failed trans to record! {}", e)

    return trans_buf


def import_trans(
    connect, market, quotations, api, dest_dir, max_days=30, progress=ProgressBar
):
    add_record_count = 0
    market = market.upper()

    stock_list = get_stock_list(connect, market, quotations)
    total = len(stock_list)
    a_stktype_list = get_a_stktype_list()
    buf = []
    for i, stock in enumerate(stock_list):
        market, code, valid, stype = stock
        if valid == 0 or len(code) != 6 or stype not in a_stktype_list:
            if progress:
                progress(i, total)
            continue

        data = import_on_stock_trans(connect, api, market, stock, max_days)
        add_record_count += len(data)
        if len(data) > 0:
            buf.extend(data)
            if len(buf) > 500000:
                table = get_trans_table(connect, market, code)
                ic = connect.create_insert_context(table=table[0], data=buf)
                connect.insert(context=ic, settings={"prefer_warmed_unmerged_parts_seconds": 86400})
                buf.clear()
                # hku_info(f"写入 {market} {table[0]} 分笔数据: {len(buf)} ...")

        if progress:
            progress(i, total)

    if len(buf) > 0:
        ic = connect.create_insert_context(table='hku_data.transdata', data=buf)
        connect.insert(context=ic, settings={"prefer_warmed_unmerged_parts_seconds": 86400})
        buf.clear()
        # hku_info(f"写入 {market} hku_data.transdata 分笔数据：{len(buf)} ...")

    warn_duplicate_dates(connect, market, 'transdata')

    cur_year = Datetime.today().year
    hku_run_ignore_exception(connect.command,
                             f"OPTIMIZE TABLE hku_data.transdata PARTITION ('{market}', {cur_year}) FINAL DEDUPLICATE BY market, code, date", settings={"mutations_sync": 0})
    return add_record_count


def get_time_table(connect, market, code):
    return get_table(connect, market, code, 'timeline')


@hku_catch(ret=[], trace=True)
def import_on_stock_time(connect, api, market, stock_record, max_days):
    market = market.upper()
    pytdx_market = to_pytdx_market(market)

    market, code, valid, type = stock_record
    hku_debug("{}{}".format(market, code))
    table = get_time_table(connect, market, code)
    last_datetime = get_lastdatetime(connect, table)

    today = datetime.date.today()
    if last_datetime is not None:
        # yyyymmddHHMM
        last_y = last_datetime.year
        last_m = last_datetime.month
        last_d = last_datetime.day
        last_date = datetime.date(last_y, last_m, last_d)
        need_days = (today - last_date).days
    else:
        need_days = max_days

    date_list = []
    for i in range(need_days):
        cur_date = today - datetime.timedelta(i)
        if cur_date.weekday() not in (5, 6):
            date_list.append(cur_date.year * 10000 + cur_date.month * 100 + cur_date.day)
    date_list.reverse()

    ticks = 1000000
    time_buf = []
    # 用于去重的集合，记录已处理的 datetime
    seen_datetimes = set()

    for cur_date in date_list:
        buf = api.get_history_minute_time_data(pytdx_market, code, cur_date)
        if buf is None or len(buf) != 240:
            # print(cur_date, "获取的分时线长度不为 240!", stock_record[1], stock_record[2])
            continue
        this_date = cur_date * 10000
        time = 930
        for record in buf:
            if time == 960:
                time = 1000
            elif time == 1060:
                time = 1100
            elif time == 1130:
                time = 1300
            elif time == 1360:
                time = 1400
            try:
                if record['price'] > 0.0 and record['vol'] >= 0.0:
                    # 构建完整的 datetime 值作为去重键值
                    bar_datetime = this_date + time

                    # 检查是否重复
                    if bar_datetime not in seen_datetimes:
                        time_buf.append((market, code, to_ch_timestamp(Datetime(bar_datetime)),
                                         int(record['price']*1000.0), int(record['vol'])))
                        # 标记为已处理
                        seen_datetimes.add(bar_datetime)
                time += 1
            except Exception as e:
                hku_error("Failed trans record {}! {}".format(record, e))

    return time_buf


def import_time(connect, market, quotations, api, dest_dir, max_days=9000, progress=ProgressBar):
    add_record_count = 0
    market = market.upper()

    # market, code, valid, type
    stock_list = get_stock_list(connect, market, quotations)
    total = len(stock_list)
    buf = []
    for i, stock in enumerate(stock_list):
        market, code, valid, stype = stock
        if valid == 0 or len(code) != 6:
            if progress:
                progress(i, total)
            continue

        data = import_on_stock_time(connect, api, market, stock, max_days)
        add_record_count += len(data)
        if len(data) > 0:
            buf.extend(data)
            if len(buf) > 500000:
                table = get_time_table(connect, market, code)
                ic = connect.create_insert_context(table=table[0], data=buf)
                connect.insert(context=ic, settings={"prefer_warmed_unmerged_parts_seconds": 86400})
                buf.clear()
                # hku_info(f"写入 {market} {table[0]} 分时数据: {len(buf)} ...")

        if progress:
            progress(i, total)

    if len(buf) > 0:
        ic = connect.create_insert_context(table='hku_data.timeline', data=buf)
        connect.insert(context=ic, settings={"prefer_warmed_unmerged_parts_seconds": 86400})
        buf.clear()
        # hku_info(f"写入 {market} hku_data.timeline 分时数据：{len(buf)} ...")

    warn_duplicate_dates(connect, market, 'timeline')

    cur_year = Datetime.today().year
    hku_run_ignore_exception(connect.command,
                             f"OPTIMIZE TABLE hku_data.timeline PARTITION ('{market}', {cur_year - cur_year % 10}) FINAL DEDUPLICATE BY market, code, date", settings={"mutations_sync": 0})
    return add_record_count
