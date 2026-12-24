/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#include "TaKdj.h"
#include <ta-lib/ta_func.h>

#include "ta_retcode.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::TaKdj)
#endif

namespace hku {

TaKdj::TaKdj() : IndicatorImp("TA_KDJ", 3) {
    m_need_context = true;
    setParam<int>("fastk_n", 9);
    setParam<int>("slowk_n", 3);
    setParam<int>("slowk_matype", 13);
    setParam<int>("slowd_n", 3);
    setParam<int>("slowd_matype", 13);
}

void TaKdj::_checkParam(const string& name) const {
    if (name == "fastk_n") {
        HKU_ASSERT(getParam<int>(name) >= 1.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "slowk_n") {
        HKU_ASSERT(getParam<int>(name) >= 1.0 && getParam<int>(name) <= 10000.0);
    }
    if (name == "slowk_matype") {
        HKU_ASSERT(getParam<int>(name) >= 0.0 && getParam<int>(name) <= 15.0);
    }
    if (name == "slowd_n") {
        HKU_ASSERT(getParam<int>(name) >= 1.0 && getParam<int>(name) <= 10000.0);
    }
    if (name == "slowd_matype") {
        HKU_ASSERT(getParam<int>(name) >= 0.0 && getParam<int>(name) <= 15.0);
    }
}

void TaKdj::_calculate(const Indicator& data) {
    HKU_WARN_IF(!isLeaf() && !data.empty(),
                "The input is ignored because {} depends on the context!", m_name);

    const KData& k = getContext();
    size_t total = k.size();
    HKU_IF_RETURN(total == 0, void());

    _readyBuffer(total, 3);

    int fastk_n = getParam<int>("fastk_n");
    int slowk_n = getParam<int>("slowk_n");
    int slowk_matype = getParam<int>("slowk_matype");
    int slowd_n = getParam<int>("slowd_n");
    int slowd_matype = getParam<int>("slowd_matype");
    int back =
      TA_KDJ_Lookback(fastk_n, slowk_n, (TA_MAType)slowk_matype, slowd_n, (TA_MAType)slowd_matype);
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
    hku::checkTARetCode(
      TA_KDJ(m_discard, total - 1, high, low, close, fastk_n, slowk_n, (TA_MAType)slowk_matype,
             slowd_n, (TA_MAType)slowd_matype, &outBegIdx, &outNbElement, dst0 + m_discard,
             dst1 + m_discard, dst2 + m_discard),
      m_name);
    HKU_ASSERT((outBegIdx == m_discard) && (outBegIdx + outNbElement) <= total);
}

Indicator HKU_API TA_KDJ(int fastk_n, int slowk_n, int slowk_matype, int slowd_n,
                         int slowd_matype) {
    auto p = make_shared<TaKdj>();
    p->setParam<int>("fastk_n", fastk_n);
    p->setParam<int>("slowk_n", slowk_n);
    p->setParam<int>("slowk_matype", slowk_matype);
    p->setParam<int>("slowd_n", slowd_n);
    p->setParam<int>("slowd_matype", slowd_matype);
    p->calculate();
    return Indicator(p);
}

Indicator HKU_API TA_KDJ(const KData& k, int fastk_n, int slowk_n, int slowk_matype, int slowd_n,
                         int slowd_matype) {
    auto p = make_shared<TaKdj>();
    p->setParam<int>("fastk_n", fastk_n);
    p->setParam<int>("slowk_n", slowk_n);
    p->setParam<int>("slowk_matype", slowk_matype);
    p->setParam<int>("slowd_n", slowd_n);
    p->setParam<int>("slowd_matype", slowd_matype);
    p->setContext(k);
    return Indicator(p);
}

} /* namespace hku */
