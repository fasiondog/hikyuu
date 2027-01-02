/*
 * test_crtFixedETFTC.cpp
 */

#include "doctest/doctest.h"
#include <hikyuu/StockManager.h>
#include <hikyuu/config.h>
#include <hikyuu/trade_manage/tradecost/crt/TC_FixedETF.h>

using namespace hku;

/**
 * @defgroup test_crtFixedETFTC test_crtFixedETFTC
 * @ingroup test_hikyuu_trade_manage_suite
 * @{
 */

/** @par Test points: the commission is rounded to yuan cents despite the 3-decimal ETF price tick
 */
TEST_CASE("test_TC_FixedETF_commission_round_to_cent") {
    StockManager& sm = StockManager::instance();
    Stock etf = sm.getStock("sh510050");
    REQUIRE_UNARY(!etf.isNull());
    REQUIRE_EQ(etf.precision(), 3);
    const Datetime dt(202101050000);
    TradeCostPtr cost = TC_FixedETF(0.0003, 5.0);

    /** @arg Buy: 5.326 * 75000 * 0.0003 = 119.835 -> 119.84 */
    CostRecord result = cost->getBuyCost(dt, etf, 5.326, 75000.0);
    CostRecord expect;
    expect.commission = 119.84;
    expect.total = 119.84;
    CHECK_EQ(result, expect);

    /** @arg Buy: 1.563 * 138700 * 0.0003 = 65.03643 -> 65.04 */
    result = cost->getBuyCost(dt, etf, 1.563, 138700.0);
    expect.commission = 65.04;
    expect.total = 65.04;
    CHECK_EQ(result, expect);

    /** @arg Sell: the same cent rounding, with no stamp duty or transfer fee */
    expect.commission = 119.84;
    expect.total = 119.84;
    CHECK_EQ(cost->getSellCost(dt, etf, 5.326, 75000.0), expect);
    expect.commission = 65.04;
    expect.total = 65.04;
    CHECK_EQ(cost->getSellCost(dt, etf, 1.563, 138700.0), expect);

    /** @arg Half-up boundary: 10.005 -> 10.01 and just below -> 10.00 */
    TradeCostPtr fine = TC_FixedETF(0.001, 0.0);
    CHECK_EQ(fine->getBuyCost(dt, etf, 1.0, 10005.0).commission, 10.01);
    CHECK_EQ(fine->getBuyCost(dt, etf, 1.0, 10004.0).commission, 10.00);
}

/** @par Test points: null stock, non-positive turnover, the commission floor and parameter checks
 */
TEST_CASE("test_TC_FixedETF_bounds") {
    StockManager& sm = StockManager::instance();
    Stock etf = sm.getStock("sh510050");
    REQUIRE_UNARY(!etf.isNull());
    const Datetime dt(202101050000);
    CostRecord expect;
    TradeCostPtr cost = TC_FixedETF(0.0003, 5.0);

    /** @arg Null stock yields a zero cost */
    CHECK_EQ(cost->getBuyCost(dt, Stock(), 5.326, 75000.0), expect);
    CHECK_EQ(cost->getSellCost(dt, Stock(), 5.326, 75000.0), expect);

    /** @arg Zero and negative turnover yield a zero cost in both directions */
    CHECK_EQ(cost->getBuyCost(dt, etf, 5.326, 0.0), expect);
    CHECK_EQ(cost->getBuyCost(dt, etf, -5.326, 75000.0), expect);
    CHECK_EQ(cost->getSellCost(dt, etf, 5.326, 0.0), expect);
    CHECK_EQ(cost->getSellCost(dt, etf, -5.326, 75000.0), expect);

    /** @arg A commission below the floor is lifted to lowest_commission */
    expect.commission = 5.0;
    expect.total = 5.0;
    CHECK_EQ(cost->getBuyCost(dt, etf, 1.0, 1000.0), expect);
    CHECK_EQ(cost->getSellCost(dt, etf, 1.0, 1000.0), expect);

    /** @arg Clone keeps the name and parameters */
    TradeCostPtr cloned = cost->clone();
    CHECK_EQ(cloned->name(), "TC_FixedETF");
    CHECK_EQ(cloned->getParam<price_t>("commission"), 0.0003);
    CHECK_EQ(cloned->getBuyCost(dt, etf, 5.326, 75000.0),
             cost->getBuyCost(dt, etf, 5.326, 75000.0));

    /** @arg Negative parameters raise */
    CHECK_THROWS_AS(cost->setParam<price_t>("commission", -0.0001), hku::exception);
    CHECK_THROWS_AS(cost->setParam<price_t>("lowest_commission", -1.0), hku::exception);
}

/** @} */
