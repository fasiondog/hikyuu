/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-27
 *      Author: fasiondog
 */

#include "../test_config.h"
#include <hikyuu/Stock.h>
#include <hikyuu/misc.h>
#include <hikyuu/trade_manage/crtTM.h>
#include <hikyuu/trade_sys/allocatefunds/crt/AF_EqualWeight.h>
#include <hikyuu/trade_sys/portfolio/crt/PF_Simple.h>
#include <hikyuu/trade_sys/selector/crt/SE_Fixed.h>
#include <hikyuu/trade_sys/signal/crt/SG_AllwaysBuy.h>
#include <hikyuu/trade_sys/moneymanager/crt/MM_Nothing.h>
#include <hikyuu/trade_sys/system/crt/SYS_Simple.h>

using namespace hku;

/**
 * @defgroup test_misc test_misc
 * @ingroup test_hikyuu_base_suite
 * @{
 */

static SystemPtr build_misc_test_sys(const Stock& stk, const KQuery& query) {
    auto proto = SYS_Simple(crtTM(query.startDatetime(), 100000.0), MM_Nothing(), EnvironmentPtr(),
                            ConditionPtr(), SG_AllwaysBuy());
    proto->setParam<bool>("buy_delay", false);
    proto->setParam<bool>("sell_delay", false);
    auto sys = proto->clone();
    sys->setStock(stk);
    return sys;
}

static MultiSystemPtr build_misc_test_pf(const StockList& stks, const KQuery& query) {
    auto proto =
      SYS_Simple(crtTM(), MM_Nothing(), EnvironmentPtr(), ConditionPtr(), SG_AllwaysBuy());
    proto->setParam<bool>("buy_delay", false);
    proto->setParam<bool>("sell_delay", false);
    return PF_Simple(crtTM(query.startDatetime(), 1000000.0), SE_Fixed(stks, proto),
                     AF_EqualWeight(), 1, "query");
}

/** @par Test points */
TEST_CASE("test_parallel_run_sys") {
    const KQuery query(Datetime(20110104), Datetime(20111206), KQuery::DAY);
    const StockList stks{getStock("sh600000"), getStock("sz000002"), getStock("sh600004")};
    for (const auto& s : stks) {
        REQUIRE(!s.isNull());
    }

    /** @arg an empty system list returns an empty result */
    CHECK_UNARY(parallel_run_sys(SystemList{}, query, true).empty());

    /** @arg a single portfolio runs via parallel_run_sys and matches sequential pf->run(query) */
    auto pf1 = build_misc_test_pf(stks, query);
    auto pf_seq = build_misc_test_pf(stks, query);
    auto fl = parallel_run_sys(SystemList{pf1}, query, true);
    pf_seq->run(query);
    auto fl_seq = pf_seq->getTM()->getFundsList(pf_seq->getTO().getDatetimeList(), KQuery::DAY);
    REQUIRE_EQ(fl.size(), 1);
    REQUIRE_EQ(fl[0].size(), fl_seq.size());
    REQUIRE_GT(fl[0].size(), 0);
    for (size_t i = 0; i < fl[0].size(); i++) {
        CHECK_EQ(fl[0][i].total_assets(), fl_seq[i].total_assets());
    }
    CHECK_EQ(pf1->getTM()->getTradeList().size(), pf_seq->getTM()->getTradeList().size());

    /** @arg multiple portfolios and plain single-stock systems can run mixed in parallel */
    SystemList sys_list{
      build_misc_test_pf({stks[0], stks[1]}, query),
      build_misc_test_sys(stks[2], query),
      build_misc_test_pf(stks, query),
    };
    CHECK_NOTHROW(parallel_run_sys(sys_list, query, true));
    for (const auto& s : sys_list) {
        CHECK_UNARY(!s->getTM()->getTradeList().empty());
    }

    /** @arg parallel_run_sys_curves works for portfolios and matches parallel_run_sys */
    auto pf_curves = SystemList{build_misc_test_pf(stks, query)};
    auto curves = parallel_run_sys_curves(pf_curves, query, true);
    auto funds = parallel_run_sys(pf_curves, query, false);
    REQUIRE_EQ(curves.size(), 1);
    REQUIRE_EQ(curves[0].total_assets.size(), funds[0].size());
    for (size_t i = 0; i < funds[0].size(); i++) {
        CHECK_EQ(curves[0].total_assets[i], funds[0][i].total_assets());
    }
}
