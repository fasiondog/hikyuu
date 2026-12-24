/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#include "TaIchimoku.h"
#include <ta-lib/ta_func.h>

#include "ta_retcode.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::TaIchimoku)
#endif

namespace hku {

TaIchimoku::TaIchimoku() : IndicatorImp("TA_ICHIMOKU", 4) {
    m_need_context = true;
    setParam<int>("tenkan_n", 9);
    setParam<int>("kijun_n", 26);
    setParam<int>("senkou_b_n", 52);
}

void TaIchimoku::_checkParam(const string& name) const {
    if (name == "tenkan_n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "kijun_n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "senkou_b_n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 100000.0);
    }
}

void TaIchimoku::_calculate(const Indicator& data) {
    HKU_WARN_IF(!isLeaf() && !data.empty(),
                "The input is ignored because {} depends on the context!", m_name);

    const KData& k = getContext();
    size_t total = k.size();
    HKU_IF_RETURN(total == 0, void());

    _readyBuffer(total, 4);

    int tenkan_n = getParam<int>("tenkan_n");
    int kijun_n = getParam<int>("kijun_n");
    int senkou_b_n = getParam<int>("senkou_b_n");
    int back = TA_ICHIMOKU_Lookback(tenkan_n, kijun_n, senkou_b_n);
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
    auto* dst3 = this->data(3);

    m_discard = back;
    int outBegIdx;
    int outNbElement;
    hku::checkTARetCode(TA_ICHIMOKU(m_discard, total - 1, high, low, tenkan_n, kijun_n, senkou_b_n,
                                    &outBegIdx, &outNbElement, dst0 + m_discard, dst1 + m_discard,
                                    dst2 + m_discard, dst3 + m_discard),
                        m_name);
    HKU_ASSERT((outBegIdx == m_discard) && (outBegIdx + outNbElement) <= total);
}

Indicator HKU_API TA_ICHIMOKU(int tenkan_n, int kijun_n, int senkou_b_n) {
    auto p = make_shared<TaIchimoku>();
    p->setParam<int>("tenkan_n", tenkan_n);
    p->setParam<int>("kijun_n", kijun_n);
    p->setParam<int>("senkou_b_n", senkou_b_n);
    p->calculate();
    return Indicator(p);
}

Indicator HKU_API TA_ICHIMOKU(const KData& k, int tenkan_n, int kijun_n, int senkou_b_n) {
    auto p = make_shared<TaIchimoku>();
    p->setParam<int>("tenkan_n", tenkan_n);
    p->setParam<int>("kijun_n", kijun_n);
    p->setParam<int>("senkou_b_n", senkou_b_n);
    p->setContext(k);
    return Indicator(p);
}

} /* namespace hku */
