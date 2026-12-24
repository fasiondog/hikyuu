/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-12-24
 *      Author: fasiondog
 */

#include "TaMaenv.h"
#include <ta-lib/ta_func.h>

#include "ta_retcode.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::TaMaenv)
#endif

namespace hku {

TaMaenv::TaMaenv() : IndicatorImp("TA_MAENV", 3) {
    setParam<int>("n", 20);
    setParam<double>("percent_up", 10.0);
    setParam<double>("percent_dn", 10.0);
    setParam<int>("matype", 0);
}

void TaMaenv::_checkParam(const string& name) const {
    if (name == "n") {
        HKU_ASSERT(getParam<int>(name) >= 1.0 && getParam<int>(name) <= 10000.0);
    }
    if (name == "percent_up") {
        HKU_ASSERT(getParam<double>(name) >= -30000000000000002158062836758597337088.0 &&
                   getParam<double>(name) <= 3.000000e+37);
    }
    if (name == "percent_dn") {
        HKU_ASSERT(getParam<double>(name) >= -30000000000000002158062836758597337088.0 &&
                   getParam<double>(name) <= 3.000000e+37);
    }
    if (name == "matype") {
        HKU_ASSERT(getParam<int>(name) >= 0.0 && getParam<int>(name) <= 15.0);
    }
}

void TaMaenv::_calculate(const Indicator& data) {
    size_t total = data.size();
    HKU_IF_RETURN(total == 0, void());

    int n = getParam<int>("n");
    double percent_up = getParam<double>("percent_up");
    double percent_dn = getParam<double>("percent_dn");
    int matype = getParam<int>("matype");
    int back = TA_MAENV_Lookback(n, percent_up, percent_dn, (TA_MAType)matype);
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
    auto* dst0 = this->data(0);
    auto* dst1 = this->data(1);
    auto* dst2 = this->data(2);

    int outBegIdx;
    int outNbElement;
    hku::checkTARetCode(
      TA_MAENV(m_discard, total - 1, src, n, percent_up, percent_dn, (TA_MAType)matype, &outBegIdx,
               &outNbElement, dst0 + m_discard, dst1 + m_discard, dst2 + m_discard),
      m_name);
    HKU_ASSERT((outBegIdx == m_discard) && (outBegIdx + outNbElement) <= total);
}

Indicator HKU_API TA_MAENV(int n, double percent_up, double percent_dn, int matype) {
    auto p = make_shared<TaMaenv>();
    p->setParam<int>("n", n);
    p->setParam<double>("percent_up", percent_up);
    p->setParam<double>("percent_dn", percent_dn);
    p->setParam<int>("matype", matype);
    return Indicator(p);
}

} /* namespace hku */
