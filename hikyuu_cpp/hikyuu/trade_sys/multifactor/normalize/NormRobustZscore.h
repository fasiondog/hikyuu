/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-22
 *      Author: fasiondog
 */

#pragma once

#include "../NormalizeBase.h"

namespace hku {

class NormRobustZscore : public NormalizeBase {
    NORMALIZE_IMP(NormRobustZscore)
    NORMALIZE_NO_PRIVATE_MEMBER_SERIALIZATION

public:
    NormRobustZscore();
    virtual ~NormRobustZscore() override;
};

}  // namespace hku
