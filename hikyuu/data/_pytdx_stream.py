"""Bounded pytdx imports. Only a validated prefix can advance a ClickHouse cursor."""
from collections import Counter
from datetime import date, datetime, timedelta
import math
import re

from pytdx.hq import TDXParams

from hikyuu import Datetime
from hikyuu.data.common import STOCKTYPE, get_a_stktype_list
from hikyuu.data.common_clickhouse import from_ch_timestamp, get_table, to_ch_timestamp
from hikyuu.data.common_pytdx import to_pytdx_market
from hikyuu.util import hku_error

_CATEGORIES = {'DAY': TDXParams.KLINE_TYPE_RI_K, '1MIN': TDXParams.KLINE_TYPE_1MIN, '5MIN': TDXParams.KLINE_TYPE_5MIN}
_CLOCK = (*range(570, 690), *range(780, 900))
_today = date.today


def _plan(start, today, kind):
    # Offsets are unsigned shorts. One overlapping record checks each page boundary.
    days = (today - datetime.strptime(str(start // 10000), '%Y%m%d').date()).days + 1
    per_day = {'DAY': 1, '1MIN': 240, '5MIN': 48}[kind]
    size = min(max(days * per_day, 1), 720)
    return min(max(days * per_day - 1, 0) // size, 90), size


def _identity(row, exchange, code, day=None):
    if (row.get('market', exchange) != exchange or row.get('code', code) != code
            or (day and str(row.get('date', day)) != str(day))):
        raise ValueError('行情身份不符')


def _uint(value, scale=1, bits=32, minimum=0):
    if type(value) not in (int, float) or not math.isfinite(value) or not minimum <= value * scale < 2**bits:
        raise ValueError('行情数值越界')
    return int(value * scale)


def _milli(price):
    """TDX represents prices as integers. Only undo floating-point decoding error."""
    _uint(price, 1000, minimum=1)
    value = price * 1000
    exact = round(value)
    if exact >= 2**32 or abs(exact - value) > 2 * math.ulp(value):
        raise ValueError('行情价格精度超过千分之一')
    return exact


def _matches(anchor, row):
    if anchor == row:
        return True
    # Old blocks used int(decoded_price * 1000). Accept only that deterministic
    # encoding of the whole OHLC tuple. Keep the stored row unchanged.
    old = tuple(int((p / 1000) * 1000) for p in row[1:5])
    return anchor == (row[0], *old, *row[5:])


def _bar(row, exchange, code, kind, cutoff):
    _identity(row, exchange, code)
    hour, minute = (0, 0) if kind == 'DAY' else (row['hour'], row['minute'])
    dt = datetime(row['year'], row['month'], row['day'], hour, minute)
    if kind != 'DAY':
        end = hour * 60 + minute
        if not (570 < end <= 690 or 780 < end <= 900) or end % int(kind[0]):
            raise ValueError('行情时间不在指定周期')
    at = int(dt.strftime('%Y%m%d%H%M'))
    if not 199001010000 <= at <= cutoff:
        raise ValueError('行情日期越界')
    prices = tuple(row[k] for k in ('open', 'high', 'low', 'close'))
    stored = tuple(_milli(p) for p in prices)
    op, high, low, close = prices
    if not low <= min(op, close) <= max(op, close) <= high:
        raise ValueError('开收盘价超出高低价')
    return (to_ch_timestamp(Datetime(at)), *stored, _uint(row['amount'], bits=64), _uint(row['vol'], 1000, 64))


def _anchor(db, table, market, code):
    rows = db.query(
        f'SELECT toUInt32(date),open,high,low,close,amount,volume FROM {table} '
        'WHERE market=%(market)s AND code=%(code)s ORDER BY date DESC LIMIT 2',
        parameters=dict(market=market, code=code)).result_rows
    if not rows:
        return None
    if (len(rows) > 1 and rows[0][0] == rows[1][0]) or min(rows[0][1:5]) <= 0:
        raise ValueError('已有行情末条重复或价格异常')
    return tuple(rows[0])


def _disconnect(api):
    # A delayed pytdx response can lack the symbol. Never give it to the next stock.
    try:
        api.disconnect()
    finally:
        api._hku_needs_connect = True


def _request(api, method, *args):
    if getattr(api, '_hku_needs_connect', False) is True:
        if not api.connect(api.ip, api.port):
            raise ConnectionError('重新连接行情服务器失败')
        api._hku_needs_connect = False
    rows = method(*args)
    if not isinstance(rows, list):
        raise ConnectionError('无有效行情响应')
    return rows


def _check_stock(market, stock):
    if market != stock[0] or not re.fullmatch('[0-9]{6}', stock[1]):
        raise ValueError('请求证券不符')
    return to_pytdx_market(market)


def bars(db, api, market, kind, stock, start):
    exchange = _check_stock(market, stock)
    code = stock[1]
    table = get_table(db, market, code, kind)[0]
    anchor = _anchor(db, table, market, code)
    last = from_ch_timestamp(anchor[0]).ymdhm if anchor else start
    today = _today()
    cutoff = int(today.strftime('%Y%m%d')) * 10000 + (0 if kind == 'DAY' else 1500)
    if last >= cutoff:
        if anchor and last > cutoff:
            raise ValueError('已有行情日期越界')
        return 0, True, Datetime(last)
    get = api.get_index_bars if stock[3] == STOCKTYPE.INDEX else api.get_security_bars
    n, size = _plan(last, today, kind)
    previous, count = None, 0
    floor = to_ch_timestamp(Datetime(last))
    for i in range(n, -1, -1):
        try:
            page = _request(api, get, _CATEGORIES[kind], exchange, code, i * size, size + 1)
            if len(page) > size + 1 or (previous and len(page) != size + 1):
                raise ValueError('分页长度不符')
            if not page:
                continue
            rows = [_bar(r, exchange, code, kind, cutoff) for r in page]
            if any(a[0] >= b[0] for a, b in zip(rows, rows[1:])):
                raise ValueError('页内时间重复或乱序')
            if previous and previous != rows[0]:
                raise ValueError('相邻页未衔接')
            if previous:
                rows = rows[1:]
            previous = rows[-1]
            if anchor and previous[0] >= floor:
                if not any(_matches(anchor, row) for row in rows if row[0] == floor):
                    raise ValueError('上次入库记录核对不符')
                anchor = None
        except Exception as exc:
            _disconnect(api)
            hku_error('{}{} {} offset={} {}', market, code, kind, i * size, str(exc))
            return count, False, Datetime(last)
        fresh = [(market, code, *r) for r in rows if r[0] > floor]
        if fresh:
            db.insert(table, fresh)
            count += len(fresh)
            last = from_ch_timestamp(fresh[-1][2]).ymdhm
    if anchor or previous is None:
        hku_error('{}{} {} 未找到有效行情或增量衔接记录', market, code, kind)
        return count, False, Datetime(last)
    return count, True, Datetime(last)


def _ticks(api, exchange, code, day):
    chunks = []
    for offset in range(0, 42000, 2000):
        chunk = _request(api, api.get_history_transaction_data, exchange, code, offset, 2000, day)
        if len(chunk) > 2000:
            raise ValueError('分笔页越界')
        chunks.append(chunk)
        if len(chunk) < 2000:
            return [r for piece in reversed(chunks) for r in piece]
    raise ValueError('分笔页数超限，无法确认完整性')


def _detail_day(api, exchange, market, code, day, kind):
    if kind == 'timeline':
        rows = _request(api, api.get_history_minute_time_data, exchange, code, day)
        if rows and len(rows) != 240:
            raise ValueError(f'分时仅收到 {len(rows)}/240 条')
    else:
        rows = _ticks(api, exchange, code, day)
    start = to_ch_timestamp(Datetime(day * 10000))
    result, previous, second = [], -1, 0
    for pos, row in enumerate(rows):
        _identity(row, exchange, code, day)
        price, vol = _milli(row['price']), _uint(row['vol'])
        if kind == 'timeline':
            result.append((market, code, start + 60 * _CLOCK[pos], price, vol))
            continue
        tm = datetime.strptime(row['time'], '%H:%M')
        minute = tm.hour * 60 + tm.minute
        second = (second + 3) if minute == previous else (0 if minute == 900 else 2)
        if minute < previous or second > 59 or not (555 <= minute <= 690 or 780 <= minute <= 900):
            raise ValueError('分笔时间乱序或超出可表示范围')
        previous = minute
        result.append((market, code, start + minute * 60 + second, price, vol, _uint(row['buyorsell'], bits=8)))
    return result


def days(db, api, market, stock, kind, max_days):
    exchange = _check_stock(market, stock)
    code = stock[1]
    table = get_table(db, market, code, kind)[0]
    stamp = db.command(f'SELECT toUInt32(max(date)) FROM {table} WHERE market=%(market)s AND code=%(code)s',
                       parameters=dict(market=market, code=code))
    today = _today()
    span = (today - datetime.strptime(str(from_ch_timestamp(stamp).ymd), '%Y%m%d').date()).days if stamp else max_days
    for back in range(span - 1, -1, -1):
        dt = today - timedelta(days=back)
        if dt.weekday() >= 5:
            continue
        day = int(dt.strftime('%Y%m%d'))
        try:
            rows = _detail_day(api, exchange, market, code, day, kind)
        except Exception as exc:
            _disconnect(api)
            # Stop this cursor at the gap. A later day would hide it on the next import.
            raise ValueError(f'{market}{code} {day} {kind} {exc}') from exc
        if rows:
            yield rows


def check_list(market, stocks):
    for stock in stocks:
        _check_stock(market, stock)
    return {key for key, n in Counter(s[1] for s in stocks).items() if n > 1}


def finish(issues, written):
    if issues:
        error = RuntimeError(f'部分导入失败，已写 {written} 条，保留原记录，失败 {len(issues)} 项 {issues[:20]}')
        error.written = written
        raise error
    return written


def details(db, api, market, stocks, kind, max_days, progress):
    duplicates = check_list(market, stocks)
    issues = sorted(duplicates)
    written = 0
    for i, stock in enumerate(stocks):
        if (stock[2] and stock[1] not in duplicates and
                (kind == 'timeline' or stock[3] in get_a_stktype_list())):
            try:
                for rows in days(db, api, market, stock, kind, max_days):
                    db.insert('hku_data.' + kind, rows)
                    written += len(rows)
            except ValueError as exc:
                hku_error('{}', str(exc))
                issues.append(str(exc))
        if progress:
            progress(i, len(stocks))
    return finish(issues, written)


def refresh_tail(db, table, row):
    """Only replace a verified incomplete period, never clear a market in advance."""
    market, code, stamp, *values = row
    fields = ('open', 'high', 'low', 'close', 'amount', 'volume')
    key = 'market=%(market)s AND code=%(code)s AND date=toDateTime(%(stamp)s)'
    params = dict(market=market, code=code, stamp=stamp)
    sql = f"SELECT {','.join(fields)} FROM {table} WHERE {key} LIMIT 2"
    previous = db.query(sql, parameters=params).result_rows
    if len(previous) != 1:
        raise ValueError(f'{market}{code} {table} 扩展周期记录缺失或重复')
    old = list(previous[0])
    if old == values:
        return
    if (values[0] != old[0] or values[1] < old[1] or values[2] > old[2]
            or values[4] < old[4] or values[5] < old[5]):
        raise ValueError(f'{market}{code} {table} 扩展周期与历史矛盾')
    assignments = ', '.join(f'{field}=%({field})s' for field in fields)
    conditions = ' AND '.join(f'{field}=%(old_{field})s' for field in fields)
    db.command(f'ALTER TABLE {table} UPDATE {assignments} WHERE {key} AND {conditions}',
               parameters={**params, **dict(zip(fields, values)), **dict(zip(('old_'+f for f in fields), old))},
               settings={'mutations_sync': 1})
    result = db.query(sql, parameters=params).result_rows
    if len(result) != 1 or list(result[0]) != values:
        raise RuntimeError(f'{market}{code} {table} 扩展周期回读不符')
