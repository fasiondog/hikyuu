/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#include "TaKc.h"
#include <ta-lib/ta_func.h>

#include "ta_retcode.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::TaKc)
#endif

namespace hku {

TaKc::TaKc() : IndicatorImp("TA_KC", 3) {
    m_need_context = true;
    setParam<int>("n", 20);
    setParam<int>("atr_n", 10);
    setParam<double>("nbdev", 2.0);
}

void TaKc::_checkParam(const string& name) const {
    if (name == "n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "atr_n") {
        HKU_ASSERT(getParam<int>(name) >= 1.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "nbdev") {
        HKU_ASSERT(getParam<double>(name) >= -30000000000000002158062836758597337088.0 &&
                   getParam<double>(name) <= 3.000000e+37);
    }
}

void TaKc::_calculate(const Indicator& data) {
    HKU_WARN_IF(!isLeaf() && !data.empty(),
                "The input is ignored because {} depends on the context!", m_name);

    const KData& k = getContext();
    size_t total = k.size();
    HKU_IF_RETURN(total == 0, void());

    _readyBuffer(total, 3);

    int n = getParam<int>("n");
    int atr_n = getParam<int>("atr_n");
    double nbdev = getParam<double>("nbdev");
    int back = TA_KC_Lookback(n, atr_n, nbdev);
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
    auto* dst2 = this->data(2);

    m_discard = back;
    int outBegIdx;
    int outNbElement;
    hku::checkTARetCode(TA_KC(m_discard, total - 1, high, low, close, n, atr_n, nbdev, &outBegIdx,
                              &outNbElement, dst0 + m_discard, dst1 + m_discard, dst2 + m_discard),
                        m_name);
    HKU_ASSERT((outBegIdx == m_discard) && (outBegIdx + outNbElement) <= total);
}

Indicator HKU_API TA_KC(int n, int atr_n, double nbdev) {
    auto p = make_shared<TaKc>();
    p->setParam<int>("n", n);
    p->setParam<int>("atr_n", atr_n);
    p->setParam<double>("nbdev", nbdev);
    p->calculate();
    return Indicator(p);
}

Indicator HKU_API TA_KC(const KData& k, int n, int atr_n, double nbdev) {
    auto p = make_shared<TaKc>();
    p->setParam<int>("n", n);
    p->setParam<int>("atr_n", atr_n);
    p->setParam<double>("nbdev", nbdev);
    p->setContext(k);
    return Indicator(p);
}

} /* namespace hku */
