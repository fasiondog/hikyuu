/*
 *  Copyright (c) 2024 hikyuu.org
 *
 *  Created on: 2024-09-13
 *      Author: fasiondog
 *
 *  Recursive combination refactoring: the aggregate trading system (portfolio backtesting)
 *  Three modes (A/B/C) + arbitrary nesting + AF L1/L2/L3 + rebalancing cycle + hierarchy path.
 */

#include "MultiSystem.h"

#include <algorithm>
#include <map>
#include <cmath>
#include <set>
#include <unordered_map>
#include <tuple>
#include <vector>

#include "../../selector/SelectorBase.h"
#include "../../../utilities/arithmetic.h"
#include "../../../StockManager.h"
#include "../../../plugin/interface/AttributionRecorderInterface.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::MultiSystem)
#endif

namespace hku {

// The member trading-object bar look-ups (defined with the lag visibility helpers)
static size_t barPosAt(const KData& to, const Datetime& date);

// Void the queued delayed entries of a member tree: after a forced exit the entry intent is
// void, while the queued exits are kept because they only cut risk (see
// System::_dropPendingEntries)
static void dropMemberEntryRequests(const SystemPtr& sys) {
    if (!sys) {
        return;
    }
    sys->clearDelayBuyRequest();
    sys->clearDelaySellRequest();
    for (auto& sub : sys->getSubSystemList()) {
        dropMemberEntryRequests(sub);
    }
}

MultiSystem::MultiSystem() : System() {
    _initAxisParam();
    // The default MM of the aggregate parent system is mode A (signal aggregation, the base
    // allocate implements the equal weight allocation)
    if (!getMM()) {
        setMM(MM_Nothing());
    }
}

MultiSystem::MultiSystem(const string& name) : System(name) {
    _initAxisParam();
    if (!getMM()) {
        setMM(MM_Nothing());
    }
}

MultiSystem::MultiSystem(const SystemPtr& sys) : m_sys_list(sys ? SystemList{sys} : SystemList{}) {
    _initAxisParam();
    if (!getMM()) {
        setMM(MM_Nothing());
    }
}

MultiSystem::MultiSystem(const SystemList& sys_list, const string& name)
: System(name), m_sys_list(sys_list) {
    _initAxisParam();
    if (!getMM()) {
        setMM(MM_Nothing());
    }
}

void MultiSystem::_initAxisParam() {
    setParam<string>("axis_mode", "kdata");
    // Aligned with the master PF adjust_mode / delay_to_trading_day
    setParam<string>("adjust_mode", "query");
    setParam<bool>("delay_to_trading_day", true);
    // Snapshotted into the run-time switches at readyForRun
    setParam<int>("adjust_cycle", 1);
    setParam<bool>("trade_on_close", true);
    setParam<bool>("sell_at_not_selected", false);
    setParam<bool>("keep_watch_force_sell", false);
    setParam<bool>("auto_checkin", false);
}

void MultiSystem::_refreshRunConfig() {
    int cycle = getAdjustCycle();
    if (cycle <= 0) {
        HKU_WARN("Invalid adjust_cycle {} (<=0), treated as 1! [{}]", cycle, name());
        cycle = 1;
        m_params.set<int>("adjust_cycle", cycle);
    }
    string mode = getAdjustMode();
    string fixed = mode;
    to_lower(fixed);
    if (fixed != mode) {
        m_params.set<string>("adjust_mode", fixed);
    }
    const bool delay = getDelayToTradingDay();
    if (cycle != m_adjust_cycle || fixed != m_adjust_mode || delay != m_delay_to_trading_day) {
        m_adjust_cycle = cycle;
        m_adjust_mode = fixed;
        m_delay_to_trading_day = delay;
        _clearCycleDates();
        m_adjust_cycle_warned = false;
    }
    m_trade_on_close = getTradeOnClose();
    m_sell_at_not_selected = getSellAtNotSelected();
    m_keep_watch_force_sell = getKeepWatchForceSell();
    m_auto_checkin = getAutoCheckin();
    if (!m_adjust_cycle_warned) {
        m_adjust_cycle_warned = true;
        _warnAdjustCycleOutOfRange();
    }
}

void MultiSystem::_checkParam(const string& name) const {
    // Only the fully illegal values are rejected here; the clamping/normalization and the
    // derived state reset belong to the run-time preparation (_refreshRunConfig)
    if (name == "adjust_cycle") {
        HKU_ASSERT(getParam<int>("adjust_cycle") >= 0);
    } else if (name == "adjust_mode") {
        string mode = getParam<string>("adjust_mode");
        to_lower(mode);
        HKU_CHECK(mode == "query" || mode == "day" || mode == "week" || mode == "month" ||
                    mode == "quarter" || mode == "year",
                  "Invalid adjust_mode: {}! only query/day/week/month/quarter/year supported",
                  getParam<string>("adjust_mode"));
    } else if (name == "axis_mode") {
        string mode = getParam<string>("axis_mode");
        HKU_CHECK(mode == "kdata" || mode == "calendar",
                  "Invalid axis_mode: {}! only \"kdata\" / \"calendar\" supported", mode);
    }
}

void MultiSystem::setMode(const string& mode) {
    string m = mode;
    to_upper(m);
    if (m != "A" && m != "B" && m != "C") {
        HKU_WARN("Invalid mode: {}, only \"A\"/\"B\"/\"C\" supported, fallback to \"A\"! [{}]",
                 mode, name());
        m = "A";
    }
    if (m != m_mode) {
        // The account form of the sub-systems follows the mode (a shadow account in A/B, the
        // shared real account in C) and so does the mode C pool: a mode change must recreate them
        // on the next readyForRun, otherwise the sub-systems would keep the account form of the
        // previous mode (e.g. trading directly on the real account after switching C -> A)
        m_shadow_sys.clear();
        m_running_set.clear();
        m_running_order.clear();
        m_force_sell_list.clear();
        _clearCycleDates();
    }
    m_mode = m;
}

bool MultiSystem::_subtreeHasNetShort(const SystemPtr& sys) {
    if (!sys) {
        return false;
    }
    // The node's own book (a nested aggregate holds on its own shadow account) ...
    TMPtr tm = sys->getTM();
    if (tm) {
        for (const auto& pos : tm->getShortPositionList()) {
            if (!pos.stock.isNull() && pos.number > 0.0) {
                return true;
            }
        }
    }
    // ... plus the recursive leaves: a nested aggregate has an empty getStock(), so a direct
    // getShortPosition(stock) check would never fire on it
    if (auto* ms = dynamic_cast<MultiSystem*>(sys.get())) {
        for (auto& s : ms->m_sys_list) {
            if (_subtreeHasNetShort(s)) {
                return true;
            }
        }
    }
    return false;
}

bool MultiSystem::_subtreeContains(const SystemPtr& candidate, System* target) {
    if (!candidate || !target) {
        return false;
    }
    if (candidate.get() == target) {
        return true;
    }
    if (auto* ms = dynamic_cast<MultiSystem*>(candidate.get())) {
        for (auto& s : ms->m_sys_list) {
            if (_subtreeContains(s, target)) {
                return true;
            }
        }
    }
    return false;
}

bool MultiSystem::hasPythonPart() const {
    return System::hasPythonPart() || (m_se && m_se->hasPythonPart()) ||
           (m_af && m_af->hasPythonPart());
}

void MultiSystem::add(const SystemPtr& sys) {
    HKU_WARN_IF_RETURN(!sys, void(), "Null subsystem!");
    HKU_WARN_IF_RETURN(_subtreeContains(sys, this), void(), "Cyclic reference detected! {}",
                       name());
    for (auto& s : m_sys_list) {
        if (s.get() == sys.get()) {
            HKU_WARN("Subsystem already exists, ignored! {}", name());
            return;
        }
    }
    m_sys_list.push_back(sys);
    m_sub_index[sys.get()] = m_sys_list.size() - 1;
}

void MultiSystem::_syncEvQuery(const KQuery& query) {
    if (m_ev) {
        m_ev->setQuery(query);  // The same query is a no-op
    }
}

void MultiSystem::readyForRun() {
    HKU_CHECK(m_tm, "Not setTradeManager! {}", name());
    // MultiSystem overrides readyForRun without delegating to System::readyForRun, so the two
    // margin-trading switches have to be applied to the parent TM here. A system that leaves them
    // off must not silently disable the account the caller configured (the System convention):
    // wiping the account switch drops the mode A negative net targets back to zero.
    const bool sys_borrow_cash = getParam<bool>("support_borrow_cash");
    const bool tm_borrow_cash = m_tm->tryGetParam<bool>("support_borrow_cash", false);
    HKU_WARN_IF(!sys_borrow_cash && tm_borrow_cash,
                "{} support_borrow_cash=False would disable the financing of the trade manager, "
                "the account keeps it enabled!",
                name());
    m_tm->setParam<bool>("support_borrow_cash", sys_borrow_cash || tm_borrow_cash);

    const bool sys_borrow_stock = getParam<bool>("support_borrow_stock");
    const bool tm_borrow_stock = m_tm->tryGetParam<bool>("support_borrow_stock", false);
    HKU_WARN_IF(!sys_borrow_stock && tm_borrow_stock,
                "{} support_borrow_stock=False would disable the securities lending of the trade "
                "manager, the account keeps it enabled!",
                name());
    m_tm->setParam<bool>("support_borrow_stock", sys_borrow_stock || tm_borrow_stock);
    // The SE-provided prototypes are materialized here as well, so that an aggregate configured
    // only with an SE can be prepared for running (the legacy Portfolio usage and the live trading
    // entry, which calls readyForRun before the first run)
    _adoptSEProtos();
    HKU_CHECK(!m_sys_list.empty(), "No subsystem specified! {}", name());
    _rebuildMemberStockMap();

    _refreshRunConfig();

    // The EV belongs to the aggregate system: assigned to the AF unconditionally, while the parent
    // itself does not gate on it (an AF subclass implements the total position control). The run
    // query is pushed at the run entry (see _syncEvQuery), readyForRun may precede any KData.
    if (m_af) {
        m_af->setEV(m_ev);
    }

    // The rebalancing days are the run-level input of the cycle signals: push the days declared by
    // _runAxis down BEFORE the sub-system trading objects are (re)calculated. The entries without a
    // precomputed axis (runMoment* / intraday live / nested) declare each day at the close stage
    _injectCycleDates();

    // The aggregate form does not validate its own single-security parts such as SG/MM/ST (they
    // belong to every sub-system); it only prepares the running environment, the sub-system parts
    // are completed by the readyForRun of every sub-system in the validation loop.
    // Rebuild the O(1) slot index (the list constructors bypass add()); NOTE: the close-day
    // counter is deliberately NOT reset here -- this runs on every live replay day as well, and
    // resetting it would turn every day into a rebalancing day (the counter restarts only via
    // reset / forceResetAll, see _reset).
    m_sub_index.clear();
    for (size_t i = 0; i < m_sys_list.size(); ++i) {
        m_sub_index[m_sys_list[i].get()] = i;
    }
    if (m_path.empty()) {
        m_path = name();
    }

    // The account form of the sub-systems is decided by the running mode: mode A gives a fixed
    // shadow account, mode B gives a quota account starting from zero (both isolated from the real
    // funds of the parent); mode C shares the real account of the parent itself, so no shadow
    // account is created at all. The sub-systems keep their own
    // SG/MM/EV/CN/ST/TP/PG/SP (the strategies of their own independent securities).
    const bool mode_c = (getMode() == "C");
    for (auto& sys : m_sys_list) {
        if (mode_c) {
            // Mode C (the legacy Portfolio behavior): the sub-system trades directly on the real
            // account of the parent and is sized by its own MM.
            // @note shared_tm can only be set here, after the sub-systems have been adopted:
            //       SelectorBase::addStock rejects a prototype carrying shared_tm, so it must not
            //       be set earlier at the factory / the SE construction stage.
            sys->setTM(m_tm);
            // Restore the delay mapping of the legacy Portfolio: when the rebalancing is executed
            // at the close the orders of the sub-systems must not be delayed, otherwise the delayed
            // requests get dropped by the SE buy gate on the next rebalancing day (the reason why
            // the refactored engine produced no trade at all for the existing strategies).
            // Only a changed value is written: setParam always notifies and would invalidate the
            // component cache on every live replay day
            const bool delay = !m_trade_on_close;
            if (!sys->tryGetParam<bool>("shared_tm", false)) {
                sys->setParam<bool>("shared_tm", true);
            }
            if (sys->tryGetParam<bool>("buy_delay", false) != delay) {
                sys->setParam<bool>("buy_delay", delay);
            }
            if (sys->tryGetParam<bool>("sell_delay", false) != delay) {
                sys->setParam<bool>("sell_delay", delay);
            }
        } else {
            // The shadow account is created only once: re-creating it would wipe the sub-account
            // state of the reset=false live replay (the pending delayed requests, the mode B quota)
            // Mode B (master SimplePortfolio compatibility): the sub-account starts from zero and
            // is injected with the exact quota on every rebalancing day (the cost function follows
            // the parent account, so the shadow book keeps in step with the parent trades). The
            // quota cash is virtual: the injections never take the money out of the parent TM.
            // Mode A (signal aggregation): the fixed shadow cash (pure signal source).
            if (!m_shadow_sys.count(sys.get())) {
                price_t init_cash = (getMode() == "B") ? 0.0 : m_sub_init_cash;
                TMPtr sub_tm = crtTM(m_tm->initDatetime(), init_cash, m_tm->costFunc(), "TM_SUB");
                // The shadow book must share the parent account's currency convention: its
                // suggestions are consumed as account-currency ratios by the parent account
                string rates = m_tm->tryGetParam<string>("currency_rates", "");
                if (!rates.empty()) {
                    sub_tm->setParam<string>("currency_rates", rates);
                }
                sys->setTM(sub_tm);
                m_shadow_sys.insert(sys.get());
            }
            if (sys->tryGetParam<bool>("shared_tm", false)) {
                sys->setParam<bool>("shared_tm", false);
            }
        }
        if (sys->getAggregateOwner() && sys->getAggregateOwner() != this &&
            !m_multi_parent_warned) {
            m_multi_parent_warned = true;
            HKU_WARN(
              "Sub-system {} is already driven by another aggregate; its account is "
              "re-parented to {} and the other aggregate will keep driving it too!",
              sys->name(), name());
        }
        sys->setAggregateOwner(this);
        // The hierarchy path is written recursively
        sys->setPath(m_path + "/" + sys->name());
        if (sys->isComposite()) {
            // A nested aggregate has no instrument of its own and its own run() is never called on
            // that path (the parent drives it bar by bar), so it inherits the driving KData of the
            // parent: otherwise its price queries and its own SE would be left with no time axis at
            // all and the nested layer could never trade
            auto inner = std::dynamic_pointer_cast<MultiSystem>(sys);
            if (inner && !m_kdata.empty() && inner->m_kdata != m_kdata) {
                inner->m_kdata = m_kdata;
                inner->m_kdata_cache.clear();
                inner->m_kdata_cache_mark = Datetime();
                // A nested layer never runs its own _runAxis, so align its EV query here
                inner->_syncEvQuery(m_kdata.getQuery());
            }
        } else if (sys->getTO().empty()) {
            // master compatibility: when the sub-system has no trading object but its instrument is
            // set, build the TO with the query of this run (SimplePortfolio did the same for the
            // real systems cloned from the proto systems)
            Stock stk = sys->getStock();
            if (!stk.isNull() && !m_kdata.empty()) {
                sys->setTO(stk.getKData(m_kdata.getQuery()));
            } else {
                HKU_WARN("Subsystem {} has no trading object (setTO), it will run with no trades!",
                         sys->name());
            }
        } else {
            // The reset clears the internal state of the SG and other components, so the TO must
            // be reset to trigger the components to recalculate with the current TO (when
            // reset=false is replayed in live trading, it short-circuits via m_calculated and
            // causes no repeated overhead)
            sys->setTO(sys->getTO());
        }
        sys->readyForRun();
    }

    // Notify SE of the actually running system list and start its calculation. Apart from _runAxis
    // this is also needed here: an aggregate driven by its parent (the nesting case) never runs its
    // own _runAxis, so its SE would never learn its sub-systems and nothing would ever be admitted.
    // The internal m_calculated + query guard makes the repeated call free of cost.
    if (m_se && !m_sys_list.empty() && !m_kdata.empty()) {
        m_se->calculate(m_sys_list, m_kdata.getQuery());
    }
}

void MultiSystem::_reset() {
    for (auto& sys : m_sys_list) {
        sys->reset();
    }
    m_trade_list.clear();
    m_buyRequestList.clear();
    m_sellRequestList.clear();
    m_sellShortRequestList.clear();
    m_buyShortRequestList.clear();
    m_last_suggestions.clear();
    m_open_trades.clear();
    m_sub_funds_before.clear();
    m_adjust_turnover.clear();
    m_open_pending_suggestions.clear();
    m_open_pending_date = Datetime();
    m_open_pending_assets = 0.0;
    m_open_pending_retry = false;
    m_open_pending_adjust = false;
    m_pending_calibration.clear();
    m_pending_calibration_date = Datetime();
    m_pending_calibration_assets = 0.0;
    m_open_trades_date = Datetime();
    m_kdata_cache.clear();
    m_kdata_cache_mark = Datetime();
    // The lag visibility runtime states restart with a fresh run
    m_last_driven_bar.clear();
    m_member_drive_cache.clear();
    m_axis_history.clear();
    m_member_lag.clear();
    // The one-shot notices must become visible again after a reset: the risks they report
    // (truncated injection, dropped pending batch, skipped net-short calibration) still apply
    m_open_pending_notified = false;
    m_inject_truncated_notified = false;
    m_short_reduce_warned = false;
    m_short_inject_warned = false;
    m_cover_cash_warned = false;
    m_no_se_cycle_warned = false;
    m_axis_rollback_warned = false;
    // mode C: the running pool and the force-sell pool are runtime states, dropped on reset
    m_running_set.clear();
    m_running_order.clear();
    m_force_sell_list.clear();
    // The rebalancing cycle restarts with a fresh run; kept across the live reset=false replays
    m_close_day_index = 0;
    m_last_close_date = Datetime();
    m_last_adjust_period = Datetime();
    m_last_sampled_date = Datetime();
    m_external_quota = 0.0;
    m_external_quota_set = false;
    m_external_delegate_notified = false;
    m_external_quota_capped_notified = false;
    m_multi_parent_warned = false;
    m_not_ready_warned = false;
    m_pending_calibration_retry = false;
    m_cycle_dates.clear();
    if (m_se) {
        // Drop the cached selection only: the prototypes and their bindings stay valid
        m_se->invalidateCache();
    }
}

void MultiSystem::_forceResetAll() {
    // The instrument of a sub-system is the topology handed over by the parent / the SE, not the
    // running state; the full reset below wipes it, so snapshot it first and restore it after,
    // otherwise a resetAll run silently degrades into "no trades"
    std::vector<Stock> sub_stocks;
    sub_stocks.reserve(m_sys_list.size());
    for (auto& sys : m_sys_list) {
        sub_stocks.push_back(sys->getStock());
    }

    for (auto& sys : m_sys_list) {
        sys->forceResetAll();
    }
    m_trade_list.clear();
    m_buyRequestList.clear();
    m_sellRequestList.clear();
    m_sellShortRequestList.clear();
    m_buyShortRequestList.clear();
    m_last_suggestions.clear();
    m_open_trades.clear();
    m_sub_funds_before.clear();
    m_adjust_turnover.clear();
    m_open_pending_suggestions.clear();
    m_open_pending_date = Datetime();
    m_open_pending_assets = 0.0;
    m_open_pending_retry = false;
    m_open_pending_adjust = false;
    m_pending_calibration.clear();
    m_pending_calibration_date = Datetime();
    m_pending_calibration_assets = 0.0;
    m_open_trades_date = Datetime();
    m_kdata_cache.clear();
    m_kdata_cache_mark = Datetime();
    // The lag visibility runtime states restart with a fresh run
    m_last_driven_bar.clear();
    m_member_drive_cache.clear();
    m_axis_history.clear();
    m_member_lag.clear();
    // The one-shot notices must become visible again after a full reset
    m_open_pending_notified = false;
    m_inject_truncated_notified = false;
    m_short_reduce_warned = false;
    m_short_inject_warned = false;
    m_cover_cash_warned = false;
    m_no_se_cycle_warned = false;
    m_axis_rollback_warned = false;
    // mode C: the running pool and the force-sell pool are runtime states, dropped on reset
    m_running_set.clear();
    m_running_order.clear();
    m_force_sell_list.clear();
    // The rebalancing cycle restarts with a fresh run; kept across the live reset=false replays
    m_close_day_index = 0;
    m_last_close_date = Datetime();
    m_last_adjust_period = Datetime();
    m_last_sampled_date = Datetime();
    m_external_quota = 0.0;
    m_external_quota_set = false;
    m_external_delegate_notified = false;
    m_external_quota_capped_notified = false;
    m_multi_parent_warned = false;
    m_not_ready_warned = false;
    m_pending_calibration_retry = false;
    m_cycle_dates.clear();
    if (m_se) {
        // Drop the cached selection only: the prototypes and their bindings stay valid
        m_se->invalidateCache();
    }

    // Restore the instruments and drop the stale trading objects: readyForRun rebuilds the TO
    // from the restored instrument with the query of the new run
    for (size_t i = 0; i < m_sys_list.size(); ++i) {
        if (sub_stocks[i].isNull()) {
            continue;
        }
        m_sys_list[i]->setTO(KData());
        m_sys_list[i]->setStock(sub_stocks[i]);
    }
}

SystemPtr MultiSystem::_clone() {
    auto ret = make_shared<MultiSystem>(name());

    // The prototypes adopted from the SE are the running systems themselves. The clone re-adopts
    // the prototypes of the cloned SE (the same instances, keeping the identity real==proto
    // binding), cloning the running list separately would create a second disjoint instance set
    // and the logical selector would silently select nothing on the clone
    std::unordered_map<System*, SYSPtr> cloned_protos;
    if (m_se) {
        ret->m_se = m_se->clone();
        const auto& old_protos = m_se->getProtoSystemList();
        const auto& new_protos = ret->m_se->getProtoSystemList();
        if (old_protos.size() == new_protos.size()) {
            for (size_t i = 0, total = old_protos.size(); i < total; i++) {
                cloned_protos[old_protos[i].get()] = new_protos[i];
            }
        } else {
            HKU_WARN("The prototype count of the cloned SE is inconsistent: {} != {}",
                     old_protos.size(), new_protos.size());
        }
    }

    for (auto& sys : m_sys_list) {
        auto iter = cloned_protos.find(sys.get());
        SystemPtr new_sys;
        if (iter != cloned_protos.end()) {
            new_sys = iter->second;
            ret->m_se->bindRealToProto(new_sys, new_sys);
        } else {
            new_sys = sys->clone();
        }
        ret->add(new_sys);
        if (m_shadow_sys.count(sys.get())) {
            ret->m_shadow_sys.insert(new_sys.get());
        }
    }

    ret->m_sub_init_cash = m_sub_init_cash;
    ret->m_mode = m_mode;            // The running mode is owned by the aggregate system itself
    ret->m_path = m_path;            // The hierarchy path is copied with the configuration
    ret->m_date_axis = m_date_axis;  // The fixed time axis is copied with the configuration (the
                                     // axis_mode parameter is copied by System::clone)
    ret->m_adjust_dates =
      m_adjust_dates;  // The external rebalancing day table is copied with the configuration
    if (getMM()) {
        ret->setMM(getMM()->clone());
    }
    // The AF does not hold the running mode any more (it is copied above with m_mode)
    if (m_af) {
        ret->setAF(m_af->clone());
    }
    // m_shadow_sys / m_running_set / m_running_order / m_force_sell_list / m_sub_index /
    // m_open_pending_suggestions / m_kdata_cache are the runtime states, not copied (the shadow
    // registry is rebuilt on the cloned children)
    return ret;
}

void MultiSystem::setDateAxis(const DatetimeList& dates) {
    m_date_axis = dates;
    _clearCycleDates();
}

void MultiSystem::clearDateAxis() {
    m_date_axis.clear();
    _clearCycleDates();
}

void MultiSystem::clearAdjustDates() {
    m_adjust_dates.clear();
    _clearCycleDates();
}

void MultiSystem::setAdjustDates(const DatetimeList& dates) {
    m_adjust_dates.clear();
    for (const auto& date : dates) {
        if (!date.isNull()) {
            m_adjust_dates.insert(date.startOfDay());
        }
    }
    _clearCycleDates();
}

void MultiSystem::_warnAdjustCycleOutOfRange() const {
    string mode = getAdjustMode();
    to_lower(mode);
    int max_days = 0;
    if (mode == "week") {
        // The week period starts on Monday: Saturday/Sunday are never driven
        max_days = 5;
    } else if (mode == "month") {
        max_days = 31;
    } else if (mode == "quarter") {
        max_days = 92;
    } else if (mode == "year") {
        max_days = 366;
    }
    HKU_IF_RETURN(max_days == 0, void());
    const int cycle = getAdjustCycle();
    HKU_IF_RETURN(cycle <= max_days, void());
    HKU_WARN(
      "adjust_cycle {} can never reach a driven day of the {} period (max {} calendar days), "
      "that mode never rebalances! [{}]",
      cycle, mode, max_days, name());
}

Datetime MultiSystem::_periodStart(const Datetime& date) const {
    string mode = m_adjust_mode;
    to_lower(mode);
    if (mode == "week") {
        return date.startOfWeek();
    }
    if (mode == "month") {
        return date.startOfMonth();
    }
    if (mode == "quarter") {
        return date.startOfQuarter();
    }
    if (mode == "year") {
        return date.startOfYear();
    }
    return Datetime();
}

void MultiSystem::_buildCycleDates(const DatetimeList& axis) {
    HKU_IF_RETURN(axis.empty(), void());

    // The rebalancing-day sequence: the explicit (setAdjustDates) table takes precedence; the
    // calendar modes use the same period rule as _isAdjustDate (with a local period cursor seeded
    // from m_last_adjust_period, so a live single-bar replay does not restart the period); the
    // other modes fall back to the close-day counting of m_adjust_cycle
    DatetimeList adjust_dates;
    if (!m_adjust_dates.empty()) {
        for (const auto& d : axis) {
            if (m_adjust_dates.find(d.startOfDay()) != m_adjust_dates.end()) {
                adjust_dates.emplace_back(d);
            }
        }
    } else if (!axis.empty() && !_periodStart(axis.front()).isNull()) {
        Datetime last_period = m_last_adjust_period;
        for (const auto& d : axis) {
            if (_isAdjustDateByPeriod(d, last_period)) {
                adjust_dates.emplace_back(d);
                last_period = _periodStart(d);
            }
        }
    } else {
        const size_t cycle = static_cast<size_t>(m_adjust_cycle > 0 ? m_adjust_cycle : 1);
        for (size_t i = 0, total = axis.size(); i < total; ++i) {
            if ((m_close_day_index + i) % cycle == 0) {
                adjust_dates.emplace_back(axis[i]);
            }
        }
    }

    // Merge with the days declared by the previous runs: the live replay keeps the history
    DatetimeList merged = m_cycle_dates;
    merged.insert(merged.end(), adjust_dates.begin(), adjust_dates.end());
    std::sort(merged.begin(), merged.end());
    merged.erase(std::unique(merged.begin(), merged.end()), merged.end());
    m_cycle_dates = std::move(merged);
}

void MultiSystem::_declareCycleDate(const Datetime& date) {
    // Mode C declares the cycle start day on admission instead (the legacy Portfolio behavior)
    HKU_IF_RETURN(getMode() == "C" || date.isNull(), void());
    // The days stay sorted: a bulk run declares the whole schedule in advance
    HKU_IF_RETURN(std::binary_search(m_cycle_dates.begin(), m_cycle_dates.end(), date), void());

    DatetimeList dates = m_cycle_dates;
    dates.push_back(date);
    std::sort(dates.begin(), dates.end());
    dates.erase(std::unique(dates.begin(), dates.end()), dates.end());
    HKU_IF_RETURN(dates == m_cycle_dates, void());

    m_cycle_dates = std::move(dates);
    _injectCycleDates();
}

void MultiSystem::_clearCycleDates() {
    // Mode C declares the cycle days on admission: they are entry events rather than a schedule and
    // a running sub-system never re-declares, so a configuration change must not retract them
    HKU_IF_RETURN(getMode() == "C", void());

    m_cycle_dates.clear();
    m_last_adjust_period = Datetime();
    // Retract the declared days from the sub-system signals: the whole list is replaced, so an
    // empty list clears them
    DatetimeList empty;
    for (auto& sys : m_sys_list) {
        auto sg = sys->getSG();
        if (sg) {
            sg->setCycleDates(empty);
        } else if (auto* inner = dynamic_cast<MultiSystem*>(sys.get())) {
            // A nested aggregate has no signal of its own, its cycle days live one level down
            inner->_clearCycleDates();
        }
    }
}

void MultiSystem::_injectCycleDates() {
    // Mode C declares the cycle start day on admission (the legacy Portfolio behavior), so the
    // whole run is not pushed down in advance. Only the cycle signals consume the days: skipping
    // the others avoids an extra full-range recalculation on every new declared day
    HKU_IF_RETURN(getMode() == "C" || m_cycle_dates.empty(), void());
    for (auto& sys : m_sys_list) {
        auto sg = sys->getSG();
        if (sg && sg->getParam<bool>("cycle")) {
            sg->setCycleDates(m_cycle_dates);
        } else if (auto* inner = dynamic_cast<MultiSystem*>(sys.get())) {
            // The parent is the scheduler of a nested aggregate (it never runs its own _runAxis)
            if (inner->getMode() != "C") {
                inner->m_cycle_dates = m_cycle_dates;
                inner->_injectCycleDates();
            }
        }
    }
}

Datetime MultiSystem::_getCycleEnd(const Datetime& date) const {
    for (const auto& d : m_cycle_dates) {
        if (d > date) {
            return d;
        }
    }
    return date + Days(1);
}

void MultiSystem::_reduceSubSystemToQuota(const SystemPtr& sys, const Datetime& date, price_t quota,
                                          KQuery::KType ktype, TradeRecordList& out_executed) {
    TMPtr sub_tm = sys->getTM();
    HKU_WARN_IF_RETURN(!sub_tm, void(), "Sub system has no trade manager! {}", sys->name());

    // Scaling a net-short book is not supported yet: covering consumes cash, which the
    // recycle-first order already withdrew. Warn and skip instead of mis-calibrating.
    if (_subtreeHasNetShort(sys)) {
        if (!m_short_reduce_warned) {
            m_short_reduce_warned = true;
            HKU_WARN("Net-short quota reduction is not supported yet (sub {}), skipped!",
                     sys->name());
        }
        return;
    }

    // The sub cash has been recycled before (trade_on_close=true), so the net assets measure the
    // holding value; with trade_on_close=false that recycle is skipped and the idle cash must be
    // excluded too. The sub legs, the net assets and the quantity basis all use the member-visible
    // time (see _subLegDate); the parent legs and their pricing stay at the axis day (decision 4)
    Datetime sub_date = _subLegDate(sys, date);
    FundsRecord funds = sub_tm->getFunds(sub_date, ktype);
    price_t sub_total = funds.net_assets();
    price_t reduce_base = m_trade_on_close ? sub_total : (sub_total - funds.cash);
    if (sys->isComposite()) {
        auto* inner = dynamic_cast<MultiSystem*>(sys.get());
        const bool delegatable = inner && inner->getMode() == "B" && inner->getAF();
        if (delegatable && quota > 0.0) {
            // The inner manages its own leaf ledgers: delegate the budget and let it reduce its
            // leaves (the FOF/MOM semantics, both book levels stay matched)
            inner->m_external_quota = quota;
            inner->m_external_quota_set = true;
        } else {
            if (!delegatable && inner && inner->getMode() == "B" && quota > 0.0 &&
                !m_external_delegate_notified) {
                m_external_delegate_notified = true;
                HKU_DEBUG(
                  "The nested mode B {} has no AF to consume the delegated quota, fall back to "
                  "the direct pro rata reduction",
                  inner->name());
            }
            if (quota > 0.0 && reduce_base > quota) {
                // Reduce the composite account pro rata over its leaf holdings
                _reduceCompositeToQuota(sys, date, reduce_base - quota, ktype, out_executed);
            }
        }
        return;
    }
    if (reduce_base <= quota || quota <= 0.0) {
        return;
    }

    // Above the quota: reduce the position by the over quota market value (the master algorithm)
    price_t need_back_funds = reduce_base - quota;
    Stock stock = sys->getStock();
    if (stock.isNull()) {
        return;
    }
    // The shares convert in the same price basis as the net assets: the member-visible close, not
    // the axis-day close the member has not seen yet
    price_t last_close_price = stock.getMarketValue(sub_date, ktype);
    if (last_close_price <= 0.0) {
        return;  // The security is invalid (e.g. delisted), nothing to do
    }
    double min_num = stock.minTradeNumber();
    if (min_num <= 0.0) {
        return;
    }
    PositionRecord position = sub_tm->getPosition(sub_date, stock);
    double hold_num = position.number;
    if (hold_num <= 0.0) {
        return;
    }
    double need_back_num = floorToMultiple(need_back_funds / last_close_price, min_num);
    HKU_WARN_IF_RETURN(!std::isfinite(need_back_num), void(),
                       "Invalid quota reduction number of {} on {}!", stock.market_code(), date);
    double remainder = hold_num - need_back_num;
    if (remainder < min_num && !nearly_equal(remainder, min_num)) {
        need_back_num = hold_num;
    }
    // A cross-day retry leg may already be planned for this stock: deduct it so the same excess
    // is not sold twice
    double planned = 0.0;
    for (const auto& a : m_pending_calibration) {
        if (a.sys == sys && a.kind == CalibrationKind::SUB_SELL && a.stock == stock) {
            planned += a.number;
        }
    }
    need_back_num = std::max(0.0, need_back_num - planned);
    if (need_back_num <= 0.0) {
        return;
    }

    if (!m_trade_on_close) {
        // Defer the whole reduction (sub and parent side) to the next open, capping the parent
        // leg by the parent holding (a parent side without shares can never fill)
        m_pending_calibration.push_back({CalibrationKind::SUB_SELL, sys, stock, need_back_num});
        double parent_num = std::min(need_back_num, m_tm->getPosition(date, stock).number);
        if (parent_num > 0.0) {
            m_pending_calibration.push_back({CalibrationKind::PARENT_SELL, sys, stock, parent_num});
        }
        m_pending_calibration.push_back({CalibrationKind::SUB_CHECKOUT, sys, Stock(), 0.0});
        return;
    }

    price_t close_price = _getClosePrice(date, stock);
    if (close_price <= 0.0) {
        // Suspended at the close: queue the legs and let the executor retry them
        m_pending_calibration.push_back({CalibrationKind::SUB_SELL, sys, stock, need_back_num});
        double parent_num = std::min(need_back_num, m_tm->getPosition(date, stock).number);
        if (parent_num > 0.0) {
            m_pending_calibration.push_back({CalibrationKind::PARENT_SELL, sys, stock, parent_num});
        }
        m_pending_calibration.push_back({CalibrationKind::SUB_CHECKOUT, sys, Stock(), 0.0});
        return;
    }

    // The sub-system sells on its own book, and the parent sells the same quantity immediately
    // (the master AF executed the reduction inside the sub account and recorded it in the total
    // account), so the freed cash is already in the parent pool when the injection phase runs
    TradeRecord tr = sys->sellForceOnClose(sub_date, need_back_num, PART_PORTFOLIO);
    if (!tr.isNull()) {
        FundsRecord f2 = sub_tm->getFunds(sub_date, ktype);
        if (f2.cash > 0.0) {
            sub_tm->checkout(sub_date, f2.cash);
        }
    }
    // The parent sells what its own book actually holds: asking for more than that would be
    // rejected as a whole, leaving the divergence uncorrected
    double parent_num = std::min(need_back_num, m_tm->getPosition(date, stock).number);
    TradeRecord parent_tr;
    if (parent_num > 0.0) {
        price_t exec_price =
          _slippagePrice(m_sp, stock, date, close_price, _getSrcBar(date, stock), false, false);
        parent_tr = m_tm->sell(date, stock, exec_price, parent_num, 0.0, 0.0, close_price,
                               PART_PORTFOLIO, "MultiSystem");
    }
    if (!parent_tr.isNull()) {
        out_executed.push_back(parent_tr);
    }
}

price_t MultiSystem::_injectSubSystemGap(const SystemPtr& sys, const Datetime& date, price_t quota,
                                         KQuery::KType ktype, price_t parent_cash_limit) {
    TMPtr sub_tm = sys->getTM();
    HKU_WARN_IF_RETURN(!sub_tm, 0.0, "Sub system has no trade manager! {}", sys->name());

    // The quota cash is a virtual budget: the injection only credits the sub ledger, the parent TM
    // is never debited. The remaining-cash cap (accumulated over the injections of this rebalancing
    // day) is what keeps the mirrored parent buys fundable and the two books matched

    // Injecting into a net-short book is not supported yet: warn and skip
    if (_subtreeHasNetShort(sys)) {
        if (!m_short_inject_warned) {
            m_short_inject_warned = true;
            HKU_WARN("Net-short quota injection is not supported yet (sub {}), skipped!",
                     sys->name());
        }
        return 0.0;
    }

    // Below the quota: inject the cash gap (limited by the remaining free cash of the parent pool,
    // so the sum of the injections within one rebalancing day never exceeds what the parent can
    // actually fund -- the two books must stay matched). The quota cash lands at the
    // member-visible time so the member sees and spends it on the shifted drive of this day
    Datetime sub_date = _subLegDate(sys, date);
    FundsRecord funds = sub_tm->getFunds(sub_date, ktype);
    price_t sub_total = funds.net_assets();
    if (sub_total >= quota || quota <= 0.0) {
        return 0.0;
    }

    price_t diff = quota - sub_total;
    if (diff > parent_cash_limit) {
        // The gap is truncated by the remaining parent cash: without a notice the under-funded
        // sub-system would silently stay below its quota (once per instance, to avoid flooding)
        if (!m_inject_truncated_notified) {
            m_inject_truncated_notified = true;
            HKU_DEBUG(
              "{}: the mode B gap injection of the sub {} is truncated by the parent cash "
              "({:.2f} available < {:.2f} needed)",
              name(), sys->name(), parent_cash_limit, diff);
        }
        diff = parent_cash_limit;
    }
    if (diff > 0.0) {
        sub_tm->checkin(sub_date, diff);
        return diff;
    }
    return 0.0;
}

void MultiSystem::_clearSubSystem(const SystemPtr& sys, const Datetime& date, KQuery::KType ktype) {
    HKU_IF_RETURN(!sys, void());
    _purgePendingFor(sys);
    if (sys->isComposite()) {
        for (const auto& child : sys->getSubSystemList()) {
            _clearSubSystem(child, date, ktype);
        }
    }
    if (auto* ms = dynamic_cast<MultiSystem*>(sys.get())) {
        ms->_discardOpenPending("the sub-system is cleared");
        ms->m_external_quota = 0.0;
        ms->m_external_quota_set = false;
    }
    sys->clearDelayBuyRequest();
    sys->clearDelaySellRequest();
    _clearSubSystemLedger(sys, date, ktype);
}

void MultiSystem::_clearSubSystemAccounts(const SystemPtr& sys, const Datetime& date,
                                          KQuery::KType ktype) {
    HKU_IF_RETURN(!sys, void());
    if (sys->isComposite()) {
        for (const auto& child : sys->getSubSystemList()) {
            _clearSubSystemAccounts(child, date, ktype);
        }
    }
    if (auto* ms = dynamic_cast<MultiSystem*>(sys.get())) {
        ms->_discardOpenPending("the sub-system is removed");
        ms->m_external_quota = 0.0;
        ms->m_external_quota_set = false;
    }
    sys->clearDelayBuyRequest();
    sys->clearDelaySellRequest();
    TMPtr tm = sys->getTM();
    if (tm && tm == m_tm) {
        return;  // the shared account itself is cleared by the parent own sells
    }
    _clearSubSystemLedger(sys, date, ktype);
}

void MultiSystem::_discardOpenPending(const string& reason) {
    if (!m_open_pending_suggestions.empty()) {
        HKU_DEBUG("{}: discard {} suggestion(s) queued for the next open ({})", name(),
                  m_open_pending_suggestions.size(), reason);
        m_open_pending_suggestions.clear();
        m_open_pending_date = Datetime();
        m_open_pending_assets = 0.0;
    }
    m_pending_calibration.clear();
    m_pending_calibration_date = Datetime();
    m_pending_calibration_assets = 0.0;
    m_pending_calibration_retry = false;
    m_open_pending_retry = false;
    m_open_pending_adjust = false;
}

void MultiSystem::_clearOpenPendingBatch() {
    m_open_pending_suggestions.clear();
    m_open_pending_date = Datetime();
    m_open_pending_assets = 0.0;
    m_open_pending_retry = false;
    m_open_pending_adjust = false;
}

void MultiSystem::_pushCheckoutOnce(const SystemPtr& sys) {
    auto& v = m_pending_calibration;
    v.erase(std::remove_if(v.begin(), v.end(),
                           [&](const CalibrationAction& a) {
                               return a.sys == sys && a.kind == CalibrationKind::SUB_CHECKOUT;
                           }),
            v.end());
    v.push_back({CalibrationKind::SUB_CHECKOUT, sys, Stock(), 0.0});
}

void MultiSystem::_purgePendingFor(const SystemPtr& sys) {
    std::set<Stock> stocks;
    const Stock& own = sys->getStock();
    if (own.isNull()) {
        _collectLeafStocks(sys, stocks);
    } else {
        stocks.insert(own);
    }
    auto& v = m_open_pending_suggestions;
    v.erase(std::remove_if(v.begin(), v.end(),
                           [&](const TradeSuggestion& s) {
                               // A mirror suggestion may not carry the owner: fall back to the
                               // stock set of the cleared sub-system
                               return s.sys == sys || (!s.sys && stocks.count(s.stock) > 0);
                           }),
            v.end());
    if (v.empty()) {
        m_open_pending_date = Datetime();
        m_open_pending_assets = 0.0;
        m_open_pending_retry = false;
        m_open_pending_adjust = false;
    }
}

void MultiSystem::_executePendingCalibration(const Datetime& date, KQuery::KType ktype,
                                             TradeRecordList& out) {
    HKU_IF_RETURN(m_pending_calibration.empty(), void());
    std::vector<CalibrationAction> retry;
    // Phase 1: the sub / parent sells and the checkouts
    for (const auto& a : m_pending_calibration) {
        if (a.kind == CalibrationKind::INJECT) {
            continue;
        }
        if (a.kind == CalibrationKind::SUB_CHECKOUT) {
            if (!a.sys || !a.sys->getTM()) {
                continue;
            }
            // The checkout waits while a sell leg of the same sub-system is still retried: the
            // sell proceeds are not in the sub ledger yet
            bool waiting = std::any_of(retry.begin(), retry.end(), [&](const CalibrationAction& r) {
                return r.sys == a.sys && (r.kind == CalibrationKind::SUB_SELL ||
                                          r.kind == CalibrationKind::SUB_COVER);
            });
            if (waiting) {
                retry.push_back(a);
                continue;
            }
            Datetime sub_date = _subLegDate(a.sys, date);
            FundsRecord f = a.sys->getTM()->getFunds(sub_date, ktype);
            if (f.cash > 0.0) {
                a.sys->getTM()->checkout(sub_date, f.cash);
            }
            continue;
        }
        // A sub leg is judged and capped by the initiating sub book, a parent leg by the parent
        // book (the parent side can only sell what the parent account actually holds)
        const bool is_parent =
          (a.kind == CalibrationKind::PARENT_SELL || a.kind == CalibrationKind::PARENT_COVER);
        const bool leg_is_buy =
          (a.kind == CalibrationKind::SUB_COVER || a.kind == CalibrationKind::PARENT_COVER);
        TMPtr own_tm = (a.sys && a.sys->getTM()) ? a.sys->getTM() : m_tm;
        // The member-side leg lives on the member-visible time: it books, prices and judges on the
        // same visible bar the member itself trades on at this open (the deferred leg is that
        // member's own next visible open); the parent leg keeps the axis-day bar (decision 4)
        const Datetime leg_date = is_parent ? date : _subLegDate(a.sys, date);
        price_t price = 0.0;
        bool tradable = false;
        KRecord src_today = Null<KRecord>();
        if (is_parent) {
            price = _getOpenPrice(date, a.stock);
            src_today = _getSrcBar(date, a.stock);
            tradable = _isTradableAt(date, a.stock, leg_is_buy);
        } else {
            const KData to = a.sys ? a.sys->getTO() : KData();
            const size_t pos = barPosAt(to, leg_date);
            if (pos != Null<size_t>()) {
                // The leg mirrors the member's own fill, which System books in the raw coordinate:
                // the member's m_src_kdata is exactly that NO_RECOVER copy (built at setTO with
                // the same bars as the member TO), so the bar is read directly without a lookup.
                // A composite's TO carries the driving axis stock instead of the leg instrument,
                // so it falls back to the parent probe
                const KData* src = (a.sys && a.sys->m_src_kdata.getStock() == a.stock)
                                     ? &a.sys->m_src_kdata
                                     : nullptr;
                if (src && pos < src->size()) {
                    const KRecord& bar = src->getKRecord(pos);
                    price = bar.openPrice;
                    src_today = bar;
                    const KRecord* preday = pos == 0 ? nullptr : &src->getKRecord(pos - 1);
                    tradable = _isTradableBar(bar, preday, leg_is_buy);
                } else {
                    // A composite or a TO bound to another instrument: fall back to the parent raw
                    // probe
                    price = _getOpenPrice(leg_date, a.stock);
                    src_today = _getSrcBar(leg_date, a.stock);
                    tradable = _isTradableAt(leg_date, a.stock, leg_is_buy);
                }
            } else {
                // A leg stamped outside the member trading object (a replay clamp): fall back to
                // the axis-day bar
                price = _getOpenPrice(leg_date, a.stock);
                src_today = _getSrcBar(leg_date, a.stock);
                tradable = _isTradableAt(leg_date, a.stock, leg_is_buy);
            }
        }
        // A bar the leg cannot trade is deferred like a missing quote
        if (price <= 0.0 || !tradable) {
            // No quote: the leg is left to the next session -- unless the holding is already gone
            // (e.g. the instrument was delisted and force-cleared while the leg waited): such a
            // dead leg would retry forever and block every future injection
            const bool is_long =
              (a.kind == CalibrationKind::SUB_SELL || a.kind == CalibrationKind::PARENT_SELL);
            TMPtr judge_tm = is_parent ? m_tm : own_tm;
            const double own = is_long ? judge_tm->getPosition(leg_date, a.stock).number
                                       : judge_tm->getShortPosition(a.stock).number;
            if (own <= 0.0) {
                continue;
            }
            retry.push_back(a);
            continue;
        }
        if (a.kind == CalibrationKind::SUB_SELL || a.kind == CalibrationKind::SUB_COVER) {
            if (!a.sys || !a.sys->getTM()) {
                continue;
            }
            TMPtr sub_tm = a.sys->getTM();
            // The deferred sub legs book at the member-visible time and price the member's own
            // visible open (see _subLegDate)
            if (a.kind == CalibrationKind::SUB_SELL) {
                double num = std::min(a.number, sub_tm->getPosition(leg_date, a.stock).number);
                if (num > 0.0) {
                    price_t exec_price = _slippagePrice(a.sys->m_sp, a.stock, leg_date, price,
                                                        src_today, false, false);
                    sub_tm->sell(leg_date, a.stock, exec_price, num, 0.0, 0.0, price,
                                 PART_PORTFOLIO, "MultiSystem");
                }
            } else {
                double num = std::min(a.number, sub_tm->getShortPosition(a.stock).number);
                if (num > 0.0) {
                    price_t exec_price =
                      _slippagePrice(a.sys->m_sp, a.stock, leg_date, price, src_today, true, true);
                    _topUpCoverCash(sub_tm, _mmAutoCheckin(a.sys), leg_date, a.stock, exec_price,
                                    num);
                    sub_tm->buyShort(leg_date, a.stock, exec_price, num, 0.0, 0.0, price,
                                     PART_PORTFOLIO, "MultiSystem");
                }
            }
            continue;
        }
        if (a.kind == CalibrationKind::PARENT_SELL) {
            // The parent leg carries the sub's intended quantity, capped by the parent holding
            // (for a reduction leg the sub book already sold its part in the same phase; for a
            // liquidation leg this leg runs before the sub legs)
            double need = a.number;
            double num = std::min(need, m_tm->getPosition(date, a.stock).number);
            if (num > 0.0) {
                price_t exec_price =
                  _slippagePrice(m_sp, a.stock, date, price, src_today, false, false);
                TradeRecord tr = m_tm->sell(date, a.stock, exec_price, num, 0.0, 0.0, price,
                                            PART_PORTFOLIO, "MultiSystem");
                if (!tr.isNull()) {
                    out.push_back(tr);
                }
            }
            if (need > num) {
                // The parent has no quantity left: the residual can never fill (keeping it would
                // later sell shares the parent acquires for somebody else)
                if (m_tm->getPosition(date, a.stock).number <= 0.0) {
                    continue;
                }
                CalibrationAction residual = a;
                residual.number = need - num;
                retry.push_back(residual);
            }
        } else {
            double need = a.number;
            double num = std::min(need, m_tm->getShortPosition(a.stock).number);
            if (num > 0.0) {
                price_t exec_price =
                  _slippagePrice(m_sp, a.stock, date, price, src_today, true, true);
                _topUpCoverCash(m_tm, m_auto_checkin, date, a.stock, exec_price, num);
                TradeRecord tr = m_tm->buyShort(date, a.stock, exec_price, num, 0.0, 0.0, price,
                                                PART_PORTFOLIO, "MultiSystem");
                if (!tr.isNull()) {
                    out.push_back(tr);
                }
            }
            if (need > num) {
                if (m_tm->getShortPosition(a.stock).number <= 0.0) {
                    continue;
                }
                CalibrationAction residual = a;
                residual.number = need - num;
                retry.push_back(residual);
            }
        }
    }

    // Phase 2: the deferred injections, funded by the actual cash after the sells. While some
    // sell legs still wait for a quote, the injections wait with them: the freed cash is part of
    // their funding, injecting now would truncate the quota
    if (retry.empty()) {
        price_t cash_left = m_tm->getFunds(date, ktype).cash;
        for (const auto& a : m_pending_calibration) {
            if (a.kind != CalibrationKind::INJECT || !a.sys || cash_left <= 0.0) {
                continue;
            }
            cash_left -= _injectSubSystemGap(a.sys, date, a.quota, ktype, cash_left);
        }
    } else {
        for (const auto& a : m_pending_calibration) {
            if (a.kind == CalibrationKind::INJECT) {
                retry.push_back(a);
            }
        }
    }

    if (!retry.empty()) {
        m_pending_calibration = std::move(retry);
        m_pending_calibration_retry = true;
    } else {
        m_pending_calibration.clear();
        m_pending_calibration_date = Datetime();
        m_pending_calibration_assets = 0.0;
        m_pending_calibration_retry = false;
    }
}

void MultiSystem::_clearSubSystemLedger(const SystemPtr& sys, const Datetime& date,
                                        KQuery::KType ktype) {
    TMPtr sub_tm = sys->getTM();
    HKU_WARN_IF_RETURN(!sub_tm, void(), "Sub system has no trade manager! {}", sys->name());

    // Only the sub ledger is cleared: the cash checkout has no parent counterpart, the parent side
    // is liquidated by its own sell (see the unselected handling), so the two books stay matched.
    // The direct legs book at the member-visible time (see _subLegDate); a composite book keeps the
    // raw axis day (its leaves are shifted by the inner aggregate itself)
    Datetime sub_date = _subLegDate(sys, date);
    Stock stock = sys->getStock();
    if (!m_trade_on_close) {
        // Defer to the next open: the legs of the whole rebalancing share one price basis
        std::set<Stock> stocks;
        if (stock.isNull()) {
            _collectLeafStocks(sys, stocks);
        } else {
            stocks.insert(stock);
        }
        for (const auto& stk : stocks) {
            double num = sub_tm->getPosition(date, stk).number;
            if (num > 0.0) {
                m_pending_calibration.push_back({CalibrationKind::SUB_SELL, sys, stk, num});
            }
            double short_num = sub_tm->getShortPosition(stk).number;
            if (short_num > 0.0) {
                m_pending_calibration.push_back({CalibrationKind::SUB_COVER, sys, stk, short_num});
            }
        }
        m_pending_calibration.push_back({CalibrationKind::SUB_CHECKOUT, sys, Stock(), 0.0});
        return;
    }

    bool deferred = false;
    if (stock.isNull()) {
        // A composite has no single instrument: sell its leaf holdings directly on the sub ledger
        std::set<Stock> stocks;
        _collectLeafStocks(sys, stocks);
        for (const auto& stk : stocks) {
            price_t p = _getClosePrice(date, stk);
            if (p <= 0.0) {
                // Suspended: queue the legs so the checkout waits for the sell proceeds
                double num = sub_tm->getPosition(date, stk).number;
                if (num > 0.0) {
                    m_pending_calibration.push_back({CalibrationKind::SUB_SELL, sys, stk, num});
                    deferred = true;
                }
                double short_num = sub_tm->getShortPosition(stk).number;
                if (short_num > 0.0) {
                    m_pending_calibration.push_back(
                      {CalibrationKind::SUB_COVER, sys, stk, short_num});
                    deferred = true;
                }
                continue;
            }
            KRecord src_today = _getSrcBar(date, stk);
            double num = sub_tm->getPosition(date, stk).number;
            if (num > 0.0) {
                price_t exec_price =
                  _slippagePrice(sys->m_sp, stk, date, p, src_today, false, false);
                sub_tm->sell(date, stk, exec_price, num, 0.0, 0.0, p, PART_PORTFOLIO,
                             "MultiSystem");
            }
            double short_num = sub_tm->getShortPosition(stk).number;
            if (short_num > 0.0) {
                price_t exec_price = _slippagePrice(sys->m_sp, stk, date, p, src_today, true, true);
                _topUpCoverCash(sub_tm, _mmAutoCheckin(sys), date, stk, exec_price, short_num);
                sub_tm->buyShort(date, stk, exec_price, MAX_DOUBLE, 0.0, 0.0, p, PART_PORTFOLIO,
                                 "MultiSystem");
            }
        }
    } else {
        price_t p = _getClosePrice(date, stock);
        if (p <= 0.0) {
            double num = sub_tm->getPosition(date, stock).number;
            if (num > 0.0) {
                m_pending_calibration.push_back({CalibrationKind::SUB_SELL, sys, stock, num});
                deferred = true;
            }
            double short_num = sub_tm->getShortPosition(stock).number;
            if (short_num > 0.0) {
                m_pending_calibration.push_back(
                  {CalibrationKind::SUB_COVER, sys, stock, short_num});
                deferred = true;
            }
        } else {
            // The gate reads the same stance the force sell would see (the member-visible time)
            PositionRecord position = sub_tm->getPosition(sub_date, stock);
            // A long is sold and a short is covered (System::_sellForce flattens whichever side)
            if (position.number > 0.0 || sub_tm->getShortPosition(stock).number > 0.0) {
                sys->sellForceOnClose(sub_date, MAX_DOUBLE, PART_PORTFOLIO);
            }
        }
    }
    if (deferred) {
        m_pending_calibration.push_back({CalibrationKind::SUB_CHECKOUT, sys, Stock(), 0.0});
        return;
    }
    FundsRecord funds = sub_tm->getFunds(sub_date, ktype);
    if (funds.cash > 0.0) {
        sub_tm->checkout(sub_date, funds.cash);
    }
}

void MultiSystem::_liquidateParent(const SystemPtr& sys, const Datetime& date,
                                   TradeRecordList& out) {
    std::set<Stock> stocks;
    const Stock& own = sys->getStock();
    if (own.isNull()) {
        _collectLeafStocks(sys, stocks);
    } else {
        stocks.insert(own);
    }
    // The child own book caps the parent sell: with several children holding the same instrument
    // the parent total is not attributable to the removed one alone
    TMPtr own_tm = sys->getTM();
    const bool has_own_book = own_tm && own_tm != m_tm;
    for (const auto& stk : stocks) {
        price_t price = _getClosePrice(date, stk);
        double long_num = m_tm->getPosition(date, stk).number;
        double short_num = m_tm->getShortPosition(stk).number;
        if (has_own_book) {
            long_num = std::min(long_num, own_tm->getPosition(date, stk).number);
            short_num = std::min(short_num, own_tm->getShortPosition(stk).number);
        }
        if (!m_trade_on_close) {
            // Enqueue before the quote check: the executor re-checks the quote and the holding,
            // so a suspended close must not drop the parent side while the sub side is queued
            if (long_num > 0.0) {
                m_pending_calibration.push_back({CalibrationKind::PARENT_SELL, sys, stk, long_num});
            }
            if (short_num > 0.0) {
                m_pending_calibration.push_back(
                  {CalibrationKind::PARENT_COVER, sys, stk, short_num});
            }
            continue;
        }
        if (price <= 0.0) {
            // Suspended at the close even with trade_on_close=true: defer the parent legs, the
            // executor retries them at the next open
            if (long_num > 0.0) {
                m_pending_calibration.push_back({CalibrationKind::PARENT_SELL, sys, stk, long_num});
            }
            if (short_num > 0.0) {
                m_pending_calibration.push_back(
                  {CalibrationKind::PARENT_COVER, sys, stk, short_num});
            }
            continue;
        }
        KRecord src_today = _getSrcBar(date, stk);
        if (long_num > 0.0) {
            price_t exec_price = _slippagePrice(m_sp, stk, date, price, src_today, false, false);
            TradeRecord tr = m_tm->sell(date, stk, exec_price, long_num, 0.0, 0.0, price,
                                        PART_PORTFOLIO, "MultiSystem");
            if (!tr.isNull()) {
                out.push_back(tr);
            }
        }
        if (short_num > 0.0) {
            // Cover the short book (MAX_DOUBLE is capped at the actual short)
            price_t exec_price = _slippagePrice(m_sp, stk, date, price, src_today, true, true);
            _topUpCoverCash(m_tm, m_auto_checkin, date, stk, exec_price, short_num);
            TradeRecord tr = m_tm->buyShort(date, stk, exec_price, short_num, 0.0, 0.0, price,
                                            PART_PORTFOLIO, "MultiSystem");
            if (!tr.isNull()) {
                out.push_back(tr);
            }
        }
    }
}

void MultiSystem::_reduceCompositeToQuota(const SystemPtr& sys, const Datetime& date,
                                          price_t need_back_funds, KQuery::KType ktype,
                                          TradeRecordList& out_executed) {
    TMPtr sub_tm = sys->getTM();
    HKU_WARN_IF_RETURN(!sub_tm, void(), "Sub system has no trade manager! {}", sys->name());
    if (need_back_funds <= 0.0) {
        return;
    }

    std::set<Stock> stocks;
    _collectLeafStocks(sys, stocks);
    std::map<Stock, double> values;
    std::map<Stock, double> remaining;
    double total_value = 0.0;
    for (const auto& stk : stocks) {
        double num = sub_tm->getPosition(date, stk).number;
        price_t p = _getClosePrice(date, stk);
        if (p <= 0.0) {
            // Suspended: fall back to the last available close, so the pro-rata reduction covers
            // the whole composite instead of liquidating only the quoted leaves
            p = stk.getMarketValue(date, ktype);
        }
        if (num <= 0.0 || p <= 0.0) {
            continue;
        }
        double v = num * p * stk.unit();
        values[stk] = v;
        remaining[stk] = num;
        total_value += v;
    }
    if (total_value <= 0.0) {
        return;
    }

    // The queued legs of this sub-system count as sold for the residual base only: the pro-rata
    // ratio still uses the full gap, otherwise the share deduction below would subtract the same
    // legs twice (the round would undersell when the queued legs cover only part of the gap)
    const price_t need_gap = need_back_funds;
    std::map<Stock, double> planned_nums;
    double planned_value = 0.0;
    for (const auto& [stk, value] : values) {
        double hold = sub_tm->getPosition(date, stk).number;
        double sum = 0.0;
        for (const auto& a : m_pending_calibration) {
            if (a.sys == sys && a.kind == CalibrationKind::SUB_SELL && a.stock == stk) {
                sum += a.number;
            }
        }
        double planned = std::min(sum, hold);
        if (planned <= 0.0) {
            continue;
        }
        price_t p = _getClosePrice(date, stk);
        if (p <= 0.0) {
            p = stk.getMarketValue(date, ktype);
        }
        if (p > 0.0) {
            planned_nums[stk] = planned;
            planned_value += planned * p * stk.unit();
        }
    }

    double sold_value = 0.0;
    bool deferred = false;

    auto sell_part = [&](const Stock& stk, double num, price_t close_price) {
        if (num <= 0.0) {
            return;
        }
        remaining[stk] -= num;
        sold_value += num * close_price * stk.unit();
        if (!m_trade_on_close) {
            m_pending_calibration.push_back({CalibrationKind::SUB_SELL, sys, stk, num});
            double parent_num = std::min(num, m_tm->getPosition(date, stk).number);
            if (parent_num > 0.0) {
                m_pending_calibration.push_back(
                  {CalibrationKind::PARENT_SELL, sys, stk, parent_num});
            }
            return;
        }
        KRecord src_today = _getSrcBar(date, stk);
        price_t sub_exec =
          _slippagePrice(sys->m_sp, stk, date, close_price, src_today, false, false);
        sub_tm->sell(date, stk, sub_exec, num, 0.0, 0.0, close_price, PART_PORTFOLIO,
                     "MultiSystem");
        double parent_num = std::min(num, m_tm->getPosition(date, stk).number);
        if (parent_num > 0.0) {
            price_t parent_exec =
              _slippagePrice(m_sp, stk, date, close_price, src_today, false, false);
            TradeRecord tr = m_tm->sell(date, stk, parent_exec, parent_num, 0.0, 0.0, close_price,
                                        PART_PORTFOLIO, "MultiSystem");
            if (!tr.isNull()) {
                out_executed.push_back(tr);
            }
        }
    };

    if (planned_value >= need_gap) {
        // The queued legs already cover the whole gap: trim them to the gap instead of adding
        // pro-rata sells on top (they would push the sub-system below its quota)
        double keep_ratio = need_gap / planned_value;
        auto trim_kind = [&](const Stock& stk, CalibrationKind kind, double target) {
            double left = target;
            for (auto& a : m_pending_calibration) {
                if (a.sys != sys || a.stock != stk || a.kind != kind) {
                    continue;
                }
                if (left <= 0.0) {
                    a.number = 0.0;
                } else if (a.number > left) {
                    a.number = left;
                    left = 0.0;
                } else {
                    left -= a.number;
                }
            }
        };
        for (const auto& [stk, value] : values) {
            double hold = sub_tm->getPosition(date, stk).number;
            double min_num = stk.minTradeNumber();
            price_t p = _getClosePrice(date, stk);
            if (p <= 0.0) {
                p = stk.getMarketValue(date, ktype);
            }
            if (min_num <= 0.0 || p <= 0.0 || hold <= 0.0) {
                continue;
            }
            double sum_sub = 0.0;
            double sum_parent = 0.0;
            for (const auto& a : m_pending_calibration) {
                if (a.sys != sys || a.stock != stk) {
                    continue;
                }
                if (a.kind == CalibrationKind::SUB_SELL) {
                    sum_sub += a.number;
                } else if (a.kind == CalibrationKind::PARENT_SELL) {
                    sum_parent += a.number;
                }
            }
            double sub_target = floorToMultiple(std::min(sum_sub, hold) * keep_ratio, min_num);
            double parent_target = floorToMultiple(sum_parent * keep_ratio, min_num);
            if (!std::isfinite(sub_target)) {
                sub_target = 0.0;
            }
            if (!std::isfinite(parent_target)) {
                parent_target = 0.0;
            }
            parent_target = std::min(parent_target, sub_target);
            trim_kind(stk, CalibrationKind::SUB_SELL, sub_target);
            trim_kind(stk, CalibrationKind::PARENT_SELL, parent_target);
            remaining[stk] -= sub_target;
            sold_value += sub_target * p * stk.unit();
            if (sub_target > 0.0) {
                deferred = true;
            }
        }
        m_pending_calibration.erase(
          std::remove_if(m_pending_calibration.begin(), m_pending_calibration.end(),
                         [&](const CalibrationAction& a) {
                             return a.sys == sys && !a.stock.isNull() &&
                                    (a.kind == CalibrationKind::SUB_SELL ||
                                     a.kind == CalibrationKind::PARENT_SELL) &&
                                    a.number <= 0.0;
                         }),
          m_pending_calibration.end());
    } else {
        need_back_funds = std::max(0.0, need_back_funds - planned_value);
        for (const auto& kv : planned_nums) {
            remaining[kv.first] -= kv.second;
        }

        double ratio = std::min(1.0, need_gap / total_value);

        for (const auto& [stk, value] : values) {
            price_t close_price = _getClosePrice(date, stk);
            double hold = sub_tm->getPosition(date, stk).number;
            double min_num = stk.minTradeNumber();
            if (min_num <= 0.0) {
                continue;
            }
            // A cross-day retry leg may already be planned for this stock: deduct it so the same
            // excess is not sold twice
            double planned = 0.0;
            if (auto it = planned_nums.find(stk); it != planned_nums.end()) {
                planned = it->second;
            }
            if (close_price <= 0.0) {
                // Suspended: queue the pro-rata leg so the excess is sold at the next quoted open
                double num = floorToMultiple(hold * ratio, min_num);
                num = std::min(num, hold);
                num = std::max(0.0, num - planned);
                num = floorToMultiple(num, min_num);
                if (!std::isfinite(num)) {
                    num = 0.0;
                }
                if (num > 0.0) {
                    m_pending_calibration.push_back({CalibrationKind::SUB_SELL, sys, stk, num});
                    double parent_num = std::min(num, m_tm->getPosition(date, stk).number);
                    if (parent_num > 0.0) {
                        m_pending_calibration.push_back(
                          {CalibrationKind::PARENT_SELL, sys, stk, parent_num});
                    }
                    remaining[stk] -= num;
                    sold_value += value * num / hold;
                    deferred = true;
                }
                continue;
            }
            double num = floorToMultiple(value * ratio / close_price, min_num);
            num = std::min(num, hold);
            num = std::max(0.0, num - planned);
            num = floorToMultiple(num, min_num);
            if (!std::isfinite(num)) {
                num = 0.0;
            }
            sell_part(stk, num, close_price);
        }
    }

    // The lot rounding leaves a residual: sell one more lot from the largest remaining holdings
    // until the excess is covered (or there is nothing left to sell)
    double residual = need_back_funds - sold_value;
    bool progressed = true;
    while (residual > 0.0 && progressed) {
        progressed = false;
        std::vector<std::pair<Stock, double>> candidates;
        for (const auto& item : remaining) {
            price_t p = _getClosePrice(date, item.first);
            candidates.emplace_back(item.first, item.second * p * item.first.unit());
        }
        std::sort(candidates.begin(), candidates.end(),
                  [](const auto& a, const auto& b) { return a.second > b.second; });
        for (const auto& item : candidates) {
            const Stock& stk = item.first;
            price_t close_price = _getClosePrice(date, stk);
            double min_num = stk.minTradeNumber();
            if (close_price <= 0.0 || min_num <= 0.0) {
                continue;
            }
            double held = remaining[stk];
            if (held < min_num && !nearly_equal(held, min_num)) {
                continue;
            }
            double num = std::min(min_num, held);
            sell_part(stk, num, close_price);
            residual -= num * close_price * stk.unit();
            progressed = true;
            if (residual <= 0.0) {
                break;
            }
        }
    }
    bool has_pending_sell = std::any_of(
      m_pending_calibration.begin(), m_pending_calibration.end(), [&](const CalibrationAction& a) {
          return a.sys == sys &&
                 (a.kind == CalibrationKind::SUB_SELL || a.kind == CalibrationKind::SUB_COVER);
      });
    if (!m_trade_on_close || deferred || has_pending_sell) {
        _pushCheckoutOnce(sys);
        return;
    }
    FundsRecord funds = sub_tm->getFunds(date, ktype);
    if (funds.cash > 0.0) {
        sub_tm->checkout(date, funds.cash);
    }
}
DatetimeList MultiSystem::calcAdjustDates(const DatetimeList& dates, const string& mode,
                                          int adjust_cycle, bool delay_to_trading_day) {
    std::set<Datetime> result;
    if (dates.empty()) {
        return DatetimeList();
    }
    // Strictly restrict mode: only week/month/quarter/year are valid, the others (query/day/invalid
    // values) return empty
    string m = mode;
    to_lower(m);
    if (m != "week" && m != "month" && m != "quarter" && m != "year") {
        return DatetimeList();
    }
    const size_t total = dates.size();
    const int cycle = adjust_cycle > 0 ? adjust_cycle : 1;

    if (delay_to_trading_day) {
        // The postponement semantics: when the target day is not a trading day, it is postponed to
        // the first trading day within the current cycle (consistent with master Portfolio).
        // emitted records the "theoretical rebalancing day" already hit, only one hit per cycle.
        std::set<Datetime> emitted;
        for (size_t i = 0; i < total; ++i) {
            const Datetime& date = dates[i];
            Datetime adjust_date;
            if (m == "week") {
                adjust_date = date.startOfWeek() + Days(cycle - 1);
            } else if (m == "month") {
                adjust_date = date.startOfMonth() + Days(cycle - 1);
            } else if (m == "quarter") {
                adjust_date = date.startOfQuarter() + Days(cycle - 1);
            } else {  // year
                adjust_date = date.startOfYear() + Days(cycle - 1);
            }
            bool adjust = false;
            if (date == adjust_date) {
                adjust = true;
                emitted.emplace(adjust_date);
            } else if (emitted.find(adjust_date) == emitted.end() && date > adjust_date) {
                adjust = true;
                emitted.emplace(adjust_date);
            }
            if (adjust) {
                result.insert(date);
            }
        }
    } else {
        for (size_t i = 0; i < total; ++i) {
            const Datetime& date = dates[i];
            bool adjust = false;
            if (m == "week") {
                adjust =
                  (date.dayOfWeek() ==
                   cycle);  // The cycle-th day of every week (0=Sunday, 1=Monday ... 6=Saturday)
            } else if (m == "month") {
                adjust = (date.day() == cycle);  // The cycle-th day of every month
            } else if (m == "quarter") {
                adjust = (date == date.startOfQuarter() + Days(cycle - 1));  // The cycle-th day
            } else {                                                         // year
                adjust = (date.dayOfYear() == cycle);  // The cycle-th day of every year
            }
            if (adjust) {
                result.insert(date);
            }
        }
    }
    return DatetimeList(result.begin(), result.end());
}

void MultiSystem::run(const KData& kdata, bool reset, bool resetAll) {
    // The driving axis selection (the axis_mode parameter, see MultiSystem.h):
    //   "kdata"    -- the date sequence of the input KData is used as the axis (the default,
    //   keeping the existing behavior) "calendar" -- the fixed date table (e.g. the market-wide
    //   trading calendar) injected by setDateAxis() is used as the axis;
    //                 the input KData degenerates into the query/ktype and the price query context
    //                 (runMoment/_closePhase only take its query)
    string axis_mode = tryGetParam<string>("axis_mode", "kdata");
    bool use_calendar_axis = (axis_mode == "calendar");
    if (use_calendar_axis && m_date_axis.empty()) {
        HKU_WARN("axis_mode=calendar but date axis is empty, fallback to kdata axis! [{}]", name());
        use_calendar_axis = false;
    }
    _runAxis(kdata, use_calendar_axis ? &m_date_axis : nullptr, reset, resetAll);
}

Stock MultiSystem::_findStock(const SystemPtr& sys) {
    HKU_IF_RETURN(!sys, Stock());
    Stock stk = sys->getStock();
    HKU_IF_RETURN(!stk.isNull(), stk);
    for (const auto& sub : sys->getSubSystemList()) {
        stk = _findStock(sub);
        HKU_IF_RETURN(!stk.isNull(), stk);
    }
    return Stock();
}

void MultiSystem::run(const KQuery& query, bool reset, bool resetAll) {
    // master compatibility overload: equivalent to Portfolio::run(query), it uses the market
    // trading calendar as the driving axis
    auto& sm = StockManager::instance();

    // Consistent with master: when ktype is not the daily line, it is only allowed when adjust_mode
    // is query/day (the calendar axis is a daily line sequence)
    string mode = getAdjustMode();
    to_lower(mode);
    HKU_CHECK(mode == "query" || mode == "day" || query.kType() == KQuery::DAY,
              "The kType of query must be DAY when adjust_mode is not \"query\"! [{}]", name());

    // Axis: an injected fixed axis wins, else the merged calendar of the sub-system and own
    // securities, else the market trading calendar
    _adoptSEProtos();
    DatetimeList dates;
    if (getAxisMode() == "calendar" && !m_date_axis.empty()) {
        dates = m_date_axis;
    } else {
        StockList axis_stocks;
        for (const auto& sys : m_sys_list) {
            Stock stk = _findStock(sys);
            if (!stk.isNull()) {
                axis_stocks.emplace_back(stk);
            }
        }
        Stock own_stk = getStock();
        if (!own_stk.isNull()) {
            axis_stocks.emplace_back(own_stk);
        }
        dates = axis_stocks.empty() ? sm.getTradingCalendar(query)
                                    : sm.getTradingCalendar(axis_stocks, query);
    }
    HKU_WARN_IF_RETURN(dates.empty(), void(), "No trading date in the query range! [{}]", name());

    // The context KData (only carrying the query/ktype and the price query context):
    //   its own instrument (explicitly set) -> the first (recursive) sub-system instrument -> the
    //   calendar benchmark index
    Stock ref_stk = getStock();
    for (size_t i = 0; i < m_sys_list.size() && ref_stk.isNull(); ++i) {
        ref_stk = _findStock(m_sys_list[i]);
    }
    if (ref_stk.isNull()) {
        const MarketInfo& market_info = sm.getMarketInfo("SH");
        ref_stk = sm.getStock(market_info.market() + market_info.code());
    }
    HKU_WARN_IF_RETURN(ref_stk.isNull(), void(), "No stock as price context! [{}]", name());

    _runAxis(ref_stk.getKData(query), &dates, reset, resetAll);
}

void MultiSystem::_runAxis(const KData& kdata, const DatetimeList* axis, bool reset,
                           bool resetAll) {
    // master compatibility: materialize the sub-systems from the SE prototypes when needed (the
    // same call readyForRun makes, kept here so that this entry stays self-sufficient)
    _adoptSEProtos();
    HKU_WARN_IF_RETURN(m_sys_list.empty(), void(), "No subsystem specified!");
    HKU_CHECK(m_tm, "Not setTradeManager! {}", name());
    _refreshRunConfig();

    if (resetAll) {
        this->forceResetAll();
    } else if (reset) {
        this->reset();
    }

    // The driving context is (re)built after the reset: a full reset wipes it, and without it the
    // sub-system trading objects could not be rebuilt and nothing would be driven at all
    m_kdata = kdata;
    m_stock = m_kdata.getStock();
    m_kdata_cache.clear();
    m_kdata_cache_mark = Datetime();

    // The EV query is only known here, readyForRun may precede any KData
    _syncEvQuery(kdata.getQuery());

    // The account date filtering consistent with the single-security System::run: only the bars
    // after [the account initialization day, the account last trade day] are driven. Purpose: when
    // the live trading replays with the BrokerTM full alignment of the time axis daily, skip the
    // historical bars already executed on the real account,
    //       to avoid the duplicate orders polluting the real account. For a brand-new backtesting
    //       account (lastDatetime == initDatetime == the start of the time axis) this filtering is
    //       a no-op, it does not affect the portfolio backtesting traversing the whole axis.
    Datetime tm_init_datetime = m_tm->initDatetime();
    Datetime tm_last_datetime = m_tm->lastDatetime();
    if (KQuery::getKTypeInSeconds(m_kdata.getQuery().kType()) >= 86400) {
        tm_init_datetime = tm_init_datetime.startOfDay();
        tm_last_datetime = tm_last_datetime.startOfDay();
    }

    // The driven subset of the axis: only the bars after the account window are driven, and the
    // rebalancing-day expansion and the declared cycle days are built on that very subset, so that
    // they agree with the close-day counter behind the rebalancing test
    DatetimeList driven_axis;
    if (axis) {
        // Driven by the fixed time axis: the dates on the axis may not exist in the input KData
        // (the suspended/non-trading days do not constitute a gap)
        for (const auto& dt : *axis) {
            if (dt >= tm_init_datetime && dt >= tm_last_datetime) {
                driven_axis.push_back(dt);
            }
        }
    } else {
        // The aggregate system drives all the sub-systems on the fully aligned time axis
        size_t total = m_kdata.size();
        auto const* ks = m_kdata.data();
        for (size_t i = 0; i < total; ++i) {
            if (ks[i].datetime >= tm_init_datetime && ks[i].datetime >= tm_last_datetime) {
                driven_axis.push_back(ks[i].datetime);
            }
        }
    }
    // The cycle days are declared on the driven axis before the sub-system trading objects are
    // (re)calculated (the external setAdjustDates table takes precedence, see _buildCycleDates)
    _buildCycleDates(driven_axis);

    readyForRun();

    // Notify SE of the actually running system list (mapped with the prototypes), and start its
    // calculation
    if (m_se) {
        m_se->calculate(m_sys_list, m_kdata.getQuery());
    }

    // One writer per system, sharing the run-level stock table and node tree. The writers are
    // attached after readyForRun, when the sub-system trading objects of this run exist.
    _beginLedger();
    try {
        for (const auto& dt : driven_axis) {
            runMoment(dt);
        }
    } catch (...) {
        _endLedger(kdata);
        throw;
    }
    _endLedger(kdata);
    m_calculated = true;
}

void MultiSystem::_beginLedger() {
    m_ledger_session.reset();
    if (!m_tm) {
        return;
    }
    m_ledger_session = createAggregateAttributionRecorder(*this, m_kdata);
}

void MultiSystem::_endLedger(const KData& kdata) {
    if (m_ledger_session) {
        try {
            m_ledger_session->finish(kdata);
        } catch (const std::exception& e) {
            HKU_ERROR("[{}] decision ledger not closed: {}", name(), e.what());
        } catch (...) {
            HKU_ERROR("[{}] decision ledger not closed: unknown error", name());
        }
        m_ledger_session.reset();
    }
}

TradeSuggestionList MultiSystem::_toSuggestions(const SystemPtr& sys, const TradeRecordList& trades,
                                                const FundsRecord& funds_before,
                                                const Datetime& datetime) const {
    TradeSuggestionList result;
    // The "before-trade" fund benchmark of the sub-system (to prevent division by zero): used to
    // calculate the three ratios of the suggestion. The denominator is the net assets so that a
    // short book keeps a meaningful ratio.
    double base_assets = funds_before.net_assets();
    double base_cash = funds_before.cash;
    TMPtr sub_tm = sys->getTM();

    // One suggestion per executed leg (per instrument and TM primitive), never folded into one
    // signed net delta: the leg structure is the only thing the parent can mirror 1:1. A folded
    // net delta that crosses zero (e.g. a nested aggregate selling its long leg and opening a
    // short leg on the same instrument in one bar) is not expressible by any single TM primitive
    // -- the reconstructed one-leg order would sell more than the parent holds and be rejected.
    enum LegAction { LEG_BUY = 0, LEG_SELL, LEG_COVER, LEG_OPENSHORT };
    struct LegAcc {
        double number{0.0};
        price_t price{0.0};
    };
    std::map<std::pair<Stock, int>, LegAcc> legs;
    std::set<Stock> stocks;
    for (const auto& tr : trades) {
        int action;
        switch (tr.business) {
            case BUSINESS_BUY:
                action = LEG_BUY;
                break;
            case BUSINESS_SELL:
                action = LEG_SELL;
                break;
            case BUSINESS_BUY_SHORT:
                action = LEG_COVER;
                break;
            case BUSINESS_SELL_SHORT:
                action = LEG_OPENSHORT;
                break;
            default:
                continue;
        }
        if (tr.stock.isNull() || tr.number == 0.0) {
            continue;
        }
        LegAcc& acc = legs[{tr.stock, action}];
        acc.number += tr.number;
        if (tr.realPrice > 0.0) {
            acc.price = tr.realPrice;
        }
        stocks.insert(tr.stock);
    }

    // The post-trade book of every traded instrument (getPosition already reflects the just
    // executed trades), used for the CLEAR detection
    std::map<Stock, std::pair<double, double>> post_book;  // stock -> (long, short)
    if (sys->getTM()) {
        for (const auto& stock : stocks) {
            post_book[stock] = {sys->getTM()->getPosition(datetime, stock).number,
                                sys->getTM()->getShortPosition(stock).number};
        }
    }

    for (const auto& kv : legs) {
        const Stock& stock = kv.first.first;
        int action = kv.first.second;
        const LegAcc& acc = kv.second;
        if (stock.isNull() || acc.number == 0.0) {
            continue;
        }
        TradeSuggestion s;
        s.stock = stock;
        s.sys = sys;
        s.number = std::fabs(acc.number);
        s.plan_price = acc.price;
        s.plan_cash = s.number * s.plan_price * stock.unit();
        price_t plan_cash_acct = sub_tm ? sub_tm->toAccount(stock, s.plan_cash) : s.plan_cash;
        s.from = PART_SYSTEM;
        bool flattens = false;
        switch (action) {
            case LEG_BUY:
                s.type = SuggestionType::BUY;
                s.short_side = false;
                break;
            case LEG_SELL:
                s.short_side = false;
                flattens = post_book.count(stock) && post_book[stock].first == 0.0;
                s.type = flattens ? SuggestionType::CLEAR : SuggestionType::SELL;
                break;
            case LEG_COVER:
                s.short_side = true;
                flattens = post_book.count(stock) && post_book[stock].second == 0.0;
                s.type = flattens ? SuggestionType::CLEAR : SuggestionType::BUY;
                break;
            case LEG_OPENSHORT:
                s.type = SuggestionType::SELL;
                s.short_side = true;
                break;
        }
        // The three ratios: the sub-system before-trade net assets are the denominator. The sign
        // of assets_ratio encodes the direction (> 0 buy/cover, < 0 sell/open-short);
        // target_position_ratio carries the signed net target level of the instrument -- attached
        // to the first leg of the stock only, so that a per-suggestion summation does not double
        // the level of a two-leg crossing
        if (base_assets > 0.0 && s.plan_price > 0.0) {
            double ratio = plan_cash_acct / base_assets;
            if (ratio > 1.0) {
                ratio = 1.0;
            } else if (ratio < -1.0) {
                ratio = -1.0;
            }
            s.assets_ratio = (action == LEG_BUY || action == LEG_COVER) ? ratio : -ratio;
            bool first_leg_of_stock =
              std::none_of(result.begin(), result.end(),
                           [&stock](const TradeSuggestion& x) { return x.stock == stock; });
            if (first_leg_of_stock) {
                double long_pos = post_book.count(stock) ? post_book[stock].first : 0.0;
                double short_pos = post_book.count(stock) ? post_book[stock].second : 0.0;
                price_t target_value = (long_pos - short_pos) * s.plan_price * stock.unit();
                s.target_position_ratio =
                  (sub_tm ? sub_tm->toAccount(stock, target_value) : target_value) / base_assets;
            }
        }
        if (base_cash > 0.0) {
            s.cash_ratio = plan_cash_acct / base_cash;
        }
        result.push_back(s);
    }
    return result;
}

void MultiSystem::_queueOpenPending(const Datetime& date, const TradeSuggestionList& suggestions,
                                    bool is_adjust) {
    HKU_WARN_IF_RETURN(suggestions.empty(), void(), "Empty suggestions!");
    m_open_pending_assets =
      m_tm ? m_tm->getFunds(date, m_kdata.getQuery().kType()).total_assets() : 0.0;
    // Keyed by the driving day: a repeat drive of the same close day replaces the queued batch, so
    // that a double-driven session cannot silently double the orders executed at the next open
    if (!m_open_pending_date.isNull() && date == m_open_pending_date) {
        if (m_open_pending_retry) {
            return;  // keep the batch with the merged retry legs (a re-drive is idempotent)
        }
        m_open_pending_suggestions = suggestions;
        return;
    }
    // A batch left over from an earlier day was never consumed at an open (a session that only
    // drives the close): drop it, keeping only the latest batch. Warn once instead of on every
    // append, so the log is not flooded. A mode B retry batch is exempt: its legs mirror sub-system
    // fills that already happened, so they are merged into the new batch instead (the prices are
    // re-set at the next open).
    if (!m_open_pending_suggestions.empty() && !m_open_pending_retry) {
        if (!m_open_pending_notified) {
            m_open_pending_notified = true;
            HKU_DEBUG(
              "{}: un-executed open pending suggestions ({} from {}) were never consumed, "
              "dropped and replaced by the latest batch",
              name(), m_open_pending_suggestions.size(), m_open_pending_date);
        }
        m_open_pending_suggestions.clear();
    }
    m_open_pending_date = date;
    if (!m_open_pending_suggestions.empty() && m_open_pending_retry) {
        m_open_pending_adjust = m_open_pending_adjust || is_adjust;
        if (m_mode == "A") {
            // The mode A target is re-derived from the leaf intents on every rebalancing day and
            // the conversion nets the filled holdings only: a kept retry leg plus the re-derived
            // one would order the same delta twice, so the newest batch supersedes the queued legs
            m_open_pending_suggestions = suggestions;
        } else {
            TradeSuggestionList merged = m_open_pending_suggestions;
            merged.insert(merged.end(), suggestions.begin(), suggestions.end());
            m_open_pending_suggestions = merged;
        }
    } else {
        m_open_pending_suggestions = suggestions;
        m_open_pending_adjust = is_adjust;
    }
}

bool MultiSystem::_isAdjustDate(const Datetime& date) const {
    // The external rebalancing day table takes precedence: the rebalancing is only performed on the
    // dates hitting the table (used when PF maps the master adjust_mode / delay_to_trading_day)
    if (!date.isNull()) {
        if (!m_adjust_dates.empty()) {
            return m_adjust_dates.find(date.startOfDay()) != m_adjust_dates.end();
        }
        // The calendar modes use the period rule directly (the bulk run and the live / nested
        // entries share it, so a single-bar live feed is handled correctly)
        if (!_periodStart(date).isNull()) {
            return _isAdjustDateByPeriod(date, m_last_adjust_period);
        }
    }
    // Fallback: rebalance every m_adjust_cycle close days
    if (m_adjust_cycle <= 1) {
        return true;
    }
    return (m_close_day_index % static_cast<size_t>(m_adjust_cycle)) == 0;
}

bool MultiSystem::_isAdjustDateByPeriod(const Datetime& date, const Datetime& last_period) const {
    Datetime period_start = _periodStart(date);
    HKU_IF_RETURN(period_start.isNull(), false);
    Datetime target = period_start + Days(m_adjust_cycle > 0 ? m_adjust_cycle - 1 : 0);
    if (!m_delay_to_trading_day) {
        return date.startOfDay() == target;
    }
    return date.startOfDay() >= target && last_period != period_start;
}

TradeSuggestionList MultiSystem::_netSuggestions(const Datetime& date,
                                                 const TradeSuggestionList& suggestions) const {
    struct Leg {
        double buy{0.0};
        double sell{0.0};
        double clear_num{0.0};
        bool clear{false};
        price_t buy_price{0.0};
        price_t sell_price{0.0};
        price_t clear_price{0.0};
        SystemPtr sys;
        bool mirror_same_time{false};
    };
    // Mirror legs and parent legs have different SP bases, so they are netted separately; a mirror
    // leg is further split by its fill timing (a same-time mirror keeps the member's fill price, a
    // cross-time mirror is repriced with the member's own SP) and by its source sub-system, so no
    // group ever shares the last leg's price basis or another member's SP
    std::map<std::tuple<Stock, bool, bool, bool, const System*>, Leg> legs;
    for (const auto& s : suggestions) {
        if (s.stock.isNull() || s.plan_price <= 0.0) {
            continue;
        }
        if (s.type != SuggestionType::BUY && s.type != SuggestionType::SELL &&
            s.type != SuggestionType::CLEAR) {
            continue;
        }
        const bool is_mirror = (s.from == PART_SYSTEM);
        const bool same_time = is_mirror && s.mirror_same_time;
        const System* sys_key = is_mirror ? s.sys.get() : nullptr;
        Leg& leg = legs[std::make_tuple(s.stock, s.short_side, is_mirror, same_time, sys_key)];
        leg.sys = s.sys;
        leg.mirror_same_time = same_time;
        double num = std::abs(s.number);
        if (s.type == SuggestionType::BUY) {
            leg.buy += num;
            leg.buy_price = s.plan_price;
        } else if (s.type == SuggestionType::SELL) {
            leg.sell += num;
            leg.sell_price = s.plan_price;
        } else {
            leg.clear = true;
            leg.clear_num += num;
            leg.clear_price = s.plan_price;
        }
    }

    TradeSuggestionList result;
    HKU_IF_RETURN(!m_tm, result);
    for (const auto& item : legs) {
        const Stock& stock = std::get<0>(item.first);
        const bool short_side = std::get<1>(item.first);
        const bool is_mirror = std::get<2>(item.first);
        const Leg& leg = item.second;
        double current =
          short_side ? m_tm->getShortPosition(stock).number : m_tm->getPosition(date, stock).number;
        // The same-batch legs that increase the side: the CLEAR may cover them when it is the
        // full-close form (number >= MAX_DOUBLE)
        double same_batch = short_side ? leg.sell : leg.buy;
        double clear_amount = 0.0;
        if (leg.clear) {
            // A CLEAR only clears the attributable part (the sum of the clearing legs), never the
            // whole parent book when several child books hold the same instrument
            double cap = (leg.clear_num <= 0.0 || leg.clear_num >= MAX_DOUBLE)
                           ? (current + same_batch)
                           : leg.clear_num;
            clear_amount = std::min(std::max(0.0, cap), current + same_batch);
        }
        // net > 0: buy a long / cover a short; net < 0: sell a long / open a short
        double net =
          short_side ? (clear_amount + leg.buy - leg.sell) : (leg.buy - leg.sell - clear_amount);
        if (std::abs(net) < 1e-9) {
            continue;
        }
        price_t price = net > 0.0 ? (leg.buy > 0.0 ? leg.buy_price : leg.clear_price)
                                  : (leg.sell > 0.0 ? leg.sell_price : leg.clear_price);
        if (price <= 0.0) {
            continue;
        }
        TradeSuggestion s;
        s.stock = stock;
        s.sys = leg.sys;
        s.short_side = short_side;
        s.type = net > 0.0 ? SuggestionType::BUY : SuggestionType::SELL;
        s.number = std::abs(net);
        s.plan_price = price;
        s.from = is_mirror ? PART_SYSTEM : PART_SIGNAL;
        s.mirror_same_time = is_mirror && leg.mirror_same_time;
        result.push_back(s);
    }
    return result;
}

price_t MultiSystem::_slippagePrice(const SlippagePtr& sp, const Stock& stock, const Datetime& date,
                                    price_t plan_price, const KRecord& src_today, bool buy,
                                    bool short_side) const {
    price_t price = plan_price;
    if (sp) {
        price = buy ? (short_side ? sp->getRealBuyShortPrice(date, plan_price)
                                  : sp->getRealBuyPrice(date, plan_price))
                    : (short_side ? sp->getRealSellShortPrice(date, plan_price)
                                  : sp->getRealSellPrice(date, plan_price));
    }
    if (!std::isfinite(price) || price <= 0.0) {
        price = plan_price;
    } else {
        price = roundEx(price, stock.isNull() ? 2 : stock.precision());
    }
    if (src_today.isValid() && (price < src_today.lowPrice || price > src_today.highPrice)) {
        price = std::min(std::max(price, src_today.lowPrice), src_today.highPrice);
    }
    return price;
}

KRecord MultiSystem::_getSrcBar(const Datetime& date, const Stock& stock) {
    if (stock.isNull()) {
        return Null<KRecord>();
    }
    KData kdata = _getStockSrcKData(stock);
    size_t pos = kdata.getPos(date);
    return pos == Null<size_t>() ? Null<KRecord>() : kdata.getKRecord(pos);
}

price_t MultiSystem::_suggestionExecPrice(const Datetime& date, const TradeSuggestion& s) {
    // A same-time mirror keeps the member's real fill price (already SP-adjusted, no fixup clamp)
    if (s.from == PART_SYSTEM && s.mirror_same_time) {
        return s.plan_price;
    }
    // Parent legs use the parent SP; a mirror leg uses its own sub-system's SP only (never the
    // parent SP, even when its source system is unknown)
    SlippagePtr sp = m_sp;
    if (s.from == PART_SYSTEM) {
        sp = s.sys ? s.sys->m_sp : SlippagePtr();
    }
    return _slippagePrice(sp, s.stock, date, s.plan_price, _getSrcBar(date, s.stock),
                          s.type == SuggestionType::BUY, s.short_side);
}

void MultiSystem::_executeSuggestions(const Datetime& date, const TradeSuggestionList& suggestions,
                                      KQuery::KType ktype, TradeRecordList& out_trades,
                                      bool check_tradable_all) {
    TradeSuggestionList netted = _netSuggestions(date, suggestions);
    // The parent target is decided here, before any leg is placed, so the attribution can tell an
    // unfilled target from a position that was never intended
    if (m_ledger_session) {
        m_ledger_session->recordParentTargets(date, netted);
    }
    // A mode A leg is the parent's own target delta: a bar the parent cannot trade is skipped like
    // a missing quote (the intent is re-sampled at the next rebalancing close). The mode B legs
    // mirror the sub-system fills, which the sub-system itself gated already
    const bool check_tradable = check_tradable_all;
    // The parent places its own legs, so it has to book the L3 gap like a sub-system would:
    // a size clipped here is the "second ordering friction" the attribution must be able to see
    auto ledger_l3 = [&](const TradeSuggestion& s, bool cut, AttributionDecisionCause cause,
                         double in_qty, double out_qty, bool market_refusal = false) {
        if (!m_ledger_session) {
            return;
        }
        // A full-close request carries MAX_DOUBLE: record the actual book quantity it resolves to
        double resolved_in = in_qty;
        if (!std::isfinite(resolved_in) || std::abs(resolved_in) >= MAX_DOUBLE) {
            resolved_in = s.short_side ? m_tm->getShortPosition(s.stock).number
                                       : m_tm->getPosition(date, s.stock).number;
        }
        const double resolved_out = std::isfinite(out_qty) ? out_qty : 0.0;
        m_ledger_session->recordParentLeg(date, s.stock, s.plan_price, s.short_side, cause,
                                          resolved_in, resolved_out, cut, market_refusal);
    };
    // The slippage result of a leg is resolved once per batch and reused: the cash feasibility
    // estimate and the order must share the same price, and a stateful model (e.g. a random
    // slippage) must not be consumed twice for one leg
    std::vector<price_t> exec_prices(netted.size(), 0.0);
    std::vector<bool> exec_priced(netted.size(), false);
    auto leg_exec_price = [&](size_t i) -> price_t {
        if (!exec_priced[i]) {
            exec_prices[i] = _suggestionExecPrice(date, netted[i]);
            exec_priced[i] = true;
        }
        return exec_prices[i];
    };
    // The cash-generating group runs first (sell a long, open a short) so that the freed cash backs
    // the cash-consuming group (cover a short, buy a long) that runs afterwards
    for (size_t i = 0; i < netted.size(); ++i) {
        const TradeSuggestion& s = netted[i];
        if (s.stock.isNull()) {
            continue;
        }
        // The netted list only carries BUY / SELL: the buys and the short covers belong to the
        // cash-consuming group below
        if (s.type != SuggestionType::SELL) {
            continue;
        }
        // SELL: sell the suggested quantity (in mode A it is rewritten to the parent account
        // quantity; in mode B the sub-instruction is passed through). The number is always
        // positive; a short-side SELL opens/increases a short (sellShort)
        double num = s.number;
        if (num < 0.0) {
            num = -num;  // Defensive: legacy custom AF may still emit a negative number
        }
        if (num <= 0.0) {
            continue;
        }
        double min_trade = s.stock.minTradeNumber();
        if (s.short_side) {
            // A netted short open must still respect the lot size
            if (min_trade > 0.0) {
                num = floorToMultiple(num, min_trade);
                if (!std::isfinite(num) || num < min_trade) {
                    ledger_l3(s, true, AttributionDecisionCause::LotSize, s.number, 0.0);
                    continue;
                }
            }
        } else if (min_trade > 0.0) {
            // A full odd-lot liquidation (CLEAR folded into SELL) is declared as a whole position
            // sell, which the trade manager accepts without a board-lot check
            double hold = m_tm->getPosition(date, s.stock).number;
            if (num < min_trade && !nearly_equal(num, min_trade) && hold > 0.0 &&
                nearly_equal(num, hold)) {
                num = MAX_DOUBLE;
            }
        }
        // No quote (e.g. suspended): a 0-price sell would wipe the holding, skip it
        AttributionDecisionCause untradable = s.plan_price <= 0.0
                                                ? AttributionDecisionCause::Suspended
                                                : AttributionDecisionCause::None;
        if (untradable == AttributionDecisionCause::None && check_tradable) {
            untradable = _untradableReasonAt(date, s.stock, false);
        }
        if (untradable != AttributionDecisionCause::None) {
            HKU_DEBUG("Skip the SELL suggestion, {} cannot be traded on {}", s.stock.market_code(),
                      date);
            // A market-given refusal carries no knob, so it is booked against no part
            ledger_l3(s, false, untradable, num, 0.0, true);
            continue;
        }
        price_t exec_price = leg_exec_price(i);
        TradeRecord tr = s.short_side ? m_tm->sellShort(date, s.stock, exec_price, num, 0.0, 0.0,
                                                        s.plan_price, PART_SYSTEM, "MultiSystem")
                                      : m_tm->sell(date, s.stock, exec_price, num, 0.0, 0.0,
                                                   s.plan_price, PART_SYSTEM, "MultiSystem");
        if (tr.isNull()) {
            ledger_l3(s, false, AttributionDecisionCause::None, num, 0.0);
        } else {
            out_trades.push_back(tr);
            if (tr.number + 1e-9 < num) {
                ledger_l3(s, true, AttributionDecisionCause::None, num, tr.number);
            }
        }
    }

    // L3 cash feasibility: the mandatory short covers claim the cash first (a short left open is
    // not the intended target and a cover reduces the wrong-direction exposure); only the long
    // buys are scaled down, with the cash left after the covers as their budget. A plain-book
    // cover pays its notional, while a margin-accounted one returns the released margin instead,
    // so only the former is charged here. The long buys follow the accounting of the trade
    // manager leg by leg: a margin-accounted leg pays its margin, a plain one the full notional.
    // The requirement always includes the commission, otherwise the last leg of a topped-up batch
    // is rejected
    auto buy_cost_total = [&](const TradeSuggestion& s, double qty, price_t exec_price) {
        return m_tm->toAccount(s.stock, qty * exec_price * s.stock.unit() +
                                          m_tm->getBuyCost(date, s.stock, exec_price, qty).total);
    };
    // The cash an opening of the long leg really pays, exactly like TradeManager::buy does
    auto leg_cash_need = [&](const TradeSuggestion& s, double qty, price_t exec_price) {
        if (!m_tm->isMarginAccounted(s.stock)) {
            return buy_cost_total(s, qty, exec_price);
        }
        price_t locked =
          m_tm->getOpenMarginToLock(date, s.stock, exec_price, qty, MarginSide::LONG);
        // A model reporting no requirement cannot book the holding by margin, so the trade manager
        // falls back to the cash books and the leg pays the full notional
        if (!(locked > 0.0)) {
            return buy_cost_total(s, qty, exec_price);
        }
        return m_tm->toAccount(s.stock,
                               locked + m_tm->getBuyCost(date, s.stock, exec_price, qty).total);
    };
    // The cover quantity of a short leg: capped at the short book and rounded down to board lots.
    // A leg that would leave a remainder below one lot takes the whole book instead: the trade
    // manager refuses a sub-lot cover, so such a remainder could never be closed afterwards (a
    // bonus share / consolidation adjustment turns a lot-aligned short into an odd one)
    auto cover_qty = [&](const TradeSuggestion& s) {
        double short_num = m_tm->getShortPosition(s.stock).number;
        if (short_num <= 0.0 || s.number <= 0.0) {
            return 0.0;
        }
        double min_trade = s.stock.minTradeNumber();
        double qty = std::min(s.number, short_num);
        if (min_trade <= 0.0) {
            return qty;
        }
        qty = floorToMultiple(qty, min_trade);
        if (!std::isfinite(qty)) {
            return 0.0;  // An out-of-range lot quotient: refuse instead of returning a NaN cover
        }
        double remainder = short_num - qty;
        return (remainder < min_trade && !nearly_equal(remainder, min_trade)) ? short_num : qty;
    };
    double need_plain_cover_cash = 0.0;  // only the plain books pay cash for a cover
    // The scale denominator: exactly the cash the long legs pay, i.e. the margin or the full
    // notional. It is also what the optional top-up must deposit, aligned with
    // System::_autoCheckin
    double need_buy_cash = 0.0;
    for (size_t i = 0; i < netted.size(); ++i) {
        const TradeSuggestion& s = netted[i];
        if (s.stock.isNull() || s.plan_price <= 0.0) {
            continue;
        }
        if (s.type != SuggestionType::BUY) {
            continue;  // SELL legs generate cash
        }
        if (s.short_side) {
            double qty = cover_qty(s);
            if (qty <= 0.0) {
                continue;
            }
            // A margin-accounted short returns its margin and settles the profit instead of paying
            // the notional, so only the plain books need the cash
            if (m_tm->getShortPosition(s.stock).margin <= 0.0) {
                need_plain_cover_cash += buy_cost_total(s, qty, leg_exec_price(i));
            }
            continue;
        }
        double min_trade = s.stock.minTradeNumber();
        if (min_trade <= 0.0) {
            continue;
        }
        double aligned = floorToMultiple(s.number, min_trade);
        if (!std::isfinite(aligned) || aligned < min_trade) {
            continue;  // Below one lot: the leg is never ordered
        }
        // The requirement is measured on the intent the scale is applied to, not on the lot
        // aligned quantity: flooring twice would leave the batch one lot per leg above the cash
        need_buy_cash += leg_cash_need(s, s.number, leg_exec_price(i));
    }
    price_t cash = m_tm->getFunds(date, ktype).cash;
    // The optional top-up (aligned with MoneyManagerBase::auto_checkin): deposit the gap the legs
    // really pay, so every leg is cash-covered and can be filled at its planned quantity. It
    // raises the parent principal instead of borrowing, so it is meant to keep the planned
    // quantities tradable, not as a funding policy
    if (m_auto_checkin && need_plain_cover_cash + need_buy_cash > cash) {
        price_t gap = roundUp(need_plain_cover_cash + need_buy_cash - cash, m_tm->precision());
        if (m_tm->checkin(date, gap)) {
            cash = m_tm->getFunds(date, ktype).cash;
        } else {
            HKU_WARN(
              "{}: auto_checkin could not deposit the cash gap, the batch is scaled to the current "
              "cash!",
              name());
        }
    }
    // A plain-book cover pays its notional from the cash, and the covers are never scaled down (a
    // partial cover would leave a position nobody asked for), so a shortfall makes the leg fail at
    // the trade manager and leaves the short to the next rebalancing close. Report it once instead
    // of leaving only the trade manager rejection in the log
    if (need_plain_cover_cash > cash && !m_cover_cash_warned) {
        m_cover_cash_warned = true;
        HKU_WARN(
          "{}: the short covers need {:.2f} cash but only {:.2f} is available; a plain-book cover "
          "is not scaled down, the uncovered short is retried at the next rebalancing close (turn "
          "on auto_checkin to top up the account)",
          name(), need_plain_cover_cash, cash);
    }
    double cash_scale = 1.0;
    if (need_buy_cash > 0.0) {
        double available = cash - need_plain_cover_cash;
        if (available < need_buy_cash) {
            cash_scale = available > 0.0 ? available / need_buy_cash : 0.0;
            HKU_DEBUG(
              "The BUY suggestions need {:.2f} cash but only {:.2f} left after the covers, scale "
              "down by {:.2f}",
              need_buy_cash, available, cash_scale);
        }
    }

    // The short covers: a netted cover buys back the targeted quantity (capped at the current
    // short book)
    for (size_t i = 0; i < netted.size(); ++i) {
        const TradeSuggestion& s = netted[i];
        if (s.stock.isNull() || !s.short_side || s.type != SuggestionType::BUY) {
            continue;
        }
        AttributionDecisionCause untradable = s.plan_price <= 0.0
                                                ? AttributionDecisionCause::Suspended
                                                : AttributionDecisionCause::None;
        if (untradable == AttributionDecisionCause::None && check_tradable) {
            untradable = _untradableReasonAt(date, s.stock, true);
        }
        if (untradable != AttributionDecisionCause::None) {
            HKU_DEBUG("Skip the BUY suggestion, {} cannot be traded on {}", s.stock.market_code(),
                      date);
            // A market-given refusal carries no knob, so it is booked against no part
            ledger_l3(s, false, untradable, cover_qty(s), 0.0, true);
            continue;
        }
        double short_num = m_tm->getShortPosition(s.stock).number;
        double num = cover_qty(s);
        if (num <= 0.0) {
            continue;
        }
        if (num >= short_num) {
            // Flatten the book through the full-close sentinel: a sub-lot remainder of an odd
            // (bonus-adjusted) short is not accepted as a plain order number by the trade manager
            num = MAX_DOUBLE;
        }
        // The requested quantity is the order quantity, not the whole short book: a partial cover
        // must not record the remainder as a cut
        const double requested = num >= MAX_DOUBLE ? short_num : num;
        price_t exec_price = leg_exec_price(i);
        TradeRecord tr = m_tm->buyShort(date, s.stock, exec_price, num, 0.0, 0.0, s.plan_price,
                                        PART_SYSTEM, "MultiSystem");
        if (tr.isNull()) {
            ledger_l3(s, false, AttributionDecisionCause::CashInsufficient, requested, 0.0);
        } else {
            out_trades.push_back(tr);
            cash = m_tm->getFunds(date, ktype).cash;
            if (tr.number + 1e-9 < requested) {
                ledger_l3(s, true, AttributionDecisionCause::None, requested, tr.number);
            }
        }
    }

    for (size_t i = 0; i < netted.size(); ++i) {
        const TradeSuggestion& s = netted[i];
        if (s.stock.isNull() || s.type != SuggestionType::BUY || s.short_side) {
            continue;  // The short covers have already run above
        }
        if (s.number <= 0.0) {
            continue;
        }
        AttributionDecisionCause untradable = s.plan_price <= 0.0
                                                ? AttributionDecisionCause::Suspended
                                                : AttributionDecisionCause::None;
        if (untradable == AttributionDecisionCause::None && check_tradable) {
            untradable = _untradableReasonAt(date, s.stock, true);
        }
        if (untradable != AttributionDecisionCause::None) {
            HKU_DEBUG("Skip the BUY suggestion, {} cannot be traded on {}", s.stock.market_code(),
                      date);
            // A market-given refusal carries no knob, so it is booked against no part
            ledger_l3(s, false, untradable, s.number, 0.0, true);
            continue;
        }
        double min_trade = s.stock.minTradeNumber();
        if (min_trade <= 0.0) {
            HKU_WARN("Invalid minTradeNumber {} of {}, skip the BUY suggestion!", min_trade,
                     s.stock.market_code());
            ledger_l3(s, false, AttributionDecisionCause::LotSize, s.number, 0.0);
            continue;
        }
        double qty = floorToMultiple(s.number * cash_scale, min_trade);
        if (!std::isfinite(qty)) {
            ledger_l3(s, false, AttributionDecisionCause::LotSize, s.number, 0.0);
            continue;
        }
        price_t exec_price = leg_exec_price(i);
        if (qty >= min_trade && m_tm->isMarginAccounted(s.stock)) {
            // A margin-accounted leg pays only its margin, so the cash on hand buys more than the
            // notional; the cash shrinks after every fill, hence the buying power is re-evaluated
            // leg by leg, otherwise the tail of the batch is rejected by the TM
            constexpr double BUY_POWER_MARGIN = 0.995;
            double cap_qty = m_tm->getMaxOpenNumber(date, s.stock, exec_price,
                                                    cash * BUY_POWER_MARGIN, MarginSide::LONG);
            // A model reporting no requirement books the leg by cash: the trade manager decides
            if (cap_qty > 0.0 && cap_qty < qty) {
                HKU_DEBUG(
                  "The BUY leg of {} is reduced from {:.0f} to {:.0f} by the margin buying power",
                  s.stock.market_code(), qty, cap_qty);
                qty = cap_qty;
            }
        }
        // The gap between the planned quantity and what the parent account can afford is exactly
        // the second-ordering friction, so it is booked before the order goes out
        if (qty + 1e-9 < s.number) {
            const bool cash_bound = qty < min_trade && !nearly_equal(qty, min_trade) &&
                                    (s.number >= min_trade || nearly_equal(s.number, min_trade));
            ledger_l3(s, true,
                      cash_bound ? AttributionDecisionCause::CashInsufficient
                                 : AttributionDecisionCause::LotSize,
                      s.number, std::max(0.0, qty));
        }
        if (qty >= min_trade || nearly_equal(qty, min_trade)) {
            TradeRecord tr = m_tm->buy(date, s.stock, exec_price, qty, 0.0, 0.0, s.plan_price,
                                       PART_SYSTEM, "MultiSystem");
            if (tr.isNull()) {
                ledger_l3(s, false, AttributionDecisionCause::CashInsufficient, qty, 0.0);
            } else {
                out_trades.push_back(tr);
                cash = m_tm->getFunds(date, ktype).cash;
                if (tr.number + 1e-9 < qty) {
                    ledger_l3(s, true, AttributionDecisionCause::None, qty, tr.number);
                }
            }
        }
    }
}

MomentResult MultiSystem::runMoment(const Datetime& datetime) {
    MomentResult result;
    HKU_IF_RETURN(!m_tm, result);
    result.datetime = datetime;
    KQuery::KType ktype = m_kdata.getQuery().kType();

    result.funds_before_open = m_tm->getFunds(datetime, ktype);

    // The open stage: drive the sub-systems to fulfill the delayed requests, and collect the open
    // trades (used by the close stage to aggregate into the parent suggestions)
    MomentResult open_result = runMomentOnOpen(datetime);
    result.tradesOnOpen = open_result.tradesOnOpen;

    result.funds_before_close = m_tm->getFunds(datetime, ktype);

    // The close stage: drive the sub-systems to generate signals, merge the "open+close" trades and
    // aggregate them into the suggestions, the parent orders uniformly
    TradeRecordList executed = _closePhase(datetime);
    for (auto& tr : executed) {
        result.tradesOnClose.push_back(tr);
        m_trade_list.push_back(tr);
    }

    // The aggregate target orders queued for the next open (trade_on_close=false)
    result.pendingOnNextOpen = m_open_pending_suggestions;
    result.suggestions = m_last_suggestions;

    result.funds = m_tm->getFunds(datetime, ktype);

    // Mirror the base composite contract: surface the parent account's current holdings so that an
    // upper aggregate or the live driver sees the aggregate positions rather than an empty list
    PositionRecordList positions = m_tm->getPositionList();
    result.positions.insert(result.positions.end(), positions.begin(), positions.end());
    PositionRecordList short_positions = m_tm->getShortPositionList();
    result.positions.insert(result.positions.end(), short_positions.begin(), short_positions.end());
    return result;
}

MomentResult MultiSystem::runMomentOnOpen(const Datetime& datetime) {
    if (m_sub_index.empty() && !m_not_ready_warned) {
        m_not_ready_warned = true;
        HKU_WARN("[{}] driven without readyForRun: no sub-system is indexed, nothing will run!",
                 name());
    }
    MomentResult result;
    HKU_IF_RETURN(!m_tm, result);
    result.datetime = datetime;
    // The axis day is noted once per stage (the lag history, see _noteAxisDate), before any
    // member drive decision of this day
    _noteAxisDate(datetime);
    // The parent handles the delisted instruments uniformly at the open stage: force selling the
    // parent holdings
    TradeRecordList delist_trades = _forceSellDelisted(datetime);
    for (auto& tr : delist_trades) {
        result.tradesOnOpen.push_back(tr);
        m_trade_list.push_back(tr);
    }

    // The margin call armed by the last parent settlement flattens the parent book at this open,
    // before any queued entry. A queued entry would rebuild the position at this very open and
    // defeat the risk control, so the entry legs are dropped; the exit legs are kept because they
    // only cut risk (System::_liquidateOnOpen does the same on a plain system).
    if (m_tm->isForcedLiquidationQueued(datetime)) {
        TradeRecordList liquidated = _liquidateParentOnOpen(datetime);
        for (auto& tr : liquidated) {
            result.tradesOnOpen.push_back(tr);
            m_trade_list.push_back(tr);
        }
        if (!liquidated.empty()) {
            // A queued delayed entry of a member would rebuild the flattened position at this very
            // open, so the entry intents of the whole member tree are voided
            for (auto& sys : m_sys_list) {
                dropMemberEntryRequests(sys);
            }
            auto& pending = m_open_pending_suggestions;
            pending.erase(
              std::remove_if(pending.begin(), pending.end(),
                             [](const TradeSuggestion& s) {
                                 return (s.type == SuggestionType::BUY && !s.short_side) ||
                                        (s.type == SuggestionType::SELL && s.short_side);
                             }),
              pending.end());
            if (pending.empty()) {
                _clearOpenPendingBatch();
            }
        }
    }

    // The deferred quota calibration of the last rebalancing close executes at this open, before
    // the queued suggestions, so all legs share one price basis
    TradeRecordList calibration_trades;
    Datetime calibration_date = m_pending_calibration_date;
    double calibration_assets = m_pending_calibration_assets;
    bool had_calibration = !m_pending_calibration.empty();
    if (had_calibration) {
        _executePendingCalibration(datetime, m_kdata.getQuery().kType(), calibration_trades);
        for (auto& tr : calibration_trades) {
            result.tradesOnOpen.push_back(tr);
            m_trade_list.push_back(tr);
        }
    }

    // trade_on_close=false: the suggestions converted on the last rebalancing day are executed
    // uniformly at this open (re-priced by the open price of the day)
    TradeRecordList executed_open;
    Datetime pending_date = m_open_pending_date;
    double pending_assets = m_open_pending_assets;
    if (!m_trade_on_close && !m_open_pending_suggestions.empty()) {
        TradeSuggestionList executable;
        TradeSuggestionList retry;
        // A cross-day queued batch (both a parent target leg and a cross-day mirror leg) is
        // executed at this open: re-price it to this open's market basis and gate on tradability
        // (the same-open mirror batch never queues here and is gated by the member itself)
        for (auto& s : m_open_pending_suggestions) {
            price_t op = _getOpenPrice(datetime, s.stock);
            const bool pending_is_buy = (s.type == SuggestionType::BUY);
            if (op > 0.0 && _isTradableAt(datetime, s.stock, pending_is_buy)) {
                s.plan_price = op;
                s.mirror_same_time = false;
                executable.push_back(s);
            } else {
                retry.push_back(s);  // No quote or not tradable: leave it to the next open
            }
        }
        KQuery::KType kt = m_kdata.getQuery().kType();
        if (!executable.empty()) {
            _executeSuggestions(datetime, executable, kt, executed_open, true);
            for (auto& tr : executed_open) {
                result.tradesOnOpen.push_back(tr);
                m_trade_list.push_back(tr);
            }
        }
        m_open_pending_suggestions = retry;
        m_open_pending_retry = !retry.empty();
        if (retry.empty()) {
            m_open_pending_date = Datetime();
            m_open_pending_assets = 0.0;
        }
    }

    // A new day: clear and rebuild the open trade buffer of every sub-system (used by the close
    // stage of this layer for the aggregation). Note: the open trades of the sub-systems happen on
    // their own (virtual) accounts, they are only cached into m_open_trades for the close merge of
    // this layer; they are [not counted] into the tradesOnOpen of the parent itself -- otherwise
    // when this MultiSystem is a sub-system of an upper aggregate, the upper layer would count
    // these grand-system raw open trades and the net trades already executed by this layer's close
    // together (nested double counting), causing the wrong direction/quantity of the parent
    // suggestion. The open trades of the parent's own account (e.g. the delisting forced
    // liquidation) have been merged into result.tradesOnOpen above, conforming to the MomentResult
    // contract.
    m_open_trades.assign(m_sys_list.size(), TradeRecordList{});
    m_sub_funds_before.assign(m_sys_list.size(), FundsRecord{});
    m_open_trades_date = datetime;
    KQuery::KType ktype = m_kdata.getQuery().kType();
    const bool mode_c = (getMode() == "C");
    if (mode_c) {
        // The legacy open stage of the Portfolio without AF, part 1: the force-sell pool is swept
        // first. A sub-system whose holding reached zero leaves the pool; while the forced
        // liquidation is on, the still held ones are sold at the open.
        for (auto iter = m_force_sell_list.begin(); iter != m_force_sell_list.end();) {
            if (_subTreeHoldNumber(*iter, datetime) <= 0.0) {
                iter = m_force_sell_list.erase(iter);
                continue;
            }
            if (m_sell_at_not_selected) {
                TradeRecordList sold;
                _forceSellSubTree(*iter, datetime, true, sold);
                for (auto& tr : sold) {
                    result.tradesOnOpen.push_back(tr);
                    m_trade_list.push_back(tr);
                }
            }
            ++iter;
        }
    }

    // The "before-trade" fund snapshot of every sub-system on that day (before the open drive),
    // used by the close stage _toSuggestions to calculate the three ratios. Mode C takes it for all
    // of them (also for the ones it does not drive), so that a sub-system admitted the very same
    // day still has a valid ratio denominator.
    for (size_t i = 0; i < m_sys_list.size(); ++i) {
        if (m_sys_list[i]->getTM()) {
            // The member-visible time: a snapshot at the axis day would advance the member holdings
            // through the corporate actions of a day it has not seen yet
            m_sub_funds_before[i] =
              m_sys_list[i]->getTM()->getFunds(_subLegDate(m_sys_list[i], datetime), ktype);
        }
    }

    // The sub-systems to drive at the open. Mode C drives the pools in their own order (the cash
    // competition order of the shared account) and never drives a sub-system that the SE has not
    // admitted, so an entry cannot happen behind the SE gate. @note the legacy engine skipped the
    // open drive on the rebalancing days altogether, which strands the delayed requests when
    // trade_on_close=false; here the open drive is kept on every day instead, which is neutral for
    // the golden case (trade_on_close=true produces no delayed request at all).
    SystemList drive_list;
    if (mode_c) {
        // The forced liquidation drives the pool to mirror its open sweep; the watch-only opt-in
        // drives it so the removed holding keeps running its own exit logic (no forced selling)
        if (m_sell_at_not_selected || m_keep_watch_force_sell) {
            drive_list.insert(drive_list.end(), m_force_sell_list.begin(), m_force_sell_list.end());
        }
        if (m_se) {
            drive_list.insert(drive_list.end(), m_running_order.begin(), m_running_order.end());
        } else {
            drive_list = m_sys_list;
        }
    } else {
        drive_list = m_sys_list;
    }

    for (auto& sys : drive_list) {
        size_t i = _subIndex(sys);
        if (i == Null<size_t>()) {
            continue;
        }
        MomentResult sub = _driveMemberOnOpen(sys, datetime);
        for (auto& tr : sub.tradesOnOpen) {
            m_open_trades[i].push_back(tr);
            if (mode_c) {
                // Mode C: those open trades happen ON the real account of the parent, so they are
                // surfaced by this layer as well; in mode A/B they stay shadow bookkeeping and are
                // deliberately not counted here (see the nested double counting note above).
                result.tradesOnOpen.push_back(tr);
                m_trade_list.push_back(tr);
            }
        }
    }

    // Mode B with trade_on_close=false: mirror the member's open fills in this very open stage
    // (same-time mirror, keeping the member's real fill price without adding the parent SP).
    // The member suggestions are merged into one batch before the pass-through AF and the
    // execution, so the open legs share one cash budget with the sells ahead of the buys
    // regardless of the member order; the netting still splits by source sub-system, so no
    // member's fill is netted against another's. The consumed buffer is cleared so the close
    // stage does not mirror the same fills again.
    if (getMode() == "B" && !m_trade_on_close) {
        TradeSuggestionList suggestions;
        KQuery::KType kt = m_kdata.getQuery().kType();
        for (size_t i = 0; i < m_sys_list.size(); ++i) {
            if (m_open_trades[i].empty()) {
                continue;
            }
            TradeSuggestionList open_sug =
              _toSuggestions(m_sys_list[i], m_open_trades[i], m_sub_funds_before[i], datetime);
            m_open_trades[i].clear();
            for (auto& s : open_sug) {
                s.mirror_same_time = true;
                suggestions.push_back(s);
            }
        }
        if (!suggestions.empty()) {
            const auto ledger_before = suggestions;
            getAF()->allocateTargets(datetime, m_tm, suggestions, AllocateFundsBase::Weights(),
                                     m_kdata.getQuery(), getMode());
            if (m_ledger_session) {
                m_ledger_session->recordAfRewrite(datetime, ledger_before, suggestions);
            }
            TradeRecordList mirror_trades;
            _executeSuggestions(datetime, suggestions, kt, mirror_trades);
            for (auto& tr : mirror_trades) {
                result.tradesOnOpen.push_back(tr);
                m_trade_list.push_back(tr);
            }
        }
    }

    // The turnover of the rebalancing executions at this open: the deferred calibration legs (a
    // toc=false rebalancing or a toc=true suspended close), a batch queued on a rebalancing close
    // and the mode C fills (a continuous-mirror batch of the modes A/B is not rebalancing turnover
    // and is not counted)
    if (!m_trade_on_close || had_calibration) {
        double traded = 0.0;
        for (const auto& tr : result.tradesOnOpen) {
            traded += tr.number * tr.realPrice * tr.stock.unit();
        }
        Datetime adjust_date = calibration_date;
        double assets = calibration_assets;
        if (adjust_date.isNull()) {
            if (m_open_pending_adjust) {
                adjust_date = pending_date;
                assets = pending_assets;
            } else if (getMode() == "C" || getMode() == "B") {
                // The mode C surfaced fills and the mode B open mirrors keep the last rebalance
                // attribution; a mirror on a non-rebalancing day is not rebalancing turnover
                adjust_date = m_open_turnover_date;
                assets = m_open_turnover_assets;
            }
        }
        if (!adjust_date.isNull() && assets > 0.0 && traded > 0.0) {
            m_adjust_turnover.push_back({adjust_date, traded / assets});
        }
        m_open_turnover_date = Datetime();
        m_open_turnover_assets = 0.0;
        if (m_open_pending_suggestions.empty()) {
            m_open_pending_adjust = false;
        }
    }
    return result;
}

MomentResult MultiSystem::runMomentOnClose(const Datetime& datetime) {
    MomentResult result;
    HKU_IF_RETURN(!m_tm, result);
    result.datetime = datetime;
    KQuery::KType ktype = m_kdata.getQuery().kType();
    result.funds_before_close = m_tm->getFunds(datetime, ktype);

    TradeRecordList executed = _closePhase(datetime);
    for (auto& tr : executed) {
        result.tradesOnClose.push_back(tr);
        m_trade_list.push_back(tr);
    }

    // The aggregate target orders queued for the next open (trade_on_close=false)
    result.pendingOnNextOpen = m_open_pending_suggestions;
    result.suggestions = m_last_suggestions;

    result.funds = m_tm->getFunds(datetime, ktype);
    return result;
}

TradeRecordList MultiSystem::_closePhase(const Datetime& datetime) {
    KQuery::KType ktype = m_kdata.getQuery().kType();
    // The axis day is noted once per stage (the lag history, see _noteAxisDate), before any
    // member drive decision of this day
    _noteAxisDate(datetime);
    TradeSuggestionList suggestions;
    SubSystemContextList contexts;

    // A calibration batch left over from an earlier close without an open in between is stale:
    // drop it (with a notice), like the queued suggestion batch
    if (!m_trade_on_close && !m_pending_calibration_retry && !m_pending_calibration.empty() &&
        !m_pending_calibration_date.isNull() &&
        m_pending_calibration_date.startOfDay() != datetime.startOfDay()) {
        HKU_DEBUG("{}: un-executed deferred calibration legs from {} dropped on {}", name(),
                  m_pending_calibration_date, datetime);
        m_pending_calibration.clear();
        m_pending_calibration_date = Datetime();
        m_pending_calibration_assets = 0.0;
    }

    // Prevent out-of-bounds + prevent cross-day residue: ensure the open buffer is aligned with the
    // sub-system quantity, and it is only reused when the buffer belongs to the current trading
    // day. Scenario: if only the close drive is registered during the live trading (runMomentOnOpen
    // is not called first on that day) or it has just gone through reset,
    //       m_open_trades may be empty (the [i] indexing below would crash out-of-bounds) or hold
    //       the open trades of the previous trading day (duplicate merging with the today close
    //       suggestions -> duplicate orders). The isNull() pre-short-circuit avoids calling
    //       startOfDay() on Null.
    if (m_open_trades.size() != m_sys_list.size() ||
        m_sub_funds_before.size() != m_sys_list.size() || m_open_trades_date.isNull() ||
        m_open_trades_date.startOfDay() != datetime.startOfDay()) {
        m_open_trades.assign(m_sys_list.size(), TradeRecordList{});
        m_sub_funds_before.assign(m_sys_list.size(), FundsRecord{});
        m_open_trades_date = datetime;
        // The before-trade snapshot is missing (e.g. only the close drive is registered during the
        // session, runMomentOnOpen is not called first): use the current funds of the sub-system as
        // the fallback, to ensure the ratio denominator is not empty
        KQuery::KType kt = m_kdata.getQuery().kType();
        for (size_t i = 0; i < m_sys_list.size(); ++i) {
            if (m_sys_list[i]->getTM()) {
                // The member-visible time: a snapshot at the axis day would advance the member
                // holdings through the corporate actions of a day it has not seen yet
                m_sub_funds_before[i] =
                  m_sys_list[i]->getTM()->getFunds(_subLegDate(m_sys_list[i], datetime), kt);
            }
        }
    }

    bool is_adjust = _isAdjustDate(datetime);
    // Remember the period of the calendar rule (the external table has its own schedule)
    if (is_adjust && m_adjust_dates.empty()) {
        m_last_adjust_period = _periodStart(datetime);
    }
    // Declare the rebalancing day before the sub-systems are driven: the runMoment* / intraday live
    // / nested entries have no precomputed axis, while the bulk run() entry has already declared
    // the whole run (the call is a no-op then)
    if (is_adjust) {
        _declareCycleDate(datetime);
    }
    // The total assets before any trade of this close stage: the rebalancing turnover rate is
    // measured against it (the convention is the opening capital of the period)
    const double assets_before = m_tm->getFunds(datetime, ktype).total_assets();
    // Mode C (the shared account of the legacy Portfolio): the sub-system trades directly on the
    // real account of the parent (shared_tm), so this layer neither converts the suggestions nor
    // orders again. Its driven set is the running pool (plus the force-sell pool when the forced
    // liquidation is on), updated by the SE selection of the rebalancing day -- the dual pools of
    // the legacy engine are implemented in _closePhaseModeC.
    const bool mode_c = (getMode() == "C");
    TradeRecordList executed;  // The parent executed trades (incl. the immediate calibration sells)

    // The SE stock selection on the rebalancing day: only collect the suggestions of the selected
    // sub-systems; the unselected ones are liquidated by sell_at_not_selected. The SE filtering is
    // not enabled on the non-rebalancing days (every sub-system runs normally).
    std::set<System*> selected;
    SystemList se_selected;  // The same content in the order returned by the SE (mode C admits the
                             // pool in that order, as the legacy Portfolio did)
    std::unordered_map<System*, double> se_scores;  // The SE scores, used by AF_MultiFactor
                                                    // etc. to take the scores as the weights
    if (m_se && is_adjust) {
        SystemWeightList sws = m_se->getSelected(datetime);
        for (auto& sw : sws) {
            if (sw.sys) {
                selected.insert(sw.sys.get());
                se_selected.push_back(sw.sys);
                se_scores[sw.sys.get()] = sw.weight;
            }
        }
    }

    // Mode A (Signal Aggregation): the shadows run continuously, so the parent owns its whole
    // close path (drive every sub-system + sample the selected ones) -- see _closePhaseModeA
    if (getMode() == "A") {
        return _closePhaseModeA(datetime, is_adjust, selected, se_scores, ktype, assets_before);
    }

    // Mode B without an SE: every sub-system is treated as selected (the mode A/C convention).
    // Otherwise no quota would ever be allocated and the zero-cash shadow accounts would stay
    // empty for the whole run (an empty backtest)
    const bool select_all = (getMode() == "B" && !m_se);
    if (is_adjust && select_all) {
        for (auto& sys : m_sys_list) {
            selected.insert(sys.get());
        }
    }

    // Mode B (master SimplePortfolio compatibility): on the rebalancing day the quota must be
    // allocated BEFORE driving the sub-systems, so every selected sub-system trades with its exact
    // allocated quota (the master AF adjusted the funds first and ran the systems afterwards)
    bool quota_calibrated = false;
    bool adjust_running_sys = true;
    AllocateFundsBase::Weights af_weights;
    std::unordered_map<System*, price_t> quota_map;
    // The running sub-systems for adjust_running_sys=false. Mode B keeps no running pool of its
    // own (m_running_set is mode C-only), and a mode B sub-account starts from zero and is funded
    // only by the quota injection, so a context still holding value at the calibration time was
    // funded in a previous period, i.e. it is a running sub-system
    std::set<System*> running_subs;
    if (is_adjust && getMode() == "B" && getAF()) {
        // adjust_running_sys=false: the running sub-systems keep their current holdings on the
        // rebalancing day; only the new sub-systems get the remaining parent cash (the master
        // _adjust_without_running semantics)
        adjust_running_sys = m_af->getParam<bool>("adjust_running_sys");
        SubSystemContextList quota_ctxs;
        for (size_t i = 0; i < m_sys_list.size(); ++i) {
            SystemPtr& sys = m_sys_list[i];
            if (selected.count(sys.get()) == 0) {
                continue;
            }
            SubSystemContext ctx;
            ctx.sys = sys;
            auto sc = se_scores.find(sys.get());
            if (sc != se_scores.end()) {
                ctx.score = sc->second;
            }
            if (sys->getTM()) {
                ctx.funds = sys->getTM()->getFunds(datetime, ktype);
                if (ctx.funds.net_assets() > 0.0) {
                    running_subs.insert(sys.get());
                }
            }
            quota_ctxs.push_back(ctx);
        }
        if (!quota_ctxs.empty()) {
            af_weights =
              m_af->allocateQuota(datetime, m_tm, quota_ctxs, m_kdata.getQuery(), getMode());
            for (auto& ctx : quota_ctxs) {
                quota_map[ctx.sys.get()] = ctx.quota;
            }
            // The outer mode B layer may have assigned this aggregate a budget: scale the leaf
            // quotas to that total (the FOF/MOM budget semantics), capped by the inner reserve
            // (max_total_position x the inner net assets)
            if (m_external_quota_set) {
                price_t total = 0.0;
                for (const auto& kv : quota_map) {
                    total += kv.second;
                }
                price_t budget = m_external_quota;
                double fixed_amount = m_af->getParam<double>("fixed_amount");
                double max_total = m_af->getParam<double>("max_total_position");
                if (fixed_amount <= 0.0 && max_total > 0.0 && max_total < 1.0) {
                    price_t cap = max_total * m_tm->getFunds(datetime, ktype).net_assets();
                    if (budget > cap) {
                        if (!m_external_quota_capped_notified) {
                            m_external_quota_capped_notified = true;
                            HKU_DEBUG(
                              "The delegated quota {:.2f} exceeds the inner reserve cap "
                              "{:.2f} (max_total_position), capped",
                              budget, cap);
                        }
                        budget = cap;
                    }
                }
                if (total > 0.0 && budget > 0.0) {
                    double scale = budget / total;
                    for (auto& kv : quota_map) {
                        kv.second *= scale;
                    }
                }
            }
            quota_calibrated = true;
        }
        // The recorded context carries the weight caliber of the mirror rows without changing what
        // the AF saw in allocateQuota
        SubSystemContextList ledger_contexts;
        ledger_contexts.reserve(quota_ctxs.size());
        for (const auto& ctx : quota_ctxs) {
            ledger_contexts.push_back(ctx);
            if (assets_before > 0.0 && ctx.sys && ctx.sys->getTM()) {
                ledger_contexts.back().current_weight = ctx.funds.total_assets() / assets_before;
            }
        }
        if (m_ledger_session) {
            m_ledger_session->recordAfContext(datetime, ledger_contexts, &quota_map);
        }
        m_external_quota_set = false;
        m_external_quota = 0.0;
    }

    // The injections are re-derived from this round's quotas: drop the stale targets of earlier
    // rounds (a lowered quota must not be re-inflated). This also runs when the SE selected nobody
    // (quota_calibrated is false in that case), so a stale target cannot survive a full clear.
    if (is_adjust && (m_se || select_all) && !m_trade_on_close) {
        m_pending_calibration.erase(
          std::remove_if(
            m_pending_calibration.begin(), m_pending_calibration.end(),
            [](const CalibrationAction& a) { return a.kind == CalibrationKind::INJECT; }),
          m_pending_calibration.end());
    }

    // The sub-systems liquidated by this round (zero quota): they must not be driven afterwards,
    // and their open-buffer fills must not be mirrored (the parent would buy back what the
    // liquidation just sold)
    std::set<const void*> liquidated;

    // Mode B (master SimplePortfolio compatibility): the calibration runs in the master order --
    // zero-quota liquidation -> per sub the unselected liquidation or the selected cash recycle ->
    // reduce the over quota -> inject the gap, so the freed cash is already in the parent pool
    // when the following injection runs
    if (quota_calibrated) {
        // A same-day re-drive rebuilds the round: the legs pushed by the previous drive of the same
        // close are replaced instead of duplicated (the retry legs of earlier days are kept)
        if (!m_pending_calibration_retry && !m_pending_calibration_date.isNull() &&
            m_pending_calibration_date.startOfDay() == datetime.startOfDay()) {
            m_pending_calibration.clear();
            m_pending_calibration_date = Datetime();
            m_pending_calibration_assets = 0.0;
        }
        // A selected sub-system with a zero quota is cleared like an unselected one: both books
        // liquidated, the sub not driven any more this close
        if (m_sell_at_not_selected) {
            for (auto& sys : m_sys_list) {
                if (selected.count(sys.get()) == 0) {
                    continue;
                }
                auto qit = quota_map.find(sys.get());
                if (qit != quota_map.end() && qit->second <= 0.0) {
                    if (!adjust_running_sys && running_subs.count(sys.get()) > 0) {
                        continue;  // the running sub-system is left untouched
                    }
                    _liquidateParent(sys, datetime, executed);
                    _clearSubSystem(sys, datetime, ktype);
                    liquidated.insert(sys.get());
                }
            }
        }

        for (size_t i = 0; i < m_sys_list.size(); ++i) {
            SystemPtr& sys = m_sys_list[i];
            if (selected.count(sys.get()) == 0) {
                // The unselected: with sell_at_not_selected the parent liquidates its holding and
                // the shadow account is cleared together, so the two books stay matched; without
                // it both books keep running and the sub-system only skips this round of quota
                // calibration. have() only reports the long book, so the short book needs its own
                // check -- otherwise a parent short on an unselected instrument would never be
                // covered.
                if (m_sell_at_not_selected) {
                    // Liquidate the parent holdings and clear the shadow account together: the two
                    // books must stay matched (a composite covers all of its leaf instruments)
                    _liquidateParent(sys, datetime, executed);
                    _clearSubSystem(sys, datetime, ktype);
                }
            } else if (liquidated.count(sys.get()) == 0) {
                // The selected: recycle the sub cash first (bookkeeping). With
                // adjust_running_sys=false the running sub-system is left untouched (its idle
                // cash stays in the sub account); only a new sub-system goes through here.
                if (!adjust_running_sys && running_subs.count(sys.get()) > 0) {
                    continue;
                }
                if (m_trade_on_close) {
                    TMPtr sub_tm = sys->getTM();
                    if (sub_tm) {
                        // The recycle books at the member-visible time, so the member's own fills
                        // at the shifted drive of this day stay monotonic (see _subLegDate)
                        Datetime sub_date = _subLegDate(sys, datetime);
                        FundsRecord funds = sub_tm->getFunds(sub_date, ktype);
                        if (funds.cash > 0.0) {
                            sub_tm->checkout(sub_date, funds.cash);
                        }
                    }
                }
                // With trade_on_close=false the recycle is skipped: the injection of this round
                // lands at this open (or at a later open while a sell leg still waits for a
                // quote), so the idle cash stays in the sub ledger and the gap injection accounts
                // for it
            }
        }
        // The reduction of all the over quota sub-systems runs before the injection (the master
        // AF order), so the freed cash is available to the injection phase
        for (size_t i = 0; i < m_sys_list.size(); ++i) {
            SystemPtr& sys = m_sys_list[i];
            if (selected.count(sys.get()) == 0) {
                continue;
            }
            if (!adjust_running_sys && running_subs.count(sys.get()) > 0) {
                continue;  // adjust_running_sys=false: the running sub-system is not force-reduced
            }
            auto qit = quota_map.find(sys.get());
            if (qit != quota_map.end() && liquidated.count(sys.get()) == 0) {
                _reduceSubSystemToQuota(sys, datetime, qit->second, ktype, executed);
            }
        }
        // The cash already freed by the reduction phase, shared by the injections: the total must
        // never exceed what the parent can actually fund
        price_t cash_left = m_tm->getFunds(datetime, ktype).cash;
        for (size_t i = 0; i < m_sys_list.size(); ++i) {
            SystemPtr& sys = m_sys_list[i];
            if (selected.count(sys.get()) == 0) {
                continue;
            }
            if (!adjust_running_sys && running_subs.count(sys.get()) > 0) {
                continue;  // adjust_running_sys=false: the running sub-system is not force-injected
            }
            auto qit = quota_map.find(sys.get());
            if (qit != quota_map.end() && liquidated.count(sys.get()) == 0) {
                if (m_trade_on_close) {
                    if (cash_left <= 0.0) {
                        continue;
                    }
                    cash_left -= _injectSubSystemGap(sys, datetime, qit->second, ktype, cash_left);
                } else {
                    // Defer the injection to the next open: the actual cash freed by the deferred
                    // sells is known then (no expectation mismatch on a gap)
                    m_pending_calibration.push_back(
                      {CalibrationKind::INJECT, sys, Stock(), 0.0, qit->second});
                }
            }
        }
    }

    if (mode_c) {
        _closePhaseModeC(datetime, is_adjust, se_selected, suggestions, executed);
        // Mode C: nothing is accumulated as pending and the parent does not order again (the trades
        // have already landed on the shared real account). The translated suggestions are still
        // kept in m_last_suggestions, so that this system can serve as a sub-system of an upper
        // mode A/B aggregate (the nesting translation of the design 9.3); the ratio denominator is
        // the shared account funds taken from m_sub_funds_before.
        m_last_suggestions = suggestions;
        _finishClosePhase(datetime, suggestions, executed, is_adjust, assets_before);
        return executed;
    }

    // A member's open fill reaching the parent at the close is a cross-time mirror: it is repriced
    // at the parent's close basis with the member's own SP. Without a close quote the member's fill
    // price stays the basis instead of a 0 plan price dropping the leg
    auto apply_close_mirror_basis = [&](TradeSuggestion& s) {
        price_t close_price = _getClosePrice(datetime, s.stock);
        if (close_price > 0.0) {
            s.plan_price = close_price;
            s.mirror_same_time = false;
        } else {
            s.mirror_same_time = true;
        }
    };
    double parent_total_assets = m_tm->getFunds(datetime, ktype).total_assets();
    for (size_t i = 0; i < m_sys_list.size(); ++i) {
        SystemPtr sys = m_sys_list[i];
        const bool is_selected = (selected.count(sys.get()) > 0);
        if (m_se && is_adjust && (!is_selected || liquidated.count(sys.get()) > 0)) {
            // The unselected sub-system: it has already been liquidated (executed immediately) when
            // the quota was calibrated; without a quota pre-calculation (e.g. no AF) the
            // liquidation suggestion is generated here
            if (m_sell_at_not_selected) {
                if (!quota_calibrated) {
                    std::set<Stock> stocks;
                    const Stock& own = sys->getStock();
                    if (own.isNull()) {
                        _collectLeafStocks(sys, stocks);
                    } else {
                        stocks.insert(own);
                    }
                    TMPtr own_tm = sys->getTM();
                    const bool has_own_book = own_tm && own_tm != m_tm;
                    for (const auto& stock : stocks) {
                        price_t plan_price = _getClosePrice(datetime, stock);
                        double long_num = m_tm->getPosition(datetime, stock).number;
                        double short_num = m_tm->getShortPosition(stock).number;
                        if (has_own_book) {
                            long_num =
                              std::min(long_num, own_tm->getPosition(datetime, stock).number);
                            short_num = std::min(short_num, own_tm->getShortPosition(stock).number);
                        }
                        if (long_num > 0.0) {
                            TradeSuggestion s;
                            s.stock = stock;
                            s.sys = sys;
                            s.type = SuggestionType::CLEAR;
                            s.plan_price = plan_price;
                            s.number = long_num;
                            suggestions.push_back(s);
                        }
                        // The parent short on the unselected instrument: a short-side CLEAR covers
                        // it (a plain CLEAR only touches the long book)
                        if (short_num > 0.0) {
                            TradeSuggestion s;
                            s.stock = stock;
                            s.sys = sys;
                            s.type = SuggestionType::CLEAR;
                            s.short_side = true;
                            s.plan_price = plan_price;
                            s.number = short_num;
                            suggestions.push_back(s);
                        }
                    }
                    // Clear the sub-system shadow account as well (the master AF liquidated the sub
                    // account and recycled all its funds). Gated by sell_at_not_selected together
                    // with the parent liquidation above: in mode B the two books must stay matched
                    _clearSubSystem(sys, datetime, ktype);
                }
                continue;
            }

            // Without sell_at_not_selected the shadow keeps running and is not liquidated. Its
            // fills already executed at the open of this day must still be mirrored, otherwise the
            // two books would diverge; the sub-system itself is not driven on this rebalance day
            TradeRecordList open_trades = m_open_trades[i];
            m_open_trades[i].clear();
            if (!open_trades.empty()) {
                TradeSuggestionList subsug =
                  _toSuggestions(sys, open_trades, m_sub_funds_before[i], datetime);
                for (auto& s : subsug) {
                    apply_close_mirror_basis(s);
                    suggestions.push_back(s);
                }
            }
            continue;
        }

        MomentResult sub = _driveMemberOnClose(sys, datetime);
        // The sub-system decision may be reflected in the open trade (the delayed buy) or the close
        // trade (the immediate buy/sell), it is merged and translated into the parent suggestion
        // (mode A/B share this glue). The open buffer is consumed once merged, to avoid the
        // duplicate merging when the close is driven multiple times in the same day.
        TradeRecordList open_trades = m_open_trades[i];
        m_open_trades[i].clear();
        if (!open_trades.empty()) {
            // A member's open fill reached the parent at the close: cross-time mirror
            TradeSuggestionList open_sug =
              _toSuggestions(sys, open_trades, m_sub_funds_before[i], datetime);
            for (auto& s : open_sug) {
                apply_close_mirror_basis(s);
                suggestions.push_back(s);
            }
        }
        TradeSuggestionList subsug =
          _toSuggestions(sys, sub.tradesOnClose, m_sub_funds_before[i], datetime);
        for (auto& s : subsug) {
            s.mirror_same_time = true;
            suggestions.push_back(s);
        }
        SubSystemContext ctx;
        ctx.sys = sys;
        if (sys->getTM()) {
            ctx.funds = sys->getTM()->getFunds(datetime, ktype);
        }
        // Backfill the SE score (0 on the non-rebalancing days / for the unselected ones), used
        // by AF_MultiFactor etc. to take the scores as the weights
        auto score_it = se_scores.find(sys.get());
        if (score_it != se_scores.end()) {
            ctx.score = score_it->second;
        }
        if (parent_total_assets > 0.0) {
            ctx.current_weight = ctx.funds.total_assets() / parent_total_assets;
        }
        // total_return stays 0 here: it is the mode A shadow return over the fixed signal cash, and
        // a mode B sub account starts from zero (no fixed initial cash)
        contexts.push_back(ctx);
    }

    if (!is_adjust) {
        // Continuous mirror (mode B): only the non-rebalancing days land a context row here; the
        // rebalancing day row comes from the quota calibration hook, which carries the quota
        // (mode A returns earlier and mode C trades on the shared account, so only mode B reaches
        // here); the quota calibration stays on the rebalancing day only. No L1 runs here, so the
        // L2 pass-through is called with an empty weight table: the built-in mode B _toTargets
        // ignores the weights by contract (it passes the sub-system instruction through unchanged).
        if (m_ledger_session) {
            m_ledger_session->recordAfContext(datetime, contexts);
        }
        if (!suggestions.empty()) {
            const auto ledger_before = suggestions;
            getAF()->allocateTargets(datetime, m_tm, suggestions, AllocateFundsBase::Weights(),
                                     m_kdata.getQuery(), getMode());
            if (m_ledger_session) {
                m_ledger_session->recordAfRewrite(datetime, ledger_before, suggestions);
            }
            if (m_trade_on_close) {
                _executeSuggestions(datetime, suggestions, ktype, executed);
            } else {
                _queueOpenPending(datetime, suggestions, is_adjust);
            }
        }
        m_last_suggestions = suggestions;
        _finishClosePhase(datetime, suggestions, executed, is_adjust, assets_before);
        return executed;
    }

    // Only mode B reaches here: mode A has its own close path (_closePhaseModeA) and mode C trades
    // directly on the shared account, both returning before this point, so the mode guards below
    // are dropped.
    if (quota_calibrated) {
        // The quota has been calibrated into the sub-system shadow accounts before driving
        // (the master order: adjust the funds first, run the systems afterwards). Here only
        // the L2 pass-through and the L3 risk control remain, then the parent orders uniformly.
        const auto ledger_before = suggestions;
        getAF()->allocateTargets(datetime, m_tm, suggestions, af_weights, m_kdata.getQuery(),
                                 getMode());
        if (m_ledger_session) {
            m_ledger_session->recordAfRewrite(datetime, ledger_before, suggestions);
        }
        if (!suggestions.empty()) {
            if (m_trade_on_close) {
                _executeSuggestions(datetime, suggestions, ktype, executed);
            } else {
                // trade_on_close=false: convert first, execute uniformly at the next open
                _queueOpenPending(datetime, suggestions, is_adjust);
            }
        }
    } else {
        // No quota pre-calculation (no AF, or the SE selected nobody): keep the suggestion-driven
        // legacy flow, L1 runs here and the next-period quota is written back on the rebalancing
        // day (lagging one period behind, quota penetration).
        const auto ledger_before = suggestions;
        getAF()->allocate(datetime, m_tm, suggestions, contexts, m_kdata.getQuery(), getMode());
        if (m_ledger_session) {
            m_ledger_session->recordAfRewrite(datetime, ledger_before, suggestions);
        }
        // A zero quota takes the sub-system out of the allocation: liquidate both books and drop
        // its same-close fills from the mirror batch (the sub ledger is cleared as a whole, so
        // mirroring those fills would leave the parent with a phantom position)
        if (m_sell_at_not_selected) {
            const bool adjust_running_sys = m_af->getParam<bool>("adjust_running_sys");
            for (auto& ctx : contexts) {
                if (ctx.quota > 0.0) {
                    continue;
                }
                if (!adjust_running_sys && ctx.sys->getTM() &&
                    ctx.sys->getTM()->getFunds(datetime, ktype).net_assets() > 0.0) {
                    continue;  // the running sub-system is left untouched
                }
                suggestions.erase(
                  std::remove_if(suggestions.begin(), suggestions.end(),
                                 [&](const TradeSuggestion& s) { return s.sys == ctx.sys; }),
                  suggestions.end());
                _liquidateParent(ctx.sys, datetime, executed);
                _clearSubSystem(ctx.sys, datetime, ktype);
            }
        }
        if (!suggestions.empty()) {
            if (m_trade_on_close) {
                _executeSuggestions(datetime, suggestions, ktype, executed);
            } else {
                // trade_on_close=false: convert first, execute uniformly at the next open
                _queueOpenPending(datetime, suggestions, is_adjust);
            }
        }
        for (auto& ctx : contexts) {
            if (ctx.quota > 0.0) {
                setSubSystemQuota(ctx.sys, datetime, ctx.quota);
            }
        }
    }

    m_last_suggestions = suggestions;
    _finishClosePhase(datetime, suggestions, executed, is_adjust, assets_before);
    return executed;
}

TradeRecordList MultiSystem::_closePhaseModeA(const Datetime& datetime, bool is_adjust,
                                              const std::set<System*>& selected,
                                              const std::unordered_map<System*, double>& se_scores,
                                              KQuery::KType ktype, double assets_before) {
    TradeSuggestionList suggestions;
    TradeRecordList executed;

    // The shadows run continuously: every sub-system is driven at the close of every bar (the SE
    // selection gates the parent sampling only, it never changes the sub-system itself)
    std::vector<MomentResult> sub_results(m_sys_list.size());
    for (size_t i = 0; i < m_sys_list.size(); ++i) {
        SystemPtr& sys = m_sys_list[i];
        sub_results[i] = _driveMemberOnClose(sys, datetime);
    }

    if (!is_adjust) {
        // Non-rebalancing day: the parent does nothing (it holds the previous target)
        m_last_suggestions.clear();
        _finishClosePhase(datetime, suggestions, executed, is_adjust, assets_before);
        return executed;
    }
    m_last_sampled_date = datetime;

    // Sampling point: build the L1 context of every selected sub-system and turn its current net
    // exposure snapshot into the per-instrument net target suggestions for the L2 synthesis
    const double parent_total_assets = m_tm->getFunds(datetime, ktype).total_assets();
    SubSystemContextList contexts;
    for (size_t i = 0; i < m_sys_list.size(); ++i) {
        SystemPtr& sys = m_sys_list[i];
        if (m_se && selected.count(sys.get()) == 0) {
            continue;  // Unselected: zero signal, its instruments drop out of the parent target
        }
        SubSystemContext ctx;
        ctx.sys = sys;
        if (sys->getTM()) {
            ctx.funds = sys->getTM()->getFunds(datetime, ktype);
        }
        // The L1 context carries the scale of the sub account over the parent real account and the
        // shadow cumulative return over the initial signal cash (mode A only: the mode B shadow
        // account starts from zero and has no fixed initial cash)
        if (parent_total_assets > 0.0) {
            ctx.current_weight = ctx.funds.total_assets() / parent_total_assets;
        }
        if (m_sub_init_cash > 0.0) {
            ctx.total_return = (ctx.funds.total_assets() - m_sub_init_cash) / m_sub_init_cash;
        }
        auto sc = se_scores.find(sys.get());
        if (sc != se_scores.end()) {
            ctx.score = sc->second;
        }
        contexts.push_back(ctx);
        _fillNetRatioSuggestions(sys, sub_results[i], datetime, suggestions);
    }
    if (m_ledger_session) {
        m_ledger_session->recordAfContext(datetime, contexts);
    }

    // Include the parent's current holdings in the target set: an orphan position (held but no
    // longer covered by any sub-system) is flattened to zero instead of lingering forever. Only
    // the instruments of this aggregate's own sub-systems are in scope: under a shared parent
    // account (mode C) the positions of the other children must not be treated as orphans
    {
        std::set<Stock> covered;
        for (const auto& s : suggestions) {
            covered.insert(s.stock);
        }
        std::set<Stock> own_stocks;
        for (const auto& sys : m_sys_list) {
            _collectLeafStocks(sys, own_stocks);
        }
        std::vector<PositionRecord> zero_targets;
        for (const auto& stk : own_stocks) {
            PositionRecord pos = m_tm->getPosition(datetime, stk);
            if (pos.number > 0.0) {
                zero_targets.push_back(pos);
            }
            PositionRecord short_pos = m_tm->getShortPosition(stk);
            if (short_pos.number > 0.0) {
                zero_targets.push_back(short_pos);
            }
        }
        // One net zero target per instrument covers a hedged book as well (a long plus a short of
        // the same instrument): the conversion closes both sides when the target is flat
        auto add_zero_target = [&](const PositionRecord& pos) {
            if (pos.stock.isNull() || covered.count(pos.stock) > 0) {
                return;
            }
            price_t p = _getClosePrice(datetime, pos.stock);
            if (p <= 0.0) {
                // No bar on the sampling day (a suspended day with no data): value the clear leg at
                // the last quoted close so a full exit still queues on the suspended close (the
                // tradability gates defer it to the next tradable open, or the leg is re-derived at
                // the next quoted rebalancing close)
                p = _getLastClosePrice(datetime, pos.stock);
            }
            if (p <= 0.0) {
                return;
            }
            covered.insert(pos.stock);
            TradeSuggestion s;
            s.stock = pos.stock;
            s.from = PART_PORTFOLIO;
            s.type = SuggestionType::HOLD;
            s.plan_price = p;
            s.target_position_ratio = 0.0;
            suggestions.push_back(s);
        };
        for (const auto& pos : zero_targets) {
            add_zero_target(pos);
        }
    }

    const auto ledger_before = suggestions;
    getAF()->allocate(datetime, m_tm, suggestions, contexts, m_kdata.getQuery(), getMode());
    if (m_ledger_session) {
        m_ledger_session->recordAfRewrite(datetime, ledger_before, suggestions);
    }
    if (m_trade_on_close) {
        if (!suggestions.empty()) {
            _executeSuggestions(datetime, suggestions, ktype, executed, true);
        }
    } else if (!suggestions.empty()) {
        _queueOpenPending(datetime, suggestions, is_adjust);
    } else if (m_open_pending_retry) {
        // The mode A target is re-derived on every rebalancing day: an empty batch supersedes the
        // queued retry legs, whose intents are already covered by the parent holdings
        _clearOpenPendingBatch();
    }

    m_last_suggestions = suggestions;
    _finishClosePhase(datetime, suggestions, executed, is_adjust, assets_before);
    return executed;
}

void MultiSystem::_foldSubtreePendingRequests(const SystemPtr& sys, const Datetime& date,
                                              double base, std::map<Stock, double>& ratio) {
    FoldQuota quota;
    _foldSubtreePendingRequests(sys, date, base, ratio, quota);
}

double MultiSystem::_takeFoldQuota(FoldQuota& quota, const TMPtr& tm, const Datetime& date,
                                   const Stock& stock, bool long_side, double want) {
    HKU_IF_RETURN(!tm || want <= 0.0, 0.0);
    auto key = std::make_pair(tm.get(), stock);
    auto iter = quota.find(key);
    if (iter == quota.end()) {
        iter = quota.try_emplace(key).first;
        iter->second.first = tm->getPosition(date, stock).number;
        iter->second.second = tm->getShortPosition(stock).number;
    }
    double& remain = long_side ? iter->second.first : iter->second.second;
    double num = std::min(want, remain);
    HKU_IF_RETURN(num <= 0.0, 0.0);
    remain -= num;
    return num;
}

void MultiSystem::_foldSubtreePendingRequests(const SystemPtr& sys, const Datetime& date,
                                              double base, std::map<Stock, double>& ratio,
                                              FoldQuota& quota) {
    HKU_IF_RETURN(!sys || base <= 0.0, void());
    // A nested mode A has already folded the same leaf intents into its sampling / queued batch
    // on the day it sampled: folding them again would double count the intent
    if (auto* ms = dynamic_cast<MultiSystem*>(sys.get())) {
        if (ms->getMode() == "A" && ms->m_last_sampled_date == date) {
            return;
        }
    }
    for (const auto& child : sys->getSubSystemList()) {
        if (!child) {
            continue;
        }
        if (auto* ms = dynamic_cast<MultiSystem*>(child.get())) {
            const bool sampled_a = (ms->getMode() == "A" && ms->m_last_sampled_date == date);
            for (const auto& sug : ms->m_open_pending_suggestions) {
                if (sug.stock.isNull() || sug.plan_price <= 0.0 || sug.number <= 0.0) {
                    continue;
                }
                double num = sug.number;
                if (sug.type == SuggestionType::CLEAR) {
                    double held = sug.short_side ? ms->getTM()->getShortPosition(sug.stock).number
                                                 : ms->getTM()->getPosition(date, sug.stock).number;
                    num = std::min(num, held);
                }
                if (num <= 0.0) {
                    continue;
                }
                double v = num * sug.plan_price * sug.stock.unit() / base;
                if (sug.type == SuggestionType::BUY ||
                    (sug.type == SuggestionType::CLEAR && sug.short_side)) {
                    ratio[sug.stock] += v;
                } else if (sug.type == SuggestionType::SELL ||
                           (sug.type == SuggestionType::CLEAR && !sug.short_side)) {
                    ratio[sug.stock] -= v;
                }
            }
            if (sampled_a) {
                continue;  // its queued batch (folded above) already carries the leaf intents
            }
            if (ms->getMode() == "A") {
                if (!ms->m_open_pending_suggestions.empty()) {
                    continue;  // the converted batch already represents the leaf intents
                }
                // No converted batch: fall through to the raw leaf requests
            } else {
                _foldSubtreePendingRequests(child, date, base, ratio, quota);
                continue;
            }
        }
        if (child->isComposite()) {
            _foldSubtreePendingRequests(child, date, base, ratio, quota);
            continue;
        }
        Stock stk = child->getStock();
        if (stk.isNull()) {
            continue;
        }
        price_t p = _getClosePrice(date, stk);
        if (p <= 0.0) {
            // No bar on the sampling day (a suspended day with no data): value at the last quoted
            // close so the pending intents stay visible (the same convention as the mode A leaf
            // sampling)
            p = _getLastClosePrice(date, stk);
        }
        if (p <= 0.0) {
            continue;
        }
        // A full-close request carries a MAX_DOUBLE number: fold it at most up to the remaining
        // holding of the owning account, so a full exit nets to zero instead of folding a phantom
        // short exposure. The quota is shared by every queued request of the same account and side
        // (a locked one-price board or a zero-volume day queues one per close), and by the leaves
        // sharing that account
        const TMPtr child_tm = child->getTM();
        if (!child_tm) {
            continue;  // No account to judge the intent against: skip the leaf
        }
        auto fold_close = [&](const std::vector<TradeRequest>& reqs, double sign, bool long_side) {
            for (const auto& r : reqs) {
                if (!r.valid || r.number <= 0.0) {
                    continue;
                }
                double num = _takeFoldQuota(quota, child_tm, date, stk, long_side, r.number);
                if (num <= 0.0) {
                    continue;
                }
                ratio[stk] += sign * num * p * stk.unit() / base;
            }
        };
        auto fold_open = [&](const std::vector<TradeRequest>& reqs, double sign) {
            for (const auto& r : reqs) {
                if (!r.valid || r.number <= 0.0) {
                    continue;
                }
                ratio[stk] += sign * r.number * p * stk.unit() / base;
            }
        };
        fold_open(child->getBuyTradeRequestList(), 1.0);
        fold_close(child->getSellTradeRequestList(), -1.0, true);
        fold_close(child->getBuyShortTradeRequestList(), 1.0, false);
        fold_open(child->getSellShortTradeRequestList(), -1.0);
    }
}

void MultiSystem::_fillNetRatioSuggestions(const SystemPtr& sys, const MomentResult& sub,
                                           const Datetime& datetime, TradeSuggestionList& out) {
    TMPtr sub_tm = sys->getTM();
    HKU_WARN_IF_RETURN(!sub_tm, void(), "Sub system has no trade manager! {}", sys->name());
    double base = sub_tm->getFunds(datetime, m_kdata.getQuery().kType()).net_assets();
    if (base <= 0.0) {
        return;  // Non-positive NAV: no signal at this sampling point
    }
    auto price_of = [&](const Stock& s, price_t fallback) {
        price_t p = _getClosePrice(datetime, s);
        if (p <= 0.0) {
            // No bar on the sampling day (a suspended day with no data): fall back to the last
            // quoted close, the same price a padded suspension bar (close == the previous close)
            // carries, so both suspension shapes sample identically
            p = _getLastClosePrice(datetime, s);
        }
        return p > 0.0 ? p : fallback;
    };
    std::map<Stock, double> ratio;  // instrument -> signed net exposure ratio
    for (const auto& pos : sub_tm->getPositionList()) {
        if (!pos.stock.isNull()) {
            double p = price_of(pos.stock, 0.0);
            if (p > 0.0) {
                ratio[pos.stock] += pos.number * p * pos.stock.unit() / base;
            }
        }
    }
    for (const auto& pos : sub_tm->getShortPositionList()) {
        if (!pos.stock.isNull()) {
            double p = price_of(pos.stock, 0.0);
            if (p > 0.0) {
                ratio[pos.stock] -= pos.number * p * pos.stock.unit() / base;
            }
        }
    }
    // The unfilled requests belong to the intent state: fold them in so that a pending sell is not
    // read as still held (a leaf sub-system acts on its own single instrument)
    Stock stk = sys->getStock();
    if (!stk.isNull()) {
        price_t p = price_of(stk, 0.0);
        if (p > 0.0) {
            // A full-close request carries a MAX_DOUBLE number: fold it at most up to the remaining
            // holding of the sub account, so "sell exactly what is held" nets to zero (the
            // uncovered zero target drives it flat) instead of folding a phantom short exposure.
            // The quota is shared by every queued request of the same side
            FoldQuota quota;
            auto fold_request = [&](const TradeRequest& req) {
                if (!req.valid || req.number <= 0.0) {
                    return;
                }
                const double sign =
                  (req.business == BUSINESS_BUY || req.business == BUSINESS_BUY_SHORT) ? 1.0 : -1.0;
                if (req.business == BUSINESS_SELL || req.business == BUSINESS_BUY_SHORT) {
                    const bool long_side = (req.business == BUSINESS_SELL);
                    double num =
                      _takeFoldQuota(quota, sub_tm, datetime, stk, long_side, req.number);
                    if (num <= 0.0) {
                        return;
                    }
                    ratio[stk] += sign * num * p * stk.unit() / base;
                    return;
                }
                ratio[stk] += sign * req.number * p * stk.unit() / base;
            };
            // The snapshot carries the requests only when the leaf ran this close (a suspended
            // leaf early-returns with pos == Null and an empty snapshot): fold them straight from
            // the request lists then, the same run-independent convention as the nested folding
            if (!sub.delayOnNextOpen.empty()) {
                for (const auto& req : sub.delayOnNextOpen) {
                    fold_request(req);
                }
            } else {
                for (const auto& req : sys->getBuyTradeRequestList()) {
                    fold_request(req);
                }
                for (const auto& req : sys->getSellTradeRequestList()) {
                    fold_request(req);
                }
                for (const auto& req : sys->getSellShortTradeRequestList()) {
                    fold_request(req);
                }
                for (const auto& req : sys->getBuyShortTradeRequestList()) {
                    fold_request(req);
                }
            }
        }
    }
    // Fold a nested aggregate child's queued (converted but unexecuted) orders into the intent
    FoldQuota clear_quota;
    for (const auto& sug : sub.pendingOnNextOpen) {
        if (sug.stock.isNull() || sug.plan_price <= 0.0 || sug.number <= 0.0) {
            continue;
        }
        // A CLEAR order is capped at the remaining holding of its side (the queued orders are
        // already converted, but stay defensive against a MAX_DOUBLE full-close number); the quota
        // is shared by every queued CLEAR leg of the same instrument
        double num = sug.number;
        if (sug.type == SuggestionType::CLEAR) {
            num =
              _takeFoldQuota(clear_quota, sub_tm, datetime, sug.stock, !sug.short_side, sug.number);
        }
        if (num <= 0.0) {
            continue;
        }
        double v = num * sug.plan_price * sug.stock.unit() / base;
        // The signed net exposure delta (long minus short):
        //   + : buy a long / cover a short (BUY any side, or a short-side CLEAR)
        //   - : sell a long / open a short (SELL any side, or a long-side CLEAR)
        if (sug.type == SuggestionType::BUY ||
            (sug.type == SuggestionType::CLEAR && sug.short_side)) {
            ratio[sug.stock] += v;
        } else if (sug.type == SuggestionType::SELL ||
                   (sug.type == SuggestionType::CLEAR && !sug.short_side)) {
            ratio[sug.stock] -= v;
        }
    }
    if (sys->isComposite()) {
        _foldSubtreePendingRequests(sys, datetime, base, ratio);
    }
    for (auto& kv : ratio) {
        if (kv.first.isNull() || kv.second == 0.0) {
            continue;
        }
        TradeSuggestion s;
        s.stock = kv.first;
        s.sys = sys;
        s.from = PART_SYSTEM;
        s.type =
          SuggestionType::HOLD;  // A snapshot carrier, the direction is the sign of the ratio
        s.plan_price = price_of(kv.first, 0.0);
        // The intent is reported unchanged (a levered shadow may exceed its own equity): the
        // per-channel bound belongs to the portfolio risk layer, see AF's max_signal_ratio
        s.target_position_ratio = kv.second;
        s.short_side = (kv.second < 0.0);
        out.push_back(s);
    }
}

void MultiSystem::_finishClosePhase(const Datetime& datetime,
                                    const TradeSuggestionList& suggestions,
                                    const TradeRecordList& executed, bool is_adjust,
                                    double assets_before) {
    // The close-day counter advances once per distinct trading day: a repeated close drive of the
    // same day (e.g. an intraday timer firing twice) must not shift the rebalancing rhythm
    if (m_last_close_date != datetime) {
        m_last_close_date = datetime;
        m_close_day_index++;
    }

    // The rebalancing close of a trade_on_close=false session records its date/assets here, so
    // the open stage can attribute the deferred calibration legs, a batch queued on this close
    // and the mode C fills to that close (a continuous-mirror batch of A/B is not rebalancing
    // turnover)
    if (is_adjust) {
        m_open_turnover_date = datetime;
        m_open_turnover_assets = assets_before;
    }

    // The deferred calibration legs (a trade_on_close=false rebalancing, or a trade_on_close=true
    // close suspended by a missing quote) record their date/assets here, so the open stage can
    // attribute the executed legs to the rebalancing day (all modes)
    if (!m_pending_calibration.empty() && m_pending_calibration_date.isNull()) {
        m_pending_calibration_date = datetime;
        m_pending_calibration_assets = assets_before;
    }

    // The rebalancing turnover rate: the turnover amount / the total assets before rebalancing
    // (recorded on the rebalancing days with actual trades; the mode C close-stage force sells
    // count even with trade_on_close=false)
    if (is_adjust && (m_trade_on_close || getMode() == "C") && !executed.empty()) {
        double turnover_cash = 0.0;
        for (auto& tr : executed) {
            turnover_cash += std::fabs(tr.realPrice) * tr.number * tr.stock.unit();
        }
        m_adjust_turnover.emplace_back(datetime,
                                       assets_before > 0.0 ? turnover_cash / assets_before : 0.0);
    }

    // The day end settlement of the parent account: the aggregate overrides the System open/close
    // hooks, so without this call the real book of the modes A/B would never be marked to market
    // nor checked for a margin call. It is idempotent, so the mode C shared account (already
    // settled by the member drives at this same moment) is left untouched.
    m_tm->settlement(datetime, m_kdata.getQuery().kType());

    // trace: output the rebalancing suggestions and trades
    if (getParam<bool>("trace")) {
        HKU_INFO_IF(!suggestions.empty(), "[{}] {} | {} adjust suggestions={} executed={}",
                    getPath(), datetime.ymd(), name(), suggestions.size(), executed.size());
        for (auto& s : suggestions) {
            const char* typ = s.type == SuggestionType::BUY
                                ? "BUY"
                                : (s.type == SuggestionType::CLEAR ? "CLEAR" : "SELL");
            HKU_INFO("[{}]   sug {} {} num={:.2f} price={:.3f}", getPath(), s.stock.market_code(),
                     typ, s.number, s.plan_price);
        }
    }
}

void MultiSystem::_adoptSEProtos() {
    if (!m_sys_list.empty() || !m_se) {
        return;
    }
    for (const auto& proto : m_se->getProtoSystemList()) {
        // The adopted prototypes are the running systems themselves, so record the identity
        // mapping: a logical selector (OperatorSelector) relies on it to tell which operand side
        // each running system belongs to, otherwise every combination would select nothing.
        m_se->bindRealToProto(proto, proto);
        add(proto);
    }
}

size_t MultiSystem::_subIndex(const SystemPtr& sys) const {
    auto iter = m_sub_index.find(sys.get());
    return iter != m_sub_index.end() ? iter->second : Null<size_t>();
}

bool MultiSystem::_addToRunning(const SystemPtr& sys) {
    if (m_running_set.count(sys.get()) > 0) {
        return false;
    }
    m_running_set.insert(sys.get());
    m_running_order.push_back(sys);
    return true;
}

void MultiSystem::_removeFromRunning(const SystemPtr& sys) {
    m_running_set.erase(sys.get());
    for (auto it = m_running_order.begin(); it != m_running_order.end(); ++it) {
        if (it->get() == sys.get()) {
            m_running_order.erase(it);
            break;
        }
    }
}

void MultiSystem::_removeStockFromPoolsRecursive(const Stock& stock) {
    for (auto& sys : m_sys_list) {
        if (!sys) {
            continue;
        }
        if (sys->getStock() == stock) {
            _removeFromRunning(sys);
            for (auto it = m_force_sell_list.begin(); it != m_force_sell_list.end(); ++it) {
                if (it->get() == sys.get()) {
                    m_force_sell_list.erase(it);
                    break;
                }
            }
        } else if (sys->isComposite()) {
            // A nested aggregate keeps its own pools; the delisting must be reflected there too
            if (auto* inner = dynamic_cast<MultiSystem*>(sys.get())) {
                inner->_removeStockFromPoolsRecursive(stock);
            }
        }
    }
}

void MultiSystem::_collectLeafStocks(const SystemPtr& sys, std::set<Stock>& out) {
    if (!sys) {
        return;
    }
    const Stock& stk = sys->getStock();
    if (!stk.isNull()) {
        out.insert(stk);
        return;
    }
    for (auto& sub : sys->getSubSystemList()) {
        _collectLeafStocks(sub, out);
    }
}

SystemPtr MultiSystem::_findLeafByStock(const SystemPtr& sys, const Stock& stock) {
    if (!sys) {
        return SystemPtr();
    }
    if (sys->getStock() == stock) {
        return sys;
    }
    for (auto& sub : sys->getSubSystemList()) {
        auto found = _findLeafByStock(sub, stock);
        if (found) {
            return found;
        }
    }
    return SystemPtr();
}

double MultiSystem::_subTreeHoldNumber(const SystemPtr& sys, const Datetime& date) const {
    std::set<Stock> stocks;
    _collectLeafStocks(sys, stocks);
    double total = 0.0;
    for (auto& stk : stocks) {
        total += m_tm->getHoldNumber(date, stk);
    }
    return total;
}

void MultiSystem::_forceSellSubTree(const SystemPtr& sys, const Datetime& date, bool on_open,
                                    TradeRecordList& out) {
    std::set<Stock> stocks;
    _collectLeafStocks(sys, stocks);
    for (auto& stk : stocks) {
        double num = m_tm->getHoldNumber(date, stk);
        if (num <= 0.0) {
            continue;
        }
        // A leaf trading directly on the shared account books the sale itself (the quantity is
        // sold once); a leaf sitting on the shadow account of an intermediate aggregate cannot
        // touch the real account, so the parent sells on its own account instead
        SystemPtr holder = _findLeafByStock(sys, stk);
        if (holder && holder->getTM() == m_tm) {
            TradeRecord tr = on_open ? holder->sellForceOnOpen(date, num, PART_PORTFOLIO)
                                     : holder->sellForceOnClose(date, num, PART_PORTFOLIO);
            if (!tr.isNull()) {
                out.push_back(tr);
            }
            continue;
        }
        price_t price = on_open ? _getOpenPrice(date, stk) : _getClosePrice(date, stk);
        if (price <= 0.0 || !_isTradableAt(date, stk, false)) {
            continue;  // No quote or not tradable: the liquidation is left to the next session
        }
        price_t exec_price =
          _slippagePrice(m_sp, stk, date, price, _getSrcBar(date, stk), false, false);
        TradeRecord tr =
          m_tm->sell(date, stk, exec_price, num, 0.0, 0.0, price, PART_PORTFOLIO, "MultiSystem");
        if (!tr.isNull()) {
            out.push_back(tr);
        }
    }
}

void MultiSystem::_runModeCClose(const SystemPtr& sys, const Datetime& datetime,
                                 TradeSuggestionList& suggestions, TradeRecordList& executed) {
    size_t i = _subIndex(sys);
    if (i == Null<size_t>()) {
        return;
    }
    MomentResult sub = sys->runMomentOnClose(datetime);
    // Mode C: the trades of the sub-system ARE the trades of the real account of the parent, they
    // are surfaced as they are (the parent must not order again). The open trades have already been
    // surfaced by the open stage, so only the close ones are pushed here, no double counting.
    for (auto& tr : sub.tradesOnClose) {
        executed.push_back(tr);
    }
    // The translated suggestions are still produced (the nesting case: this system may be a
    // sub-system of an upper mode A/B aggregate, which reads them via toSuggestions()); the open
    // buffer is consumed once merged, so a repeated close drive of the same day cannot duplicate
    // it.
    TradeRecordList sub_trades = m_open_trades[i];
    m_open_trades[i].clear();
    sub_trades.insert(sub_trades.end(), sub.tradesOnClose.begin(), sub.tradesOnClose.end());
    TradeSuggestionList subsug = _toSuggestions(sys, sub_trades, m_sub_funds_before[i], datetime);
    for (auto& s : subsug) {
        suggestions.push_back(s);
    }
}

void MultiSystem::_closePhaseModeC(const Datetime& datetime, bool is_adjust,
                                   const SystemList& se_selected, TradeSuggestionList& suggestions,
                                   TradeRecordList& executed) {
    // Without SE every sub-system is driven every day (equivalent to an "all selected" SE): the
    // legacy Portfolio always had an SE, this keeps the mode well-defined anyway. The cycle days
    // are declared on admission only, so without an SE the direct cycle signals never get a day.
    // A nested aggregate has no SG of its own: its cycle leaves are declared by its own mode, so
    // they must not be checked (and warned) here
    if (!m_se) {
        if (!m_no_se_cycle_warned) {
            for (auto& sys : m_sys_list) {
                auto sg = sys->getSG();
                if (sg && sg->getParam<bool>("cycle")) {
                    m_no_se_cycle_warned = true;
                    HKU_WARN(
                      "Mode C without an SE never declares cycle days, the cycle signal {} stays "
                      "silent!",
                      sg->name());
                    break;
                }
            }
        }
        for (auto& sys : m_sys_list) {
            _runModeCClose(sys, datetime, suggestions, executed);
        }
        return;
    }

    if (!is_adjust) {
        // Non-rebalancing day (legacy): the pools are not updated; the force-sell pool is driven
        // when the forced liquidation is on (to mirror its open sweep), or under the watch-only
        // opt-in (the removed holding keeps running its own exit logic), then the running pool is
        // driven.
        if (m_sell_at_not_selected || m_keep_watch_force_sell) {
            for (auto& sys : m_force_sell_list) {
                _runModeCClose(sys, datetime, suggestions, executed);
            }
        }
        for (auto& sys : m_running_order) {
            _runModeCClose(sys, datetime, suggestions, executed);
        }
        return;
    }

    // Rebalancing day: will_remove = running - selected, whatever the holding state (the legacy
    // rule; an "until it is closed" rule would keep watching the position and would not reproduce
    // the legacy results)
    std::set<System*> keep;
    for (auto& sys : se_selected) {
        keep.insert(sys.get());
    }
    SystemList will_remove;
    for (auto& sys : m_running_order) {
        if (keep.count(sys.get()) == 0) {
            will_remove.push_back(sys);
        }
    }
    for (auto& sys : will_remove) {
        _removeFromRunning(sys);
        // The internal ledgers of the removed subtree stop being driven: clear them now when the
        // forced liquidation is on (the parent shared holding is handled by the force-sell pool).
        // Without it the legacy leaves the holding unfollowed, so the child books are frozen to
        // stay consistent with the still held parent position
        if (m_sell_at_not_selected) {
            _clearSubSystemAccounts(sys, datetime, m_kdata.getQuery().kType());
        }
    }

    // The admitted ones enter the pool (in the SE order) and ONLY the new ones get the cycle start
    // declared, as the legacy Portfolio did (modes A/B declare the whole run in advance instead).
    // A pool member is never re-declared, and an SE that snapshots the buy signals (SE_Signal)
    // never admits a cycle sub-system at all
    for (auto& sys : se_selected) {
        if (_addToRunning(sys)) {
            // Being admitted again also takes the sub-system out of the force-sell pool: the two
            // pools stay mutually exclusive (the legacy engine left the stale entry behind, which
            // then made the open stage force-sell a system the SE had just re-admitted and drove it
            // twice in the same open). This is neutral for the golden case, where the forced
            // liquidation is off and the force-sell pool is never driven.
            for (auto it = m_force_sell_list.begin(); it != m_force_sell_list.end();) {
                if (it->get() == sys.get()) {
                    it = m_force_sell_list.erase(it);
                } else {
                    ++it;
                }
            }
            auto sg = sys->getSG();
            if (sg) {
                sg->startCycle(datetime, _getCycleEnd(datetime));
            }
        }
    }

    // Watch-only drive of the force-sell pool on the rebalancing day (keep_watch_force_sell with
    // the forced liquidation off -- otherwise the members were force-sold at the open sweep): the
    // removed holdings keep running their own exit logic every day. Driven before the running pool
    // so the cash freed by their sells is available to the admitted systems; the re-admitted ones
    // have left the pool above and are driven once as running members.
    if (m_keep_watch_force_sell && !m_sell_at_not_selected) {
        for (auto& sys : m_force_sell_list) {
            _runModeCClose(sys, datetime, suggestions, executed);
        }
    }

    // Drive the running pool in the insertion order: with one shared real account this is exactly
    // the cash competition order of the legacy engine (an empty sub-system opens a fresh position,
    // a held one may add to it by its own MM, C-O2=B)
    for (auto& sys : m_running_order) {
        _runModeCClose(sys, datetime, suggestions, executed);
    }

    // Then the removed ones: forced liquidation when asked to, otherwise ONE last drive (so that a
    // sell signal of that very day is still realized); whatever still holds afterwards goes to the
    // force-sell pool, where it stops being watched when the forced liquidation is off.
    for (auto& sys : will_remove) {
        // A nested aggregate carries no stock of its own: its holding lives on the shared account
        // under the leaf instruments, so the judgement looks through the sub-tree
        if (_subTreeHoldNumber(sys, datetime) <= 0.0) {
            continue;
        }
        if (m_sell_at_not_selected) {
            _forceSellSubTree(sys, datetime, false, executed);
        } else {
            _runModeCClose(sys, datetime, suggestions, executed);
        }
        if (_subTreeHoldNumber(sys, datetime) > 0.0) {
            bool already = false;
            for (auto& held : m_force_sell_list) {
                if (held.get() == sys.get()) {
                    already = true;
                    break;
                }
            }
            if (!already) {
                m_force_sell_list.emplace_back(sys);
            }
        }
    }
}

void MultiSystem::_rebuildMemberStockMap() {
    m_member_by_stock.clear();
    auto collect = [&](auto&& self, const SystemList& list) -> void {
        for (const auto& sys : list) {
            if (!sys) {
                continue;
            }
            if (sys->isComposite()) {
                self(self, sys->getSubSystemList());
                continue;
            }
            const Stock& stk = sys->getStock();
            if (!stk.isNull()) {
                m_member_by_stock[stk.market_code()] = sys;
            }
        }
    };
    collect(collect, m_sys_list);
}

KData MultiSystem::_getStockSrcKData(const Stock& stock) {
    // A member's System::setTO already builds its raw series (m_src_kdata: the TO itself when it is
    // NO_RECOVER, or the NO_RECOVER copy otherwise), so the aggregate reads it directly without
    // another lookup: this covers both the non-adjusted run (zero copy) and the adjusted run (the
    // raw copy is built once at setTO). An instrument without a member, or a member whose series
    // does not cover the run query, falls back to the per-run cache
    auto iter = m_member_by_stock.find(stock.market_code());
    if (iter != m_member_by_stock.end() && iter->second) {
        const KData& src = iter->second->m_src_kdata;
        if (!src.empty() && src.getStock() == stock) {
            KQuery want = m_kdata.getQuery();
            want.recoverType(src.getQuery().recoverType());
            if (src.getQuery() == want) {
                return src;
            }
        }
    }
    return _getStockKData(stock);
}

KData MultiSystem::_getStockKData(const Stock& stock) {
    // The cache is dropped as soon as the driving KData advances: a live session replays with the
    // same query while the data grows every day, and a stale KData would make the price lookups
    // silently miss the new bars
    Datetime mark = m_kdata.empty() ? Datetime() : m_kdata.back().datetime;
    if (mark != m_kdata_cache_mark) {
        m_kdata_cache.clear();
        m_kdata_cache_mark = mark;
    }
    auto iter = m_kdata_cache.find(stock.market_code());
    if (iter != m_kdata_cache.end()) {
        return iter->second;
    }
    // The parent orders in the raw coordinate (the System contract: signals run on the adjusted
    // KData, the fills price on the NO_RECOVER source): a NO_RECOVER run query is used as is (the
    // shared buffer fast path), an adjusted one is converted before the lookup
    KQuery query = m_kdata.getQuery();
    if (query.recoverType() != KQuery::NO_RECOVER) {
        query.recoverType(KQuery::NO_RECOVER);
    }
    KData kdata = stock.getKData(query);
    m_kdata_cache.emplace(stock.market_code(), kdata);
    return kdata;
}

void MultiSystem::_noteAxisDate(const Datetime& date) {
    // The axis days are normalized to the day stamp, so the intraday drives of one session cannot
    // append twice; a same-day re-drive (the live replay) reuses the history as is
    Datetime day = date.startOfDay();
    HKU_IF_RETURN(day.isNull(), void());
    if (!m_axis_history.empty()) {
        HKU_IF_RETURN(day == m_axis_history.back(), void());
        if (day < m_axis_history.back()) {
            // An out-of-order axis: keeping the history would make the size-1-lag target point
            // after the current day (a future bar); rebuild it from this day instead (once warned).
            // The drive decisions and the frozen gates of the dropped days go with it: a replay
            // needs a reset, the member books are past those days already
            if (!m_axis_rollback_warned) {
                m_axis_rollback_warned = true;
                HKU_WARN(
                  "{}: the driving axis went back to {} (last day {})! Rebuilding the lag history "
                  "(reset the system to replay an earlier range; without it the replayed fills of "
                  "the lag members are dropped)",
                  name(), day, m_axis_history.back());
            }
            m_axis_history.clear();
            m_member_drive_cache.clear();
            m_last_driven_bar.clear();
        }
    }
    m_axis_history.push_back(day);
    // The history only needs to reach back to the largest member lag; re-measure the cap lazily so
    // members added after the run started are covered as well
    size_t cap = static_cast<size_t>(_maxMemberLag()) + 1;
    while (m_axis_history.size() > cap) {
        m_axis_history.pop_front();
    }
}

/** The data_lag of the member market in trading days, resolved once and cached; the shared
 *  resolution keeps the axis-history cap and the drive-date target lookup from ever diverging.
 *  Precondition: sys is non-null and its stock is not null (both call sites guard this) */
int MultiSystem::_memberLagOf(const SystemPtr& sys) {
    auto iter = m_member_lag.find(sys.get());
    if (iter != m_member_lag.end()) {
        return iter->second;
    }
    // An unregistered market has no delay; MarketInfo guarantees a non-negative data_lag
    const MarketInfo& info = StockManager::instance().getMarketInfo(sys->getStock().market());
    int lag = info.isValid() ? info.dataLag() : 0;
    m_member_lag.emplace(sys.get(), lag);
    return lag;
}

/** The latest bar of the member trading object at or before the target (Null when there is none) */
static Datetime latestBarAtOrBefore(const KData& to, const Datetime& target) {
    if (to.empty()) {
        return Datetime();
    }
    auto const* ks = to.data();
    size_t lo = 0;
    size_t hi = to.size();
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        if (ks[mid].datetime <= target) {
            lo = mid + 1;
        } else {
            hi = mid;
        }
    }
    return lo > 0 ? ks[lo - 1].datetime : Datetime();
}

/** The position of the bar exactly at the date (Null when the trading object has no such bar) */
static size_t barPosAt(const KData& to, const Datetime& date) {
    if (to.empty()) {
        return Null<size_t>();
    }
    auto const* ks = to.data();
    size_t lo = 0;
    size_t hi = to.size();
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        if (ks[mid].datetime < date) {
            lo = mid + 1;
        } else {
            hi = mid;
        }
    }
    return (lo < to.size() && ks[lo].datetime == date) ? lo : Null<size_t>();
}

int MultiSystem::_maxMemberLag() {
    int max_lag = 0;
    for (const auto& sys : m_sys_list) {
        // A nested aggregate has no instrument of its own: it shifts its own leaves recursively
        if (!sys || sys->isComposite()) {
            continue;
        }
        if (sys->getStock().isNull()) {
            continue;
        }
        int lag = _memberLagOf(sys);
        if (lag > max_lag) {
            max_lag = lag;
        }
    }
    return max_lag;
}

Datetime MultiSystem::_memberDriveDate(const SystemPtr& sys, const Datetime& date) {
    // The mode C members trade on the shared account of the parent, which cannot book at the
    // member-visible time (the TM datetime monotonicity), so they keep the raw axis day
    HKU_IF_RETURN(getMode() == "C", date);
    // A nested aggregate is driven at the raw axis day: it shifts its own leaves recursively (its
    // own instrument, when one is set, must not shift it a second time)
    HKU_IF_RETURN(!sys || sys->isComposite() || sys->getStock().isNull(), date);
    // Only the daily (or above) axes take the lag: the minute axes are tz-unified instead. The
    // ktype is resolved once (the lookup warns on unknown names and must not repeat per member)
    const KQuery::KType ktype = m_kdata.getQuery().kType();
    if (ktype != m_lag_axis_ktype) {
        m_lag_axis_ktype = ktype;
        m_lag_axis_daily_plus = KQuery::getKTypeInSeconds(ktype) >= 86400;
    }
    HKU_IF_RETURN(!m_lag_axis_daily_plus, date);

    // The decision is cached per axis day (normalized to the day stamp, so the open at one
    // intraday time and the close at another still share one decision); the open drive cannot
    // consume the "new bar" gate of the close stage on the same day
    const Datetime day = date.startOfDay();
    auto cache_iter = m_member_drive_cache.find(sys.get());
    if (cache_iter != m_member_drive_cache.end() && cache_iter->second.first == day) {
        return cache_iter->second.second;
    }

    int lag = _memberLagOf(sys);

    Datetime v;
    if (lag > 0) {
        // The target is the axis day lag trading days before the given day; without enough history
        // the member has no visible bar yet
        if (static_cast<size_t>(lag) < m_axis_history.size()) {
            const Datetime& target = m_axis_history[m_axis_history.size() - 1 - lag];
            v = latestBarAtOrBefore(sys->getTO(), target);
        }
    } else {
        // lag == 0: the raw axis day (the leaf itself no-ops on a day without its bar)
        v = date;
    }

    // The frozen gate: no new visible bar since the last drive -> skip this axis day. The gate is
    // committed by the drive itself (see _driveMemberOnOpen/Close), so a look-up of the leg date
    // cannot mark a member that is not driven today as already driven
    if (!v.isNull()) {
        auto driven_iter = m_last_driven_bar.find(sys.get());
        if (driven_iter != m_last_driven_bar.end() && driven_iter->second == v) {
            v = Datetime();
        }
    }
    m_member_drive_cache[sys.get()] = std::make_pair(day, v);
    return v;
}

bool MultiSystem::_containsMember(const SystemPtr& sys) const {
    if (!sys) {
        return false;
    }
    for (const auto& member : m_sys_list) {
        if (member == sys) {
            return true;
        }
        auto* ms = dynamic_cast<MultiSystem*>(member.get());
        if (ms && ms->_containsMember(sys)) {
            return true;
        }
    }
    return false;
}

MultiSystem* MultiSystem::_memberAggregate(const SystemPtr& sys) {
    if (!sys) {
        return nullptr;
    }
    for (const auto& member : m_sys_list) {
        if (member == sys) {
            return nullptr;
        }
    }
    for (const auto& member : m_sys_list) {
        auto* ms = dynamic_cast<MultiSystem*>(member.get());
        if (ms && ms->_containsMember(sys)) {
            return ms;
        }
    }
    return nullptr;
}

Datetime MultiSystem::_subLegDate(const SystemPtr& sys, const Datetime& date) {
    // A leaf of a nested aggregate books at the time its own aggregate drives it: the outer clear
    // legs must not sit after the inner drive. The owner's history must include this day first
    if (auto* owner = _memberAggregate(sys)) {
        owner->_noteAxisDate(date);
        return owner->_subLegDate(sys, date);
    }
    Datetime v = _memberDriveDate(sys, date);
    if (!v.isNull()) {
        return v;
    }
    auto iter = m_last_driven_bar.find(sys.get());
    if (iter != m_last_driven_bar.end()) {
        return iter->second;
    }
    // The warm-up days (the axis history is not deep enough for a drive yet): book at the bar the
    // first drive will use, never at the raw day, or that drive of a member closed on this day
    // (v < the raw day) would be rejected by the member book's datetime monotonicity
    if (sys) {
        const KData to = sys->getTO();
        if (!to.empty()) {
            Datetime leg;
            if (!m_axis_history.empty()) {
                leg = latestBarAtOrBefore(to, m_axis_history.front());
            }
            if (leg.isNull()) {
                leg = to.getKRecord(0).datetime;
            }
            TMPtr tm = sys->getTM();
            if (tm && !tm->lastDatetime().isNull() && leg < tm->lastDatetime()) {
                leg = tm->lastDatetime();
            }
            return leg;
        }
    }
    return date;
}

MomentResult MultiSystem::_driveMemberOnOpen(const SystemPtr& sys, const Datetime& date) {
    Datetime v = _memberDriveDate(sys, date);
    HKU_IF_RETURN(v.isNull(), MomentResult());
    // The drive commits the frozen gate: only a member that really ran on this bar is marked
    m_last_driven_bar[sys.get()] = v;
    return sys->runMomentOnOpen(v);
}

MomentResult MultiSystem::_driveMemberOnClose(const SystemPtr& sys, const Datetime& date) {
    Datetime v = _memberDriveDate(sys, date);
    HKU_IF_RETURN(v.isNull(), MomentResult());
    // The drive commits the frozen gate: only a member that really ran on this bar is marked
    m_last_driven_bar[sys.get()] = v;
    return sys->runMomentOnClose(v);
}

price_t MultiSystem::_getClosePrice(const Datetime& date, const Stock& stock) {
    if (stock.isNull()) {
        return 0.0;
    }
    KData kdata = _getStockSrcKData(stock);
    size_t pos = kdata.getPos(date);
    return pos == Null<size_t>() ? 0.0 : kdata.getKRecord(pos).closePrice;
}

price_t MultiSystem::_getLastClosePrice(const Datetime& date, const Stock& stock) {
    HKU_IF_RETURN(stock.isNull(), 0.0);
    // A delisted instrument is owned by the delisting path, never re-valued here
    HKU_IF_RETURN(!stock.valid() && date > stock.lastDatetime(), 0.0);
    // The last bar at or before the date, looked up in the same raw KData as the other price
    // probes (the run query's kType, no future data)
    KData kdata = _getStockSrcKData(stock);
    size_t lo = 0;
    size_t hi = kdata.size();
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        if (kdata.getKRecord(mid).datetime <= date) {
            lo = mid + 1;
        } else {
            hi = mid;
        }
    }
    return lo == 0 ? 0.0 : kdata.getKRecord(lo - 1).closePrice;
}

AttributionDecisionCause MultiSystem::_untradableReason(const KRecord& today, const KRecord* preday,
                                                        bool is_buy) const {
    // A one-price bar is either a one-price board or a padded suspension bar; the board locks out
    // only one side, so the fill follows the System entry guards
    if (today.highPrice == today.lowPrice && !getParam<bool>("can_trade_when_high_eq_low")) {
        // Without a reference close the lock direction cannot be judged: the bar is refused like a
        // suspension, which is the only market-given reading left
        HKU_IF_RETURN(!preday, AttributionDecisionCause::Suspended);
        if (is_buy && today.closePrice > preday->closePrice) {
            return AttributionDecisionCause::LimitUp;
        }
        if (!is_buy && today.closePrice < preday->closePrice) {
            return AttributionDecisionCause::LimitDown;
        }
    }
    // A bar without any trade carries no fill (a padded suspension bar, or a zero-volume minute)
    return today.transAmount != 0.0 && today.transCount != 0.0
             ? AttributionDecisionCause::None
             : AttributionDecisionCause::Suspended;
}

bool MultiSystem::_isTradableBar(const KRecord& today, const KRecord* preday, bool is_buy) const {
    return _untradableReason(today, preday, is_buy) == AttributionDecisionCause::None;
}

AttributionDecisionCause MultiSystem::_untradableReasonAt(const Datetime& date, const Stock& stock,
                                                          bool is_buy) {
    HKU_IF_RETURN(stock.isNull(), AttributionDecisionCause::Suspended);
    KData kdata = _getStockSrcKData(stock);
    size_t pos = kdata.getPos(date);
    HKU_IF_RETURN(pos == Null<size_t>(), AttributionDecisionCause::Suspended);
    const KRecord* preday = pos == 0 ? nullptr : &kdata.getKRecord(pos - 1);
    return _untradableReason(kdata.getKRecord(pos), preday, is_buy);
}

bool MultiSystem::_isTradableAt(const Datetime& date, const Stock& stock, bool is_buy) {
    return _untradableReasonAt(date, stock, is_buy) == AttributionDecisionCause::None;
}

price_t MultiSystem::_getOpenPrice(const Datetime& date, const Stock& stock) {
    if (stock.isNull()) {
        return 0.0;
    }
    KData kdata = _getStockSrcKData(stock);
    size_t pos = kdata.getPos(date);
    return pos == Null<size_t>() ? 0.0 : kdata.getKRecord(pos).openPrice;
}

bool MultiSystem::_mmAutoCheckin(const SystemPtr& sys) {
    if (!sys) {
        return false;
    }
    // The account owner's own switch: a nested aggregate carries it as its parameter, a leaf in
    // the money manager
    if (auto* ms = dynamic_cast<MultiSystem*>(sys.get())) {
        return ms->getAutoCheckin();
    }
    auto mm = sys->getMM();
    return mm && mm->getParam<bool>("auto_checkin");
}

void MultiSystem::_topUpCoverCash(const TMPtr& tm, bool enabled, const Datetime& date,
                                  const Stock& stock, price_t price, double number) {
    HKU_IF_RETURN(!enabled || !tm || !(price > 0.0) || !(number > 0.0), void());
    HKU_IF_RETURN(date < tm->lastDatetime(), void());

    // A margin-accounted short returns its margin and settles the profit instead of paying the
    // notional (an overdraft is legal), so it must not deposit anything: that would create new
    // principal out of a close
    HKU_IF_RETURN(tm->getShortPosition(stock).margin > 0.0, void());

    // The gap is rounded up so that the following cover always passes the cash check of
    // TradeManager::buyShort
    int precision = tm->precision();
    CostRecord cost = tm->getBuyCost(date, stock, price, number);
    price_t needed =
      roundEx(tm->toAccount(stock, roundEx(price * number * stock.unit(), precision) + cost.total),
              precision);
    price_t cash = tm->cash(date);
    if (cash < needed) {
        tm->checkin(date, roundUp(needed - cash, precision));
    }
}

TradeRecordList MultiSystem::_forceSellDelisted(const Datetime& date) {
    TradeRecordList result;
    if (!m_tm) {
        return result;
    }
    auto positions = m_tm->getPositionList();
    for (auto& pos : positions) {
        if (pos.stock.isNull()) {
            continue;
        }
        // Judge the delisting by the last bar time of the instrument itself, rather than the
        // last bar within the query window (the axis may be longer than the window)
        Datetime last_dt = pos.stock.lastDatetime();
        if (last_dt == Null<Datetime>() || last_dt >= date) {
            continue;
        }
        // The sub-system trading this delisted instrument leaves the mode C pools at once, no
        // matter whether the liquidation below succeeds: it can never trade again, and the pools
        // are the "watched" sets (the design 9.3 delisting rule)
        _removeStockFromPoolsRecursive(pos.stock);
        // The last trading day of the instrument has passed (delisting): force liquidation at the
        // close price of the last trading day within the query window
        KData kdata = _getStockSrcKData(pos.stock);
        if (kdata.empty()) {
            continue;
        }
        KRecord src_today = kdata.getKRecord(kdata.size() - 1);
        price_t price = src_today.closePrice;
        price_t exec_price = _slippagePrice(m_sp, pos.stock, date, price, src_today, false, false);
        // The shadow books of the sub-systems must be flattened as well
        for (auto& sys : m_sys_list) {
            _clearStockInSubTree(sys, pos.stock, date, price, src_today, "DELIST");
        }
        TradeRecord tr = m_tm->sell(date, pos.stock, exec_price, MAX_DOUBLE, 0.0, 0.0, price,
                                    PART_SYSTEM, "DELIST");
        if (!tr.isNull()) {
            result.push_back(tr);
        }
    }
    // A short position in a delisted instrument is force-COVERED (buyShort), not sold
    for (auto& pos : m_tm->getShortPositionList()) {
        if (pos.stock.isNull()) {
            continue;
        }
        Datetime last_dt = pos.stock.lastDatetime();
        if (last_dt == Null<Datetime>() || last_dt >= date) {
            continue;
        }
        _removeStockFromPoolsRecursive(pos.stock);
        KData kdata = _getStockSrcKData(pos.stock);
        if (kdata.empty()) {
            continue;
        }
        KRecord src_today = kdata.getKRecord(kdata.size() - 1);
        price_t price = src_today.closePrice;
        price_t exec_price = _slippagePrice(m_sp, pos.stock, date, price, src_today, true, true);
        // The shadow books of the sub-systems must be flattened as well
        for (auto& sys : m_sys_list) {
            _clearStockInSubTree(sys, pos.stock, date, price, src_today, "DELIST");
        }
        _topUpCoverCash(m_tm, m_auto_checkin, date, pos.stock, exec_price, pos.number);
        TradeRecord tr = m_tm->buyShort(date, pos.stock, exec_price, MAX_DOUBLE, 0.0, 0.0, price,
                                        PART_SYSTEM, "DELIST");
        if (!tr.isNull()) {
            result.push_back(tr);
        }
    }
    return result;
}

void MultiSystem::_clearStockInSubTree(const SystemPtr& sys, const Stock& stock,
                                       const Datetime& date, price_t price,
                                       const KRecord& src_today, const string& remark) {
    if (!sys) {
        return;
    }
    TMPtr tm = sys->getTM();
    if (tm && tm != m_tm) {
        // The member-side legs book at the member-visible time: this runs before the same-day
        // drive, which is shifted before the raw day (see _subLegDate). The clamp bar stays the
        // caller's price-source bar: a delisted instrument has no bar at this date, and a
        // margin-call price comes from the axis-day open
        Datetime sub_date = _subLegDate(sys, date);
        if (tm->getPosition(sub_date, stock).number > 0.0) {
            price_t exec_price =
              _slippagePrice(sys->m_sp, stock, sub_date, price, src_today, false, false);
            tm->sell(sub_date, stock, exec_price, MAX_DOUBLE, 0.0, 0.0, price, PART_PORTFOLIO,
                     remark);
        }
        double short_num = tm->getShortPosition(stock).number;
        if (short_num > 0.0) {
            price_t exec_price =
              _slippagePrice(sys->m_sp, stock, sub_date, price, src_today, true, true);
            _topUpCoverCash(tm, _mmAutoCheckin(sys), sub_date, stock, exec_price, short_num);
            tm->buyShort(sub_date, stock, exec_price, MAX_DOUBLE, 0.0, 0.0, price, PART_PORTFOLIO,
                         remark);
        }
    }
    for (auto& sub : sys->getSubSystemList()) {
        _clearStockInSubTree(sub, stock, date, price, src_today, remark);
    }
}

TradeRecordList MultiSystem::_liquidateParentOnOpen(const Datetime& date) {
    TradeRecordList result;
    if (!m_tm) {
        return result;
    }
    // The queue is rebuilt from the fresh equity at every settlement, so an account that has
    // recovered since does not reach here
    if (!m_tm->isForcedLiquidationQueued(date)) {
        return result;
    }
    HKU_WARN("{} {}: margin call, the parent holdings are liquidated at the open", date, name());

    auto close_leg = [&](const PositionRecord& pos, bool is_long) {
        if (pos.stock.isNull() || !(pos.number > 0.0)) {
            return;
        }
        // A suspended instrument has no open quote: keep the holding for the next open rather
        // than selling it at a made-up price
        price_t price = _getOpenPrice(date, pos.stock);
        if (!(price > 0.0)) {
            HKU_WARN("{} {}: no open quote, the liquidation of {} is deferred", date, name(),
                     pos.stock.market_code());
            return;
        }
        // The shadow books follow the parent: a member must not keep a position the real account
        // no longer holds (the delisting path takes the same measure)
        KRecord src_today = _getSrcBar(date, pos.stock);
        for (auto& sys : m_sys_list) {
            _clearStockInSubTree(sys, pos.stock, date, price, src_today, "MARGIN_CALL");
        }
        TradeRecord tr;
        if (is_long) {
            price_t exec_price =
              _slippagePrice(m_sp, pos.stock, date, price, src_today, false, false);
            tr = m_tm->sell(date, pos.stock, exec_price, MAX_DOUBLE, 0.0, 0.0, price, PART_SYSTEM,
                            "MARGIN_CALL");
        } else {
            price_t exec_price =
              _slippagePrice(m_sp, pos.stock, date, price, src_today, true, true);
            _topUpCoverCash(m_tm, m_auto_checkin, date, pos.stock, exec_price, pos.number);
            tr = m_tm->buyShort(date, pos.stock, exec_price, MAX_DOUBLE, 0.0, 0.0, price,
                                PART_SYSTEM, "MARGIN_CALL");
        }
        if (!tr.isNull()) {
            result.push_back(tr);
        }
    };
    // The lists are copies: the closes below drop the holdings from the account
    for (const auto& pos : m_tm->getPositionList()) {
        close_leg(pos, true);
    }
    for (const auto& pos : m_tm->getShortPositionList()) {
        close_leg(pos, false);
    }
    return result;
}

void MultiSystem::setSubSystemQuota(const SYSPtr& sub_sys, const Datetime& date, price_t quota) {
    HKU_WARN_IF_RETURN(!sub_sys, void(), "Null subsystem!");
    TMPtr sub_tm = sub_sys->getTM();
    HKU_WARN_IF_RETURN(!sub_tm, void(), "Sub system has no trade manager! {}", sub_sys->name());
    HKU_WARN_IF_RETURN(quota <= 0.0, void(), "Invalid quota {} for subsystem {}!", quota,
                       sub_sys->name());

    // Adjust the net assets of the sub-system to the target quota:
    //   - Quota increase: deposit the cash (checkin the difference)
    //   - Quota decrease: withdraw the cash (checkout the difference; when the cash is insufficient
    //   the sub-system reduces the position itself, a warning is recorded here)
    // The aggregate sub-system (nested) also triggers its internal allocation by adjusting the
    // net assets of its virtual account (quota penetration).
    // Inside the driven axis day the legs book at the member-visible time, the same decision the
    // member had today (see _subLegDate), so the next drive cannot sit before them; an external
    // call outside the axis keeps the raw day
    KQuery::KType ktype = m_kdata.getQuery().kType();
    if (ktype.empty()) {
        ktype = KQuery::DAY;
    }
    Datetime sub_date = date;
    if (!date.isNull() && !m_axis_history.empty() && m_axis_history.back() == date.startOfDay()) {
        sub_date = _subLegDate(sub_sys, date);
    }
    FundsRecord funds = sub_tm->getFunds(sub_date, ktype);
    price_t diff = quota - funds.net_assets();
    if (diff > 0.0) {
        sub_tm->checkin(sub_date, diff);
    } else if (diff < 0.0) {
        // The quota reduction needs free cash; when the sub-system is fully invested it cannot
        // return the cash itself (it would have to reduce the position on its own). Keep the
        // current quota (lags one period) and log at info level to avoid flooding the log with the
        // inner TradeManager checkout errors on every rebalancing day.
        if (funds.cash < -diff) {
            HKU_INFO(
              "Quota reduction {:.2f} exceeds sub cash({:.2f}), subsystem {} must reduce "
              "position itself, quota remains!",
              -diff, funds.cash, sub_sys->name());
            return;
        }
        sub_tm->checkout(sub_date, -diff);
    }
}

TradeRecord MultiSystem::sellForceOnOpen(const Datetime& date, double num, Part from) {
    TradeRecord ret;
    HKU_WARN_IF_RETURN(m_sys_list.empty(), ret, "No subsystem specified!");
    for (auto& sys : m_sys_list) {
        TradeRecord tr = sys->sellForceOnOpen(date, num, from);
        if (!tr.isNull()) {
            ret = tr;
            m_trade_list.push_back(tr);
        }
    }
    return ret;
}

TradeRecord MultiSystem::sellForceOnClose(const Datetime& date, double num, Part from) {
    TradeRecord ret;
    HKU_WARN_IF_RETURN(m_sys_list.empty(), ret, "No subsystem specified!");
    for (auto& sys : m_sys_list) {
        TradeRecord tr = sys->sellForceOnClose(date, num, from);
        if (!tr.isNull()) {
            ret = tr;
            m_trade_list.push_back(tr);
        }
    }
    return ret;
}

void MultiSystem::clearDelayBuyRequest() {
    HKU_WARN_IF_RETURN(m_sys_list.empty(), void(), "No subsystem specified!");
    for (auto& sys : m_sys_list) {
        sys->clearDelayBuyRequest();
    }
    m_buyRequestList.clear();
}

TradeRecord MultiSystem::pfProcessDelaySellRequest(const Datetime& date) {
    TradeRecord ret;
    HKU_WARN_IF_RETURN(m_sys_list.empty(), ret, "No subsystem specified!");
    for (auto& sys : m_sys_list) {
        TradeRecord tr = sys->pfProcessDelaySellRequest(date);
        if (!tr.isNull()) {
            ret = tr;
            m_trade_list.push_back(tr);
        }
    }
    return ret;
}

}  // namespace hku
