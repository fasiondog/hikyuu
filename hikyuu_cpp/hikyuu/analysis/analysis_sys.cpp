/*
 *  Copyright (c) 2023 hikyuu.org
 *
 *  Created on: 2023-12-25
 *      Author: fasiondog
 */

#include <memory>
#include <set>
#include <type_traits>
#include <vector>

#include <fmt/format.h>

#include "hikyuu/Block.h"
#include "analysis_sys.h"

namespace hku {

namespace {

// The ledger settings are lent to one run only: the caller's system keeps its own parameters
// once the run returns, whether it returned normally or threw
struct LedgerRunScope {
    System* sys;
    string dir;
    string run_id;
    int sys_sn{0};
    int writer_id{0};

    LedgerRunScope(const LedgerRunScope&) = delete;
    LedgerRunScope& operator=(const LedgerRunScope&) = delete;
    LedgerRunScope(LedgerRunScope&&) = delete;
    LedgerRunScope& operator=(LedgerRunScope&&) = delete;

    LedgerRunScope(System* sys_, const string& base, size_t i) : sys(sys_) {
        dir = sys->getParam<string>("decision_ledger_dir");
        run_id = sys->getParam<string>("decision_ledger_run_id");
        sys_sn = sys->getParam<int>("decision_ledger_sys_sn");
        writer_id = sys->getParam<int>("decision_ledger_writer_id");
        // Each run-i is its own run directory with a single writer. The id is stable, so a later
        // call rewrites that directory instead of colliding with the earlier run
        sys->setParam<string>("decision_ledger_dir", fmt::format("{}/run-{}", base, i));
        sys->setParam<string>("decision_ledger_run_id", fmt::format("r{}", i));
        sys->setParam<int>("decision_ledger_sys_sn", static_cast<int>(i + 1));
        sys->setParam<int>("decision_ledger_writer_id", 0);
    }

    ~LedgerRunScope() {
        sys->setParam<string>("decision_ledger_dir", dir);
        sys->setParam<string>("decision_ledger_run_id", run_id);
        sys->setParam<int>("decision_ledger_sys_sn", sys_sn);
        sys->setParam<int>("decision_ledger_writer_id", writer_id);
    }
};

// Only lend a ledger scope when the caller asked to record: the ledger is on when the system's
// ``decision_ledger_dir`` is non-empty. Every entry point which runs the same system repeatedly
// must give each candidate its own run directory.
std::unique_ptr<LedgerRunScope> makeLedgerScope(System* sys, const string& base, size_t i) {
    if (!base.empty()) {
        return std::make_unique<LedgerRunScope>(sys, base, i);
    }
    return nullptr;
}

// A System is not thread-safe and its ledger parameters are mutated per run: repeated pointers in
// the list must be executed serially instead of racing on the same instance
// NOLINTNEXTLINE(cppcoreguidelines-missing-std-forward)
template <typename FunctionType>
auto run_for_system_index(const SystemList& sys_list, FunctionType&& f) {
    using Ret = typename std::invoke_result<FunctionType, size_t>::type;
    const size_t total = sys_list.size();
    std::set<const System*> seen;
    bool has_duplicate = false;
    for (const auto& sys : sys_list) {
        if (sys && !seen.insert(sys.get()).second) {
            has_duplicate = true;
            break;
        }
    }
    if (has_duplicate) {
        std::vector<Ret> ret;
        ret.reserve(total);
        for (size_t i = 0; i < total; ++i) {
            ret.emplace_back(f(i));
        }
        return ret;
    }
    return global_parallel_for_index(0, total, std::forward<FunctionType>(f));
}

}  // namespace

DatetimeList getAnalysisCalendar(const StockList& stk_list, const KQuery& query) {
    auto& sm = StockManager::instance();

    // A positive index counts in each security's own K-lines, not the market index, so the market
    // calendar would shift the stop date years into the past
    if (query.queryType() != KQuery::INDEX || query.start() < 0) {
        return sm.getTradingCalendar(stk_list, query);
    }

    Datetime start_date;
    Datetime end_date;
    bool has = false;
    for (const auto& stk : stk_list) {
        if (stk.isNull()) {
            continue;
        }
        DatetimeList dates = stk.getDatetimeList(query);
        if (dates.empty()) {
            continue;
        }
        if (!has || dates.front() < start_date) {
            start_date = dates.front();
        }
        if (!has || dates.back() > end_date) {
            end_date = dates.back();
        }
        has = true;
    }

    if (!has) {
        return sm.getTradingCalendar(stk_list, query);
    }

    // The date query is right-open; push the end one minute forward so end_date stays included for
    // both day and intraday ktypes.
    KQuery date_query =
      KQueryByDate(start_date, end_date + Minutes(1), query.kType(), query.recoverType());
    return sm.getTradingCalendar(stk_list, date_query);
}

vector<AnalysisSystemOutput> HKU_API analysisSystemList(const SystemList& sys_list,
                                                        const StockList& stk_list,
                                                        const KQuery& query) {
    HKU_ASSERT(sys_list.size() == stk_list.size());

    vector<AnalysisSystemOutput> result;
    size_t total = sys_list.size();
    HKU_IF_RETURN(0 == total, result);

    auto date_list = getAnalysisCalendar(stk_list, query);
    HKU_IF_RETURN(date_list.empty(), result);
    Datetime last_datetime = date_list.back();

    result = run_for_system_index(sys_list, [&, last_datetime](size_t i) {
        const auto& sys = sys_list[i];
        const auto& stk = stk_list[i];

        AnalysisSystemOutput ret;
        if (!sys || stk.isNull()) {
            return ret;
        }

        try {
            auto ledger =
              makeLedgerScope(sys.get(), sys->getParam<string>("decision_ledger_dir"), i);
            sys->run(stk, query);
            Performance per;
            per.statistics(sys->getTM(), last_datetime);
            ret.market_code = stk.market_code();
            ret.name = stk.name();
            ret.values = per.values();
        } catch (const std::exception& e) {
            HKU_ERROR(e.what());
        } catch (...) {
            HKU_ERROR("Unknown error!");
        }
        return ret;
    });

    return result;
}

vector<AnalysisSystemOutput> HKU_API analysisSystemList(const SystemPtr& sys_proto,
                                                        const StockList& stk_list,
                                                        const KQuery& query) {
    HKU_CHECK(sys_proto, "sys_proto is null!");
    vector<AnalysisSystemOutput> result;
    size_t total = stk_list.size();
    HKU_IF_RETURN(0 == total, result);

    auto date_list = getAnalysisCalendar(stk_list, query);
    HKU_IF_RETURN(date_list.empty(), result);
    Datetime last_datetime = date_list.back();

    // Reset prototype once so clones inherit clean parts and run with reset=false
    sys_proto->forceResetAll();
    
    // Python parts run serially via a threshold above total
    const size_t threshold = sys_proto->hasPythonPart() ? total + 1 : 2;
    result = global_parallel_for_index(
      0, total,
      [&](size_t i) {
          const auto& stk = stk_list[i];
          AnalysisSystemOutput ret;
          if (stk.isNull()) {
              return ret;
          }
          try {
              auto sys = sys_proto->clone();
              auto ledger =
                makeLedgerScope(sys.get(), sys->getParam<string>("decision_ledger_dir"), i);
              sys->run(stk, query, false);
              Performance per;
              per.statistics(sys->getTM(), last_datetime);
              ret.market_code = stk.market_code();
              ret.name = stk.name();
              ret.values = per.values();
          } catch (const std::exception& e) {
              HKU_ERROR(e.what());
          } catch (...) {
              HKU_ERROR("Unknown error!");
          }
          return ret;
      },
      threshold);
    return result;
}

vector<AnalysisSystemOutput> HKU_API analysisSystemList(const SystemList& sys_list,
                                                        const Stock& stk, const KQuery& query) {
    vector<AnalysisSystemOutput> result;
    size_t total = sys_list.size();
    HKU_IF_RETURN(0 == total, result);

    auto date_list = getAnalysisCalendar(StockList{stk}, query);
    HKU_IF_RETURN(date_list.empty(), result);
    Datetime last_datetime = date_list.back();

    result = run_for_system_index(sys_list, [&, stk, last_datetime](size_t i) {
        const auto& sys = sys_list[i];
        AnalysisSystemOutput ret;
        if (!sys || stk.isNull()) {
            return ret;
        }

        try {
            auto ledger =
              makeLedgerScope(sys.get(), sys->getParam<string>("decision_ledger_dir"), i);
            sys->run(stk, query);
            Performance per;
            per.statistics(sys->getTM(), last_datetime);
            ret.market_code = stk.market_code();
            ret.name = sys->name();
            ret.values = per.values();
        } catch (const std::exception& e) {
            HKU_ERROR(e.what());
        } catch (...) {
            HKU_ERROR("Unknown error!");
        }
        return ret;
    });

    return result;
}

std::pair<double, SYSPtr> HKU_API findOptimalSystem(const SystemList& sys_list, const Stock& stk,
                                                    const KQuery& query, const string& sort_key,
                                                    int sort_mode) {
    SPEND_TIME(findOptimalSystem);
    HKU_CHECK(Performance().exist(sort_key), "Invalid sort_key: {}!", sort_key);
    double init_val =
      sort_mode == 0 ? std::numeric_limits<double>::lowest() : std::numeric_limits<double>::max();
    std::pair<double, SYSPtr> result{init_val, SYSPtr()};
    size_t total = sys_list.size();
    HKU_IF_RETURN(0 == total, result);

    HKU_ERROR_IF_RETURN(stk.isNull(), result, "stock is null!");

    // Guarantee that the statistics only go to the last date given by query rather than to now by
    // default, otherwise the return of a system still holding a position would be inappropriate
    auto date_list = getAnalysisCalendar(StockList{stk}, query);
    HKU_IF_RETURN(date_list.empty(), result);
    Datetime last_datetime = date_list.back();

    for (size_t i = 0; i < total; i++) {
        const auto& sys = sys_list[i];
        if (!sys) {
            continue;
        }

        try {
            auto ledger =
              makeLedgerScope(sys.get(), sys->getParam<string>("decision_ledger_dir"), i);
            sys->run(stk, query);
            Performance per;
            per.statistics(sys->getTM(), last_datetime);
            double val = per.get(sort_key);
            if (sort_mode == 0 && val > result.first) {
                result.first = val;
                result.second = sys;
            } else if (sort_mode != 0 && val < result.first) {
                result.first = val;
                result.second = sys;
            }

        } catch (const std::exception& e) {
            HKU_ERROR("sys_list[{}] run failed! {}", i, e.what());
        } catch (...) {
            HKU_ERROR("sys_list[{}] run failed! Unknown error!", i);
        }
    }

    return result;
}

std::pair<double, SYSPtr> HKU_API findOptimalSystemMulti(const SystemList& sys_list,
                                                         const Stock& stk, const KQuery& query,
                                                         const string& sort_key, int sort_mode) {
    SPEND_TIME(findOptimalSystemMulti);
    HKU_CHECK(Performance().exist(sort_key), "Invalid sort_key: {}!", sort_key);
    double init_val =
      sort_mode == 0 ? std::numeric_limits<double>::lowest() : std::numeric_limits<double>::max();
    std::pair<double, SYSPtr> result{init_val, SYSPtr()};
    size_t total = sys_list.size();
    HKU_IF_RETURN(0 == total, result);

    HKU_ERROR_IF_RETURN(stk.isNull(), result, "stock is null!");

    // Guarantee that the statistics only go to the last date given by query rather than to now by
    // default, otherwise the return of a system still holding a position would be inappropriate
    auto date_list = getAnalysisCalendar(StockList{stk}, query);
    HKU_IF_RETURN(date_list.empty(), result);
    Datetime last_datetime = date_list.back();

    auto all_result =
      run_for_system_index(sys_list, [&, stk, last_datetime, init_val](size_t i) {
          const auto& sys = sys_list[i];
          std::pair<double, SYSPtr> ret{init_val, sys};

          HKU_ERROR_IF_RETURN(!sys, ret, "sys_list[{}] is null!", i);

          try {
              auto ledger =
                makeLedgerScope(sys.get(), sys->getParam<string>("decision_ledger_dir"), i);
              sys->run(stk, query);
              Performance per;
              per.statistics(sys->getTM(), last_datetime);
              ret = std::make_pair(per.get(sort_key), sys);

          } catch (const std::exception& e) {
              HKU_ERROR("sys_list[{}] run failed! {}", i, e.what());
          } catch (...) {
              HKU_ERROR("sys_list[{}] run failed! Unknown error!", i);
          }
          return ret;
      });

    if (0 == sort_mode) {
        for (const auto& v : all_result) {
            if (v.first > result.first) {
                result.first = v.first;
                result.second = v.second;
            }
        }
    } else {
        for (const auto& v : all_result) {
            if (v.first < result.first) {
                result.first = v.first;
                result.second = v.second;
            }
        }
    }

    return result;
}

}  // namespace hku
