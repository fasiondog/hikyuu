/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#include "TaVidya.h"
#include <ta-lib/ta_func.h>

#include "ta_retcode.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::TaVidya)
#endif

namespace hku {

TaVidya::TaVidya() : IndicatorImp("TA_VIDYA", 1) {
    setParam<int>("n", 12);
    setParam<int>("cmo_n", 9);
}

void TaVidya::_checkParam(const string& name) const {
    if (name == "n") {
        HKU_ASSERT(getParam<int>(name) >= 1.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "cmo_n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 100000.0);
    }
}

void TaVidya::_calculate(const Indicator& data) {
    size_t total = data.size();
    HKU_IF_RETURN(total == 0, void());

    int n = getParam<int>("n");
    int cmo_n = getParam<int>("cmo_n");
    int back = TA_VIDYA_Lookback(n, cmo_n);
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
      TA_VIDYA(m_discard, total - 1, src, n, cmo_n, &outBegIdx, &outNbElement, dst0 + m_discard),
      m_name);
    HKU_ASSERT((outBegIdx == m_discard) && (outBegIdx + outNbElement) <= total);
}

Indicator HKU_API TA_VIDYA(int n, int cmo_n) {
    auto p = make_shared<TaVidya>();
    p->setParam<int>("n", n);
    p->setParam<int>("cmo_n", cmo_n);
    return Indicator(p);
}

} /* namespace hku */
