/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#pragma once

#include "hikyuu/indicator/Indicator.h"

namespace hku {

class TaSmi : public IndicatorImp {
    INDICATOR_IMP(TaSmi)
    INDICATOR_IMP_NO_PRIVATE_MEMBER_SERIALIZATION

public:
    TaSmi();
    virtual ~TaSmi() = default;
    virtual void _checkParam(const string& name) const override;
};

}  // namespace hku
