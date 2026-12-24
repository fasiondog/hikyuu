/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#include "TaSwakBp.h"
#include <ta-lib/ta_func.h>

#include "ta_retcode.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::TaSwakBp)
#endif

namespace hku {

TaSwakBp::TaSwakBp() : IndicatorImp("TA_SWAK_BP", 1) {
    setParam<int>("n", 20);
    setParam<double>("delta", 0.1);
}

void TaSwakBp::_checkParam(const string& name) const {
    if (name == "n") {
        HKU_ASSERT(getParam<int>(name) >= 5.0 && getParam<int>(name) <= 2000.0);
    }
    if (name == "delta") {
        HKU_ASSERT(getParam<double>(name) >= 0.05 && getParam<double>(name) <= 0.5);
    }
}

void TaSwakBp::_calculate(const Indicator& data) {
    size_t total = data.size();
    HKU_IF_RETURN(total == 0, void());

    int n = getParam<int>("n");
    double delta = getParam<double>("delta");
    int back = TA_SWAK_BP_Lookback(n, delta);
    if (back < 0) {
        m_discard = total;
        return;
    }

    m_discard = data.discard() + back;
    if (m_discard >= total) {
        m_discard = total;
        return;
    }

    const double* src = data.data();
    auto* dst0 = this->data();

    int outBegIdx;
    int outNbElement;
    hku::checkTARetCode(
      TA_SWAK_BP(m_discard, total - 1, src, n, delta, &outBegIdx, &outNbElement, dst0 + m_discard),
      m_name);
    HKU_ASSERT((outBegIdx == m_discard) && (outBegIdx + outNbElement) <= total);
}

Indicator HKU_API TA_SWAK_BP(int n, double delta) {
    auto p = make_shared<TaSwakBp>();
    p->setParam<int>("n", n);
    p->setParam<double>("delta", delta);
    return Indicator(p);
}

} /* namespace hku */
