/*
 * MoneyManagerBase.h
 *
 *  Created on: 2013-3-3
 *      Author: fasiondog
 */

#pragma once
#ifndef MONEYMANAGERBASE_H_
#define MONEYMANAGERBASE_H_

#include "../../utilities/Parameter.h"
#include "../system/SystemPart.h"
#include "../environment/EnvironmentBase.h"
#include "../condition/ConditionBase.h"
#include "../../trade_manage/TradeManager.h"

namespace hku {

class AttributionRecorder;

/**
 * Base class of the money management (**single system/single security** form)
 * @details Responsibility: given the market data, price, risk and cash of a single instrument (its
 *          own account), it decides the buy/sell quantity. The portfolio-level fund allocation
 *          (L1/L2/L3) has been migrated to AllocateFundsBase (AF); the two no longer share the
 * class hierarchy, the parameter family or the allocation mode.
 * @ingroup MoneyManager
 */
class HKU_API MoneyManagerBase {
    PARAMETER_SUPPORT_WITH_CHECK

public:
    MoneyManagerBase();
    explicit MoneyManagerBase(const string& name);
    MoneyManagerBase(const MoneyManagerBase&) = default;
    virtual ~MoneyManagerBase();

    /** Get the name */
    const string& name() const {
        return m_name;
    }

    /** Set the name */
    void name(const string& name) {
        m_name = name;
    }

    /** Reset */
    void reset();

    /**
     * Set the trade account
     * @param tm the given trade account
     */
    void setTM(const TradeManagerPtr& tm) {
        m_tm = tm;
    }

    /**
     * Get the trade account
     * @return
     */
    TradeManagerPtr getTM() const {
        return m_tm;
    }

    /** Attach the runtime attribution recorder (not serialized) */
    void setAttributionRecorder(AttributionRecorder* recorder) {
        m_attribution_recorder = recorder;
    }

    /** Get the runtime attribution recorder */
    AttributionRecorder* getAttributionRecorder() const {
        return m_attribution_recorder;
    }

    /**
     * Set the market environment strategy (EV) of the owning system
     * @param ev the environment strategy, it may be null
     * @note Assigned by the system at run time, overwriting any previous value; the base only
     *       holds it for the subclass use
     */
    void setEV(const EnvironmentPtr& ev) {
        m_ev = ev;
    }

    /** Get the market environment strategy (may be null) */
    const EnvironmentPtr& getEV() const {
        return m_ev;
    }

    /**
     * Set the system valid condition (CN) of the owning system
     * @param cn the valid condition, it may be null
     * @note Assigned by the system at run time, overwriting any previous value; the base only
     *       holds it for the subclass use
     * @note Unlike the EV, the CN is not driven by the MM: the system pushes the trading object and
     *       the TM/SG into that instance. Without a system, isValid is always false
     */
    void setCN(const ConditionPtr& cn) {
        m_cn = cn;
    }

    /** Get the system valid condition (may be null) */
    const ConditionPtr& getCN() const {
        return m_cn;
    }

    /** Set the query condition */
    void setQuery(const KQuery& query) {
        m_query = query;
    }

    /** Get the K-line type of the trade */
    const KQuery& getQuery() const {
        return m_query;
    }

    typedef shared_ptr<MoneyManagerBase> MoneyManagerPtr;
    /** Clone operation */
    MoneyManagerPtr clone();

    /** Receive the actual trade change situation */
    void buyNotify(const TradeRecord& tr);

    /** Interface for the subclass to receive the actual trade change situation; it generally needs
     *  to be overloaded only when there are multiple position increases and decreases */
    virtual void _buyNotify(const TradeRecord&) {}

    /** Receive the actual trade change situation */
    void sellNotify(const TradeRecord& tr);

    /** Interface for the subclass to receive the actual trade change situation; it generally needs
     *  to be overloaded only when there are multiple position increases and decreases */
    virtual void _sellNotify(const TradeRecord&) {}

    /**
     * Get the quantity of the given trading object that can be sold
     * @param datetime trade date
     * @param stock the trading object
     * @param price trade price
     * @param risk the risk taken by the new trade; if it is 0, it means the whole loss, i.e. the
     *             market value drops to 0 yuan
     * @param from signal source
     * @note The default implementation returns MAX_DOUBLE, i.e. selling everything; this interface
     * is needed only for the multiple position reductions
     * @note When the risk is not positive (NaN included, i.e. the price has reached or fallen
     * below the stop loss price), the MMs which do not support multi-trading will liquidate the
     * whole position directly (return MAX_DOUBLE), otherwise the subclass _getSellNumber is left
     * to decide
     * @note A finite size is capped at maxTradeNumber; it is not aligned to minTradeNumber,
     * because a dividend or a stock gift may leave an odd lot
     */
    double getSellNumber(const Datetime& datetime, const Stock& stock, price_t price, price_t risk,
                         SystemPart from);

    /**
     * Get the quantity of the given trading object that can be short sold
     * @param datetime trade date
     * @param stock the trading object
     * @param price trade price
     * @param risk the per-share risk (stop-loss price - trade price); the short stop-loss is above
     *             the entry, so a valid risk is positive
     * @param from signal source
     * @note When the risk is not positive (NaN included, i.e. the price has reached or risen
     * above the stop loss price), the order is rejected and 0 is returned, otherwise the subclass
     * _getSellShortNumber is left to decide
     */
    double getSellShortNumber(const Datetime& datetime, const Stock& stock, price_t price,
                              price_t risk, SystemPart from);

    /**
     * Get the buy quantity to cover the short position of the given trading object
     * @param datetime trade date
     * @param stock the trading object
     * @param price trade price
     * @param risk the per-share risk (stop-loss price - trade price)
     * @param from signal source
     * @note When the risk is not positive (NaN included, i.e. the price has reached or risen
     * above the stop loss price), the MMs which do not support multi-trading will cover the whole
     * position directly (return MAX_DOUBLE), otherwise the subclass _getBuyShortNumber is left
     * to decide
     */
    double getBuyShortNumber(const Datetime& datetime, const Stock& stock, price_t price,
                             price_t risk, SystemPart from);

    /**
     * Get the quantity of the given trading object that can be bought
     * @param datetime trade date
     * @param stock the trading object
     * @param price trade price
     * @param from signal source
     * @param risk the per-share risk taken by the trade; it must be positive, a non-positive value
     *             (NaN included) is rejected and 0 is returned
     */
    double getBuyNumber(const Datetime& datetime, const Stock& stock, price_t price, price_t risk,
                        SystemPart from);

    /** Current number of the buy trades; it counts the consecutive buys and is reset to 0 once a
     *  sell is received */
    size_t currentBuyCount(const Stock&) const;

    /** Current number of the sell trades; it counts the consecutive sells and is reset to 0 once a
     *  buy is received */
    size_t currentSellCount(const Stock&) const;

    virtual double _getBuyNumber(const Datetime& datetime, const Stock& stock, price_t price,
                                 price_t risk, SystemPart from) = 0;

    virtual double _getSellNumber(const Datetime& datetime, const Stock& stock, price_t price,
                                  price_t risk, SystemPart from);

    virtual double _getSellShortNumber(const Datetime& datetime, const Stock& stock, price_t price,
                                       price_t risk, SystemPart from);

    virtual double _getBuyShortNumber(const Datetime& datetime, const Stock& stock, price_t price,
                                      price_t risk, SystemPart from);

    // The shares bought within the last n trading days (the "t_plus_n" lock); the expired entries
    // are dropped on the way
    double _getTplusLockedNumber(const Datetime& datetime, const Stock& stock);

    // Drop the entries that have passed n trading days from the T+n cache
    void _trimTplusCache(std::vector<std::pair<Datetime, double>>& entries, const Datetime& today,
                         int n);

    // Cap a sell size (the MAX_DOUBLE "sell everything" sentinel included) at the holding minus
    // the T+n locked part; 0 when nothing is sellable, n unchanged when the rule is off
    double _capSellNumber(const Datetime& datetime, const Stock& stock, double n);

    // Whether the query is on the daily KType or above (bar period >= one day), where the T+n
    // rule is skipped
    bool _isDailyOrAboveQuery() const;

    /** Subclass reset interface */
    virtual void _reset() {}

    /** Interface for the subclass to clone its private variables */
    virtual MoneyManagerPtr _clone() = 0;

    bool isPythonObject() const noexcept {
        return m_is_python_object;
    }

    /** Whether this component or any part it holds is defined in Python; overrides may recurse */
    virtual bool hasPythonPart() const noexcept {
        return m_is_python_object || (m_tm && m_tm->hasPythonPart()) ||
               (m_ev && m_ev->hasPythonPart()) || (m_cn && m_cn->hasPythonPart());
    }

    /** Whether the MM supports multiple position building/reducing (the capability flag assigned
     *  by the subclass constructor) */
    bool isSupportMultBuySell() const noexcept {
        return m_support_mult_buy_sell;
    }

protected:
    string m_name;
    KQuery m_query;
    TradeManagerPtr m_tm;
    AttributionRecorder* m_attribution_recorder{nullptr};  // runtime only, not serialized
    // Assigned by the owning system at run time (System::readyForRun), not serialized; with
    // shared_mm the last system to run decides them
    EnvironmentPtr m_ev;
    ConditionPtr m_cn;
    unordered_map<Stock, std::pair<size_t, size_t>> m_buy_sell_counts;
    // Not thread-safe when shared_mm=true (multiple Systems mutate the same map concurrently)
    // The T+n cache of the long buy fills (the "t_plus_n" parameter), aggregated per buy date per
    // stock and aged by the trading days; not serialized (rebuilt by the notifications on the
    // next run)
    unordered_map<Stock, std::vector<std::pair<Datetime, double>>> m_tplus_buys;
    // Whether the subclass supports multi-trading (multiple position building/reducing); it is a
    // class capability which is assigned directly by the subclass constructor and not serialized
    bool m_support_mult_buy_sell{false};
    bool m_is_python_object{false};

//============================================
// Serialization support
//============================================
#if HKU_SUPPORT_SERIALIZATION
private:
    friend class boost::serialization::access;
    template <class Archive>
    void save(Archive& ar, const unsigned int version) const {
        ar& BOOST_SERIALIZATION_NVP(m_name);
        ar& BOOST_SERIALIZATION_NVP(m_params);
        ar& BOOST_SERIALIZATION_NVP(m_is_python_object);
        // m_mode has been migrated to AllocateFundsBase (portfolio-level allocation), it is no
        // longer saved.
        // m_query, m_tm, m_ev and m_cn are assigned when the system runs, not serialized
        // ar & BOOST_SERIALIZATION_NVP(m_query);
        // ar & BOOST_SERIALIZATION_NVP(m_tm);
        // ar & BOOST_SERIALIZATION_NVP(m_ev);
        // ar & BOOST_SERIALIZATION_NVP(m_cn);
    }

    template <class Archive>
    void load(Archive& ar, const unsigned int version) {
        ar& BOOST_SERIALIZATION_NVP(m_name);
        ar& BOOST_SERIALIZATION_NVP(m_params);
        ar& BOOST_SERIALIZATION_NVP(m_is_python_object);
        if (version < 1) {
            // m_mode was at this position in the old archives (the
            // portfolio-level allocation mode), it is discarded after being read.
            string legacy_mode = "A";
            ar& boost::serialization::make_nvp("m_mode", legacy_mode);
        }
    }

    BOOST_SERIALIZATION_SPLIT_MEMBER()
#endif /* HKU_SUPPORT_SERIALIZATION */
};

#if HKU_SUPPORT_SERIALIZATION
BOOST_SERIALIZATION_ASSUME_ABSTRACT(MoneyManagerBase)
#endif

#if HKU_SUPPORT_SERIALIZATION
/**
 * For an inheriting subclass without private variables, this macro can be used directly for the
 * serialization
 * @code
 * class Drived: public MoneyManagerBase {
 *     MONEY_MANAGER_NO_PRIVATE_MEMBER_SERIALIZATION
 *
 * public:
 *     Drived();
 *     ...
 * };
 * @endcode
 * @ingroup MoneyManager
 */
#define MONEY_MANAGER_NO_PRIVATE_MEMBER_SERIALIZATION              \
private:                                                           \
    friend class boost::serialization::access;                     \
    template <class Archive>                                       \
    void serialize(Archive& ar, const unsigned int version) {      \
        ar& BOOST_SERIALIZATION_BASE_OBJECT_NVP(MoneyManagerBase); \
    }
#else
#define MONEY_MANAGER_NO_PRIVATE_MEMBER_SERIALIZATION
#endif

/**
 * Client programs should all use this pointer type
 * @ingroup MoneyManager
 */
typedef shared_ptr<MoneyManagerBase> MoneyManagerPtr;
typedef shared_ptr<MoneyManagerBase> MMPtr;

#define MONEY_MANAGER_IMP(classname)                                                          \
public:                                                                                       \
    virtual MoneyManagerPtr _clone() override {                                               \
        return std::make_shared<classname>();                                                 \
    }                                                                                         \
    virtual double _getBuyNumber(const Datetime& datetime, const Stock& stock, price_t price, \
                                 price_t risk, SystemPart from) override;

HKU_API std::ostream& operator<<(std::ostream&, const MoneyManagerBase&);
HKU_API std::ostream& operator<<(std::ostream&, const MoneyManagerPtr&);

} /* namespace hku */

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_VERSION(::hku::MoneyManagerBase, 1)
#endif

#if FMT_VERSION >= 90000
template <>
struct fmt::formatter<hku::MoneyManagerBase> : ostream_formatter {};

template <>
struct fmt::formatter<hku::MoneyManagerPtr> : ostream_formatter {};
#endif

#endif /* MONEYMANAGERBASE_H_ */
