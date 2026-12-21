/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-10-03
 *      Author: fasiondog
 */

#include <cmath>
#include "NormZScore.h"
#include "norm_utils.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::NormZScore)
#endif

namespace hku {

NormZScore::NormZScore() : NormalizeBase("NORM_Zscore") {
    setParam<double>("nsigma", 3);         // The multiple used to judge the outliers
    setParam<bool>("out_extreme", false);  // Remove the outliers
    setParam<bool>("recursive", false);    // Remove the outliers recursively
}

NormZScore::NormZScore(bool outExtreme, double nsigma, bool recursive)
: NormalizeBase("NORM_Zscore") {
    setParam<double>("nsigma", nsigma);
    setParam<bool>("out_extreme", outExtreme);
    setParam<bool>("recursive", recursive);
}

NormZScore::~NormZScore() {}

void NormZScore::_checkParam(const string& name) const {
    HKU_CHECK(name != "out-extreme",
              "Deprecated parameter name 'out-extreme'! use 'out_extreme' instead");
    if ("nsigma" == name) {
        HKU_ASSERT(getParam<double>("nsigma") > 0.);
    }
}

namespace {

// Clip the z-score result into [-nsigma, nsigma]; clipped is set when at least one value is cut
PriceList clipExtremes(PriceList z, bool outExtreme, double nsigma, bool* clipped) {
    if (clipped) {
        *clipped = false;
    }
    if (!outExtreme) {
        return z;
    }

    price_t ulimit = nsigma;
    price_t llimit = -nsigma;
    for (size_t i = 0; i < z.size(); i++) {
        if (!std::isnan(z[i])) {
            if (z[i] > ulimit) {
                z[i] = ulimit;
                if (clipped) {
                    *clipped = true;
                }
            } else if (z[i] < llimit) {
                z[i] = llimit;
                if (clipped) {
                    *clipped = true;
                }
            }
        }
    }
    return z;
}

// A full z-score pass followed by the optional extreme clipping, both computed from data.
PriceList normalizeOnce(const PriceList& data, bool outExtreme, double nsigma, bool* clipped) {
    return clipExtremes(zscore_standardize(data), outExtreme, nsigma, clipped);
}

constexpr size_t MAX_RECURSION_DEPTH = 10;

}  // namespace

PriceList NormZScore::normalize(const PriceList& data) {
    size_t total = data.size();
    if (total <= 1) {
        PriceList ret(total, Null<price_t>());
        for (size_t i = 0; i < total; i++) {
            if (std::isfinite(data[i])) {
                ret[i] = 0.0;
            }
        }
        return ret;
    }

    bool outExtreme = getParam<bool>("out_extreme");
    double nsigma = getParam<double>("nsigma");
    bool recursive = getParam<bool>("recursive");

    PriceList cur = normalizeOnce(data, outExtreme, nsigma, nullptr);
    // Recursion only has meaning when the outliers are being clipped
    if (!recursive || !outExtreme) {
        return cur;
    }

    // Keep re-normalizing while a pass actually clips at least one value; the depth cap bounds the
    // loop because a fixed point need not exist
    for (size_t depth = 0; depth < MAX_RECURSION_DEPTH; depth++) {
        bool clipped = false;
        PriceList next = normalizeOnce(cur, outExtreme, nsigma, &clipped);
        if (!clipped) {
            break;
        }
        cur = std::move(next);
    }
    return cur;
}

NormPtr HKU_API NORM_Zscore(bool outExtreme, double nsigma, bool recursive) {
    return std::make_shared<NormZScore>(outExtreme, nsigma, recursive);
}

}  // namespace hku