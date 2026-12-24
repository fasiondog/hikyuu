/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#include "TaPvo.h"
#include <ta-lib/ta_func.h>

#include "ta_retcode.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::TaPvo)
#endif

namespace hku {

TaPvo::TaPvo() : IndicatorImp("TA_PVO", 1) {
    m_need_context = true;
    setParam<int>("fast_n", 12);
    setParam<int>("slow_n", 26);
    setParam<int>("matype", 1);
}

void TaPvo::_checkParam(const string& name) const {
    if (name == "fast_n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 10000.0);
    }
    if (name == "slow_n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 10000.0);
    }
    if (name == "matype") {
        HKU_ASSERT(getParam<int>(name) >= 0.0 && getParam<int>(name) <= 15.0);
    }
}

void TaPvo::_calculate(const Indicator& data) {
    HKU_WARN_IF(!isLeaf() && !data.empty(),
                "The input is ignored because {} depends on the context!", m_name);

    const KData& k = getContext();
    size_t total = k.size();
    HKU_IF_RETURN(total == 0, void());

    _readyBuffer(total, 1);

    int fast_n = getParam<int>("fast_n");
    int slow_n = getParam<int>("slow_n");
    int matype = getParam<int>("matype");
    int back = TA_PVO_Lookback(fast_n, slow_n, (TA_MAType)matype);
    if (back < 0 || back >= (int)total) {
        m_discard = total;
        return;
    }

    std::unique_ptr<double[]> buf = std::make_unique<double[]>(1 * total);
    double* vol = buf.get();
    const KRecord* kptr = k.data();
    for (size_t i = 0; i < total; ++i) {
        vol[i] = kptr[i].transCount;
    }
    auto* dst0 = this->data();

    m_discard = back;
    int outBegIdx;
    int outNbElement;
    hku::checkTARetCode(TA_PVO(m_discard, total - 1, vol, fast_n, slow_n, (TA_MAType)matype,
                               &outBegIdx, &outNbElement, dst0 + m_discard),
                        m_name);
    HKU_ASSERT((outBegIdx == m_discard) && (outBegIdx + outNbElement) <= total);
}

Indicator HKU_API TA_PVO(int fast_n, int slow_n, int matype) {
    auto p = make_shared<TaPvo>();
    p->setParam<int>("fast_n", fast_n);
    p->setParam<int>("slow_n", slow_n);
    p->setParam<int>("matype", matype);
    p->calculate();
    return Indicator(p);
}

Indicator HKU_API TA_PVO(const KData& k, int fast_n, int slow_n, int matype) {
    auto p = make_shared<TaPvo>();
    p->setParam<int>("fast_n", fast_n);
    p->setParam<int>("slow_n", slow_n);
    p->setParam<int>("matype", matype);
    p->setContext(k);
    return Indicator(p);
}

} /* namespace hku */
