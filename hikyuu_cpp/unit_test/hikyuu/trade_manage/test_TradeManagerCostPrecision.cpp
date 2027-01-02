/*
 * test_TradeManagerCostPrecision.cpp
 */

#include "doctest/doctest.h"
#include <hikyuu/StockManager.h>
#include <hikyuu/config.h>
#include <hikyuu/trade_manage/crtTM.h>
#include <hikyuu/trade_manage/tradecost/crt/TC_Fixed.h>

using namespace hku;

/**
 * @defgroup test_TradeManagerCostPrecision test_TradeManagerCostPrecision
 * @ingroup test_hikyuu_trade_manage_suite
 * @{
 */

/** A custom cost model returning fees finer than the account's settlement grid; unique file-scope
 *  name instead of an anonymous namespace (unity build safe) */
class CostPrecisionFineCost final : public TradeCostBase {
public:
    CostPrecisionFineCost(bool total_only = false)
    : TradeCostBase("CostPrecisionFineCost"), m_total_only(total_only) {}

    CostRecord getBuyCost(const Datetime&, const Stock&, price_t, double) const override {
        return _fineRecord();
    }

    CostRecord getSellCost(const Datetime&, const Stock&, price_t, double) const override {
        return _fineRecord();
    }

    CostRecord getBorrowCashCost(const Datetime&, price_t) const override {
        return _fineRecord();
    }

    CostRecord getReturnCashCost(const Datetime&, const Datetime&, price_t) const override {
        return _fineRecord();
    }

    CostRecord getBorrowStockCost(const Datetime&, const Stock&, price_t, double) const override {
        return _fineRecord();
    }

    CostRecord getReturnStockCost(const Datetime&, const Datetime&, const Stock&, price_t,
                                  double) const override {
        return _fineRecord();
    }

    TradeCostPtr _clone() override {
        return make_shared<CostPrecisionFineCost>(m_total_only);
    }

private:
    CostRecord _fineRecord() const {
        CostRecord record;
        if (m_total_only) {
            record.total = 1.005;
        } else {
            record.commission = 1.005;
            record.stamptax = 0.004;
            record.transferfee = 0.003;
            record.total = 1.012;
        }
        return record;
    }

    bool m_total_only;
};

/** @par Test points: TM converges the cost record to its account precision on top of the model's
 *  instrument settlement precision */
TEST_CASE("test_TM_cost_precision_builtin_model") {
    StockManager& sm = StockManager::instance();
    Stock etf = sm.getStock("sh510050");
    REQUIRE_UNARY(!etf.isNull());
    REQUIRE_EQ(etf.precision(), 3);
    const Datetime dt(202101050000);
    TradeCostPtr cost = TC_Fixed(0.0003, 0.0, 0.0005, 0.00001);
    const CostRecord direct = cost->getBuyCost(dt, etf, 5.326, 75000.0);  // 119.84 + 0.75

    /** @arg Default precision=2: the TM record matches the model's cent-rounded record */
    auto tm = crtTM(dt, 1000000.0, cost);
    CHECK_EQ(tm->getParam<int>("precision"), 2);
    CHECK_EQ(tm->getBuyCost(dt, etf, 5.326, 75000.0), direct);
    TradeRecord tr = tm->buy(dt, etf, 5.326, 75000.0);
    CHECK_EQ(tr.cost, direct);
    CHECK_EQ(tm->getSellCost(dt, etf, 5.326, 75000.0), cost->getSellCost(dt, etf, 5.326, 75000.0));

    /** @arg Coarser account precision=1: components and total follow the account grid */
    tm->setParam<int>("precision", 1);
    CostRecord expect;
    expect.commission = 119.8;
    expect.others = 0.8;
    expect.total = 120.6;
    CHECK_EQ(tm->getBuyCost(dt, etf, 5.326, 75000.0), expect);

    /** @arg Finer account precision=3: the model's own cent settlement is not lost */
    tm->setParam<int>("precision", 3);
    CHECK_EQ(tm->getBuyCost(dt, etf, 5.326, 75000.0), direct);

    /** @arg precision must be positive */
    CHECK_THROWS_AS(crtTM(dt, 1000000.0, cost)->setParam<int>("precision", 0), hku::exception);
}

/** @par Test points: TM convergence also applies to custom / Python cost models */
TEST_CASE("test_TM_cost_precision_custom_model") {
    StockManager& sm = StockManager::instance();
    Stock sh = sm.getStock("sh600004");
    REQUIRE_UNARY(!sh.isNull());
    const Datetime dt(202101050000);
    auto tm = crtTM(dt, 1000000.0, make_shared<CostPrecisionFineCost>());

    /** @arg precision=2: each component is rounded and total follows the rounded sum */
    CostRecord expect(1.01, 0.0, 0.0, 0.0, 1.01);
    CHECK_EQ(tm->getBuyCost(dt, sh, 10.0, 1000.0), expect);
    CHECK_EQ(tm->getSellCost(dt, sh, 10.0, 1000.0), expect);
    TradeRecord tr = tm->buy(dt, sh, 10.0, 1000.0);
    CHECK_EQ(tr.cost, expect);

    /** @arg precision=3: the original fine-grained record is preserved */
    tm->setParam<int>("precision", 3);
    expect = CostRecord(1.005, 0.004, 0.003, 0.0, 1.012);
    CHECK_EQ(tm->getBuyCost(dt, sh, 10.0, 1000.0), expect);

    /** @arg A custom total that does not equal the component sum is kept, not overwritten */
    auto total_only = crtTM(dt, 1000000.0, make_shared<CostPrecisionFineCost>(true));
    expect = CostRecord();
    expect.total = 1.01;
    CHECK_EQ(total_only->getBuyCost(dt, sh, 10.0, 1000.0), expect);
}

/** @par Test points: margin financing and securities lending costs converge at the same TM
 *  boundary as buy/sell costs */
TEST_CASE("test_TM_cost_precision_margin") {
    StockManager& sm = StockManager::instance();
    Stock sh = sm.getStock("sh600004");
    REQUIRE_UNARY(!sh.isNull());
    const Datetime dt(202101050000);
    auto tm = crtTM(dt, 1000000.0, make_shared<CostPrecisionFineCost>());

    /** @arg precision=2: all four margin cost records follow the account grid */
    CostRecord expect(1.01, 0.0, 0.0, 0.0, 1.01);
    CHECK_EQ(tm->getBorrowCashCost(dt, 10000.0), expect);
    CHECK_EQ(tm->getReturnCashCost(dt, dt, 10000.0), expect);
    CHECK_EQ(tm->getBorrowStockCost(dt, sh, 10.0, 1000.0), expect);
    CHECK_EQ(tm->getReturnStockCost(dt, dt, sh, 10.0, 1000.0), expect);

    /** @arg precision=3: the fine-grained margin records are preserved */
    tm->setParam<int>("precision", 3);
    CostRecord fine(1.005, 0.004, 0.003, 0.0, 1.012);
    CHECK_EQ(tm->getBorrowCashCost(dt, 10000.0), fine);
    CHECK_EQ(tm->getReturnCashCost(dt, dt, 10000.0), fine);
    CHECK_EQ(tm->getBorrowStockCost(dt, sh, 10.0, 1000.0), fine);
    CHECK_EQ(tm->getReturnStockCost(dt, dt, sh, 10.0, 1000.0), fine);

    /** @arg A custom total that does not equal the component sum is kept for margin costs too */
    auto total_only = crtTM(dt, 1000000.0, make_shared<CostPrecisionFineCost>(true));
    CostRecord expect_total;
    expect_total.total = 1.01;
    CHECK_EQ(total_only->getBorrowCashCost(dt, 10000.0), expect_total);
    CHECK_EQ(total_only->getReturnCashCost(dt, dt, 10000.0), expect_total);
    CHECK_EQ(total_only->getBorrowStockCost(dt, sh, 10.0, 1000.0), expect_total);
    CHECK_EQ(total_only->getReturnStockCost(dt, dt, sh, 10.0, 1000.0), expect_total);

    /** @arg No cost model: all margin cost queries stay empty */
    auto no_cost = crtTM(dt, 1000000.0);
    CHECK_EQ(no_cost->getBorrowCashCost(dt, 10000.0), CostRecord());
    CHECK_EQ(no_cost->getReturnCashCost(dt, dt, 10000.0), CostRecord());
    CHECK_EQ(no_cost->getBorrowStockCost(dt, sh, 10.0, 1000.0), CostRecord());
    CHECK_EQ(no_cost->getReturnStockCost(dt, dt, sh, 10.0, 1000.0), CostRecord());
}

/** @par Test points: under currency_rates, cost records stay in the security's currency (converged
 * to the account precision grid) while cash is booked in the account currency after conversion */
TEST_CASE("test_TM_cost_precision_multi_currency") {
    StockManager& sm = StockManager::instance();
    Stock sh = sm.getStock("sh600004");
    REQUIRE_UNARY(!sh.isNull());
    const Datetime dt(202101050000);
    auto tm = crtTM(dt, 100000.0, make_shared<CostPrecisionFineCost>());
    tm->setParam<string>("currency_rates", "SH:0.92");

    /** @arg Cost queries return the security-currency amount rounded on the account grid, without
     *  the FX rate applied */
    CostRecord expect_cost(1.01, 0.0, 0.0, 0.0, 1.01);
    CHECK_EQ(tm->getBuyCost(dt, sh, 10.0, 1000.0), expect_cost);
    CHECK_EQ(tm->getBorrowStockCost(dt, sh, 10.0, 1000.0), expect_cost);

    /** @arg The booked trade keeps the rounded security-currency cost in the record, while cash is
     *  converted and rounded on the account grid */
    TradeRecord tr = tm->buy(dt, sh, 10.0, 1000.0);
    REQUIRE_EQ(tr.business, BUSINESS_BUY);
    CHECK_EQ(tr.cost, expect_cost);
    CHECK_EQ(tr.cash, tm->currentCash());
    CHECK_EQ(tm->currentCash(), doctest::Approx(90799.07));
}

/** @} */
