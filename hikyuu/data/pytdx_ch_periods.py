"""Refresh existing period tails without dropping data for other securities."""
from collections import defaultdict
import re

from hikyuu.data.pytdx_bar_checks import audit

PERIODS = ('week', 'month', 'quarter', 'halfyear', 'year', 'min15', 'min30', 'min60', 'hour2')
FIELDS = ('open', 'high', 'low', 'close', 'amount', 'volume')


def validate_scope(stocks, market, allowed_types):
    if market not in ('SH', 'SZ', 'BJ'):
        raise ValueError("行情市场无效")
    seen = set()
    for exchange, code, valid, kind in stocks:
        if (exchange != market or kind not in allowed_types or valid not in (0, 1)
                or not re.fullmatch('[0-9]{6}', code) or code in seen):
            raise ValueError(f"{market} 证券名单重复或与导入范围不符 {code!r}")
        seen.add(code)


def _check_values(values):
    if len(values) != 6 or any(type(n) is not int or n < 0 or n >= (1 << (32 if i < 4 else 64))
                               for i, n in enumerate(values)):
        raise ValueError('衍生行情数值越界')
    op, hi, lo, close = values[:4]
    if not 0 < lo <= min(op, close) <= max(op, close) <= hi:
        raise ValueError('衍生行情价格无效')


def _read(connection, table, market, stamp, codes):
    names = ','.join(repr(code) for code in codes)
    sql = (f"SELECT toString(code),{','.join(FIELDS)} FROM {table} "
           f"WHERE market='{market}' AND date=toDateTime({stamp}) AND code IN ({names})")
    result = {}
    for code, *values in connection.query(sql).result_rows:
        if code in result or code not in codes:
            raise ValueError(f"{market}{code} {table} 尾部重复或超出范围，原记录保留")
        _check_values(values)
        result[code] = tuple(values)
    if result.keys() != codes.keys():
        raise ValueError(f"{market} {table} 尾部记录变动，停止更新")
    return result


def _statement(table, market, stamp, old, changed):
    """Use exact observed values as preconditions, including close and volume."""
    names = ','.join(repr(code) for code in changed)
    sets = []
    for i, column in enumerate(FIELDS):
        cast = 'toUInt32' if i < 4 else 'toUInt64'
        vals = ','.join(str(row[i]) for row in changed.values())
        sets.append(f"{column}={cast}(transform(toString(code),[{names}],[{vals}],{column}))")
    expected = ','.join(repr((code, *old[code])) for code in changed)
    return (f"ALTER TABLE {table} UPDATE {','.join(sets)} WHERE market='{market}' "
            f"AND date=toDateTime({stamp}) AND (code,{','.join(FIELDS)}) IN ({expected})")


def _refresh(connection, kind, market, stamp, new):
    table = f'hku_data.{kind}_k'
    old = _read(connection, table, market, stamp, new)
    changed = {code: vals for code, vals in new.items() if vals != old[code]}
    if not changed:
        return 0
    for code, values in changed.items():
        previous = old[code]
        # More inputs in the same period may extend, never shrink, its range.
        if (values[0] != previous[0] or values[1] < previous[1] or values[2] > previous[2]
                or values[4] < previous[4] or values[5] < previous[5]):
            raise ValueError(f"{market}{code} {kind} 基础数据与原周期矛盾，原记录保留")
    statement = _statement(table, market, stamp, old, changed)
    if len(statement) >= 250000:
        raise ValueError('衍生行情更新语句过长')
    audit(market, kind, 'before_refresh', '保留原周期记录', epoch=stamp,
          previous={key: old[key] for key in changed}, proposed=changed)
    connection.command(statement, settings={'mutations_sync': 1})
    if _read(connection, table, market, stamp, new) != new:
        raise RuntimeError(f"{market} {kind} 更改后复验未通过，禁止标记成功")
    return len(changed)


class PeriodRefresh:
    """One outstanding period per symbol and timeframe, in bounded SQL batches."""

    def __init__(self, market):
        if market not in ('SH', 'SZ', 'BJ'):
            raise ValueError('未知市场')
        self.market = market
        self.pending = defaultdict(lambda: defaultdict(dict))

    def track(self, kind, row):
        market, code, stamp, *values = row
        if (market != self.market or kind not in PERIODS or not re.fullmatch('[0-9]{6}', code)
                or type(stamp) is not int or not 0 < stamp < 2**32):
            raise ValueError('衍生行情身份或时间无效')
        _check_values(values)
        group = self.pending[kind][stamp]
        if code in group:
            raise ValueError(f'{market}{code} {kind} 待更新记录重复')
        group[code] = tuple(values)

    def flush(self, connection, kind):
        total = 0
        for stamp, group in self.pending.pop(kind, {}).items():
            keys = sorted(group)
            for offset in range(0, len(keys), 512):
                batch = {code: group[code] for code in keys[offset:offset+512]}
                total += _refresh(connection, kind, self.market, stamp, batch)
        return total
