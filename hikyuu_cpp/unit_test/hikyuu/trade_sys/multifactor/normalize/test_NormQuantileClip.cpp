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
 * @defgroup test_NormQuantileClip test_NormQuantileClip
 * @ingroup test_hikyuu_trade_sys_suite
 * @{
 */

/** @par Test points */
TEST_CASE("test_NormQuantileClip") {
    NormPtr norm = NORM_Quantile_Clip();
    CHECK_EQ(norm->name(), "NORM_Quantile_Clip");
    CHECK(norm->getParam<double>("quantile_min") == doctest::Approx(0.01));
    CHECK(norm->getParam<double>("quantile_max") == doctest::Approx(0.99));
    CHECK_UNARY(!norm->getParam<bool>("standardize"));

    /** @arg the out-of-range tail is clipped while the inner values keep their raw magnitudes */
    norm = NORM_Quantile_Clip(0.1, 0.9, false);
    PriceList ret = norm->normalize(PriceList{1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0});
    REQUIRE_EQ(ret.size(), 10);
    CHECK(ret[0] == doctest::Approx(1.0));
    CHECK(ret[8] == doctest::Approx(9.0));
    CHECK(ret[9] == doctest::Approx(9.5));

    /** @arg both tails are clipped to their boundaries */
    norm = NORM_Quantile_Clip(0.2, 0.6, false);
    ret = norm->normalize(PriceList{1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0});
    REQUIRE_EQ(ret.size(), 10);
    CHECK(ret[0] == doctest::Approx(2.5));
    CHECK(ret[1] == doctest::Approx(2.5));
    CHECK(ret[2] == doctest::Approx(3.0));
    CHECK(ret[5] == doctest::Approx(6.0));
    CHECK(ret[6] == doctest::Approx(6.5));
    CHECK(ret[9] == doctest::Approx(6.5));

    /** @arg the full range [0, 1] does not clip anything */
    norm = NORM_Quantile_Clip(0.0, 1.0, false);
    ret = norm->normalize(PriceList{1.0, 2.0, 3.0, 4.0, 100.0});
    REQUIRE_EQ(ret.size(), 5);
    CHECK(ret[4] == doctest::Approx(100.0));

    /** @arg nan positions stay nan and the valid values are clipped */
    norm = NORM_Quantile_Clip(0.01, 0.99, false);
    ret = norm->normalize(PriceList{1.0, Null<price_t>(), 3.0, 4.0, 100.0});
    REQUIRE_EQ(ret.size(), 5);
    CHECK_UNARY(std::isnan(ret[1]));
    CHECK(ret[0] == doctest::Approx(1.0));
    CHECK(ret[2] == doctest::Approx(3.0));
    CHECK(ret[3] == doctest::Approx(4.0));
    CHECK(ret[4] == doctest::Approx(4.0 + 0.96 * 96.0));

    /** @arg the all-nan input returns all nan */
    ret = norm->normalize(PriceList{Null<price_t>(), Null<price_t>()});
    REQUIRE_EQ(ret.size(), 2);
    CHECK_UNARY(std::isnan(ret[0]));
    CHECK_UNARY(std::isnan(ret[1]));

    /** @arg the empty input returns empty */
    ret = norm->normalize(PriceList());
    CHECK_UNARY(ret.empty());

    /** @arg invalid quantile boundaries are rejected */
    CHECK_THROWS_AS(NORM_Quantile_Clip(-0.1, 1.0), std::exception);
    CHECK_THROWS_AS(NORM_Quantile_Clip(0.0, 1.1), std::exception);
    CHECK_THROWS_AS(NORM_Quantile_Clip(0.5, 0.5), std::exception);
    CHECK_THROWS_AS(NORM_Quantile_Clip(std::numeric_limits<double>::quiet_NaN(), 0.99),
                    std::exception);
    CHECK_THROWS_AS(NORM_Quantile_Clip(0.01, std::numeric_limits<double>::quiet_NaN()),
                    std::exception);
}

/** @par Test points */
TEST_CASE("test_NormQuantileClip_standardize") {
    /** @arg standardize=true applies a cross-sectional z-score to the clipped values */
    NormPtr norm = NORM_Quantile_Clip(0.1, 0.9, true);
    CHECK_UNARY(norm->getParam<bool>("standardize"));
    PriceList ret = norm->normalize(PriceList{1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0});
    REQUIRE_EQ(ret.size(), 10);
    price_t sum = 0.0;
    price_t sq = 0.0;
    for (size_t i = 0; i < ret.size(); i++) {
        sum += ret[i];
        sq += ret[i] * ret[i];
    }
    CHECK(sum == doctest::Approx(0.0));
    CHECK(sq / (ret.size() - 1) == doctest::Approx(1.0));

    /** @arg nan positions stay nan when standardizing */
    norm = NORM_Quantile_Clip(0.01, 0.99, true);
    ret = norm->normalize(PriceList{1.0, Null<price_t>(), 3.0});
    REQUIRE_EQ(ret.size(), 3);
    CHECK_UNARY(std::isnan(ret[1]));
    CHECK(ret[0] == doctest::Approx(-1.0 / std::sqrt(2.0)));
    CHECK(ret[2] == doctest::Approx(1.0 / std::sqrt(2.0)));

    /** @arg a single valid value standardizes to the neutral 0 */
    ret = norm->normalize(PriceList{7.0});
    REQUIRE_EQ(ret.size(), 1);
    CHECK(ret[0] == doctest::Approx(0.0));

    /** @arg zero dispersion maps the valid positions to the neutral 0 */
    ret = norm->normalize(PriceList{5.0, 5.0, 5.0});
    REQUIRE_EQ(ret.size(), 3);
    for (size_t i = 0; i < ret.size(); i++) {
        CHECK(ret[i] == doctest::Approx(0.0));
    }

    /** @arg the full range [0, 1] with standardize only applies the z-score */
    norm = NORM_Quantile_Clip(0.0, 1.0, true);
    ret = norm->normalize(PriceList{1.0, 2.0, 3.0, 4.0, 5.0});
    REQUIRE_EQ(ret.size(), 5);
    CHECK(ret[0] == doctest::Approx(-2.0 / std::sqrt(2.5)));
}

/** @par Test points */
TEST_CASE("test_NormQuantileClip_inf") {
    /** @arg +/-inf is treated as missing and does not disable the upper clipping */
    NormPtr norm = NORM_Quantile_Clip(0.01, 0.99, false);
    PriceList ret = norm->normalize(
      PriceList{1.0, 2.0, 3.0, 4.0, std::numeric_limits<double>::infinity(), 100.0});
    REQUIRE_EQ(ret.size(), 6);
    CHECK_UNARY(std::isnan(ret[4]));
    CHECK(ret[0] == doctest::Approx(1.0));
    CHECK(ret[3] == doctest::Approx(4.0));
    CHECK(ret[5] == doctest::Approx(95.2));

    /** @arg -inf is treated as missing as well */
    ret = norm->normalize(
      PriceList{1.0, 2.0, 3.0, 4.0, -std::numeric_limits<double>::infinity(), 100.0});
    REQUIRE_EQ(ret.size(), 6);
    CHECK_UNARY(std::isnan(ret[4]));
    CHECK(ret[0] == doctest::Approx(1.0));
    CHECK(ret[5] == doctest::Approx(95.2));

    /** @arg the full range [0, 1] keeps the values but still turns +/-inf into nan */
    norm = NORM_Quantile_Clip(0.0, 1.0, false);
    ret = norm->normalize(
      PriceList{1.0, 2.0, 3.0, 4.0, std::numeric_limits<double>::infinity(), 100.0});
    REQUIRE_EQ(ret.size(), 6);
    CHECK(ret[0] == doctest::Approx(1.0));
    CHECK(ret[5] == doctest::Approx(100.0));
    CHECK_UNARY(std::isnan(ret[4]));

    /** @arg an all-inf input has no valid value and returns all nan */
    norm = NORM_Quantile_Clip(0.01, 0.99, false);
    ret = norm->normalize(
      PriceList{std::numeric_limits<double>::infinity(), -std::numeric_limits<double>::infinity()});
    REQUIRE_EQ(ret.size(), 2);
    CHECK_UNARY(std::isnan(ret[0]));
    CHECK_UNARY(std::isnan(ret[1]));

    /** @arg a single inf element is missing and returns nan */
    ret = norm->normalize(PriceList{std::numeric_limits<double>::infinity()});
    REQUIRE_EQ(ret.size(), 1);
    CHECK_UNARY(std::isnan(ret[0]));

    /** @arg +/-inf stays nan while the other values are standardized */
    norm = NORM_Quantile_Clip(0.0, 1.0, true);
    ret = norm->normalize(PriceList{1.0, 2.0, 3.0, 4.0, std::numeric_limits<double>::infinity()});
    REQUIRE_EQ(ret.size(), 5);
    CHECK_UNARY(std::isnan(ret[4]));
    CHECK(ret[0] == doctest::Approx((1.0 - 2.5) / std::sqrt(5.0 / 3.0)));
}

/** @par Test points */
TEST_CASE("test_NormQuantileClip_clone_and_zscore_consistency") {
    /** @arg clone preserves the custom parameters */
    NormPtr norm = NORM_Quantile_Clip(0.05, 0.95, true);
    NormPtr cloned = norm->clone();
    REQUIRE_UNARY(cloned);
    CHECK_EQ(cloned->name(), "NORM_Quantile_Clip");
    CHECK(cloned->getParam<double>("quantile_min") == doctest::Approx(0.05));
    CHECK(cloned->getParam<double>("quantile_max") == doctest::Approx(0.95));
    CHECK_UNARY(cloned->getParam<bool>("standardize"));

    /** @arg the cloned instance normalizes the same as the original */
    PriceList same_src = {1.0, 2.0, 3.0, 4.0, 100.0};
    PriceList origin_ret = norm->normalize(same_src);
    PriceList clone_ret = cloned->normalize(same_src);
    REQUIRE_EQ(clone_ret.size(), origin_ret.size());
    for (size_t i = 0; i < clone_ret.size(); i++) {
        CHECK(clone_ret[i] == doctest::Approx(origin_ret[i]));
    }

    /** @arg a valid boundary update takes effect on the next normalize */
    norm = NORM_Quantile_Clip(0.01, 0.99, false);
    norm->setParam<double>("quantile_min", 0.2);
    norm->setParam<double>("quantile_max", 0.6);
    CHECK(norm->getParam<double>("quantile_min") == doctest::Approx(0.2));
    PriceList ret = norm->normalize(PriceList{1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0});
    REQUIRE_EQ(ret.size(), 10);
    CHECK(ret[0] == doctest::Approx(2.5));
    CHECK(ret[9] == doctest::Approx(6.5));

    /** @arg setParam rejects an invalid boundary */
    norm = NORM_Quantile_Clip(0.01, 0.99, false);
    CHECK_THROWS_AS(norm->setParam<double>("quantile_min", 0.99), std::exception);
    CHECK_THROWS_AS(
      norm->setParam<double>("quantile_max", std::numeric_limits<double>::quiet_NaN()),
      std::exception);

    /** @arg standardize=true matches applying NORM_Zscore to the clipped series */
    PriceList src = {1.0, 2.0, Null<price_t>(), 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0};
    PriceList clipped = NORM_Quantile_Clip(0.1, 0.9, false)->normalize(src);
    PriceList expected = NORM_Zscore()->normalize(clipped);
    PriceList actual = NORM_Quantile_Clip(0.1, 0.9, true)->normalize(src);
    REQUIRE_EQ(actual.size(), expected.size());
    for (size_t i = 0; i < actual.size(); i++) {
        if (std::isnan(expected[i])) {
            CHECK_UNARY(std::isnan(actual[i]));
        } else {
            CHECK(actual[i] == doctest::Approx(expected[i]));
        }
    }
}

/** @} */
