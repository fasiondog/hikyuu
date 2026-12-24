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

from configparser import ConfigParser
import datetime
import os

from pytdx.hq import TDXParams

from hikyuu import Datetime, KDataToClickHouseImporter
from hikyuu.data import pytdx_bar_checks as checks
from hikyuu.data.common import MARKET, STOCKTYPE, get_stktype_list
from hikyuu.data.common_clickhouse import (
    create_database, from_ch_timestamp, get_stock_list, get_table, to_ch_timestamp, update_extern_data,
)
from hikyuu.data.common_pytdx import to_pytdx_market
from hikyuu.data.pytdx_ch_periods import PeriodRefresh, validate_scope
from hikyuu.util import hku_catch, hku_debug, hku_error, hku_info, hku_warn

# Keep the original import paths used by the GUI and by user scripts.
from hikyuu.data.pytdx_ch_aux import (  # noqa: F401
    ProgressBar, get_time_table, get_trans_table, import_index_name, import_stock_name,
    import_on_stock_time, import_on_stock_trans, import_time, import_trans,
)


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
    # Both pytdx bar requests encode the start position as uint16.
    return (min(n, 65535 // 800), step)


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
    # Both pytdx bar requests encode the start position as uint16.
    return (min(n, 65535 // 800), step)


def _read_bar_anchor(connect, table):
    # The legacy helper maps query errors to None. Never treat them as an empty table.
    name, market, code = table
    if market not in ('SH', 'SZ', 'BJ') or name not in (
            'hku_data.min_k', 'hku_data.min5_k', 'hku_data.day_k'):
        raise ValueError("unexpected bar table")
    result = connect.query(
        f"SELECT toUInt32(date),open,high,low,close,amount,volume FROM {name} "
        f"WHERE market='{market}' AND code='{code}' ORDER BY date DESC LIMIT 2",
        settings={'optimize_skip_merged_partitions': 1})
    rows = result.result_rows
    if not rows:
        return None
    if len(rows) > 1 and rows[0][0] == rows[1][0]:
        raise ValueError(f"duplicate bar anchor {market}{code}")
    stamp, op, hi, lo, cl, amt, vol = rows[0]
    if min(op, hi, lo, cl) <= 0:
        raise ValueError(f"invalid bar anchor {market}{code}")
    return (from_ch_timestamp(stamp).ymdhm, op*.001, hi*.001, lo*.001, cl*.001, float(amt), vol*.001)


def _discard_bar_stream(api):
    # A late response carries no code. Never let it reach another request.
    old = getattr(api, "client", None)
    api._bar_stream_invalid = True
    try:
        api.disconnect()
    except Exception:
        pass
    finally:
        if old is not None:
            try:
                old.close()
            except (OSError, AttributeError):
                pass
        api.client = None


def _prepare_bar_stream(api):
    if not getattr(api, "_bar_stream_invalid", False):
        return
    if api.client is None and not api.connect(api.ip, api.port):
        raise ConnectionError("failed to open a clean bar stream")
    if api.client is None:
        raise ConnectionError("missing bar socket")
    api._bar_stream_invalid = False


def import_one_stock_data(
    connect, api, market, ktype, stock_record, startDate=199012191500
):
    market = market.upper()
    pytdx_market = to_pytdx_market(market)
    if (market != stock_record[0] or len(stock_record[1]) != 6
            or not stock_record[1].isascii() or not stock_record[1].isdigit()):
        raise ValueError("bar request market or security code mismatch")
    market, code, valid, stktype = stock_record[:4]
    hku_debug("{}{}".format(market, code))
    table = get_table(connect, market, code, ktype)
    last_krecord = _read_bar_anchor(connect, table)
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
    original = last_datetime
    api._bar_failure = ""

    def reject(reason, row=None):
        _discard_bar_stream(api)
        detail = f"{market}{code} {ktype} {checks.describe(row)} {reason}"
        api._bar_failure = detail
        try:
            checks.audit(market + code, ktype, "rejected", detail)
        except OSError as exc:
            detail += " 日志写入失败 " + type(exc).__name__
        hku_error("K线拒绝写入，断开连接并保留原记录 " + detail)
        return (0, False, Datetime(original))

    if isinstance(api, checks.LocalPages) and last_krecord != api.anchor:
        return reject("复核时已入库记录发生变化")
    fresh_index = last_krecord is None and stktype == STOCKTYPE.INDEX and ktype != "DAY"
    api._bar_unavailable = False
    try:
        pages, rows = checks.read_pages(
            api, get_bars, _prepare_bar_stream, (pytdx_kline_type, pytdx_market, code),
            ktype, today_datetime, n, step, fresh_index)
        if fresh_index and not rows:
            reason = checks.empty_index_reason(connect, market, code, today_datetime)
            checks.audit(market + code, ktype, "unavailable", reason, offset=0)
            hku_warn("{}{} {} {}", market, code, ktype, reason)
            api._bar_unavailable = True
            return (0, False, Datetime(original))
    except checks.Rejected as exc:
        return reject(str(exc), exc.row)

    try:
        rows, changes = checks.checked(connect, market, code, stktype, ktype, rows)
    except checks.Rejected as exc:
        if (isinstance(exc, checks.MissingProof) and getattr(api, "_can_defer", False)
                and len(rows) <= 1600):
            raise checks.WaitForFacts(pages, last_krecord) from exc
        return reject(str(exc), exc.row)

    previous = 0
    for bar in rows:
        bar_datetime = ((bar["year"] * 100 + bar["month"]) * 100 + bar["day"]) * 10000
        if ktype != "DAY":
            bar_datetime += bar["hour"] * 100 + bar["minute"]
        if not previous < bar_datetime <= today_datetime:
            return reject("规范后时间乱序或越界", bar)
        previous = bar_datetime
        if last_krecord is not None and bar_datetime == original:
            # Preserve the existing anchor thresholds, including the one-tick low exception.
            for field, old in zip(checks.FIELDS[:4], last_krecord[1:5]):
                delta = abs(old - bar[field])
                if delta / old > 0.01 and (field != "low" or delta > 0.01):
                    return reject(f"上次入库记录核对不符 {field}={old}", bar)
            if ktype == 'DAY':
                for field, old, large, medium in (("amount", last_krecord[5], 1e8, 1e6),
                                                  ("vol", last_krecord[6], 1e7, 1e5)):
                    threshold = 0.5 if old >= large else (0.8 if old >= medium else 1.0)
                    if old and abs(old - bar[field]) / old > threshold:
                        return reject(f"上次入库记录核对不符 {field}={old}", bar)
            continue

        if bar_datetime <= last_datetime:
            continue
        try:
            scale = round if ktype != "DAY" and bar.get("_verified_zero") else int
            buf.append((market, code, to_ch_timestamp(Datetime(bar_datetime)),
                        scale(bar["open"] * 1000), scale(bar["high"] * 1000),
                        scale(bar["low"] * 1000), scale(bar["close"] * 1000),
                        int(bar["amount"]), int(bar["vol"] * 1000)))
        except Exception as exc:
            return reject(type(exc).__name__, bar)
        last_datetime = bar_datetime

    for before, after in changes:
        checks.audit(market + code, ktype, "validated", before, normalized=after,
                     proof="day_k+timeline", anchor=original)
    if len(buf) > 0:
        ic = connect.create_insert_context(table=table[0],
                                           data=buf)
        connect.insert(context=ic, settings={"prefer_warmed_unmerged_parts_seconds": 86400})

    return (len(buf), True, Datetime(last_datetime))


def update_stock_info(connect, market, *, allowed_codes=None):
    sql = ("SELECT a.code, a.valid, a.startDate, a.endDate, b.min_date, b.max_date "
           "FROM hku_base.stock a JOIN (SELECT market, code, toInt32(min(date)) AS min_date, "
           f"toInt32(max(date)) AS max_date FROM hku_data.day_k WHERE market = '{market}' "
           "GROUP BY market, code) b ON a.market = b.market AND a.code = b.code")
    a = connect.query(sql)
    a = a.result_rows
    for v in a:
        code, valid, startDate, endDate, min_date, max_date = v
        if allowed_codes is not None and code not in allowed_codes:
            continue
        now_start = from_ch_timestamp(min_date).ymd
        now_end = from_ch_timestamp(max_date).ymd
        if (valid == 1 and now_start != startDate) or (valid == 0 and now_end != endDate):
            end = 99999999 if valid else now_end
            sql = (f"alter table hku_base.stock update startDate={now_start}, endDate={end} "
                   f"where market='{market}' and code='{code}'")
            connect.command(sql)
        if (market, code) in ((MARKET.SH, "000001"), (MARKET.SZ, "399001"), (MARKET.BJ, "830799")):
            sql = f"alter table hku_base.market update lastDate={now_end} where market='{market}'"
            connect.command(sql)


def clear_extern_data(connect, market, data_type):
    """Compatibility only. An empty or failed task never clears other bars."""
    hku_warn("{} {} 已停用按市场清空衍生行情，导入时逐证券核实", market, data_type)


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
    """从通达信导入所选证券的K线数据，并在基础行情校验通过后更新衍生周期。

    :param connect   : ClickHouse 客户端
    :param market    : 'SH' | 'SZ'
    :param ktype     : 'DAY' | '1MIN' | '5MIN'
    :param quotations: 'stock' | 'fund' | 'bond'
    :param api       : 已连接的 pytdx 客户端
    :param dest_dir  : 保留此参数以兼容其他导入任务
    :param progress  : 进度显示函数
    :return: 导入记录数
    """
    add_record_count = 0
    market = market.upper()

    stock_list = get_stock_list(connect, market, quotations)
    validate_scope(stock_list, market, get_stktype_list(quotations))
    accepted_codes = set()

    if ktype in ("DAY", "5MIN"):
        refresh = PeriodRefresh(market)
        index_list = (('week', 'month', 'quarter', 'halfyear', 'year') if ktype == 'DAY'
                      else ('min15', 'min30', 'min60', 'hour2'))
        update_data = {kind: [] for kind in index_list}

        def flush_period(kind):
            refresh.flush(connect, kind)
            if update_data[kind]:
                table = get_table(connect, market, '000001', kind)[0]
                context = connect.create_insert_context(table=table, data=update_data[kind])
                connect.insert(context=context, settings={"prefer_warmed_unmerged_parts_seconds": 86400})
                update_data[kind].clear()

    failed_list = []
    unavailable = []
    succeeded = skipped = blocked = 0
    total = len(stock_list)
    jobs = [(stock, api) for stock in stock_list]
    completed = 0

    def tick():
        nonlocal completed
        completed += 1
        if progress:
            # Reserve completion for successful batch flush and post-checks.
            if progress is ProgressBar:
                progress(min(completed * 100 // total, 99), 100)
            else:
                progress(completed - 1, total)

    # A missing parallel DAY/TIME write is rechecked once using only the cached pages.
    for stock, source in jobs:
        success = False
        if stock[2] == 0 or len(stock[1]) != 6:
            skipped += 1
            tick()
            continue

        if len(failed_list) < 20 or source is not api:
            if source is not None:
                source._can_defer = source is api and len(jobs) - total < 64
                source._bar_failure = ""
                source._bar_unavailable = False
            try:
                this_count, success, lastdate = import_one_stock_data(
                    connect, source, market, ktype, stock, startDate)
            except checks.WaitForFacts as deferred:
                jobs.append((stock, deferred.replay))
                hku_info(f"{market}{stock[1]} {ktype} {deferred}")
                continue
            finally:
                if source is not None:
                    source._can_defer = False
            if getattr(source, "_bar_unavailable", False) is True:
                unavailable.append(stock[1])
            elif success:
                succeeded += 1
                accepted_codes.add(stock[1])
            else:
                failed_list.append(getattr(source, "_bar_failure", "") or stock[1])
            add_record_count += this_count
        else:
            blocked += 1
            checks.audit(market + stock[1], ktype, "skipped", "达到本轮失败上限，未请求")
        if ktype in ("DAY", "5MIN") and stock[1] in accepted_codes:
            index_data = update_extern_data(connect, market, stock[1], ktype, refresh=refresh.track)
            for index_type in index_list:
                update_data[index_type].extend(index_data[index_type])
                if len(update_data[index_type]) > 200000:
                    flush_period(index_type)
        tick()

    if ktype in ("DAY", "5MIN"):
        for index_type in index_list:
            flush_period(index_type)

    # A transport error never authorizes removal of the last valid record.
    summary = (f"{market} {ktype} 已处理 {completed}/{total} 成功 {succeeded} "
               f"失败 {len(failed_list)} 跳过 {skipped} 未请求 {blocked} 已写 {add_record_count} 条")
    if unavailable:
        summary += f" 无行情 {len(unavailable)}（未写入，需核实）：{','.join(unavailable[:15])}"
    if failed_list:
        raise checks.PartialImport(summary + "，失败项原记录保留：" + " | ".join(failed_list),
                                   add_record_count)

    if accepted_codes:
        # The previous market-wide FINAL DEDUPLICATE could discard conflicting
        # rows outside the requested universe. Never choose an arbitrary copy.
        table_name = get_table(connect, market, '000001', ktype)[0]
        sql = f"""
            SELECT code, count() AS dup_count
            FROM {table_name}
            WHERE market = '{market}' AND date >= now() - INTERVAL 5 DAY
            GROUP BY code, date
            HAVING count() > 1
        """
        duplicates = sorted({str(row[0].decode() if isinstance(row[0], bytes) else row[0])
                             for row in connect.query(sql).result_rows} & accepted_codes)
        if duplicates:
            raise checks.PartialImport(
                f"{market} {ktype} 存在重复记录，原记录保留，示例 {duplicates[:10]}", add_record_count)
        if ktype == 'DAY':
            update_stock_info(connect, market, allowed_codes=accepted_codes)

    if api is not None:
        api._bar_summary = summary
    hku_info(summary)
    if progress and total:
        progress(total, total)
    return add_record_count


if __name__ == "__main__":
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

    from pytdx.hq import TdxHq_API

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
