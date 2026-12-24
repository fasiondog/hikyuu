/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#include "TaCksp.h"
#include <ta-lib/ta_func.h>

#include "ta_retcode.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::TaCksp)
#endif

namespace hku {

TaCksp::TaCksp() : IndicatorImp("TA_CKSP", 2) {
    m_need_context = true;
    setParam<int>("n", 10);
    setParam<double>("multiplier", 1.0);
    setParam<int>("stop_n", 9);
}

void TaCksp::_checkParam(const string& name) const {
    if (name == "n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "multiplier") {
        HKU_ASSERT(getParam<double>(name) >= 0.0 && getParam<double>(name) <= 3.000000e+37);
    }
    if (name == "stop_n") {
        HKU_ASSERT(getParam<int>(name) >= 1.0 && getParam<int>(name) <= 100000.0);
    }
}

void TaCksp::_calculate(const Indicator& data) {
    HKU_WARN_IF(!isLeaf() && !data.empty(),
                "The input is ignored because {} depends on the context!", m_name);

    const KData& k = getContext();
    size_t total = k.size();
    HKU_IF_RETURN(total == 0, void());

    _readyBuffer(total, 2);

    int n = getParam<int>("n");
    double multiplier = getParam<double>("multiplier");
    int stop_n = getParam<int>("stop_n");
    int back = TA_CKSP_Lookback(n, multiplier, stop_n);
    if (back < 0 || back >= (int)total) {
        m_discard = total;
        return;
    }

    std::unique_ptr<double[]> buf = std::make_unique<double[]>(3 * total);
    double* high = buf.get();
    double* low = high + total;
    double* close = low + total;
    const KRecord* kptr = k.data();
    for (size_t i = 0; i < total; ++i) {
        high[i] = kptr[i].highPrice;
        low[i] = kptr[i].lowPrice;
        close[i] = kptr[i].closePrice;
    }
    auto* dst0 = this->data(0);
    auto* dst1 = this->data(1);

    m_discard = back;
    int outBegIdx;
    int outNbElement;
    hku::checkTARetCode(TA_CKSP(m_discard, total - 1, high, low, close, n, multiplier, stop_n,
                                &outBegIdx, &outNbElement, dst0 + m_discard, dst1 + m_discard),
                        m_name);
    HKU_ASSERT((outBegIdx == m_discard) && (outBegIdx + outNbElement) <= total);
}

Indicator HKU_API TA_CKSP(int n, double multiplier, int stop_n) {
    auto p = make_shared<TaCksp>();
    p->setParam<int>("n", n);
    p->setParam<double>("multiplier", multiplier);
    p->setParam<int>("stop_n", stop_n);
    p->calculate();
    return Indicator(p);
}

Indicator HKU_API TA_CKSP(const KData& k, int n, double multiplier, int stop_n) {
    auto p = make_shared<TaCksp>();
    p->setParam<int>("n", n);
    p->setParam<double>("multiplier", multiplier);
    p->setParam<int>("stop_n", stop_n);
    p->setContext(k);
    return Indicator(p);
}

} /* namespace hku */
