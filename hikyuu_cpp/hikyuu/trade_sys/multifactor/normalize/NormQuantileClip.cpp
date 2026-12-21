/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-22
 *      Author: fasiondog
 */

#include <cmath>
#include "NormQuantileClip.h"
#include "norm_utils.h"
#include "quantile_trunc.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::NormQuantileClip)
#endif

namespace hku {

NormQuantileClip::NormQuantileClip() : NormalizeBase("NORM_Quantile_Clip") {
    setParam<double>("quantile_min", 0.01);
    setParam<double>("quantile_max", 0.99);
    setParam<bool>("standardize", false);
}

NormQuantileClip::NormQuantileClip(double quantileMin, double quantileMax, bool standardize)
: NormalizeBase("NORM_Quantile_Clip") {
    setParam<double>("quantile_min", quantileMin);
    setParam<double>("quantile_max", quantileMax);
    setParam<bool>("standardize", standardize);
}

NormQuantileClip::~NormQuantileClip() {}

void NormQuantileClip::_checkParam(const string& name) const {
    if ("quantile_min" == name) {
        double quantile_min = getParam<double>("quantile_min");
        HKU_ASSERT(quantile_min >= 0.0 && quantile_min <= 1.0);
        if (haveParam("quantile_max")) {
            HKU_ASSERT(quantile_min < getParam<double>("quantile_max"));
        }
    } else if ("quantile_max" == name) {
        double quantile_max = getParam<double>("quantile_max");
        HKU_ASSERT(quantile_max >= 0.0 && quantile_max <= 1.0);
        if (haveParam("quantile_min")) {
            HKU_ASSERT(getParam<double>("quantile_min") < quantile_max);
        }
    }
}

PriceList NormQuantileClip::normalize(const PriceList& data) {
    HKU_IF_RETURN(data.empty(), PriceList());

    // Treat non-finite values as missing so they cannot pollute the quantile bounds
    bool clean = true;
    for (size_t i = 0; i < data.size(); i++) {
        if (!std::isfinite(data[i])) {
            clean = false;
            break;
        }
    }

    PriceList sanitized;
    const PriceList* src = &data;
    if (!clean) {
        sanitized.assign(data.size(), Null<price_t>());
        for (size_t i = 0; i < data.size(); i++) {
            if (std::isfinite(data[i])) {
                sanitized[i] = data[i];
            }
        }
        src = &sanitized;
    }

    PriceList clipped =
      quantile_trunc(*src, getParam<double>("quantile_min"), getParam<double>("quantile_max"));
    if (!getParam<bool>("standardize")) {
        return clipped;
    }
    zscore_standardize_inplace(clipped);
    return clipped;
}

NormPtr HKU_API NORM_Quantile_Clip(double quantileMin, double quantileMax, bool standardize) {
    return std::make_shared<NormQuantileClip>(quantileMin, quantileMax, standardize);
}

}  // namespace hku
