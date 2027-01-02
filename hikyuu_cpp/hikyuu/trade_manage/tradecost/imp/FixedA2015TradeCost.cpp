/*
 * FixedA2015TradeCost.cpp
 *
 *  Created on: 2016-5-4
 *      Author: Administrator
 */

#include "FixedA2015TradeCost.h"
#include "hikyuu/part/PartRegister.h"
#include "hikyuu/utilities/arithmetic.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::FixedA2015TradeCost)
#endif

namespace hku {

FixedA2015TradeCost::FixedA2015TradeCost() : FixedATradeCostBase("TC_FixedA2015") {
    setParam<price_t>("commission", 0.0018);
    setParam<price_t>("lowest_commission", 5.0);
    setParam<price_t>("stamptax", 0.001);
    setParam<price_t>("transferfee", 0.00002);
}

FixedA2015TradeCost::~FixedA2015TradeCost() {}

price_t FixedA2015TradeCost::_calcTransferFee(const Stock& stock, price_t value, double) const {
    // Before 2017 only the Shanghai market charges the transfer fee (by turnover value)
    if (stock.market() != "SH") {
        return 0.0;
    }
    return roundEx(value * getParam<price_t>("transferfee"), _feePrecision(stock));
}

TradeCostPtr FixedA2015TradeCost::_clone() {
    return make_shared<FixedA2015TradeCost>();
}

TradeCostPtr HKU_API TC_FixedA2015(price_t commission, price_t lowestCommission, price_t stamptax,
                                   price_t transferfee) {
    TradeCostPtr p = make_shared<FixedA2015TradeCost>();
    p->setParam<price_t>("commission", commission);
    p->setParam<price_t>("lowest_commission", lowestCommission);
    p->setParam<price_t>("stamptax", stamptax);
    p->setParam<price_t>("transferfee", transferfee);
    return p;
}

void registerPart_TC_FixedA2015() {
    auto& reg = PartRegistry::instance();
    HKU_IF_RETURN(reg.has("core.tc.fixeda2015"), void());
    PartMeta meta;
    meta.type = PartType::TC;
    meta.name = "TC_FixedA2015";
    meta.full_name = "core.tc.fixeda2015";
    meta.params.push_back(
      ParamMeta{.name = "commission", .type = "double", .default_value = "0.0018"});
    meta.params.push_back(
      ParamMeta{.name = "lowest_commission", .type = "double", .default_value = "5.0"});
    meta.params.push_back(
      ParamMeta{.name = "stamptax", .type = "double", .default_value = "0.001"});
    meta.params.push_back(
      ParamMeta{.name = "transferfee", .type = "double", .default_value = "0.00002"});
    reg.registerPart(meta, [](const Parameter& sc, const PartParamMap& pp) -> Part {
        return TC_FixedA2015(sc.get<double>("commission"), sc.get<double>("lowest_commission"),
                             sc.get<double>("stamptax"), sc.get<double>("transferfee"));
    });
}

} /* namespace hku */
