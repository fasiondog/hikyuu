/*
 * test_crtFeePrecision.cpp
 */

#include "doctest/doctest.h"
#include <cmath>
#include <hikyuu/StockManager.h>
#include <hikyuu/StockTypeInfo.h>
#include <hikyuu/config.h>
#include <hikyuu/trade_manage/tradecost/crt/TC_Fixed.h>
#include <hikyuu/trade_manage/tradecost/crt/TC_FixedA.h>
#include <hikyuu/trade_manage/tradecost/crt/TC_FixedA2015.h>
#include <hikyuu/trade_manage/tradecost/crt/TC_FixedA2017.h>
#include <hikyuu/trade_manage/tradecost/crt/TC_FixedAPre2015.h>
#include <hikyuu/trade_manage/tradecost/crt/TC_FixedETF.h>

using namespace hku;

/**
 * @defgroup test_crtFeePrecision test_crtFeePrecision
 * @ingroup test_hikyuu_trade_manage_suite
 * @{
 */

/** @par Test points: A-share fee models round every fee to cents on 3-decimal ETF prices */
TEST_CASE("test_fee_precision_A_share_models_on_etf") {
    StockManager& sm = StockManager::instance();
    Stock etf = sm.getStock("sh510050");
    REQUIRE_UNARY(!etf.isNull());
    REQUIRE_EQ(etf.type(), static_cast<uint32_t>(STOCKTYPE_ETF));
    REQUIRE_EQ(etf.precision(), 3);
    const Datetime dt(202101050000);
    const price_t price = 5.326;
    const double num = 75000.0;  // turnover 399450, rate 0.0003 -> 119.835

    /** @arg TC_FixedA: commission 119.84, transfer fee 3.99, no stamp duty for an ETF */
    CostRecord expect;
    expect.commission = 119.84;
    expect.transferfee = 3.99;
    expect.total = 123.83;
    TradeCostPtr cost = TC_FixedA(0.0003, 0.0, 0.0005, 0.00001);
    CHECK_EQ(cost->getBuyCost(dt, etf, price, num), expect);
    CHECK_EQ(cost->getSellCost(dt, etf, price, num), expect);

    /** @arg TC_FixedA2015: Shanghai transfer fee 7.989 -> 7.99 */
    expect.transferfee = 7.99;
    expect.total = 127.83;
    cost = TC_FixedA2015(0.0003, 0.0, 0.001, 0.00002);
    CHECK_EQ(cost->getBuyCost(dt, etf, price, num), expect);
    CHECK_EQ(cost->getSellCost(dt, etf, price, num), expect);

    /** @arg TC_FixedA2017: transfer fee 7.989 -> 7.99 */
    cost = TC_FixedA2017(0.0003, 0.0, 0.001, 0.00002);
    CHECK_EQ(cost->getBuyCost(dt, etf, price, num), expect);
    CHECK_EQ(cost->getSellCost(dt, etf, price, num), expect);

    /** @arg TC_FixedAPre2015: per-share Shanghai transfer fee 0.001 * 75000 = 75 */
    expect.transferfee = 75.0;
    expect.total = 194.84;
    cost = TC_FixedAPre2015(0.0003, 0.0, 0.001, 0.001, 1.0);
    CHECK_EQ(cost->getBuyCost(dt, etf, price, num), expect);
    CHECK_EQ(cost->getSellCost(dt, etf, price, num), expect);

    /** @arg TC_FixedAPre2015 half-cent boundary: 1.005 -> 1.01 */
    CHECK_EQ(cost->getBuyCost(dt, etf, price, 1005.0).transferfee, 1.01);
    CHECK_EQ(cost->getBuyCost(dt, etf, price, 1005.0).commission, 1.61);

    /** @arg TC_FixedETF: 119.835 -> 119.84 */
    expect = CostRecord();
    expect.commission = 119.84;
    expect.total = 119.84;
    cost = TC_FixedETF(0.0003, 0.0);
    CHECK_EQ(cost->getBuyCost(dt, etf, price, num), expect);
    CHECK_EQ(cost->getSellCost(dt, etf, price, num), expect);
}

/** @par Test points: A-share models keep their exact behavior on 2-decimal A-shares */
TEST_CASE("test_fee_precision_A_share_models_on_a_share") {
    StockManager& sm = StockManager::instance();
    Stock sh = sm.getStock("sh600004");
    REQUIRE_UNARY(!sh.isNull());
    REQUIRE_EQ(sh.precision(), 2);
    const Datetime dt(201001010000);

    /** @arg TC_FixedA buy and sell with stamp duty and transfer fee */
    CostRecord expect;
    expect.commission = 5.4;
    expect.transferfee = 0.18;
    expect.total = 5.58;
    TradeCostPtr cost = TC_FixedA(0.0003, 0.0, 0.0005, 0.00001);
    CHECK_EQ(cost->getBuyCost(dt, sh, 18.0, 1000.0), expect);
    expect.stamptax = 9.0;
    expect.total = 14.58;
    CHECK_EQ(cost->getSellCost(dt, sh, 18.0, 1000.0), expect);

    /** @arg TC_FixedA2017 buy and sell */
    expect = CostRecord();
    expect.commission = 5.4;
    expect.transferfee = 0.36;
    expect.total = 5.76;
    cost = TC_FixedA2017(0.0003, 0.0, 0.001, 0.00002);
    CHECK_EQ(cost->getBuyCost(dt, sh, 18.0, 1000.0), expect);
    expect.stamptax = 18.0;
    expect.total = 23.76;
    CHECK_EQ(cost->getSellCost(dt, sh, 18.0, 1000.0), expect);
}

/** @par Test points: the generic model rounds to cents for domestic exchange securities and futures
 *  and keeps the native precision for other assets */
TEST_CASE("test_fee_precision_generic_model_by_asset") {
    StockManager& sm = StockManager::instance();
    Stock etf = sm.getStock("sh510050");
    Stock sh = sm.getStock("sh600004");
    REQUIRE_UNARY(!etf.isNull());
    REQUIRE_UNARY(!sh.isNull());
    const Datetime dt(202101050000);
    TradeCostPtr cost = TC_Fixed(0.0003, 0.0, 0.0005, 0.0, 0.0);

    /** @arg ETF (3-decimal price tick): commission 119.835 -> 119.84 */
    CostRecord expect;
    expect.commission = 119.84;
    expect.total = 119.84;
    CHECK_EQ(cost->getBuyCost(dt, etf, 5.326, 75000.0), expect);

    /** @arg A-share (2 decimals): unchanged */
    CHECK_EQ(cost->getBuyCost(dt, sh, 10.0, 1000.0).commission, 3.0);

    /** @arg Synthetic typed stocks borrow a real driver so they are not Null */
    auto driver = sh.getKDataDirver();
    auto makeStock = [&](const string& market, const string& code, uint32_t type, int precision) {
        Stock s(market, code, code, type, true, dt, dt, 1.0 / std::pow(10, precision),
                1.0 / std::pow(10, precision), precision, 1, 1000000);
        s.setKDataDriver(driver);
        return s;
    };

    /** @arg Crypto (STOCKTYPE_CRYPTO, 6 decimals): keeps 6-decimal fee rounding */
    Stock crypto = makeStock("BINANCE", "BTCUSDT", STOCKTYPE_CRYPTO, 6);
    REQUIRE_EQ(crypto.precision(), 6);
    CHECK_EQ(TC_Fixed(0.5, 0.0)->getBuyCost(dt, crypto, 1.0, 1.000005).commission, 0.500003);

    /** @arg Foreign exchange (type 13, 5 decimals): keeps 5 decimals */
    Stock fx = makeStock("FX", "EURUSD", 13, 5);
    REQUIRE_EQ(fx.precision(), 5);
    CHECK_EQ(TC_Fixed(0.5, 0.0)->getBuyCost(dt, fx, 1.0, 1.00005).commission, 0.50003);

    /** @arg B-share (STOCKTYPE_B, 3-decimal price tick): settles in cents */
    Stock b = makeStock("SH", "900001", STOCKTYPE_B, 3);
    CHECK_EQ(TC_Fixed(0.0003, 0.0)->getBuyCost(dt, b, 5.326, 75000.0).commission, 119.84);

    /** @arg Futures (type 12) settle fees in cents even if price precision is customized to 0 or 1:
     *  turnover 11400 * 0.00012 = 1.368 -> 1.37 */
    Stock fut0 = makeStock("SHFE", "RB2610", 12, 0);
    Stock fut1 = makeStock("SHFE", "RB2611", 12, 1);
    REQUIRE_EQ(fut0.precision(), 0);
    REQUIRE_EQ(fut1.precision(), 1);
    CHECK_EQ(TC_Fixed(0.00012, 0.0)->getBuyCost(dt, fut0, 3800.0, 3.0).commission, 1.37);
    CHECK_EQ(TC_Fixed(0.00012, 0.0)->getBuyCost(dt, fut1, 3800.0, 3.0).commission, 1.37);
}

/** @} */
