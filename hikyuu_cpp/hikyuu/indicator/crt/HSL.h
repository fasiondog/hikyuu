/*
 * HSL.h
 *
 *  Created on: 2019-3-6
 *      Author: fasiondog
 */

#pragma once
#ifndef INDICATOR_CRT_HSL_H_
#define INDICATOR_CRT_HSL_H_

#include "KDATA.h"
#include "hikyuu/part/PartRegister.h"
#include "LIUTONGPAN.h"

namespace hku {

/**
 * Get the turnover rate; multiply it by 100 to get the percentage.
 * By default it equals VOL(k) / CAPITAL(k) * 0.01; when use_amount is true, it equals
 * turnover amount / circulating market value, i.e. transAmount / (freeCount * closePrice).
 *
 * @note The transCount unit is normalized by the query ktype: lots (x 100) on the daily line and
 *       above, shares below it; the result is a consistent turnover ratio across all periods.
 *       In the amount mode the close price is taken from raw (unadjusted) data even when the
 *       context KData is recovered, since transAmount is not adjusted.
 *
 * @param k the associated K-line data
 * @param use_amount true to calculate from the turnover amount and circulating market value,
 *                   false to calculate from the volume and circulating share capital
 * @ingroup Indicator
 */
Indicator HKU_API HSL(const KData& k, bool use_amount = false);
Indicator HKU_API HSL(bool use_amount = false);

inline void registerPart_HSL() {
    PartMeta meta;
    meta.type = PartType::IND;
    meta.name = "HSL";
    meta.params.push_back(ParamMeta{.name = "k", .type = "KData", .required = true});
    meta.params.push_back(
      ParamMeta{.name = "use_amount", .type = "bool", .default_value = "false"});
    registerIndicatorPart("core.ind.hsl", meta, [](const Parameter& sc, const PartParamMap&) -> Part {
        return HSL(sc.get<KData>("k"), sc.get<bool>("use_amount"));
    });
}

}  // namespace hku
#endif /* INDICATOR_CRT_HSL_H_ */
