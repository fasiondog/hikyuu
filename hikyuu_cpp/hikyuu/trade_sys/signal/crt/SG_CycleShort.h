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
 * It uses the MultiSystem rebalancing cycle as the sell signal: with no long position
 * held, the sell signal opens a real short (sellShort) on the rebalancing days, and the
 * members leaving the group are covered by the zero-quota clearing of the portfolio
 *
 * The days come from the MultiSystem injection (modes A/B) or from the admission
 * declaration (mode C). The trade accounts need the borrow-stock permission
 * (support_borrow_stock) for the shorts to be opened.
 *
 * @return SignalPtr
 */
SignalPtr HKU_API SG_CycleShort();

void registerPart_SG_CycleShort();

}  // namespace hku
