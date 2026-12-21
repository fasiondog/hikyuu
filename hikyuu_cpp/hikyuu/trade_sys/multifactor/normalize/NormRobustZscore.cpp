/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-22
 *      Author: fasiondog
 */

#include <cmath>
#include "NormRobustZscore.h"
#include "norm_utils.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::NormRobustZscore)
#endif

namespace hku {

NormRobustZscore::NormRobustZscore() : NormalizeBase("NORM_RobustZscore") {}

NormRobustZscore::~NormRobustZscore() {}

PriceList NormRobustZscore::normalize(const PriceList& data) {
    PriceList result(data.size(), Null<price_t>());
    HKU_IF_RETURN(data.empty(), result);

    auto [median, mad] = median_mad(data);
    HKU_IF_RETURN(std::isnan(median), result);

    price_t scale = MAD_TO_SIGMA * mad;
    bool zero_dispersion = !(mad > 0.0) || !std::isfinite(mad);
    for (size_t i = 0; i < data.size(); i++) {
        if (std::isfinite(data[i])) {
            result[i] = zero_dispersion ? 0.0 : (data[i] - median) / scale;
        }
    }
    return result;
}

NormPtr HKU_API NORM_RobustZscore() {
    return std::make_shared<NormRobustZscore>();
}

}  // namespace hku
