/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#include "TaStc.h"
#include <ta-lib/ta_func.h>

#include "ta_retcode.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::TaStc)
#endif

namespace hku {

TaStc::TaStc() : IndicatorImp("TA_STC", 1) {
    setParam<int>("fast_n", 23);
    setParam<int>("slow_n", 50);
    setParam<int>("cycle_n", 10);
}

void TaStc::_checkParam(const string& name) const {
    if (name == "fast_n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "slow_n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "cycle_n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 100000.0);
    }
}

void TaStc::_calculate(const Indicator& data) {
    size_t total = data.size();
    HKU_IF_RETURN(total == 0, void());

    int fast_n = getParam<int>("fast_n");
    int slow_n = getParam<int>("slow_n");
    int cycle_n = getParam<int>("cycle_n");
    int back = TA_STC_Lookback(fast_n, slow_n, cycle_n);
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
    hku::checkTARetCode(TA_STC(m_discard, total - 1, src, fast_n, slow_n, cycle_n, &outBegIdx,
                               &outNbElement, dst0 + m_discard),
                        m_name);
    HKU_ASSERT((outBegIdx == m_discard) && (outBegIdx + outNbElement) <= total);
}

Indicator HKU_API TA_STC(int fast_n, int slow_n, int cycle_n) {
    auto p = make_shared<TaStc>();
    p->setParam<int>("fast_n", fast_n);
    p->setParam<int>("slow_n", slow_n);
    p->setParam<int>("cycle_n", cycle_n);
    return Indicator(p);
}

} /* namespace hku */
