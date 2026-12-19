/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-03
 *      Author: fasiondog
 */

#include "../test_config.h"

#include <hikyuu/analysis/attribution/Attribution.h>
#include <hikyuu/analysis/attribution/detail/AttributionDetail.h>
#include "attribution_test_plugin.h"

using namespace hku;

namespace {

// Part and reason codes of the decision ledger format; the rows are plain result values, so the
// test pins the numbers instead of including the plugin-side format header
constexpr uint8_t LEDGER_PART_STOPLOSS = 3;
constexpr uint8_t LEDGER_PART_MM = 5;
constexpr uint8_t LEDGER_PART_PROFITGOAL = 6;
constexpr uint8_t LEDGER_PART_SLIPPAGE = 7;
constexpr uint16_t LEDGER_REASON_SLIPPAGE = 14;
constexpr uint16_t LEDGER_REASON_FEE = 15;

}  // namespace

/**
 * @defgroup test_attribution_drill test_attribution_drill
 * @ingroup test_hikyuu_analysis_suite
 * @{
 */

/** @par 检测点 */
TEST_CASE("test_attribution_drill_exec") {
    ATTRIBUTION_PLUGIN_GUARD()
    AttributionResult result;
    result.execution_loss = -0.02;

    ExecAttributionRow cut;
    cut.stock_id = 1;
    cut.market_code = "SH600000";
    cut.sys_sn = 1;
    cut.node_id = 1;
    cut.part = LEDGER_PART_MM;
    cut.event = 2;
    cut.loss = -0.004;
    attributionDetail(result).exec_rows.push_back(cut);

    ExecAttributionRow slip = cut;
    slip.part = LEDGER_PART_SLIPPAGE;
    slip.event = 5;
    slip.reason = LEDGER_REASON_SLIPPAGE;
    slip.loss = -0.001;
    attributionDetail(result).exec_rows.push_back(slip);

    ExecAttributionRow fee = slip;
    fee.reason = LEDGER_REASON_FEE;
    fee.loss = -0.0005;
    attributionDetail(result).exec_rows.push_back(fee);

    /** @arg part 过滤只保留滑点行，份额按 execution_loss 归一 */
    DrillFilter by_part;
    by_part.segment = "exec";
    by_part.part = LEDGER_PART_SLIPPAGE;
    auto r = drillAttribution(result, by_part);
    CHECK_EQ(r.rows, 2);
    CHECK_EQ(r.q, "M");
    CHECK(std::abs(r.sum_pp - (-0.0015)) < 1e-12);
    CHECK(std::abs(r.share_of_item - 0.075) < 1e-12);

    /** @arg reason 精确到成本拆分 */
    DrillFilter by_reason;
    by_reason.segment = "exec";
    by_reason.reason = LEDGER_REASON_SLIPPAGE;
    r = drillAttribution(result, by_reason);
    CHECK_EQ(r.rows, 1);
    CHECK(std::abs(r.sum_pp - (-0.001)) < 1e-12);

    /** @arg 空 segment 只返回执行段，明细上限生效 */
    DrillFilter empty;
    empty.max_rows = 2;
    r = drillAttribution(result, empty);
    CHECK_EQ(r.rows, 3);
    CHECK_EQ(r.detail.size(), 2);
    CHECK_EQ(r.detail[0], "SH600000 node=1 part=5 reason=0 loss=-0.004");

    /** @arg node / stock 过滤不匹配时为空 */
    DrillFilter by_node;
    by_node.segment = "exec";
    by_node.node_id = 9;
    r = drillAttribution(result, by_node);
    CHECK_EQ(r.rows, 0);
    CHECK_EQ(r.sum_pp, 0.0);
}

/** @par 检测点 */
TEST_CASE("test_attribution_drill_path") {
    ATTRIBUTION_PLUGIN_GUARD()
    AttributionResult result;
    PathAttributionRow stop;
    stop.stock_id = 1;
    stop.market_code = "SH600000";
    stop.node_id = 1;
    stop.part = LEDGER_PART_STOPLOSS;
    stop.exit_date = 20240103;
    stop.exit_qty = 300;
    stop.exit_price = 10.0;
    stop.horizon_date = 20240117;
    stop.horizon_price = 11.0;
    stop.opportunity = -300.0;
    stop.notional = 3000.0;
    attributionDetail(result).path_rows.push_back(stop);

    PathAttributionRow goal = stop;
    goal.part = LEDGER_PART_PROFITGOAL;
    goal.exit_date = 20240105;
    goal.exit_qty = 200;
    goal.exit_price = 10.0;
    goal.horizon_date = 20240119;
    goal.horizon_price = 9.0;
    goal.opportunity = 200.0;
    goal.notional = 2000.0;
    attributionDetail(result).path_rows.push_back(goal);

    /** @arg part 过滤：止损行单独聚合，q=S，份额分母为全部路径行 */
    DrillFilter by_part;
    by_part.segment = "path";
    by_part.part = LEDGER_PART_STOPLOSS;
    auto r = drillAttribution(result, by_part);
    CHECK_EQ(r.rows, 1);
    CHECK_EQ(r.q, "S");
    CHECK_EQ(r.sum_pp, -300.0);
    CHECK(std::abs(r.share_of_item - 3.0) < 1e-12);
    CHECK_EQ(r.detail[0], "SH600000 exit=20240103 qty=300 price=10 horizon=20240117 opp=-300");

    /** @arg 日期窗口按 exit_date 过滤，单边界可用 */
    DrillFilter by_date;
    by_date.segment = "path";
    by_date.date_start = 20240104;
    r = drillAttribution(result, by_date);
    CHECK_EQ(r.rows, 1);
    CHECK_EQ(r.sum_pp, 200.0);

    /** @arg 未识别的 segment 返回空结果 */
    DrillFilter unknown;
    unknown.segment = "bogus";
    r = drillAttribution(result, unknown);
    CHECK_EQ(r.rows, 0);
    CHECK_EQ(r.q, "M");
}

/** @} */
