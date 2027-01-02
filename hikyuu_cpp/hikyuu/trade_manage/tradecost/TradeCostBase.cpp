/*
 * TradeCostBase.cpp
 *
 *  Created on: 2013-2-13
 *      Author: fasiondog
 */

#include "TradeCostBase.h"
#include "hikyuu/StockTypeInfo.h"

static constexpr int CENT_PRECISION = 2;

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::TradeCostBase)
#endif

namespace hku {

HKU_API std::ostream& operator<<(std::ostream& os, const TradeCostBase& tc) {
    os << "TradeCostFunc(" << tc.name() << ", " << tc.getParameter() << ")";
    return os;
}

HKU_API std::ostream& operator<<(std::ostream& os, const TradeCostPtr& tc) {
    if (tc) {
        os << *tc;
    } else {
        os << "TradeCostFunc(NULL)";
    }
    return os;
}

TradeCostBase::TradeCostBase(const string& name) : m_name(name) {}

TradeCostBase::~TradeCostBase() {}

int TradeCostBase::_feePrecision(const Stock& stock) {
    switch (stock.type()) {
        case STOCKTYPE_A:
        case STOCKTYPE_GEM:
        case STOCKTYPE_START:
        case STOCKTYPE_A_BJ:
        case STOCKTYPE_ETF:
        case STOCKTYPE_FUND:
        case STOCKTYPE_B:
        case STOCKTYPE_ND:
        case STOCKTYPE_BOND:
        case 12:  // Futures: no STOCKTYPE_* macro defined for 12; fees settle in cents, not ticks
            return CENT_PRECISION;
        default:
            return stock.precision();
    }
}

void TradeCostBase::baseCheckParam(const string& name) const {}
void TradeCostBase::paramChanged() {}

TradeCostPtr TradeCostBase::clone() {
    TradeCostPtr result = _clone();
    TradeCostBase* p = result.get();
    // setParameter re-runs the param check so the clone rebuilds its derived state
    p->setParameter(m_params);
    p->m_name = m_name;
    p->m_is_python_object = m_is_python_object;
    return result;
}

} /* namespace hku */
