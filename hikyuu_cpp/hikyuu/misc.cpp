/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-10-17
 *      Author: fasiondog
 */

#pragma once

#include "misc.h"

namespace hku {

static FundsList run_sys_funds(const SystemPtr& sys, const KQuery& query, bool reset, bool resetAll,
                               DatetimeList& dates) {
    FundsList funds;
    if (!sys) {
        return funds;
    }
    sys->run(query, reset, resetAll);
    auto tm = sys->getTM();
    if (!tm) {
        return funds;
    }
    dates = sys->getTO().getDatetimeList();
    if (!dates.empty()) {
        funds = tm->getFundsList(dates, query.kType());
    }
    return funds;
}

vector<FundsList> HKU_API parallel_run_sys(const SystemList& system_list, const KQuery& query,
                                           bool reset, bool resetAll) {
    return global_parallel_for_index_single(0, system_list.size(), [&](size_t i) {
        DatetimeList dates;
        return run_sys_funds(system_list[i], query, reset, resetAll, dates);
    });
}

vector<SystemCurve> HKU_API parallel_run_sys_curves(const SystemList& system_list,
                                                    const KQuery& query, bool reset,
                                                    bool resetAll) {
    vector<SystemCurve> result(system_list.size());
    global_parallel_for_index_void_single(0, system_list.size(), [&](size_t i) {
        DatetimeList dates;
        FundsList funds = run_sys_funds(system_list[i], query, reset, resetAll, dates);
        if (dates.empty()) {
            return;
        }
        result[i].dates = std::move(dates);
        result[i].total_assets.reserve(funds.size());
        for (const auto& record : funds) {
            result[i].total_assets.push_back(record.total_assets());
        }
    });
    return result;
}

vector<FundsList> HKU_API getFundsList(const vector<TMPtr>& tm_list,
                                       const DatetimeList& ref_dates) {
    return global_parallel_for_index(0, tm_list.size(), [&](size_t i) {
        FundsList funds;
        if (tm_list[i]) {
            funds = tm_list[i]->getFundsList(ref_dates);
        }
        return funds;
    });
}

vector<Performance> HKU_API getPerformanceList(const vector<TMPtr>& tm_list,
                                               const Datetime& datetime, const KQuery::KType& ktype,
                                               bool ext) {
    return global_parallel_for_index(0, tm_list.size(), [&, datetime, ktype, ext](size_t i) {
        Performance perf;
        if (tm_list[i]) {
            perf = tm_list[i]->getPerformance(datetime, ktype, ext);
        }
        return perf;
    });
}

}  // namespace hku