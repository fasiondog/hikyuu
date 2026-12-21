/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-22
 *      Author: fasiondog
 */

#pragma once

#include "../NormalizeBase.h"

namespace hku {

class NormQuantileClip : public NormalizeBase {
    NORMALIZE_IMP(NormQuantileClip)
    NORMALIZE_NO_PRIVATE_MEMBER_SERIALIZATION

public:
    NormQuantileClip();
    NormQuantileClip(double quantileMin, double quantileMax, bool standardize);
    virtual ~NormQuantileClip() override;
    virtual void _checkParam(const string& name) const override;
};

}  // namespace hku
