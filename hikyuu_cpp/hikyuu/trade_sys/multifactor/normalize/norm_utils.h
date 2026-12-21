/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-22
 *      Author: fasiondog
 */

#pragma once

#include <utility>
#include <vector>
#include "hikyuu/DataType.h"

namespace hku {

// Consistency factor making the MAD a scale estimate for a normal distribution
constexpr double MAD_TO_SIGMA = 1.4826;

// Median and MAD of the valid values; both NaN when no value is valid
std::pair<price_t, price_t> median_mad(const PriceList& src);

// Cross-sectional z-score; NaN preserved and zero dispersion maps to the neutral 0
PriceList zscore_standardize(const PriceList& src);

// In-place variant of zscore_standardize avoiding the extra output buffer
void zscore_standardize_inplace(PriceList& data);

}  // namespace hku
