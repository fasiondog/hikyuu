/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#include "TaEmv.h"
#include <ta-lib/ta_func.h>

#include "ta_retcode.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::TaEmv)
#endif

namespace hku {

TaEmv::TaEmv() : IndicatorImp("TA_EMV", 1) {
    m_need_context = true;
    setParam<int>("n", 14);
    setParam<double>("volume_divisor", 10000.0);
}

void TaEmv::_checkParam(const string& name) const {
    if (name == "n") {
        HKU_ASSERT(getParam<int>(name) >= 1.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "volume_divisor") {
        HKU_ASSERT(getParam<double>(name) >= 1.0 && getParam<double>(name) <= 3.000000e+37);
    }
}

void TaEmv::_calculate(const Indicator& data) {
    HKU_WARN_IF(!isLeaf() && !data.empty(),
                "The input is ignored because {} depends on the context!", m_name);

    const KData& k = getContext();
    size_t total = k.size();
    HKU_IF_RETURN(total == 0, void());

    _readyBuffer(total, 1);

    int n = getParam<int>("n");
    double volume_divisor = getParam<double>("volume_divisor");
    int back = TA_EMV_Lookback(n, volume_divisor);
    if (back < 0 || back >= (int)total) {
        m_discard = total;
        return;
    }

    std::unique_ptr<double[]> buf = std::make_unique<double[]>(3 * total);
    double* high = buf.get();
    double* low = high + total;
    double* vol = low + total;
    const KRecord* kptr = k.data();
    for (size_t i = 0; i < total; ++i) {
        high[i] = kptr[i].highPrice;
        low[i] = kptr[i].lowPrice;
        vol[i] = kptr[i].transCount;
    }
    auto* dst0 = this->data();

    m_discard = back;
    int outBegIdx;
    int outNbElement;
    hku::checkTARetCode(TA_EMV(m_discard, total - 1, high, low, vol, n, volume_divisor, &outBegIdx,
                               &outNbElement, dst0 + m_discard),
                        m_name);
    HKU_ASSERT((outBegIdx == m_discard) && (outBegIdx + outNbElement) <= total);
}

Indicator HKU_API TA_EMV(int n, double volume_divisor) {
    auto p = make_shared<TaEmv>();
    p->setParam<int>("n", n);
    p->setParam<double>("volume_divisor", volume_divisor);
    p->calculate();
    return Indicator(p);
}

Indicator HKU_API TA_EMV(const KData& k, int n, double volume_divisor) {
    auto p = make_shared<TaEmv>();
    p->setParam<int>("n", n);
    p->setParam<double>("volume_divisor", volume_divisor);
    p->setContext(k);
    return Indicator(p);
}

} /* namespace hku */
