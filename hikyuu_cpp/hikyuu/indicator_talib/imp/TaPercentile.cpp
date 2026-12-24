/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#include "TaPercentile.h"
#include <ta-lib/ta_func.h>

#include "ta_retcode.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::TaPercentile)
#endif

namespace hku {

TaPercentile::TaPercentile() : IndicatorImp("TA_PERCENTILE", 1) {
    setParam<int>("n", 100);
    setParam<double>("percentile", 50.0);
}

void TaPercentile::_checkParam(const string& name) const {
    if (name == "n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 10000.0);
    }
    if (name == "percentile") {
        HKU_ASSERT(getParam<double>(name) >= 0.0 && getParam<double>(name) <= 100.0);
    }
}

void TaPercentile::_calculate(const Indicator& data) {
    size_t total = data.size();
    HKU_IF_RETURN(total == 0, void());

    int n = getParam<int>("n");
    double percentile = getParam<double>("percentile");
    int back = TA_PERCENTILE_Lookback(n, percentile);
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
    hku::checkTARetCode(TA_PERCENTILE(m_discard, total - 1, src, n, percentile, &outBegIdx,
                                      &outNbElement, dst0 + m_discard),
                        m_name);
    HKU_ASSERT((outBegIdx == m_discard) && (outBegIdx + outNbElement) <= total);
}

Indicator HKU_API TA_PERCENTILE(int n, double percentile) {
    auto p = make_shared<TaPercentile>();
    p->setParam<int>("n", n);
    p->setParam<double>("percentile", percentile);
    return Indicator(p);
}

} /* namespace hku */
