/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#include "TaAlligator.h"
#include <ta-lib/ta_func.h>

#include "ta_retcode.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::TaAlligator)
#endif

namespace hku {

TaAlligator::TaAlligator() : IndicatorImp("TA_ALLIGATOR", 3) {
    m_need_context = true;
    setParam<int>("jaw_n", 13);
    setParam<int>("jaw_shift", 8);
    setParam<int>("teeth_n", 8);
    setParam<int>("teeth_shift", 5);
    setParam<int>("lips_n", 5);
    setParam<int>("lips_shift", 3);
}

void TaAlligator::_checkParam(const string& name) const {
    if (name == "jaw_n") {
        HKU_ASSERT(getParam<int>(name) >= 1.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "jaw_shift") {
        HKU_ASSERT(getParam<int>(name) >= 0.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "teeth_n") {
        HKU_ASSERT(getParam<int>(name) >= 1.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "teeth_shift") {
        HKU_ASSERT(getParam<int>(name) >= 0.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "lips_n") {
        HKU_ASSERT(getParam<int>(name) >= 1.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "lips_shift") {
        HKU_ASSERT(getParam<int>(name) >= 0.0 && getParam<int>(name) <= 100000.0);
    }
}

void TaAlligator::_calculate(const Indicator& data) {
    HKU_WARN_IF(!isLeaf() && !data.empty(),
                "The input is ignored because {} depends on the context!", m_name);

    const KData& k = getContext();
    size_t total = k.size();
    HKU_IF_RETURN(total == 0, void());

    _readyBuffer(total, 3);

    int jaw_n = getParam<int>("jaw_n");
    int jaw_shift = getParam<int>("jaw_shift");
    int teeth_n = getParam<int>("teeth_n");
    int teeth_shift = getParam<int>("teeth_shift");
    int lips_n = getParam<int>("lips_n");
    int lips_shift = getParam<int>("lips_shift");
    int back = TA_ALLIGATOR_Lookback(jaw_n, jaw_shift, teeth_n, teeth_shift, lips_n, lips_shift);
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
    auto* dst0 = this->data(0);
    auto* dst1 = this->data(1);
    auto* dst2 = this->data(2);

    m_discard = back;
    int outBegIdx;
    int outNbElement;
    hku::checkTARetCode(TA_ALLIGATOR(m_discard, total - 1, high, low, jaw_n, jaw_shift, teeth_n,
                                     teeth_shift, lips_n, lips_shift, &outBegIdx, &outNbElement,
                                     dst0 + m_discard, dst1 + m_discard, dst2 + m_discard),
                        m_name);
    HKU_ASSERT((outBegIdx == m_discard) && (outBegIdx + outNbElement) <= total);
}

Indicator HKU_API TA_ALLIGATOR(int jaw_n, int jaw_shift, int teeth_n, int teeth_shift, int lips_n,
                               int lips_shift) {
    auto p = make_shared<TaAlligator>();
    p->setParam<int>("jaw_n", jaw_n);
    p->setParam<int>("jaw_shift", jaw_shift);
    p->setParam<int>("teeth_n", teeth_n);
    p->setParam<int>("teeth_shift", teeth_shift);
    p->setParam<int>("lips_n", lips_n);
    p->setParam<int>("lips_shift", lips_shift);
    p->calculate();
    return Indicator(p);
}

Indicator HKU_API TA_ALLIGATOR(const KData& k, int jaw_n, int jaw_shift, int teeth_n,
                               int teeth_shift, int lips_n, int lips_shift) {
    auto p = make_shared<TaAlligator>();
    p->setParam<int>("jaw_n", jaw_n);
    p->setParam<int>("jaw_shift", jaw_shift);
    p->setParam<int>("teeth_n", teeth_n);
    p->setParam<int>("teeth_shift", teeth_shift);
    p->setParam<int>("lips_n", lips_n);
    p->setParam<int>("lips_shift", lips_shift);
    p->setContext(k);
    return Indicator(p);
}

} /* namespace hku */
