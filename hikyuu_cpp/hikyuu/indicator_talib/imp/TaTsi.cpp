/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#include "TaTsi.h"
#include <ta-lib/ta_func.h>

#include "ta_retcode.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::TaTsi)
#endif

namespace hku {

TaTsi::TaTsi() : IndicatorImp("TA_TSI", 1) {
    setParam<int>("first_n", 25);
    setParam<int>("second_n", 13);
}

void TaTsi::_checkParam(const string& name) const {
    if (name == "first_n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "second_n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 100000.0);
    }
}

void TaTsi::_calculate(const Indicator& data) {
    size_t total = data.size();
    HKU_IF_RETURN(total == 0, void());

    int first_n = getParam<int>("first_n");
    int second_n = getParam<int>("second_n");
    int back = TA_TSI_Lookback(first_n, second_n);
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
    hku::checkTARetCode(TA_TSI(m_discard, total - 1, src, first_n, second_n, &outBegIdx,
                               &outNbElement, dst0 + m_discard),
                        m_name);
    HKU_ASSERT((outBegIdx == m_discard) && (outBegIdx + outNbElement) <= total);
}

Indicator HKU_API TA_TSI(int first_n, int second_n) {
    auto p = make_shared<TaTsi>();
    p->setParam<int>("first_n", first_n);
    p->setParam<int>("second_n", second_n);
    return Indicator(p);
}

} /* namespace hku */
