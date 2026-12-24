/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#pragma once

#include "hikyuu/indicator/Indicator.h"

namespace hku {

class TaMaenv : public IndicatorImp {
    INDICATOR_IMP(TaMaenv)
    INDICATOR_IMP_NO_PRIVATE_MEMBER_SERIALIZATION

public:
    TaMaenv();
    virtual ~TaMaenv() = default;
    virtual void _checkParam(const string& name) const override;
};

}  // namespace hku
