/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-01-22
 *      Author: fasiondog
 */

#include "../test_config.h"
#include <cmath>
#include <fstream>
#include <hikyuu/StockManager.h>
#include <hikyuu/indicator/crt/HSL.h>
#include <hikyuu/indicator/crt/LIUTONGPAN.h>

/**
 * @defgroup test_indicator_HSL test_indicator_HSL
 * @ingroup test_hikyuu_indicator_suite
 * @{
 */

static void check_hsl_against_formula(const KData& k, double hsl_factor) {
    Indicator volume_hsl = HSL(k);
    Indicator amount_hsl = HSL(k, true);
    Indicator free_count = LIUTONGPAN(k);

    REQUIRE_EQ(free_count.size(), k.size());
    REQUIRE_EQ(volume_hsl.size(), k.size());
    REQUIRE_EQ(amount_hsl.size(), k.size());
    CHECK_EQ(volume_hsl.name(), "HSL");
    CHECK_EQ(amount_hsl.name(), "HSL");
    REQUIRE_FALSE(volume_hsl.getParam<bool>("use_amount"));
    REQUIRE(amount_hsl.getParam<bool>("use_amount"));

    /** @arg both modes share the discard boundary of the circulating share capital */
    CHECK_EQ(volume_hsl.discard(), free_count.discard());
    CHECK_EQ(amount_hsl.discard(), free_count.discard());
    for (size_t i = 0; i < free_count.discard(); ++i) {
        CHECK_UNARY(std::isnan(volume_hsl[i]));
        CHECK_UNARY(std::isnan(amount_hsl[i]));
    }

    /** @arg the volume mode equals transCount / freeCount * hsl_factor; the amount mode equals
     *       transAmount / (freeCount * closePrice) */
    for (size_t i = free_count.discard(); i < k.size(); ++i) {
        REQUIRE_UNARY(!std::isnan(free_count[i]));
        double expect_volume = k[i].transCount / free_count[i] * hsl_factor;
        double expect_amount = k[i].transAmount / (free_count[i] * k[i].closePrice);
        CHECK_EQ(volume_hsl[i], doctest::Approx(expect_volume).epsilon(0.00001));
        CHECK_EQ(amount_hsl[i], doctest::Approx(expect_amount).epsilon(0.00001));
    }
}

/** @par Test points */
TEST_CASE("test_HSL") {
    KData k = getKData("sz000001", KQueryByIndex(-50));
    REQUIRE(!k.empty());

    check_hsl_against_formula(k, 0.01);

    Indicator volume_hsl = HSL(k);
    Indicator amount_hsl = HSL(k, true);

    /** @arg explicit false selects the volume mode, equal to the default */
    Indicator volume_explicit = HSL(k, false);
    CHECK_FALSE(volume_explicit.getParam<bool>("use_amount"));
    CHECK_EQ(volume_explicit.discard(), volume_hsl.discard());
    for (size_t i = volume_explicit.discard(); i < volume_explicit.size(); ++i) {
        CHECK_EQ(volume_explicit[i], doctest::Approx(volume_hsl[i]).epsilon(0.00001));
    }

    /** @arg the context-free form binds the parameter and computes on the context */
    Indicator default_ind = HSL();
    CHECK_EQ(default_ind.name(), "HSL");
    CHECK_FALSE(default_ind.getParam<bool>("use_amount"));
    Indicator default_result = default_ind(k);
    CHECK_EQ(default_result.size(), volume_hsl.size());
    for (size_t i = default_result.discard(); i < default_result.size(); ++i) {
        CHECK_EQ(default_result[i], doctest::Approx(volume_hsl[i]).epsilon(0.00001));
    }

    Indicator amount_ind = HSL(true);
    CHECK_UNARY(amount_ind.getParam<bool>("use_amount"));
    Indicator amount_result = amount_ind(k);
    CHECK_EQ(amount_result.size(), amount_hsl.size());
    for (size_t i = amount_result.discard(); i < amount_result.size(); ++i) {
        CHECK_EQ(amount_result[i], doctest::Approx(amount_hsl[i]).epsilon(0.00001));
    }

    /** @arg the parameter can be switched on a prototype indicator */
    Indicator switched = HSL();
    switched.setParam<bool>("use_amount", true);
    CHECK_UNARY(switched.getParam<bool>("use_amount"));
    Indicator switched_result = switched(k);
    CHECK_EQ(switched_result.size(), amount_hsl.size());
    for (size_t i = switched_result.discard(); i < switched_result.size(); ++i) {
        CHECK_EQ(switched_result[i], doctest::Approx(amount_hsl[i]).epsilon(0.00001));
    }
}

/** @par Test points: intraday transCount is in shares, normalized by the same factor as daily */
TEST_CASE("test_HSL_intraday") {
    KData k = getKData("SH600004", KQueryByIndex(-100, Null<int64_t>(), KQuery::MIN5));
    REQUIRE(!k.empty());

    check_hsl_against_formula(k, 0.0001);
}

/** @par Test points: the amount mode uses raw closes on recovered KData */
TEST_CASE("test_HSL_recovered_context") {
    KData k = getKData("sz000001", KQueryByIndex(-50));
    REQUIRE(!k.empty());

    Indicator volume_raw = HSL(k);
    Indicator amount_raw = HSL(k, true);

    const KQuery::RecoverType recover_types[] = {KQuery::FORWARD, KQuery::BACKWARD,
                                                 KQuery::EQUAL_FORWARD, KQuery::EQUAL_BACKWARD};
    for (KQuery::RecoverType recover_type : recover_types) {
        KData recovered =
          getKData("sz000001", KQueryByIndex(-50, Null<int64_t>(), KQuery::DAY, recover_type));
        REQUIRE_EQ(recovered.size(), k.size());

        Indicator volume_rec = HSL(recovered);
        Indicator amount_rec = HSL(recovered, true);
        CHECK_EQ(volume_rec.discard(), volume_raw.discard());
        CHECK_EQ(amount_rec.discard(), amount_raw.discard());
        for (size_t i = volume_raw.discard(); i < k.size(); ++i) {
            CHECK_EQ(volume_rec[i], doctest::Approx(volume_raw[i]).epsilon(0.00001));
            CHECK_EQ(amount_rec[i], doctest::Approx(amount_raw[i]).epsilon(0.00001));
        }
    }
}

/** @par Test points: an index has no weight data, so both modes discard the whole buffer */
TEST_CASE("test_HSL_no_weight_data") {
    KData k = getKData("sh000001", KQueryByIndex(-100));
    REQUIRE(!k.empty());

    Indicator volume_hsl = HSL(k);
    Indicator amount_hsl = HSL(k, true);
    CHECK_EQ(volume_hsl.name(), "HSL");
    CHECK_EQ(amount_hsl.name(), "HSL");
    CHECK_EQ(volume_hsl.size(), k.size());
    CHECK_EQ(amount_hsl.size(), k.size());
    CHECK_EQ(volume_hsl.discard(), k.size());
    CHECK_EQ(amount_hsl.discard(), k.size());
    for (size_t i = 0; i < k.size(); ++i) {
        CHECK_UNARY(std::isnan(volume_hsl[i]));
        CHECK_UNARY(std::isnan(amount_hsl[i]));
    }
}

/** @par Test points: bars before the first valid weight record stay Null */
TEST_CASE("test_HSL_leading_bars_before_first_record") {
    // sz000001 quotes start in 1991-01-02, while its first free-float record is 1991-04-03
    KData k = getKData("sz000001",
                       KQueryByDate(Datetime(199101010000), Datetime(199112310000)));
    REQUIRE(k.size() > 10);

    check_hsl_against_formula(k, 0.01);

    Datetime first_record_date(199104030000);
    size_t first_valid = 0;
    while (first_valid < k.size() && k[first_valid].datetime < first_record_date) {
        ++first_valid;
    }
    REQUIRE(first_valid > 0);
    REQUIRE(first_valid < k.size());
    Indicator volume_hsl = HSL(k);
    Indicator amount_hsl = HSL(k, true);
    CHECK_EQ(volume_hsl.discard(), first_valid);
    CHECK_EQ(amount_hsl.discard(), first_valid);
    for (size_t i = 0; i < first_valid; ++i) {
        CHECK_UNARY(std::isnan(volume_hsl[i]));
        CHECK_UNARY(std::isnan(amount_hsl[i]));
    }
}

//-----------------------------------------------------------------------------
// benchmark
//-----------------------------------------------------------------------------
#if ENABLE_BENCHMARK_TEST
TEST_CASE("test_HSL_benchmark") {
    Stock stock = getStock("sz000001");
    KData kdata = stock.getKData(KQuery(0));

    int cycle = 1000;  // Test loop count

    {
        BENCHMARK_TIME_MSG(test_HSL_benchmark, cycle, fmt::format("data len: {}", kdata.size()));
        SPEND_TIME_CONTROL(false);
        for (int i = 0; i < cycle; i++) {
            Indicator ind = HSL();
            Indicator result = ind(kdata);
        }
    }
}
#endif

//-----------------------------------------------------------------------------
// test export
//-----------------------------------------------------------------------------
#if HKU_SUPPORT_SERIALIZATION

/** @par Test points */
TEST_CASE("test_HSL_export") {
    StockManager& sm = StockManager::instance();
    string filename(sm.tmpdir());
    filename += "/HSL.xml";

    Stock stock = sm.getStock("sz000001");
    KData kdata = stock.getKData(KQuery(-20));
    Indicator x1 = HSL(kdata, true);
    REQUIRE(x1.getParam<bool>("use_amount"));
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

    CHECK_EQ(x1.name(), x2.name());
    CHECK_EQ(x1.size(), x2.size());
    CHECK_EQ(x1.discard(), x2.discard());
    CHECK_EQ(x1.getResultNumber(), x2.getResultNumber());
    CHECK_UNARY(x2.getParam<bool>("use_amount"));
    for (size_t i = 0; i < x1.size(); ++i) {
        CHECK_EQ(x1[i], doctest::Approx(x2[i]).epsilon(0.00001));
    }
}
#endif /* #if HKU_SUPPORT_SERIALIZATION */

/** @} */
