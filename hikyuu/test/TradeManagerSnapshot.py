#!/usr/bin/python
# -*- coding: utf-8 -*-
# gb18030

import unittest

from test_init import *


class TradeManagerSnapshotTest(unittest.TestCase):
    def test_position_snapshots_match_the_books(self):
        stk = sm["sz000001"]
        tm = crtTM(Datetime(199012010000), 100000)
        tm.buy(Datetime(199101020000), stk, 60.0, 100)
        tm.sell(Datetime(199206150000), stk, 75.0, 50)

        dates = DatetimeList([Datetime(199011010000), Datetime(199201010000),
                              Datetime(199301010000), Datetime(199501010000)])
        snaps = tm.get_position_snapshots(dates)
        self.assertEqual(len(snaps), 4)
        self.assertEqual(snaps[0].short_holdings, [])

        for i, d in enumerate(dates):
            self.assertEqual(snaps[i].date, d)
            self.assertEqual(snaps[i].cash, tm.get_funds(d).cash)
            expect_number = tm.get_position(d, stk).number
            if expect_number == 0.0:
                self.assertEqual(snaps[i].holdings, [])
            else:
                self.assertEqual(len(snaps[i].holdings), 1)
                self.assertEqual(snaps[i].holdings[0].stock, stk)
                self.assertEqual(snaps[i].holdings[0].number, expect_number)

    def test_latest_date_takes_the_live_books(self):
        stk = sm["sz000001"]
        tm = crtTM(Datetime(199012010000), 100000)
        tm.buy(Datetime(199101020000), stk, 60.0, 100)

        snaps = tm.get_position_snapshots(DatetimeList([Datetime(199101030000)]))
        first_number = snaps[0].holdings[0].number
        self.assertEqual(first_number, tm.get_position(Datetime(199101030000), stk).number)
        tm.buy(Datetime(199101030000), stk, 60.0, 100)
        snaps = tm.get_position_snapshots(DatetimeList([Datetime(199101030000)]))
        self.assertEqual(snaps[0].holdings[0].number,
                         tm.get_position(Datetime(199101030000), stk).number)
        self.assertGreater(snaps[0].holdings[0].number, first_number)

    def test_cleared_position_leaves_no_ghost_in_replay(self):
        stk = sm["sz000001"]
        tm = crtTM(Datetime(199012010000), 100000)
        tm.buy(Datetime(199101020000), stk, 60.0, 100)
        tm.sell(Datetime(199206150000), stk, 75.0, 100)
        # A later trade keeps the sell day on the replay path
        tm.buy(Datetime(199407110000), stk, 8.55, 200)

        # The companion later date keeps the sell day on the replay path
        snaps = tm.get_position_snapshots(
            DatetimeList([Datetime(199206150000), Datetime(199407110000)]))
        self.assertEqual(snaps[0].holdings, [])
        self.assertEqual(snaps[0].cash, tm.get_funds(Datetime(199206150000)).cash)
        self.assertEqual(len(snaps[1].holdings), 1)


def suite():
    return unittest.TestLoader().loadTestsFromTestCase(TradeManagerSnapshotTest)
