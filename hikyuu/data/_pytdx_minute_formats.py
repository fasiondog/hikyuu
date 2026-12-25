"""Protocol exceptions confined to ClickHouse minute imports."""
from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from pytdx.hq import TDXParams

from hikyuu import Datetime
from hikyuu.data.common_clickhouse import to_ch_timestamp
from hikyuu.util import hku_warn


_STEPS = {TDXParams.KLINE_TYPE_1MIN: 1, TDXParams.KLINE_TYPE_5MIN: 5}
_MARKETS = {0: 'SZ', 1: 'SH', 2: 'BJ'}


def _zero_clock(rows, positions, step, day):
    # Some flat, zero-turnover sessions label the last morning bar 13:00.
    # Only change the label if the complete session establishes its position.
    expected = [start + i for start in (570, 780) for i in range(step, 121, step)]
    index = expected.index(690)
    expected[index] = 780
    clock = [(rows[i]['hour'], rows[i]['minute']) for i in positions]
    if clock != [divmod(t, 60) for t in expected]:
        raise ValueError('13:00 占位日不完整或时间冲突')
    price = rows[positions[0]]['close']
    if not 0 < price < 2**32 / 1000:
        raise ValueError('占位日价格无效')
    for i in positions:
        row = rows[i]
        # get_volume(0) in some pytdx versions decodes as 2**-127.
        if (any(row[k] != price for k in ('open', 'high', 'low', 'close')) or
                any(row[k] not in (0, 2.0**-127) for k in ('vol', 'amount'))):
            raise ValueError('13:00 占位日有成交或价格不恒定')
    at = positions[index]
    rows[at] = dict(rows[at], hour=11, minute=30, datetime=f'{day:%Y-%m-%d} 11:30')


def _index_high(db, market, code, day, row):
    close, high = row['close'], row['high']
    if ((row['hour'], row['minute']) != (15, 0)
            or not 0 < row['low'] <= row['open'] <= high < close
            or Decimal(str(close)) - Decimal(str(high)) != Decimal('0.01')
            or not row['vol'] > 0 or not row['amount'] > 0):
        raise ValueError('指数收盘价超过最高价，无法确认')
    stamp = to_ch_timestamp(Datetime(int(day.strftime('%Y%m%d')) * 10000))
    params = dict(market=_MARKETS[market], code=code, stamp=stamp)
    key = 'WHERE market=%(market)s AND code=%(code)s AND date=toDateTime(%(stamp)s) LIMIT 2'
    daily = db.query('SELECT toUInt32(date),high,low,close,amount FROM hku_data.day_k ' + key,
                     parameters=params).result_rows
    # Timeline uses minute starts. The session close is the 14:59 record.
    end = stamp + 899 * 60
    line = db.query('SELECT toUInt32(date),price,vol FROM hku_data.timeline ' + key,
                    parameters=dict(params, stamp=end)).result_rows
    # Proofs must agree. Permit only the exact wire integer or its old float truncation.
    milli = Decimal(str(close)) * 1000
    if milli != int(milli):
        raise ValueError('收盘价精度异常')
    encodings = {int(milli), int(close * 1000)}
    if (len(daily) != 1 or len(line) != 1 or daily[0][0] != stamp or line[0][0] != end
            or daily[0][3] not in encodings
            or not daily[0][1] >= daily[0][3] == line[0][1] >= daily[0][2] > 0
            or daily[0][4] < row['amount'] or line[0][2] <= 0):
        raise ValueError('收盘价缺少一致的日线和分时依据')
    return dict(row, high=close)


class MinuteQuotes:
    """Delegate transport and keep the original reply intact."""

    def __init__(self, api, db):
        self.api = api
        self.db = db

    def __getattr__(self, name):
        return getattr(self.api, name)

    def get_security_bars(self, category, market, code, start, count):
        rows = self.api.get_security_bars(category, market, code, start, count)
        return self._normalize(category, market, code, rows, False)

    def get_index_bars(self, category, market, code, start, count):
        rows = self.api.get_index_bars(category, market, code, start, count)
        return self._normalize(category, market, code, rows, True)

    def _normalize(self, category, market, code, rows, index):
        if category not in _STEPS or not rows:
            return rows
        result = list(rows)
        sessions = defaultdict(list)
        shifted = set()
        for i, row in enumerate(rows):
            if row.get('market', market) != market or row.get('code', code) != code:
                raise ValueError('行情与请求证券不符')
            day = datetime(row['year'], row['month'], row['day'])
            sessions[day].append(i)
            if (row['hour'], row['minute']) == (13, 0):
                shifted.add(day)
            if index and row['high'] < row['close']:
                result[i] = _index_high(self.db, market, code, day, row)
                hku_warn("{}{} {} 指数收盘最高价 {} 调整至 {}", _MARKETS[market], code, day.date(),
                         row['high'], row['close'])
        for day in shifted:
            _zero_clock(result, sessions[day], _STEPS[category], day)
            hku_warn("{}{} {} 零成交日 13:00 占位调整至 11:30", _MARKETS[market], code, day.date())
        return result
