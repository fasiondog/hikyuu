/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#include "TaKvo.h"
#include <ta-lib/ta_func.h>

#include "ta_retcode.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::TaKvo)
#endif

namespace hku {

TaKvo::TaKvo() : IndicatorImp("TA_KVO", 2) {
    m_need_context = true;
    setParam<int>("fast_n", 34);
    setParam<int>("slow_n", 55);
    setParam<int>("signal_n", 13);
}

void TaKvo::_checkParam(const string& name) const {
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

void TaKvo::_calculate(const Indicator& data) {
    HKU_WARN_IF(!isLeaf() && !data.empty(),
                "The input is ignored because {} depends on the context!", m_name);

    const KData& k = getContext();
    size_t total = k.size();
    HKU_IF_RETURN(total == 0, void());

    _readyBuffer(total, 2);

    int fast_n = getParam<int>("fast_n");
    int slow_n = getParam<int>("slow_n");
    int signal_n = getParam<int>("signal_n");
    int back = TA_KVO_Lookback(fast_n, slow_n, signal_n);
    if (back < 0 || back >= (int)total) {
        m_discard = total;
        return;
    }

    std::unique_ptr<double[]> buf = std::make_unique<double[]>(4 * total);
    double* high = buf.get();
    double* low = high + total;
    double* close = low + total;
    double* vol = close + total;
    const KRecord* kptr = k.data();
    for (size_t i = 0; i < total; ++i) {
        high[i] = kptr[i].highPrice;
        low[i] = kptr[i].lowPrice;
        close[i] = kptr[i].closePrice;
        vol[i] = kptr[i].transCount;
    }
    auto* dst0 = this->data(0);
    auto* dst1 = this->data(1);

    m_discard = back;
    int outBegIdx;
    int outNbElement;
    hku::checkTARetCode(
      TA_KVO(m_discard, total - 1, high, low, close, vol, fast_n, slow_n, signal_n, &outBegIdx,
             &outNbElement, dst0 + m_discard, dst1 + m_discard),
      m_name);
    HKU_ASSERT((outBegIdx == m_discard) && (outBegIdx + outNbElement) <= total);
}

Indicator HKU_API TA_KVO(int fast_n, int slow_n, int signal_n) {
    auto p = make_shared<TaKvo>();
    p->setParam<int>("fast_n", fast_n);
    p->setParam<int>("slow_n", slow_n);
    p->setParam<int>("signal_n", signal_n);
    p->calculate();
    return Indicator(p);
}

Indicator HKU_API TA_KVO(const KData& k, int fast_n, int slow_n, int signal_n) {
    auto p = make_shared<TaKvo>();
    p->setParam<int>("fast_n", fast_n);
    p->setParam<int>("slow_n", slow_n);
    p->setParam<int>("signal_n", signal_n);
    p->setContext(k);
    return Indicator(p);
}

} /* namespace hku */
