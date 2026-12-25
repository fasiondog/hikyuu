"""Keep at most one unacknowledged ClickHouse bar insert per local writer."""
import hashlib
import json
from pathlib import Path
import re
import sqlite3


_TABLES = {'DAY': 'hku_data.day_k', '5MIN': 'hku_data.min5_k', '1MIN': 'hku_data.min_k'}
_FIELDS = 'toUInt32(date), open, high, low, close, amount, volume'


def _encode(value):
    return json.dumps(value, allow_nan=False, separators=(',', ':')).encode('utf-8')


def _digest(payload):
    return hashlib.sha256(payload).hexdigest()


class PendingBars:
    """Serialize a local writer and recover a pending block before pytdx connects."""

    def __init__(self, db, config, market, kind, start, quotations, directory=None):
        self.db = db
        self._journal = None
        try:
            self.market = market
            self.table = _TABLES[kind]
            endpoint = [str(config[k]) for k in ('host', 'port', 'username')]
            key = _digest(_encode([endpoint, market, self.table]))
            self._identity = [1, key, int(start), sorted(quotations or ())]
            root = Path(directory) if directory else Path.home() / '.hikyuu' / 'pending-inserts'
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            self._journal = sqlite3.connect(root / (key + '.sqlite3'), timeout=0)
            self._journal.execute('PRAGMA locking_mode=EXCLUSIVE')
            self._journal.execute('PRAGMA synchronous=FULL')
            with self._journal:
                self._journal.execute('BEGIN EXCLUSIVE')
                self._journal.execute('CREATE TABLE IF NOT EXISTS pending '
                                      '(id INTEGER PRIMARY KEY CHECK(id=1), payload BLOB, digest TEXT)')
            self._recover()
        except BaseException:
            self.close()
            raise

    def __getattr__(self, name):
        return getattr(self.db, name)

    def close(self):
        if self._journal is not None:
            self._journal.close()
            self._journal = None
            self.db.close()

    def _check(self, rows):
        if not rows or len(rows) > 80000:
            raise ValueError('行情写入块大小异常')
        code = rows[0][1]
        previous = 0
        for row in rows:
            if (len(row) != 9 or row[0] != self.market or row[1] != code or not re.fullmatch('[0-9]{6}', code)
                    or any(type(x) is not int for x in row[2:]) or not previous < row[2] < 2**32
                    or not 0 < row[5] <= min(row[3], row[6]) <= max(row[3], row[6]) <= row[4] < 2**32
                    or not (0 <= row[7] < 2**64 and 0 <= row[8] < 2**64)):
                raise ValueError('行情写入块身份、时间或数值异常')
            previous = row[2]
        return code

    def _anchor(self, code):
        rows = self.db.query(
            f'SELECT {_FIELDS} FROM {self.table} WHERE market=%(market)s AND code=%(code)s '
            'ORDER BY date DESC LIMIT 2', parameters={'market': self.market, 'code': code}).result_rows
        if len(rows) == 2 and rows[0][0] == rows[1][0]:
            raise RuntimeError('历史末条重复，禁止续写')
        return list(rows[0]) if rows else None

    def _stored(self, code, rows):
        records = self.db.query(
            f'SELECT {_FIELDS} FROM {self.table} WHERE market=%(market)s AND code=%(code)s '
            f'AND date>=toDateTime(%(start)s) ORDER BY date LIMIT {len(rows)+1}',
            parameters={'market': self.market, 'code': code, 'start': rows[0][2]}).result_rows
        if not records:
            return False
        if [list(record) for record in records] != [list(row[2:]) for row in rows]:
            raise RuntimeError(f'{self.market}{code} 写入部分成功或内容冲突，保留原记录和待核实块')
        return True

    def _acknowledge(self):
        with self._journal:
            self._journal.execute('DELETE FROM pending WHERE id=1')

    def _recover(self):
        record = self._journal.execute('SELECT payload, digest FROM pending WHERE id=1').fetchone()
        if record is None:
            return
        payload, digest = record
        if not isinstance(payload, bytes) or _digest(payload) != digest:
            raise RuntimeError('待核实块校验失败')
        identity, original, rows = json.loads(payload)
        if identity != self._identity:
            raise RuntimeError('待核实块导入范围不符')
        code = self._check(rows)
        if not self._stored(code, rows):
            if self._anchor(code) != original:
                raise RuntimeError('原末条已改变，禁止重放')
            self.db.insert(self.table, rows)
            if not self._stored(code, rows):
                raise RuntimeError('续写后未读到相同记录')
        self._acknowledge()

    def insert(self, table=None, data=None, **kwargs):
        context = kwargs.get('context')
        if context is not None:
            target, rows = context.table.replace('`', ''), context.data
        else:
            target, rows = table, data
        if target != self.table:
            return self.db.insert(table, data, **kwargs)
        code = self._check(rows)
        original = self._anchor(code)
        if original and original[0] >= rows[0][2]:
            raise RuntimeError('行情写入范围与已有记录重叠')
        payload = _encode([self._identity, original, rows])
        with self._journal:
            self._journal.execute('INSERT INTO pending VALUES (1, ?, ?)', (payload, _digest(payload)))
        if context is not None:
            result = self.db.insert(**kwargs)
        else:
            result = self.db.insert(table, data, **kwargs)
        self._acknowledge()
        return result
