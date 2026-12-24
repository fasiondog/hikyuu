#!/usr/bin/python
# -*- coding: utf-8 -*-
# cp936

# ===============================================================================
# Author: fasiondog
# History: 1)20120927, Added by fasiondog
# ===============================================================================

import unittest

import Datetime
import Parameter
import DataType
import MarketInfo
import StockTypeInfo
import Stock
import KData
import Indicator
import NpApply
import TradeCost
import Margin

import Environment
import Factor
import Condition
import MoneyManager
import Signal
import Stoploss
import ProfitGoal
import Slippage
import SystemWeight
import AllocateFunds
import MultiSystem
import Strategy
import ConvertAny
import Pickle
import GilSafe
import Misc
import Block
import PositionRecord
import TradeManagerSnapshot
import Selector
import MultiFactor
import ExtInd
import ExtraKType
import MultiMarketTime
import Part
import Attribution
import Report
import test_common_sql
import test_pytdx_weight
import test_pytdx_clickhouse
import test_pytdx_funds
import test_pytdx_import_tasks

if __name__ == "__main__":

    suite = unittest.TestSuite()
    suite.addTest(Datetime.suite())
    suite.addTest(Parameter.suite())
    suite.addTest(DataType.suite())

    suite.addTest(MarketInfo.suite())
    suite.addTest(StockTypeInfo.suite())
    suite.addTest(Stock.suite())
    suite.addTest(KData.suite())
    suite.addTest(Indicator.suite())
    suite.addTest(Indicator.suiteTestIndicatorContext())
    suite.addTest(Indicator.suiteTestConcatToDf())
    suite.addTest(NpApply.suite())
    suite.addTest(NpApply.suiteNpApplyResult())
    suite.addTest(NpApply.suiteNpApplyContract())
    suite.addTest(NpApply.suiteNpApplyTree())
    suite.addTest(NpApply.suiteNpApplyReject())
    suite.addTest(NpApply.suiteNpApplyRaw())
    suite.addTest(TradeCost.suite())

    suite.addTest(Environment.suite())
    suite.addTest(Environment.suiteTestCrtEV())
    suite.addTest(Environment.suiteTestEVManual())
    suite.addTest(Factor.suite())
    suite.addTest(Condition.suite())
    suite.addTest(Condition.suiteTestCrtCN())
    suite.addTest(Condition.suiteTestLogicCondition())
    suite.addTest(Condition.suiteTestCnValidRule())
    suite.addTest(MoneyManager.suite())
    suite.addTest(MoneyManager.suiteTestCrtMM())
    suite.addTest(Signal.suite())
    suite.addTest(Signal.suiteTestCrtSG())
    suite.addTest(Signal.suiteTestCrtSGWithClone())
    suite.addTest(Signal.suiteTestSGTradingObject())
    suite.addTest(Signal.suiteTestSGSignalValues())
    suite.addTest(Signal.suiteTestSGCycleDates())
    suite.addTest(Signal.suiteTestSGManual())
    suite.addTest(Signal.suiteTestSGPickle())
    suite.addTest(Signal.suiteTestSGConcurrentSetTO())
    suite.addTest(Signal.suiteTestSGLogicFactoryAlternate())
    suite.addTest(Signal.suiteTestSGValueNonFinite())

    suite.addTest(Stoploss.suite())
    suite.addTest(Stoploss.suiteTestCrtST())
    suite.addTest(Stoploss.suiteTestDispatch())
    suite.addTest(Stoploss.suiteTestConcurrent())
    suite.addTest(ProfitGoal.suite())
    suite.addTest(ProfitGoal.suiteTestCrtPG())
    suite.addTest(Slippage.suite())
    suite.addTest(Slippage.suiteTestCrtSL())

    suite.addTest(SystemWeight.suite())
    suite.addTest(AllocateFunds.suite())
    suite.addTest(MultiSystem.suite())
    suite.addTest(Strategy.suite())
    suite.addTest(ConvertAny.suite())
    suite.addTest(Pickle.suite())
    suite.addTest(GilSafe.suite())
    suite.addTest(Selector.suite())
    suite.addTest(MultiFactor.suite())
    suite.addTest(ExtInd.suite())
    suite.addTest(ExtraKType.suite())
    suite.addTest(MultiMarketTime.suite())
    suite.addTest(Misc.suite())
    suite.addTest(Part.suite())
    suite.addTest(Attribution.suite())
    suite.addTest(Report.suite())
    suite.addTest(Margin.suite())
    suite.addTest(Block.suite())
    suite.addTest(PositionRecord.suite())
    suite.addTest(TradeManagerSnapshot.suite())
    suite.addTest(test_common_sql.suite())
    suite.addTest(test_pytdx_weight.suite())
    suite.addTest(unittest.defaultTestLoader.loadTestsFromModule(test_pytdx_clickhouse))
    suite.addTest(unittest.defaultTestLoader.loadTestsFromModule(test_pytdx_funds))
    suite.addTest(unittest.defaultTestLoader.loadTestsFromModule(test_pytdx_import_tasks))

    unittest.TextTestRunner(verbosity=2).run(suite)
    # unittest.main()
