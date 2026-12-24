"""Keep a broken detail stream or a partial reply from being accepted as a complete date."""
import datetime
from collections import Counter
import math
import re

from hikyuu import Datetime
from hikyuu.data.common import get_a_stktype_list, get_stktype_list
from hikyuu.data.common_clickhouse import get_lastdatetime, to_ch_timestamp
from hikyuu.data.common_pytdx import to_pytdx_market
from hikyuu.data.pytdx_bar_checks import PartialImport, audit, grid
from hikyuu.data.pytdx_ch_periods import validate_scope

TABLES = {'TIME': 'hku_data.timeline', 'TRANS': 'hku_data.transdata'}


class BadReply(ValueError):
    """Contains only controlled diagnostics without request secrets."""


def _page(api, kind, exchange, code, day, offset=0):
    try:
        if kind == 'TIME':
            rows = api.get_history_minute_time_data(exchange, code, day)
        else:
            rows = api.get_history_transaction_data(exchange, code, offset, 2000, day)
    except Exception as exc:
        cause = getattr(exc, "original_exception", None) or exc
        raise BadReply(f"请求失败 {type(cause).__name__} offset={offset}") from exc
    if not isinstance(rows, list):
        raise BadReply(f"连接或解包失败 offset={offset}")
    for row in rows:
        if (not isinstance(row, dict) or row.get('code', code) != code
                or row.get('market', exchange) != exchange or row.get('date', day) != day):
            raise BadReply(f"返回身份与证券或日期不符 offset={offset}")
    return rows


def _transactions(api, exchange, code, day):
    pages = []
    for offset in range(0, 42000, 2000):
        page = _page(api, 'TRANS', exchange, code, day, offset)
        if not page:
            return [r for batch in reversed(pages) for r in batch]
        if len(page) > 2000:
            raise BadReply(f"分笔页长度超限 offset={offset}")
        pages.append(page)
    raise BadReply("分笔达到原分页上限，无法确认收齐")


def _number_fields(row):
    price, volume = row.get('price'), row.get('vol')
    if (type(price) not in (int, float) or not math.isfinite(price)
            or not 1 <= price * 1000 < 2**32
            or type(volume) not in (int, float) or not 0 <= volume < 2**32 or int(volume) != volume):
        raise BadReply("分时或分笔价格、成交量无效")
    # Preserve the installed reader's scale and do not rewrite historical values.
    return int(price * 1000), int(volume)


def _convert(kind, market, code, day, rows):
    start = to_ch_timestamp(Datetime(day * 10000))
    if kind == 'TIME':
        if len(rows) != 240:
            raise BadReply(f"分时只收到 {len(rows)}/240 条")
        return [(market, code, start + minute * 60, *_number_fields(row))
                for minute, row in zip(grid(1, True), rows, strict=True)]
    previous = -1
    items = []
    for row in rows:
        at = row.get("time")
        if not isinstance(at, str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', at):
            raise BadReply("分笔时间无效")
        minute = int(at[:2])*60 + int(at[3:])
        if minute < previous:
            raise BadReply("分笔记录乱序")
        if minute != previous:
            second = 0 if at == '15:00' else 2
        else:
            second += 3
        if second > 59:
            raise BadReply("同分钟分笔数超过现有时间精度")
        side = row.get('buyorsell')
        if type(side) is not int or not 0 <= side <= 255:
            raise BadReply("分笔买卖方向无效")
        items.append((market, code, start + minute * 60 + second, *_number_fields(row), side))
        previous = minute
    return items


def _verify_empty(db, market, code, days, pending):
    # Suspensions and non-trading days can legitimately have no ticks.
    for index in range(0, len(days), 512):
        batch = days[index:index+512]
        keys = ','.join(str(to_ch_timestamp(Datetime(day * 10000))) for day in batch)
        sql = ("SELECT toYYYYMMDD(date,'Asia/Shanghai'),volume FROM hku_data.day_k "
               f"WHERE market='{market}' AND code='{code}' AND toUInt32(date) IN ({keys})")
        records = db.query(sql, settings={'readonly': 1, 'max_threads': 1}).result_rows
        seen = set()
        for day, volume in records:
            if day not in batch or day in seen:
                raise BadReply("核对空返回时日线重复或越界")
            seen.add(day)
            if volume > 0:
                raise BadReply(f"{day} 日线有成交，明细空返回")
        today = int(datetime.date.today().strftime('%Y%m%d'))
        if pending is not None and today in batch and today not in seen:
            pending.append((today, code))


def late_check(config, market, kind, pending):
    """The day importer can finish after an empty reply. Recheck only those exact keys."""
    import clickhouse_connect
    if market not in ('SH', 'SZ', 'BJ') or kind not in TABLES or type(pending) is not list:
        raise ValueError("明细复核范围无效")
    grouped = {}
    for day, code in pending:
        if (type(day) is not int or len(str(day)) != 8 or type(code) is not str
                or not re.fullmatch('[0-9]{6}', code)):
            raise ValueError("明细复核身份无效")
        datetime.datetime.strptime(str(day), '%Y%m%d')
        group = grouped.setdefault(day, set())
        if code in group:
            raise ValueError("明细复核目标重复")
        group.add(code)
    db = None
    problem = []
    try:
        db = clickhouse_connect.get_client(
            host=config['clickhouse']['host'], port=config.getint('clickhouse', 'http_port'),
            username=config['clickhouse']['usr'], password=config['clickhouse']['pwd'],
            send_receive_timeout=60)
        for day, group in grouped.items():
            stamp = to_ch_timestamp(Datetime(day*10000))
            codes = sorted(group)
            for i in range(0, len(codes), 512):
                batch = codes[i:i+512]
                names = ','.join(repr(c) for c in batch)
                q = ("SELECT toString(code),volume FROM hku_data.day_k "
                     f"WHERE market='{market}' AND code IN ({names}) AND date=toDateTime({stamp})")
                rows = db.query(q, settings={'readonly': 1, 'max_threads': 1}).result_rows
                seen = set()
                for code, volume in rows:
                    if code not in batch or code in seen:
                        raise ValueError("明细复核结果无效")
                    seen.add(code)
                    if volume > 0:
                        problem.append(f"{market}{code} {day}")
    except Exception as exc:
        raise RuntimeError(f"{market} {kind} 核查空返回失败 {type(exc).__name__}") from exc
    finally:
        if db is not None:
            db.close()
    if problem:
        raise BadReply(f"{kind} 收尾复核时日线有成交、明细为空 {len(problem)} 组 " + '，'.join(problem[:20]))


def read_symbol(db, api, market, stock, max_days, kind, stats=None, pending=None):
    market = market.upper()
    validate_scope([stock], market, get_stktype_list())
    _, code, valid, stype = stock
    if not valid or (kind == 'TRANS' and stype not in get_a_stktype_list()):
        return []
    exchange = to_pytdx_market(market)
    last = get_lastdatetime(db, (TABLES[kind], market, code))
    today = datetime.date.today()
    needed = (today - datetime.date(last.year, last.month, last.day)).days if last else max_days
    output = []
    empty = []
    for i in reversed(range(needed)):
        date = today - datetime.timedelta(days=i)
        if date.weekday() >= 5:
            continue
        day = int(date.strftime('%Y%m%d'))
        try:
            records = (_page(api, kind, exchange, code, day) if kind == 'TIME'
                       else _transactions(api, exchange, code, day))
            if not records:
                empty.append(day)
                if stats is not None:
                    stats['empty'] += 1
                continue
            output.extend(_convert(kind, market, code, day, records))
        except BadReply as exc:
            raise BadReply(f"{day} {exc}") from exc
    _verify_empty(db, market, code, empty, pending)
    return output


def _discard(api):
    # A delayed TDX packet does not identify its request. Never reuse this connection.
    sock = getattr(api, 'client', None)
    try:
        api.disconnect()
    except Exception:
        pass
    if sock is not None:
        try:
            sock.close()
        except Exception:
            pass
    api.client = None


def _verify_duplicates(db, market, table, accepted):
    if not accepted:
        return
    sql = (f"SELECT toString(code), count() AS dup_count FROM {table} "
           f"WHERE market='{market}' AND date>=now()-INTERVAL 5 DAY "
           "GROUP BY code,date HAVING count()>1")
    found = {r[0] for r in db.query(sql, settings={'readonly': 1, 'max_threads': 2}).result_rows}
    conflicts = sorted(found & accepted)
    if conflicts:
        raise BadReply(f"{market} 明细重复，保留原记录 {conflicts[:10]}")


def import_details(db, market, quotations, api, max_days, progress, kind, stocks):
    market = market.upper()
    validate_scope(stocks, market, get_stktype_list(quotations))
    table = TABLES[kind]
    total = len(stocks)
    accepted, errors, buffer = set(), [], []
    stats = Counter()
    pending = []
    broken = False

    def flush():
        if buffer:
            context = db.create_insert_context(table=table, data=buffer)
            db.insert(context=context, settings={"prefer_warmed_unmerged_parts_seconds": 86400})
            stats['written'] += len(buffer)
            buffer.clear()

    for i, stock in enumerate(stocks):
        _, code, valid, stype = stock
        if not valid or (kind == 'TRANS' and stype not in get_a_stktype_list()):
            stats['skipped'] += 1
        elif len(errors) >= 20 or stats['unavailable']:
            stats['blocked'] += 1
        else:
            if broken:
                try:
                    if not api.connect(api.ip, api.port) or api.client is None:
                        raise ConnectionError()
                    broken = False
                except Exception:
                    stats['unavailable'] += 1
                    stats['blocked'] += 1
                    errors.append(f"{market}{code} 无法建立新连接，后续未发起请求")
            if not broken:
                try:
                    detail = read_symbol(db, api, market, stock, max_days, kind, stats, pending)
                except BadReply as exc:
                    _discard(api)
                    broken = True
                    errors.append(f"{market}{code} {kind} {exc}")
                    audit(market+code, kind, 'rejected', errors[-1])
                else:
                    accepted.add(code)
                    buffer.extend(detail)
                    if len(buffer) > 500000:
                        flush()
        if progress:
            progress(i, total)
    flush()
    try:
        _verify_duplicates(db, market, table, accepted)
    except BadReply as exc:
        errors.append(str(exc))
    summary = (f"{market} {kind} 已处理 {total} 只，跳过 {stats['skipped']} 只，"
               f"未请求 {stats['blocked']} 只，空返回 {stats['empty']} 组，已写 {stats['written']} 条")
    if errors:
        raise PartialImport(summary + "，部分失败，原记录保留 " + " | ".join(errors), stats['written'])
    api._detail_pending = pending
    api._detail_summary = summary
    return stats['written']
