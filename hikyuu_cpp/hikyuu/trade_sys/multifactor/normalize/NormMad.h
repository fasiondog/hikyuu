/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-22
 *      Author: fasiondog
 */

#pragma once

#include "../NormalizeBase.h"

namespace hku {

class NormMad : public NormalizeBase {
    NORMALIZE_IMP(NormMad)
    NORMALIZE_NO_PRIVATE_MEMBER_SERIALIZATION

public:
    NormMad();
    NormMad(double nMad, bool standardize);
    virtual ~NormMad() override;
    virtual void _checkParam(const string& name) const override;
};

}  // namespace hku
