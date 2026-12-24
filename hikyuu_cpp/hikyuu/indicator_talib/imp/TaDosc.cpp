/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#include "TaDosc.h"
#include <ta-lib/ta_func.h>

#include "ta_retcode.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::TaDosc)
#endif

namespace hku {

TaDosc::TaDosc() : IndicatorImp("TA_DOSC", 1) {
    setParam<int>("n", 14);
    setParam<int>("first_n", 5);
    setParam<int>("second_n", 3);
    setParam<int>("signal_n", 9);
}

void TaDosc::_checkParam(const string& name) const {
    if (name == "n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "first_n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "second_n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "signal_n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 100000.0);
    }
}

void TaDosc::_calculate(const Indicator& data) {
    size_t total = data.size();
    HKU_IF_RETURN(total == 0, void());

    int n = getParam<int>("n");
    int first_n = getParam<int>("first_n");
    int second_n = getParam<int>("second_n");
    int signal_n = getParam<int>("signal_n");
    int back = TA_DOSC_Lookback(n, first_n, second_n, signal_n);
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
    hku::checkTARetCode(TA_DOSC(m_discard, total - 1, src, n, first_n, second_n, signal_n,
                                &outBegIdx, &outNbElement, dst0 + m_discard),
                        m_name);
    HKU_ASSERT((outBegIdx == m_discard) && (outBegIdx + outNbElement) <= total);
}

Indicator HKU_API TA_DOSC(int n, int first_n, int second_n, int signal_n) {
    auto p = make_shared<TaDosc>();
    p->setParam<int>("n", n);
    p->setParam<int>("first_n", first_n);
    p->setParam<int>("second_n", second_n);
    p->setParam<int>("signal_n", signal_n);
    return Indicator(p);
}

} /* namespace hku */
