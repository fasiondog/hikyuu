/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#include "TaPercentb.h"
#include <ta-lib/ta_func.h>

#include "ta_retcode.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::TaPercentb)
#endif

namespace hku {

TaPercentb::TaPercentb() : IndicatorImp("TA_PERCENTB", 1) {
    setParam<int>("n", 20);
    setParam<double>("nbdevup", 2.0);
    setParam<double>("nbdevdn", 2.0);
    setParam<int>("matype", 0);
}

void TaPercentb::_checkParam(const string& name) const {
    if (name == "n") {
        HKU_ASSERT(getParam<int>(name) >= 2.0 && getParam<int>(name) <= 10000.0);
    }
    if (name == "nbdevup") {
        HKU_ASSERT(getParam<double>(name) >= -30000000000000002158062836758597337088.0 &&
                   getParam<double>(name) <= 3.000000e+37);
    }
    if (name == "nbdevdn") {
        HKU_ASSERT(getParam<double>(name) >= -30000000000000002158062836758597337088.0 &&
                   getParam<double>(name) <= 3.000000e+37);
    }
    if (name == "matype") {
        HKU_ASSERT(getParam<int>(name) >= 0.0 && getParam<int>(name) <= 15.0);
    }
}

void TaPercentb::_calculate(const Indicator& data) {
    size_t total = data.size();
    HKU_IF_RETURN(total == 0, void());

    int n = getParam<int>("n");
    double nbdevup = getParam<double>("nbdevup");
    double nbdevdn = getParam<double>("nbdevdn");
    int matype = getParam<int>("matype");
    int back = TA_PERCENTB_Lookback(n, nbdevup, nbdevdn, (TA_MAType)matype);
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
    hku::checkTARetCode(TA_PERCENTB(m_discard, total - 1, src, n, nbdevup, nbdevdn,
                                    (TA_MAType)matype, &outBegIdx, &outNbElement, dst0 + m_discard),
                        m_name);
    HKU_ASSERT((outBegIdx == m_discard) && (outBegIdx + outNbElement) <= total);
}

Indicator HKU_API TA_PERCENTB(int n, double nbdevup, double nbdevdn, int matype) {
    auto p = make_shared<TaPercentb>();
    p->setParam<int>("n", n);
    p->setParam<double>("nbdevup", nbdevup);
    p->setParam<double>("nbdevdn", nbdevdn);
    p->setParam<int>("matype", matype);
    return Indicator(p);
}

} /* namespace hku */
