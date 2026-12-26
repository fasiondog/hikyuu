/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-26
 *      Author: fasiondog
 */

#pragma once

#include "../SignalBase.h"

namespace hku {

/**
 * The short-side cycle signal: it emits a SELL signal on each rebalancing day injected
 * by the MultiSystem instead of a buy signal
 *
 * With no long position held, the sell signal opens a real short (sellShort) on the
 * selected members; the members leaving the group are covered by the zero-quota clearing
 * of the portfolio. The trade accounts need the borrow-stock permission
 * (support_borrow_stock) for the shorts to be opened.
 */
class CycleShortSignal : public SignalBase {
    SIGNAL_IMP(CycleShortSignal)
    SIGNAL_NO_PRIVATE_MEMBER_SERIALIZATION

public:
    CycleShortSignal();
    virtual ~CycleShortSignal() = default;

    virtual void _checkParam(const string& name) const override;
};

}  // namespace hku
