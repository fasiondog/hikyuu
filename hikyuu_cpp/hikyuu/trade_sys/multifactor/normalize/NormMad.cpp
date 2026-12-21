/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-22
 *      Author: fasiondog
 */

#include <cmath>
#include "NormMad.h"
#include "norm_utils.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::NormMad)
#endif

namespace hku {

NormMad::NormMad() : NormalizeBase("NORM_Mad") {
    setParam<double>("n_mad", 3.0);
    setParam<bool>("standardize", false);
}

NormMad::NormMad(double nMad, bool standardize) : NormalizeBase("NORM_Mad") {
    setParam<double>("n_mad", nMad);
    setParam<bool>("standardize", standardize);
}

NormMad::~NormMad() {}

void NormMad::_checkParam(const string& name) const {
    if ("n_mad" == name) {
        double n_mad = getParam<double>("n_mad");
        HKU_ASSERT(std::isfinite(n_mad) && n_mad > 0.0);
    }
}

PriceList NormMad::normalize(const PriceList& data) {
    HKU_IF_RETURN(data.empty(), PriceList());

    auto [median, mad] = median_mad(data);
    HKU_IF_RETURN(std::isnan(median), PriceList(data.size(), Null<price_t>()));

    // A zero MAD means most values share the median: skip clipping instead of collapsing them
    bool do_clip = mad > 0.0 && std::isfinite(mad);
    price_t scale = getParam<double>("n_mad") * MAD_TO_SIGMA * mad;
    price_t lower = median - scale;
    price_t upper = median + scale;

    PriceList clipped(data.size(), Null<price_t>());
    for (size_t i = 0; i < data.size(); i++) {
        if (!std::isfinite(data[i])) {
            continue;
        }
        if (do_clip && data[i] < lower) {
            clipped[i] = lower;
        } else if (do_clip && data[i] > upper) {
            clipped[i] = upper;
        } else {
            clipped[i] = data[i];
        }
    }

    if (!getParam<bool>("standardize")) {
        return clipped;
    }
    zscore_standardize_inplace(clipped);
    return clipped;
}

NormPtr HKU_API NORM_Mad(double nMad, bool standardize) {
    return std::make_shared<NormMad>(nMad, standardize);
}

}  // namespace hku
