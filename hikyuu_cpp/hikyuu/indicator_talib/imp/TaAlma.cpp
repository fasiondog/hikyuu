/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#include "TaAlma.h"
#include <ta-lib/ta_func.h>

#include "ta_retcode.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::TaAlma)
#endif

namespace hku {

TaAlma::TaAlma() : IndicatorImp("TA_ALMA", 1) {
    setParam<int>("n", 9);
    setParam<double>("sigma", 6.0);
    setParam<double>("offset", 0.85);
}

void TaAlma::_checkParam(const string& name) const {
    if (name == "n") {
        HKU_ASSERT(getParam<int>(name) >= 1.0 && getParam<int>(name) <= 100000.0);
    }
    if (name == "sigma") {
        HKU_ASSERT(getParam<double>(name) >= 0.01 && getParam<double>(name) <= 3.000000e+37);
    }
    if (name == "offset") {
        HKU_ASSERT(getParam<double>(name) >= 0.0 && getParam<double>(name) <= 1.0);
    }
}

void TaAlma::_calculate(const Indicator& data) {
    size_t total = data.size();
    HKU_IF_RETURN(total == 0, void());

    int n = getParam<int>("n");
    double sigma = getParam<double>("sigma");
    double offset = getParam<double>("offset");
    int back = TA_ALMA_Lookback(n, sigma, offset);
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
    hku::checkTARetCode(TA_ALMA(m_discard, total - 1, src, n, sigma, offset, &outBegIdx,
                                &outNbElement, dst0 + m_discard),
                        m_name);
    HKU_ASSERT((outBegIdx == m_discard) && (outBegIdx + outNbElement) <= total);
}

Indicator HKU_API TA_ALMA(int n, double sigma, double offset) {
    auto p = make_shared<TaAlma>();
    p->setParam<int>("n", n);
    p->setParam<double>("sigma", sigma);
    p->setParam<double>("offset", offset);
    return Indicator(p);
}

} /* namespace hku */
