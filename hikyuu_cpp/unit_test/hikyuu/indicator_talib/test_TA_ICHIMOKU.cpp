/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#include "../test_config.h"
#include <fstream>
#include <cmath>
#include <hikyuu/StockManager.h>
#include <hikyuu/indicator_talib/ta_crt.h>
#include <hikyuu/indicator/crt/KDATA.h>
#include <hikyuu/indicator/crt/PRICELIST.h>
#include <ta-lib/ta_func.h>

using namespace hku;

/**
 * @defgroup test_indicator_TA_ICHIMOKU test_indicator_TA_ICHIMOKU
 * @ingroup test_hikyuu_indicator_suite
 * @{
 */

/** @par Test points */
TEST_CASE("test_TA_ICHIMOKU") {
    KData k = getStock("sh000001").getKData(KQuery(-100));
    size_t total = k.size();
    CHECK_UNARY(total > 50);

    /** @arg Invalid parameters */
    CHECK_THROWS(TA_ICHIMOKU(k, 1, 26, 52));
    CHECK_THROWS(TA_ICHIMOKU(k, 100001, 26, 52));
    CHECK_THROWS(TA_ICHIMOKU(k, 9, 1, 52));
    CHECK_THROWS(TA_ICHIMOKU(k, 9, 100001, 52));
    CHECK_THROWS(TA_ICHIMOKU(k, 9, 26, 1));
    CHECK_THROWS(TA_ICHIMOKU(k, 9, 26, 100001));

    /** @arg The input is empty */
    Indicator empty_result = TA_ICHIMOKU(KData());
    CHECK_EQ(empty_result.name(), "TA_ICHIMOKU");
    CHECK_EQ(empty_result.discard(), 0);
    CHECK_EQ(empty_result.size(), 0);
    CHECK_EQ(empty_result.getResultNumber(), 4);

    /** @arg The default parameters */
    Indicator result = TA_ICHIMOKU(k);
    CHECK_EQ(result.name(), "TA_ICHIMOKU");
    CHECK_EQ(result.getResultNumber(), 4);
    Indicator high = HIGH(k);
    Indicator low = LOW(k);
    int outBegIdx;
    int outNbElement;
    std::vector<double> dout0(total);
    std::vector<double> dout1(total);
    std::vector<double> dout2(total);
    std::vector<double> dout3(total);
    TA_ICHIMOKU((int)result.discard(), total - 1, high.data(), low.data(), 9, 26, 52, &outBegIdx,
                &outNbElement, dout0.data(), dout1.data(), dout2.data(), dout3.data());
    CHECK_EQ(result.discard(), (size_t)outBegIdx);
    for (size_t i = outBegIdx; i < total; ++i) {
        if (std::isnan(dout0[i - outBegIdx])) {
            CHECK_UNARY(std::isnan(result.getResult(0)[i]));
        } else {
            CHECK_EQ(result.getResult(0)[i], doctest::Approx(dout0[i - outBegIdx]).epsilon(1e-12));
        }
    }
    for (size_t i = outBegIdx; i < total; ++i) {
        if (std::isnan(dout1[i - outBegIdx])) {
            CHECK_UNARY(std::isnan(result.getResult(1)[i]));
        } else {
            CHECK_EQ(result.getResult(1)[i], doctest::Approx(dout1[i - outBegIdx]).epsilon(1e-12));
        }
    }
    for (size_t i = outBegIdx; i < total; ++i) {
        if (std::isnan(dout2[i - outBegIdx])) {
            CHECK_UNARY(std::isnan(result.getResult(2)[i]));
        } else {
            CHECK_EQ(result.getResult(2)[i], doctest::Approx(dout2[i - outBegIdx]).epsilon(1e-12));
        }
    }
    for (size_t i = outBegIdx; i < total; ++i) {
        if (std::isnan(dout3[i - outBegIdx])) {
            CHECK_UNARY(std::isnan(result.getResult(3)[i]));
        } else {
            CHECK_EQ(result.getResult(3)[i], doctest::Approx(dout3[i - outBegIdx]).epsilon(1e-12));
        }
    }

    /** @arg The input length is less than the discard count of the default parameters */
    KData k1 = getStock("sh000001").getKData(KQuery(-1));
    Indicator short_result = TA_ICHIMOKU(k1);
    CHECK_EQ(short_result.name(), "TA_ICHIMOKU");
    CHECK_EQ(short_result.size(), 1);
    CHECK_EQ(short_result.discard(), result.discard() > 0 ? 1 : 0);
    CHECK_EQ(short_result.getResultNumber(), 4);
}

//-----------------------------------------------------------------------------
// test export
//-----------------------------------------------------------------------------
#if HKU_SUPPORT_SERIALIZATION

/** @par Test points */
TEST_CASE("test_TA_ICHIMOKU_export") {
    StockManager& sm = StockManager::instance();
    string filename(sm.tmpdir());
    filename += "/TA_ICHIMOKU.xml";

    Stock stock = sm.getStock("sh000001");
    KData kdata = stock.getKData(KQuery(-20));
    Indicator x1 = TA_ICHIMOKU(kdata, 9, 26, 52);
    {
        std::ofstream ofs(filename);
        boost::archive::xml_oarchive oa(ofs);
        oa << BOOST_SERIALIZATION_NVP(x1);
    }

    Indicator x2;
    {
        std::ifstream ifs(filename);
        boost::archive::xml_iarchive ia(ifs);
        ia >> BOOST_SERIALIZATION_NVP(x2);
    }

    CHECK_EQ(x2.name(), "TA_ICHIMOKU");
    CHECK_EQ(x1.size(), x2.size());
    CHECK_EQ(x1.discard(), x2.discard());
    CHECK_EQ(x1.getResultNumber(), x2.getResultNumber());
    for (size_t i = x1.discard(); i < x1.size(); ++i) {
        for (size_t r = 0; r < x1.getResultNumber(); ++r) {
            if (std::isnan(x1.getResult(r)[i])) {
                CHECK_UNARY(std::isnan(x2.getResult(r)[i]));
            } else {
                CHECK_EQ(x1.getResult(r)[i], doctest::Approx(x2.getResult(r)[i]));
            }
        }
    }
}
#endif /* #if HKU_SUPPORT_SERIALIZATION */

/** @} */
