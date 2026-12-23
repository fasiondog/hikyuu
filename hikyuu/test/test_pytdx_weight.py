# -*- coding: utf-8 -*-
"""Exercise the pytdx wire parser and weight importers without a TDX server."""
import socket
import sqlite3
import struct
import unittest
from unittest.mock import Mock

from pytdx.hq import TdxHq_API

from hikyuu.data.pytdx_weight_to_clickhouse import pytdx_import_weight_to_clickhouse
from hikyuu.data.pytdx_weight_to_mysql import pytdx_import_weight_to_mysql
from hikyuu.data.pytdx_weight_to_sqlite import pytdx_import_weight_to_sqlite


def _packet(code=b'600001', market=1, rows=None):
    if rows is None:
        rows = [(market, code)]
    header = struct.pack('<HB6sH', 1, market, code, len(rows))
    return header + b''.join(struct.pack('<B6sBIBffff', m, c, 0, 20240508, 1, 1.5, 0, 0, 0)
                             for m, c in rows)


def _connection(*responses):
    frames = []
    for response in responses:
        if isinstance(response, Exception):
            frames.append(response)
        else:
            frames.extend([struct.pack('<IIIHH', 0, 0, 0, len(response), len(response)), response])
    api = TdxHq_API()
    wire = api.client = Mock(send_pkg_num=0, recv_pkg_num=0, send_pkg_bytes=0, recv_pkg_bytes=0,
                             first_pkg_send_time=None)
    wire.send.side_effect = len
    wire.recv.side_effect = frames
    return api, wire


class TestPytdxWeight(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE Market (marketid, market);
            INSERT INTO Market VALUES (1, 'SH');
            CREATE TABLE Stock (stockid INTEGER PRIMARY KEY, marketid, code);
            INSERT INTO Stock VALUES (1, 1, '600001'), (2, 1, '600002');
            CREATE TABLE StkWeight (id INTEGER PRIMARY KEY, stockid, date, countAsGift, countForSell,
                priceForSell, bonus, countOfIncreasement, totalCount, freeCount, suogu);
        """)

    def test_timeout_must_not_assign_late_reply_to_next_stock(self):
        api, wire = _connection(socket.timeout('late reply'), _packet())
        with self.assertRaisesRegex(RuntimeError, '600001'):
            pytdx_import_weight_to_sqlite(api, self.db, 'SH')
        self.assertEqual(self.db.execute('SELECT * FROM StkWeight').fetchall(), [])
        self.assertEqual(wire.send.call_count, 1)
        wire.close.assert_called_once()

    def test_reject_entire_packet_before_writing(self):
        for packet in (
            _packet(b'600002'),
            _packet(market=0, rows=[(1, b'600001')]),
            _packet(rows=[(1, b'600001'), (1, b'600002')]),
            _packet(rows=[(0, b'600001')]),
            _packet(b'600002', rows=[]),
            _packet()[:9],
            _packet()[:-1],
            _packet() + b'\x00',
            b'\x02\x00' + _packet()[2:],
        ):
            with self.subTest(packet=packet):
                api, wire = _connection(packet)
                with self.assertRaisesRegex(RuntimeError, '600001'):
                    pytdx_import_weight_to_sqlite(api, self.db, 'SH')
                self.assertEqual(self.db.execute('SELECT * FROM StkWeight').fetchall(), [])
                wire.close.assert_called_once()

    def test_valid_empty_replies_allow_next_stock(self):
        for empty in (b'\x00\x00', _packet(rows=[])):
            with self.subTest(empty=empty):
                self.db.execute('DELETE FROM StkWeight')
                api, wire = _connection(empty, _packet(b'600002'))
                self.assertEqual(pytdx_import_weight_to_sqlite(api, self.db, 'SH'), 1)
                rows = self.db.execute('SELECT stockid, date, bonus FROM StkWeight').fetchall()
                self.assertEqual(rows, [(2, 20240508, 1500)])
                wire.close.assert_not_called()

    def test_clickhouse_rejects_mixed_rows_without_writing(self):
        db = Mock()
        db.query.side_effect = [Mock(result_rows=[('600001',)]), Mock(result_rows=[])]
        api, wire = _connection(_packet(rows=[(1, b'600001'), (1, b'600002')]))
        with self.assertRaisesRegex(RuntimeError, '600001'):
            pytdx_import_weight_to_clickhouse(api, db, 'SH')
        db.command.assert_not_called()
        db.insert.assert_not_called()
        wire.close.assert_called_once()

    def test_mysql_rejects_wrong_market_without_writing(self):
        db = Mock()
        db.cursor.return_value.fetchall.side_effect = [[(1,)], [(1, '000001')], []]
        api, wire = _connection(_packet(b'000001', market=1))
        with self.assertRaisesRegex(RuntimeError, '000001'):
            pytdx_import_weight_to_mysql(api, db, 'SZ')
        db.cursor.return_value.executemany.assert_not_called()
        db.commit.assert_not_called()
        wire.close.assert_called_once()


def suite():
    return unittest.TestLoader().loadTestsFromTestCase(TestPytdxWeight)


if __name__ == '__main__':
    unittest.main()
