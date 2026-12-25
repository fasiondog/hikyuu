"""Minimal reproductions of the zero-volume clock and closing-index packets."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from pytdx.hq import TDXParams

from hikyuu import Datetime
from hikyuu.data.common_clickhouse import to_ch_timestamp
from hikyuu.data._pytdx_minute_formats import MinuteQuotes


MINUTE = TDXParams.KLINE_TYPE_1MIN
FIVE = TDXParams.KLINE_TYPE_5MIN


def session(step, price):
    return [dict(year=2026, month=12, day=24, hour=m // 60, minute=m % 60,
                 open=price, high=price, low=price, close=price, amount=0, vol=2.0**-127)
            for start in [570, 780] for t in range(start + step, start + 121, step)
            for m in [780 if t == 690 else t]]


class MinuteTests(unittest.TestCase):
    def setUp(self):
        self.db, self.api = Mock(), Mock()
        self.quotes = MinuteQuotes(self.api, self.db)

    def test_complete_zero_days_across_markets_and_prices(self):
        for step, kind in [(1, MINUTE), (5, FIVE)]:
            for price in [2.01, 2.03, 4.02, 8.03, 1.001, 2.125]:
                for market, code in [(0, '200488'), (1, '510300'), (2, '920001')]:
                    rows = session(step, price)
                    self.api.get_security_bars.return_value = rows
                    copy = deepcopy(rows)
                    got = self.quotes.get_security_bars(kind, market, code, 0, 800)
                    self.assertEqual(rows, copy)
                    self.assertEqual((got[len(got)//2-1]['hour'], got[len(got)//2-1]['minute']), (11, 30))
                    self.assertEqual([int(r['close']*1000) for r in got], [int(price*1000)] * len(got))
        self.db.query.assert_not_called()

    def test_missing_duplicate_wrong_price_or_nonzero_day_rejected(self):
        for field, value in [('vol', 1), ('amount', 0.1), ('high', 2.02), ('minute', 40), ('code', '600000')]:
            rows = session(5, 2.01)
            rows[0][field] = value
            self.api.get_security_bars.return_value = rows
            with self.assertRaises(ValueError):
                self.quotes.get_security_bars(FIVE, 0, '000001', 0, 800)
        self.api.get_security_bars.return_value = session(1, 2.01)[1:]
        with self.assertRaises(ValueError):
            self.quotes.get_security_bars(MINUTE, 0, '000001', 0, 800)

    def test_normal_and_daily_bars_are_unchanged(self):
        normal = session(1, 2.01)[:1]
        self.api.get_security_bars.return_value = normal
        for kind in [MINUTE, TDXParams.KLINE_TYPE_RI_K]:
            self.assertEqual(self.quotes.get_security_bars(kind, 0, '000001', 0, 800), normal)
        self.db.query.assert_not_called()

    def index(self, price=4126.80, high=4126.79, delta=0, proof=True, stored_price=None):
        row = dict(year=2026, month=12, day=23, hour=15, minute=0, open=high, high=high, low=high,
                   close=price, amount=10, vol=10)
        self.api.get_index_bars.return_value = [row]
        stamp = to_ch_timestamp(Datetime(202612230000))
        stored = stored_price if stored_price is not None else int(price * 1000)
        self.db.query.side_effect = [
            SimpleNamespace(result_rows=[(stamp, stored+5, stored-11, stored, 120)] if proof else []),
            SimpleNamespace(result_rows=[(stamp+899*60, stored+delta, 100)])]
        return self.quotes.get_index_bars(MINUTE, 1, '000044', 0, 800)

    def test_index_close_uses_storage_precision(self):
        for price, high in [(4126.80, 4126.79), (2.01, 2.00), (2.03, 2.02), (4.02, 4.01), (8.03, 8.02)]:
            self.assertEqual(self.index(price, high)[0]['high'], price)

    def test_exact_decimal_storage_and_reproducible_old_encoding(self):
        # For 2.01 both 2009 (old writer) and 2010 (integer protocol) are possible.
        self.assertEqual(self.index(2.01, 2.00, stored_price=2010)[0]['high'], 2.01)
        for stored in [2008, 2011]:
            with self.assertRaises(ValueError):
                self.index(2.01, 2.00, stored_price=stored)

    def test_missing_proof_one_unit_disagreement_or_large_error(self):
        for kwargs in [dict(proof=False), dict(delta=1), dict(delta=-1), dict(high=4126.77)]:
            with self.assertRaises(ValueError):
                self.index(**kwargs)


if __name__ == '__main__':
    unittest.main()
