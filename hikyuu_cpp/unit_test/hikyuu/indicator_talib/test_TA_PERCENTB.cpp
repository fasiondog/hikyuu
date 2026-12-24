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
 * @defgroup test_indicator_TA_PERCENTB test_indicator_TA_PERCENTB
 * @ingroup test_hikyuu_indicator_suite
 * @{
 */

/** @par Test points */
TEST_CASE("test_TA_PERCENTB") {
    PriceList a;
    for (int i = 0; i < 150; ++i) {
        a.push_back(10.0 + (i % 7) * 0.3 + (i % 5) * 0.11 + (i % 11) * 0.05);
    }
    Indicator data = PRICELIST(a);
    int total = 150;

    /** @arg Invalid parameters */
    CHECK_THROWS(TA_PERCENTB(data, 1, 2.0, 2.0, 0));
    CHECK_THROWS(TA_PERCENTB(data, 10001, 2.0, 2.0, 0));
    CHECK_THROWS(TA_PERCENTB(data, 20, -4.5e+37, 2.0, 0));
    CHECK_THROWS(TA_PERCENTB(data, 20, 4.5e+37, 2.0, 0));
    CHECK_THROWS(TA_PERCENTB(data, 20, 2.0, -4.5e+37, 0));
    CHECK_THROWS(TA_PERCENTB(data, 20, 2.0, 4.5e+37, 0));
    CHECK_THROWS(TA_PERCENTB(data, 20, 2.0, 2.0, -1));
    CHECK_THROWS(TA_PERCENTB(data, 20, 2.0, 2.0, 16));

    /** @arg The input is empty */
    Indicator empty_result = TA_PERCENTB(PRICELIST(PriceList()));
    CHECK_EQ(empty_result.name(), "TA_PERCENTB");
    CHECK_EQ(empty_result.discard(), 0);
    CHECK_EQ(empty_result.size(), 0);
    CHECK_EQ(empty_result.getResultNumber(), 1);

    /** @arg The default parameters */
    Indicator result = TA_PERCENTB(data);
    CHECK_EQ(result.name(), "TA_PERCENTB");
    CHECK_EQ(result.getResultNumber(), 1);
    int outBegIdx;
    int outNbElement;
    std::vector<double> direct(total);
    TA_PERCENTB((int)result.discard(), total - 1, data.data(), 20, 2.0, 2.0, (TA_MAType)0,
                &outBegIdx, &outNbElement, direct.data());
    CHECK_EQ(result.discard(), (size_t)outBegIdx);
    for (size_t i = outBegIdx; i < (size_t)total; ++i) {
        if (std::isnan(direct[i - outBegIdx])) {
            CHECK_UNARY(std::isnan(result[i]));
        } else {
            CHECK_EQ(result[i], doctest::Approx(direct[i - outBegIdx]).epsilon(1e-12));
        }
    }

    /** @arg The input length is less than the discard count of the default parameters */
    PriceList short_list;
    short_list.push_back(10.0);
    Indicator short_result = TA_PERCENTB(PRICELIST(short_list));
    CHECK_EQ(short_result.name(), "TA_PERCENTB");
    CHECK_EQ(short_result.size(), 1);
    CHECK_EQ(short_result.discard(), result.discard() > 0 ? 1 : 0);
    CHECK_EQ(short_result.getResultNumber(), 1);
}

//-----------------------------------------------------------------------------
// test export
//-----------------------------------------------------------------------------
#if HKU_SUPPORT_SERIALIZATION

/** @par Test points */
TEST_CASE("test_TA_PERCENTB_export") {
    StockManager& sm = StockManager::instance();
    string filename(sm.tmpdir());
    filename += "/TA_PERCENTB.xml";

    Stock stock = sm.getStock("sh000001");
    KData kdata = stock.getKData(KQuery(-20));
    Indicator x1 = TA_PERCENTB(CLOSE(kdata), 20, 2.0, 2.0, 0);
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

    CHECK_EQ(x2.name(), "TA_PERCENTB");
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
