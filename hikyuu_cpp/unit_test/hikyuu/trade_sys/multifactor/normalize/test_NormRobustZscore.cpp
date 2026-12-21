/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-22
 *      Author: fasiondog
 */

#include "doctest/doctest.h"
#include <cmath>
#include <limits>
#include <hikyuu/DataType.h>
#include <hikyuu/trade_sys/multifactor/buildin_norm.h>

using namespace hku;

/**
 * @defgroup test_NormRobustZscore test_NormRobustZscore
 * @ingroup test_hikyuu_trade_sys_suite
 * @{
 */

/** @par Test points */
TEST_CASE("test_NormRobustZscore") {
    NormPtr norm = NORM_RobustZscore();
    CHECK_EQ(norm->name(), "NORM_RobustZscore");

    /** @arg the values are standardized by median and 1.4826 * MAD */
    PriceList ret = norm->normalize(PriceList{1.0, 2.0, 3.0, 4.0, 5.0});
    REQUIRE_EQ(ret.size(), 5);
    CHECK(ret[0] == doctest::Approx((1.0 - 3.0) / 1.4826));
    CHECK(ret[1] == doctest::Approx((2.0 - 3.0) / 1.4826));
    CHECK(ret[2] == doctest::Approx(0.0));
    CHECK(ret[3] == doctest::Approx((4.0 - 3.0) / 1.4826));
    CHECK(ret[4] == doctest::Approx((5.0 - 3.0) / 1.4826));

    /** @arg nan positions stay nan while the valid values are standardized */
    ret = norm->normalize(PriceList{1.0, 2.0, 3.0, 4.0, 100.0, Null<price_t>()});
    REQUIRE_EQ(ret.size(), 6);
    CHECK_UNARY(std::isnan(ret[5]));
    CHECK(ret[0] == doctest::Approx((1.0 - 3.0) / 1.4826));
    CHECK(ret[4] == doctest::Approx((100.0 - 3.0) / 1.4826));

    /** @arg +/-inf is treated as missing and stays nan */
    ret = norm->normalize(PriceList{1.0, 2.0, 3.0, 4.0, std::numeric_limits<double>::infinity()});
    REQUIRE_EQ(ret.size(), 5);
    // the finite values {1,2,3,4} give median 2.5 and MAD 1.0
    CHECK(ret[0] == doctest::Approx((1.0 - 2.5) / 1.4826));
    CHECK(ret[2] == doctest::Approx((3.0 - 2.5) / 1.4826));
    CHECK_UNARY(std::isnan(ret[4]));

    /** @arg -inf is treated as missing as well */
    ret = norm->normalize(PriceList{1.0, 2.0, 3.0, 4.0, -std::numeric_limits<double>::infinity()});
    REQUIRE_EQ(ret.size(), 5);
    CHECK(ret[0] == doctest::Approx((1.0 - 2.5) / 1.4826));
    CHECK_UNARY(std::isnan(ret[4]));

    /** @arg an all-inf input has no valid value and returns all nan */
    ret = norm->normalize(
      PriceList{std::numeric_limits<double>::infinity(), -std::numeric_limits<double>::infinity()});
    REQUIRE_EQ(ret.size(), 2);
    CHECK_UNARY(std::isnan(ret[0]));
    CHECK_UNARY(std::isnan(ret[1]));

    /** @arg a single inf element is missing and returns nan */
    ret = norm->normalize(PriceList{std::numeric_limits<double>::infinity()});
    REQUIRE_EQ(ret.size(), 1);
    CHECK_UNARY(std::isnan(ret[0]));

    /** @arg an all-nan input returns all nan */
    ret = norm->normalize(PriceList{Null<price_t>(), Null<price_t>()});
    REQUIRE_EQ(ret.size(), 2);
    CHECK_UNARY(std::isnan(ret[0]));
    CHECK_UNARY(std::isnan(ret[1]));

    /** @arg the empty input returns empty */
    ret = norm->normalize(PriceList());
    CHECK_UNARY(ret.empty());
}

/** @par Test points */
TEST_CASE("test_NormRobustZscore_zero_mad") {
    NormPtr norm = NORM_RobustZscore();

    /** @arg a zero MAD maps the valid positions to the neutral 0 instead of inf / nan */
    PriceList ret = norm->normalize(PriceList{4.0, 4.0, 4.0});
    REQUIRE_EQ(ret.size(), 3);
    for (size_t i = 0; i < ret.size(); i++) {
        CHECK(ret[i] == doctest::Approx(0.0));
    }

    /** @arg a zero MAD with differing values still maps the valid positions to 0 */
    ret = norm->normalize(PriceList{0.0, 0.0, 0.0, 0.0, 10.0});
    REQUIRE_EQ(ret.size(), 5);
    for (size_t i = 0; i < ret.size(); i++) {
        CHECK(ret[i] == doctest::Approx(0.0));
    }

    /** @arg nan positions stay nan while the equal valid positions become 0 */
    ret = norm->normalize(PriceList{5.0, Null<price_t>(), 5.0});
    REQUIRE_EQ(ret.size(), 3);
    CHECK(ret[0] == doctest::Approx(0.0));
    CHECK_UNARY(std::isnan(ret[1]));
    CHECK(ret[2] == doctest::Approx(0.0));

    /** @arg a single valid value must not leak its raw magnitude: 0 */
    ret = norm->normalize(PriceList{7.0});
    REQUIRE_EQ(ret.size(), 1);
    CHECK(ret[0] == doctest::Approx(0.0));
}

/** @par Test points */
TEST_CASE("test_NormRobustZscore_clone") {
    NormPtr norm = NORM_RobustZscore();
    NormPtr cloned = norm->clone();
    REQUIRE_UNARY(cloned);
    CHECK_EQ(cloned->name(), "NORM_RobustZscore");

    PriceList ret = cloned->normalize(PriceList{1.0, 2.0, 3.0, 4.0, 5.0});
    REQUIRE_EQ(ret.size(), 5);
    CHECK(ret[4] == doctest::Approx(2.0 / 1.4826));
}

/** @} */
