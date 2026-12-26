/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-26
 *      Author: fasiondog
 */

#include "CycleShortSignal.h"
#include "hikyuu/part/PartRegister.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::CycleShortSignal)
#endif

namespace hku {

CycleShortSignal::CycleShortSignal() : SignalBase("SG_CycleShort") {
    setParam<bool>("alternate", false);
    setParam<bool>("cycle", true);
}

void CycleShortSignal::_checkParam(const string& name) const {
    if ("cycle" == name) {
        HKU_CHECK(getParam<bool>(name), "param cycle must be true!");
    }
}

void CycleShortSignal::_calculate(const KData& kdata) {
    // A cycle signal only consumes the declared rebalancing days; it never derives them
    // by itself
    size_t total = kdata.size();
    HKU_IF_RETURN(total == 0, void());

    const Datetime& first = kdata[0].datetime;
    const Datetime& last = kdata[total - 1].datetime;
    for (const auto& date : getCycleDates()) {
        if (date >= first && date <= last) {
            _addSellSignal(date);
        }
    }
}

SignalPtr HKU_API SG_CycleShort() {
    return make_shared<CycleShortSignal>();
}

void registerPart_SG_CycleShort() {
    auto& reg = PartRegistry::instance();
    HKU_IF_RETURN(reg.has("core.sg.cycleshort"), void());
    PartMeta meta;
    meta.type = PartType::SG;
    meta.name = "SG_CycleShort";
    meta.full_name = "core.sg.cycleshort";
    reg.registerPart(
      meta, [](const Parameter& sc, const PartParamMap& pp) -> Part { return SG_CycleShort(); });
}

}  // namespace hku
