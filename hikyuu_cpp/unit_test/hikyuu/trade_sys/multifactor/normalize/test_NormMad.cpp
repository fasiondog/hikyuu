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
 * @defgroup test_NormMad test_NormMad
 * @ingroup test_hikyuu_trade_sys_suite
 * @{
 */

/** @par Test points */
TEST_CASE("test_NormMad") {
    NormPtr norm = NORM_Mad();
    CHECK_EQ(norm->name(), "NORM_Mad");
    CHECK(norm->getParam<double>("n_mad") == doctest::Approx(3.0));
    CHECK_UNARY(!norm->getParam<bool>("standardize"));

    /** @arg the upper outlier is clipped to median + n_mad * 1.4826 * MAD */
    PriceList ret = norm->normalize(PriceList{1.0, 2.0, 3.0, 4.0, 100.0});
    REQUIRE_EQ(ret.size(), 5);
    price_t upper = 3.0 + 3.0 * 1.4826 * 1.0;
    CHECK(ret[0] == doctest::Approx(1.0));
    CHECK(ret[1] == doctest::Approx(2.0));
    CHECK(ret[2] == doctest::Approx(3.0));
    CHECK(ret[3] == doctest::Approx(4.0));
    CHECK(ret[4] == doctest::Approx(upper));

    /** @arg the lower outlier is clipped to median - n_mad * 1.4826 * MAD */
    ret = norm->normalize(PriceList{-100.0, 1.0, 2.0, 3.0, 4.0});
    REQUIRE_EQ(ret.size(), 5);
    price_t lower = 2.0 - 3.0 * 1.4826 * 1.0;
    CHECK(ret[0] == doctest::Approx(lower));
    CHECK(ret[4] == doctest::Approx(4.0));

    /** @arg a custom n_mad narrows the clipping bounds */
    norm = NORM_Mad(1.0);
    ret = norm->normalize(PriceList{1.0, 2.0, 3.0, 4.0, 5.0});
    REQUIRE_EQ(ret.size(), 5);
    CHECK(ret[0] == doctest::Approx(3.0 - 1.0 * 1.4826 * 1.0));
    CHECK(ret[1] == doctest::Approx(2.0));
    CHECK(ret[2] == doctest::Approx(3.0));
    CHECK(ret[3] == doctest::Approx(4.0));
    CHECK(ret[4] == doctest::Approx(3.0 + 1.0 * 1.4826 * 1.0));

    /** @arg an even-sized cross-section uses the averaged median and averaged MAD */
    norm = NORM_Mad();
    ret = norm->normalize(PriceList{1.0, 2.0, 3.0, 4.0, 100.0, 200.0});
    REQUIRE_EQ(ret.size(), 6);
    price_t even_upper = 3.5 + 3.0 * 1.4826 * 2.0;
    CHECK(ret[4] == doctest::Approx(even_upper));
    CHECK(ret[5] == doctest::Approx(even_upper));

    /** @arg nan positions stay nan while the valid values are clipped */
    ret = norm->normalize(PriceList{1.0, Null<price_t>(), 3.0, 4.0, 100.0});
    REQUIRE_EQ(ret.size(), 5);
    CHECK_UNARY(std::isnan(ret[1]));
    CHECK(ret[0] == doctest::Approx(1.0));
    CHECK(ret[2] == doctest::Approx(3.0));
    CHECK(ret[3] == doctest::Approx(4.0));
    CHECK(ret[4] == doctest::Approx(3.5 + 3.0 * 1.4826 * 1.5));

    /** @arg +/-inf is treated as missing and stays nan */
    ret = norm->normalize(
      PriceList{1.0, 2.0, 3.0, 4.0, std::numeric_limits<double>::infinity(), 100.0});
    REQUIRE_EQ(ret.size(), 6);
    price_t inf_upper = 3.0 + 3.0 * 1.4826 * 1.0;
    CHECK(ret[0] == doctest::Approx(1.0));
    CHECK(ret[3] == doctest::Approx(4.0));
    CHECK_UNARY(std::isnan(ret[4]));
    CHECK(ret[5] == doctest::Approx(inf_upper));

    /** @arg -inf is treated as missing as well */
    ret = norm->normalize(
      PriceList{1.0, 2.0, 3.0, 4.0, -std::numeric_limits<double>::infinity(), 100.0});
    REQUIRE_EQ(ret.size(), 6);
    CHECK(ret[0] == doctest::Approx(1.0));
    CHECK_UNARY(std::isnan(ret[4]));
    CHECK(ret[5] == doctest::Approx(inf_upper));

    /** @arg an all-inf cross-section has no valid value and returns all nan */
    ret = norm->normalize(
      PriceList{std::numeric_limits<double>::infinity(), -std::numeric_limits<double>::infinity()});
    REQUIRE_EQ(ret.size(), 2);
    CHECK_UNARY(std::isnan(ret[0]));
    CHECK_UNARY(std::isnan(ret[1]));

    /** @arg a single inf element is missing and returns nan */
    ret = norm->normalize(PriceList{std::numeric_limits<double>::infinity()});
    REQUIRE_EQ(ret.size(), 1);
    CHECK_UNARY(std::isnan(ret[0]));

    /** @arg the all-nan input returns all nan */
    ret = norm->normalize(PriceList{Null<price_t>(), Null<price_t>()});
    REQUIRE_EQ(ret.size(), 2);
    CHECK_UNARY(std::isnan(ret[0]));
    CHECK_UNARY(std::isnan(ret[1]));

    /** @arg the empty input returns empty */
    ret = norm->normalize(PriceList());
    CHECK_UNARY(ret.empty());
}

/** @par Test points */
TEST_CASE("test_NormMad_standardize") {
    /** @arg standardize=true applies a cross-sectional z-score after clipping */
    NormPtr norm = NORM_Mad(3.0, true);
    CHECK_UNARY(norm->getParam<bool>("standardize"));
    PriceList ret = norm->normalize(PriceList{1.0, 2.0, 3.0, 4.0, 5.0});
    REQUIRE_EQ(ret.size(), 5);
    price_t sum = 0.0;
    price_t sq = 0.0;
    for (size_t i = 0; i < ret.size(); i++) {
        sum += ret[i];
        sq += ret[i] * ret[i];
    }
    CHECK(sum == doctest::Approx(0.0));
    CHECK(sq / (ret.size() - 1) == doctest::Approx(1.0));
    CHECK(ret[0] == doctest::Approx(-2.0 / std::sqrt(2.5)));

    /** @arg the outlier is clipped before the z-score so it cannot dominate the sigma */
    ret = norm->normalize(PriceList{1.0, 2.0, 3.0, 4.0, 100.0});
    REQUIRE_EQ(ret.size(), 5);
    CHECK_UNARY(std::isfinite(ret[4]));
    CHECK(ret[4] > ret[3]);
    CHECK(ret[4] < 5.0);

    /** @arg nan positions stay nan when standardizing */
    ret = norm->normalize(PriceList{1.0, Null<price_t>(), 3.0});
    REQUIRE_EQ(ret.size(), 3);
    CHECK_UNARY(std::isnan(ret[1]));
    CHECK(ret[0] == doctest::Approx(-ret[2]));

    /** @arg zero dispersion maps the valid positions to the neutral 0 */
    ret = norm->normalize(PriceList{5.0, 5.0, 5.0});
    REQUIRE_EQ(ret.size(), 3);
    for (size_t i = 0; i < ret.size(); i++) {
        CHECK(ret[i] == doctest::Approx(0.0));
    }

    /** @arg +/-inf is treated as missing and stays nan when standardizing */
    ret = norm->normalize(PriceList{1.0, 2.0, 3.0, 4.0, std::numeric_limits<double>::infinity()});
    REQUIRE_EQ(ret.size(), 5);
    CHECK_UNARY(std::isnan(ret[4]));
    CHECK(ret[0] == doctest::Approx((1.0 - 2.5) / std::sqrt(5.0 / 3.0)));
}

/** @par Test points */
TEST_CASE("test_NormMad_zero_mad") {
    /** @arg a zero MAD (most values equal the median) skips clipping instead of collapsing */
    NormPtr norm = NORM_Mad();
    PriceList ret = norm->normalize(PriceList{0.0, 0.0, 0.0, 0.0, 10.0});
    REQUIRE_EQ(ret.size(), 5);
    for (size_t i = 0; i < 4; i++) {
        CHECK(ret[i] == doctest::Approx(0.0));
    }
    CHECK(ret[4] == doctest::Approx(10.0));

    /** @arg a single valid value is kept unclipped */
    ret = norm->normalize(PriceList{7.0});
    REQUIRE_EQ(ret.size(), 1);
    CHECK(ret[0] == doctest::Approx(7.0));

    /** @arg with standardize=true the unclipped value is still standardized */
    norm = NORM_Mad(3.0, true);
    ret = norm->normalize(PriceList{0.0, 0.0, 0.0, 0.0, 10.0});
    REQUIRE_EQ(ret.size(), 5);
    CHECK(ret[4] == doctest::Approx(8.0 / std::sqrt(20.0)));

    /** @arg a single valid value standardizes to the neutral 0 */
    ret = norm->normalize(PriceList{7.0});
    REQUIRE_EQ(ret.size(), 1);
    CHECK(ret[0] == doctest::Approx(0.0));

    /** @arg +/-inf stays missing even when the MAD is 0 and standardize is on */
    ret = norm->normalize(PriceList{0.0, 0.0, 0.0, 0.0, std::numeric_limits<double>::infinity()});
    REQUIRE_EQ(ret.size(), 5);
    for (size_t i = 0; i < 4; i++) {
        CHECK(ret[i] == doctest::Approx(0.0));
    }
    CHECK_UNARY(std::isnan(ret[4]));

    /** @arg an invalid or non-finite n_mad is rejected */
    CHECK_THROWS_AS(NORM_Mad(0.0), std::exception);
    CHECK_THROWS_AS(NORM_Mad(-1.0, false), std::exception);
    CHECK_THROWS_AS(NORM_Mad(std::numeric_limits<double>::infinity()), std::exception);
    CHECK_THROWS_AS(NORM_Mad(std::numeric_limits<double>::quiet_NaN()), std::exception);
    norm = NORM_Mad();
    CHECK_THROWS_AS(norm->setParam<double>("n_mad", 0.0), std::exception);
    CHECK_THROWS_AS(norm->setParam<double>("n_mad", std::numeric_limits<double>::infinity()),
                    std::exception);
    CHECK_THROWS_AS(norm->setParam<double>("n_mad", std::numeric_limits<double>::quiet_NaN()),
                    std::exception);
}

/** @par Test points */
TEST_CASE("test_NormMad_clone_and_zscore_consistency") {
    /** @arg clone preserves the custom parameters */
    NormPtr norm = NORM_Mad(1.5, true);
    NormPtr cloned = norm->clone();
    REQUIRE_UNARY(cloned);
    CHECK_EQ(cloned->name(), "NORM_Mad");
    CHECK(cloned->getParam<double>("n_mad") == doctest::Approx(1.5));
    CHECK_UNARY(cloned->getParam<bool>("standardize"));

    /** @arg the cloned instance normalizes the same as the original */
    PriceList same_src = {1.0, 2.0, 3.0, 4.0, 100.0};
    PriceList origin_ret = norm->normalize(same_src);
    PriceList clone_ret = cloned->normalize(same_src);
    REQUIRE_EQ(clone_ret.size(), origin_ret.size());
    for (size_t i = 0; i < clone_ret.size(); i++) {
        CHECK(clone_ret[i] == doctest::Approx(origin_ret[i]));
    }

    /** @arg a valid setParam update takes effect on the next normalize */
    norm = NORM_Mad();
    norm->setParam<double>("n_mad", 1.0);
    CHECK(norm->getParam<double>("n_mad") == doctest::Approx(1.0));
    PriceList ret = norm->normalize(PriceList{1.0, 2.0, 3.0, 4.0, 5.0});
    REQUIRE_EQ(ret.size(), 5);
    CHECK(ret[0] == doctest::Approx(3.0 - 1.0 * 1.4826));
    CHECK(ret[4] == doctest::Approx(3.0 + 1.0 * 1.4826));
    norm->setParam<bool>("standardize", true);
    ret = norm->normalize(PriceList{1.0, 2.0, 3.0, 4.0, 5.0});
    price_t sum = 0.0;
    for (size_t i = 0; i < ret.size(); i++) {
        sum += ret[i];
    }
    CHECK(sum == doctest::Approx(0.0));

    /** @arg standardize=true matches applying NORM_Zscore to the clipped series */
    PriceList src = {1.0, 2.0, 3.0, 4.0, Null<price_t>(), 100.0};
    PriceList clipped = NORM_Mad(3.0, false)->normalize(src);
    PriceList expected = NORM_Zscore()->normalize(clipped);
    PriceList actual = NORM_Mad(3.0, true)->normalize(src);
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
