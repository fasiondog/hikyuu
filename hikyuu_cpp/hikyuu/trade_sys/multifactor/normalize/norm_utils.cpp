/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-22
 *      Author: fasiondog
 */

#include <algorithm>
#include <cmath>
#include "norm_utils.h"

namespace hku {

namespace {

price_t median_inplace(std::vector<price_t>& values) {
    size_t n = values.size();
    size_t mid = n / 2;
    std::nth_element(values.begin(), values.begin() + mid, values.end());
    price_t high = values[mid];
    if (n % 2 == 1) {
        return high;
    }
    price_t low = *std::max_element(values.begin(), values.begin() + mid);
    return (low + high) / 2.0;
}

}  // namespace

std::pair<price_t, price_t> median_mad(const PriceList& src) {
    std::vector<price_t> valid;
    valid.reserve(src.size());
    for (const auto& value : src) {
        // NaN and +/-Inf are both missing; a NaN would break the strict weak ordering
        if (std::isfinite(value)) {
            valid.push_back(value);
        }
    }
    if (valid.empty()) {
        return {Null<price_t>(), Null<price_t>()};
    }

    price_t median = median_inplace(valid);
    for (auto& value : valid) {
        value = std::abs(value - median);
    }
    return {median, median_inplace(valid)};
}

void zscore_standardize_inplace(PriceList& data) {
    price_t sum = 0.0;
    size_t count = 0;
    // Non-finite entries (NaN and +/-Inf) are treated as missing
    for (size_t i = 0; i < data.size(); i++) {
        if (std::isfinite(data[i])) {
            sum += data[i];
            count++;
        } else {
            data[i] = Null<price_t>();
        }
    }
    if (count == 0) {
        return;
    }
    if (count == 1) {
        // Fewer than two valid points has no dispersion: use the neutral 0
        for (size_t i = 0; i < data.size(); i++) {
            if (std::isfinite(data[i])) {
                data[i] = 0.0;
            }
        }
        return;
    }

    price_t mean = sum / count;
    price_t sq = 0.0;
    for (size_t i = 0; i < data.size(); i++) {
        if (std::isfinite(data[i])) {
            price_t diff = data[i] - mean;
            sq += diff * diff;
        }
    }
    price_t sigma = std::sqrt(sq / (count - 1));
    bool zero_sigma = !(sigma > 0.0) || !std::isfinite(sigma);
    for (size_t i = 0; i < data.size(); i++) {
        if (std::isfinite(data[i])) {
            data[i] = zero_sigma ? 0.0 : (data[i] - mean) / sigma;
        }
    }
}

PriceList zscore_standardize(const PriceList& src) {
    PriceList ret = src;
    zscore_standardize_inplace(ret);
    return ret;
}

}  // namespace hku
