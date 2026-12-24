/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#pragma once

#include "hikyuu/indicator/Indicator.h"

namespace hku {

class TaAlma : public IndicatorImp {
    INDICATOR_IMP(TaAlma)
    INDICATOR_IMP_NO_PRIVATE_MEMBER_SERIALIZATION

public:
    TaAlma();
    virtual ~TaAlma() = default;
    virtual void _checkParam(const string& name) const override;
};

}  // namespace hku
