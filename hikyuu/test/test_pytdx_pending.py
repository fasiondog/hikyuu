"""A failed ClickHouse write must be reconciled before another quote request."""
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock
import unittest

from hikyuu.data._pytdx_pending import PendingBars


class Client:
    def __init__(self):
        self.rows = []
        self.attempts = 0
        self.outcome = 'lost'
        self.close = Mock()

    def query(self, sql, parameters):
        assert parameters['code'] == '000001' and parameters['market'] == 'SZ'
        if 'DESC' in sql:
            result = self.rows[-2:][::-1]
        else:
            result = [r for r in self.rows if r[2] >= parameters['start']]
        return SimpleNamespace(result_rows=[tuple(r[2:]) for r in result])

    def insert(self, table=None, data=None, context=None):
        self.attempts += 1
        if context:
            data = context.data
        if self.outcome != 'none':
            self.rows.extend(map(tuple, data))
        if self.outcome != 'ok':
            raise TimeoutError('no acknowledgement')


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Client()
        self.rows = [('SZ', '000001', t, 1000, 1100, 900, 1005, 400, 2000) for t in (1700000000, 1700000060)]
        self.cfg = dict(host='localhost', port=8123, username='tester')
        self.table = 'hku_data.min_k'

    def open(self, start=202001010000):
        client = PendingBars(self.db, self.cfg, 'SZ', '1MIN', start, ['stock'], self.tmp.name)
        self.addCleanup(client.close)
        return client

    def interrupt(self):
        conn = self.open()
        with self.assertRaises(TimeoutError):
            conn.insert(self.table, self.rows)
        conn.close()
        self.db.outcome = 'ok'

    def test_missing_receipt_already_committed(self):
        self.interrupt()
        self.open().close()
        self.open()
        self.assertEqual(self.db.attempts, 1)
        self.assertEqual(self.db.rows, self.rows)

    def test_no_commit_replays_one_block(self):
        self.db.outcome = 'none'
        self.interrupt()
        self.open().close()
        self.open()
        self.assertEqual(self.db.attempts, 2)
        self.assertEqual(self.db.rows, self.rows)

    def test_partial_or_changed_row_stays_blocked(self):
        self.interrupt()
        self.db.rows.pop()
        with self.assertRaises(RuntimeError):
            self.open()
        self.db.rows.append((*self.rows[-1][:-1], 9999))
        with self.assertRaises(RuntimeError):
            self.open()
        self.assertEqual(self.db.attempts, 1)

    def test_changed_anchor_and_configuration(self):
        first = ('SZ', '000001', 1699999000, *self.rows[0][3:])
        self.db.rows.append(first)
        self.db.outcome = 'none'
        self.interrupt()
        with self.assertRaises(RuntimeError):
            self.open(202301010000)
        self.db.rows[0] = (*first[:-1], 9999)
        with self.assertRaises(RuntimeError):
            self.open()
        self.assertEqual(self.db.attempts, 1)

    def test_digest_mismatch_preserves_journal(self):
        self.interrupt()
        from pathlib import Path
        with sqlite3.connect(next(Path(self.tmp.name).glob('*.sqlite3'))) as journal:
            journal.execute("UPDATE pending SET payload = 'changed'")
        with self.assertRaises(RuntimeError):
            self.open()
        self.assertEqual(self.db.attempts, 1)

    def test_exclusive_writer_and_driver_context(self):
        conn = self.open()
        with self.assertRaises(sqlite3.OperationalError):
            self.open()
        self.db.outcome = 'ok'
        conn.insert(context=SimpleNamespace(table='`hku_data`.`min_k`', data=self.rows))
        self.assertEqual(self.db.rows, self.rows)

    def test_invalid_block_has_no_write(self):
        conn = self.open()
        for rows in [self.rows[::-1], [self.rows[0]]*2, [self.rows[0], ('SZ', '000002', *self.rows[1][2:])]]:
            with self.assertRaises(ValueError):
                conn.insert(self.table, rows)
        self.assertEqual(self.db.attempts, 0)


if __name__ == '__main__':
    unittest.main()
