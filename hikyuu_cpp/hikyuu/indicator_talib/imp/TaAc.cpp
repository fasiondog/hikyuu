/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#include "TaAc.h"
#include <ta-lib/ta_func.h>

#include "ta_retcode.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::TaAc)
#endif

namespace hku {

TaAc::TaAc() : IndicatorImp("TA_AC", 1) {
    m_need_context = true;
    setParam<int>("fast_n", 5);
    setParam<int>("slow_n", 34);
    setParam<int>("signal_n", 5);
}

void TaAc::_checkParam(const string& name) const {
    if (name == "fast_n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "slow_n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "signal_n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 100000.0);
    }
}

void TaAc::_calculate(const Indicator& data) {
    HKU_WARN_IF(!isLeaf() && !data.empty(),
                "The input is ignored because {} depends on the context!", m_name);

    const KData& k = getContext();
    size_t total = k.size();
    HKU_IF_RETURN(total == 0, void());

    _readyBuffer(total, 1);

    int fast_n = getParam<int>("fast_n");
    int slow_n = getParam<int>("slow_n");
    int signal_n = getParam<int>("signal_n");
    int back = TA_AC_Lookback(fast_n, slow_n, signal_n);
    if (back < 0 || back >= (int)total) {
        m_discard = total;
        return;
    }

    std::unique_ptr<double[]> buf = std::make_unique<double[]>(2 * total);
    double* high = buf.get();
    double* low = high + total;
    const KRecord* kptr = k.data();
    for (size_t i = 0; i < total; ++i) {
        high[i] = kptr[i].highPrice;
        low[i] = kptr[i].lowPrice;
    }
    auto* dst0 = this->data();

    m_discard = back;
    int outBegIdx;
    int outNbElement;
    hku::checkTARetCode(TA_AC(m_discard, total - 1, high, low, fast_n, slow_n, signal_n, &outBegIdx,
                              &outNbElement, dst0 + m_discard),
                        m_name);
    HKU_ASSERT((outBegIdx == m_discard) && (outBegIdx + outNbElement) <= total);
}

Indicator HKU_API TA_AC(int fast_n, int slow_n, int signal_n) {
    auto p = make_shared<TaAc>();
    p->setParam<int>("fast_n", fast_n);
    p->setParam<int>("slow_n", slow_n);
    p->setParam<int>("signal_n", signal_n);
    p->calculate();
    return Indicator(p);
}

Indicator HKU_API TA_AC(const KData& k, int fast_n, int slow_n, int signal_n) {
    auto p = make_shared<TaAc>();
    p->setParam<int>("fast_n", fast_n);
    p->setParam<int>("slow_n", slow_n);
    p->setParam<int>("signal_n", signal_n);
    p->setContext(k);
    return Indicator(p);
}

} /* namespace hku */
