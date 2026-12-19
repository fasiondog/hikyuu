/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-03
 *      Author: fasiondog
 */

#include "../test_config.h"

#include <hikyuu/analysis/attribution/Attribution.h>
#include "attribution_test_plugin.h"

#include <stdexcept>
#include <string>
#include <nlohmann/json.hpp>

using namespace hku;

namespace {

std::string pass_pack() {
    return R"json({
  "schema": "attribution.evidence_pack/v1",
  "basis": {"period": ["2026-01-01", "2026-10-27"], "right_open": true, "run_id": "demo",
            "nest_mode": "C", "weight_basis": "intent",
            "exec_basis": {"method": "gap_accrual", "gap_alloc": "chain_cut_ratio",
                           "price_gap_share": 0.0}},
  "gates": {"G1": {"passed": true, "reason": ""}, "G2b": {"passed": true, "reason": ""},
            "verdict": "PASS", "reason": ""},
  "headline": {"pp": 8.06, "q": "M", "ref": "h1"},
  "breakdown": {
    "factor": {"pp": 6.10, "q": "E", "ref": "h2"},
    "specific": {"pp": 2.30, "q": "E", "ref": "h3"},
    "exec": {"pp": -0.34, "q": "M", "ref": "h4"},
    "exec_items": [
      {"part": "MM", "reason": "CASH_INSUFFICIENT", "pp": -0.14, "q": "M", "ref": "e1"},
      {"part": "MM", "reason": "LOT_SIZE", "pp": -0.03, "q": "M", "ref": "e2"},
      {"part": "AF", "reason": "AF_REJECT", "pp": -0.02, "q": "E", "ref": "e3"},
      {"part": "INVALID", "reason": "SUSPENDED", "pp": -0.11, "q": "M", "ref": "e4"},
      {"part": "SP", "reason": "COST_SLIPPAGE", "pp": -0.04, "q": "M", "ref": "e5"}]
  },
  "anomalies": [],
  "caveats": [
    {"id": "c1", "kind": "mode_c_intent_weight",
     "detail": "共享账户模式，目标数量取意图，执行损耗可能被低估", "affects": ["exec.*"]},
    {"id": "c2", "kind": "price_missing", "detail": "价格真缺失 0%", "affects": ["exec.*"]}
  ],
  "drill": [{"id": "d1", "query": "attrib.query(segment='exec', part='MM')",
             "result": {"rows": 12, "sum_pp": 0.08, "q": "M"}}]
})json";
}

std::string fail_pack() {
    return R"json({
  "schema": "attribution.evidence_pack/v1",
  "basis": {"period": ["2026-01-01", "2026-10-27"], "right_open": true, "run_id": "demo",
            "nest_mode": "A", "weight_basis": "target",
            "exec_basis": {"method": "gap_accrual", "gap_alloc": "chain_cut_ratio",
                           "price_gap_share": 0.0}},
  "gates": {"G1": {"passed": true, "reason": ""},
            "G2b": {"passed": false, "reason": "factor segment unavailable"},
            "verdict": "UNUSABLE", "reason": "G2b: factor segment unavailable"},
  "headline": null,
  "breakdown": null,
  "anomalies": null,
  "caveats": [
    {"id": "c1", "kind": "factor_segment_unavailable", "detail": "缺少 factor_input，因子段未运行",
     "affects": ["breakdown.*"]},
    {"id": "c2", "kind": "unallocated_gap", "detail": "存在找不到原因记录的缺口", "affects": ["exec.*"]}
  ],
  "drill": [{"id": "d1", "query": "attrib.query(segment='exec', part='UNALLOCATED')",
             "result": {"rows": 3, "q": "M"}}]
})json";
}

const char* ZH_PASS = R"json(
【一句话】
你比基准多赚 8.06 个百分点 [h1]。主要靠持仓风格，选股也有贡献；交易拖了一点后腿。

【钱从哪来】
1. 最大一块是持仓风格：带来 6.10 个百分点，是估算 [h2]。
2. 同风格下选股多赚 2.30 个百分点，也是估算 [h3]。

【交易拖后腿了吗】
交易拖累 -0.34 个百分点（负数是少赚）[h4]。主要拖累是“钱不够”-0.14 [e1] 和“买不进”-0.11 [e4]。

【最值得先查】
“钱不够”最集中的一批有 12 笔，合计 0.08 个百分点 [d1]。

【现在不能给的建议】
资金分配是估算 [e3]，不够支撑改参数；交易损耗可能被低估 [c1]。

【证据附录】
| 数字 | 含义 | q | ref |
|---|---|---|---|
| 8.06 | 总超额 | M | h1 |
)json";

const char* EN_PASS = R"json(
You beat the benchmark by 8.06 points [h1]. Style carried most of it: 6.10 points, an estimate [h2]. Stock picking added 2.30 points, also an estimate [h3].

Trading cost -0.34 points [h4]; the biggest drag was insufficient cash, -0.14 points [e1], and unfillable orders, -0.11 points [e4].

The most concentrated batch had 12 orders, 0.08 points [d1].

No advice yet: the allocation number is an estimate [e3], and the shared account may understate the drag [c1].

Evidence appendix
| number | meaning | q | ref |
|---|---|---|---|
| 8.06 | total excess | M | h1 |
)json";

const char* ZH_FAIL_OK = R"json(
这次不能做收益复盘。

原因：因子数据没给全，没法把收益拆开（factor_input 缺失）；另有几笔交易对不上，找不到原因 [c1][c2]。

能做的：补上 factor_input 后重跑；或者先看“找不到原因”的那几笔 [d1]。
（技术原因：G2b、G3 未通过。）
)json";

bool narr_has_check(const std::string& result_json, int check) {
    const auto j = nlohmann::json::parse(result_json);
    for (const auto& reason : j["reasons"]) {
        if (reason["check"].get<int>() == check) {
            return true;
        }
    }
    return false;
}

// The design-sample texts and packs, verbatim; they are the normative PASS cases
const char* NARR7_TEXT = R"narr(【一句话】
你比基准多赚 8.06 个百分点 [h1]。主要靠持仓风格，选股本身也有贡献；交易拖了一点后腿。

【钱从哪来】
1. 最大一块是持仓风格：你偏“便宜、好公司”，这类股票这段时间整体跑赢，
   带来 6.10 个百分点，是估算 [h2]。
2. 同样风格下，你挑的具体股票比同类多赚 2.30 个百分点，也是估算；
   这部分才算选股本身 [h3]。

【交易拖后腿了吗】
交易拖累 -0.34 个百分点（负数是少赚）[h4]。主要拖累是“钱不够”-0.14 [e1]
和“买不进”-0.11 [e4]；整手取整、资金分配、价差和费用这几项较小，明细见附录。

【最值得先查】
“钱不够”里最集中的一批在 2026 年 3 月，有 12 笔，合计 0.08 个百分点 [d1]。
先看这 12 笔：多数是资金不足后上涨，还是撞上涨停/停牌。
没有这批明细之前，不要动资金或仓位参数。

【现在不能给的建议】
资金分配那一项是估算 [e3]，不够支撑“改分配比例”；
共享账户模式下，交易损耗可能被低估 [c1]。

【证据附录】
| 数字 | 含义 | q | ref |
|---|---|---|---|
| 8.06 | 总超额（个百分点） | M | h1 |
| 6.10 | 持仓风格贡献 | E | h2 |
| 2.30 | 同风格下选股贡献 | E | h3 |
| -0.34 | 交易损耗 | M | h4 |
| -0.14 | 钱不够 | M | e1 |
| -0.03 | 整手取整 | M | e2 |
| -0.02 | 资金分配 | E | e3 |
| -0.11 | 买不进 | M | e4 |
| -0.04 | 价差与费用 | M | e5 |
| 12 | 调仓次数 | M | r1 |
| 1.80 | 换手 | M | r2 |
| 0.34 | 调仓总消耗 | M | r3 |
| 0.30 / 0.04 | 数量缺口 / 价差费用 | M | r4 |
| 0.08 | 调仓带来的漂移收益 | E | r5 |
| -0.26 | 调仓净效果 | E | r6 |
| 12 笔 / 0.08 / 0.57 | 3 月“钱不够”批次、合计损耗、占该项比例 | M | d1 |
| — | 共享账户模式，目标取意图，执行损耗可能被低估 | — | c1 |
| — | 价格真缺失 0%，停牌 11 个持仓日按 Δp=0 处理 | — | c2 |
)narr";
const char* PACK7_JSON = R"json({
  "schema": "attribution.evidence_pack/v1",
  "basis": {
    "period": ["2026-01-01", "2026-10-27"],
    "right_open": true,
    "portfolio": "PF:main",
    "benchmark": "CSI300",
    "run_id": "9f2c-demo",
    "nest_mode": "C",
    "weight_basis": "intent",
    "allow_intent_weight": true,
    "exec_basis": {"method": "gap_accrual", "gap_alloc": "chain_cut_ratio",
                   "price_gap_share": 0.0, "suspended_days": 11}
  },
  "gates": {"G1": "pass", "G2a": "pass", "G2b": "pass",
            "G3": {"status": "pass", "residual_pp": 0.0000000000001},
            "verdict": "PASS", "reason": ""},
  "headline": {"pp": 8.06, "q": "M", "ref": "h1"},
  "breakdown": {
    "factor": {"pp": 6.10, "q": "E", "ref": "h2", "items": [
      {"name": "EP", "pp": 3.10, "q": "E", "ref": "f1"},
      {"name": "ROE", "pp": 1.80, "q": "E", "ref": "f2"},
      {"name": "MOM20", "pp": -0.40, "q": "E", "ref": "f3"},
      {"name": "OTHER", "pp": 1.60, "q": "E", "ref": "f4"}]},
    "specific": {"pp": 2.30, "q": "E", "ref": "h3"},
    "exec": {"pp": -0.34, "q": "M", "ref": "h4", "items": [
      {"part": "MM", "reason": "CASH_INSUFFICIENT", "pp": -0.14, "q": "M", "ref": "e1"},
      {"part": "MM", "reason": "LOT_SIZE", "pp": -0.03, "q": "M", "ref": "e2"},
      {"part": "AF", "reason": "AF_REJECT", "pp": -0.02, "q": "E", "ref": "e3"},
      {"part": "INVALID", "reason": "SUSPENDED_OR_LIMIT", "pp": -0.11, "q": "M", "ref": "e4"},
      {"part": "SP", "reason": "SLIPPAGE_AND_FEE", "pp": -0.04, "q": "M", "ref": "e5"}]}
  },
  "rebalance": {
    "triggers": {"total": 12, "periodic": 8, "threshold": 3, "cash_flow": 1,
                 "q": "M", "ref": "r1"},
    "turnover": {"value": 1.80, "q": "M", "ref": "r2"},
    "loss_pp": {"value": 0.34, "q": "M", "ref": "r3"},
    "loss_split": {"gap_pp": 0.30, "cost_pp": 0.04, "q": "M", "ref": "r4"},
    "l5_effect_pp": {"value": 0.08, "q": "E", "ref": "r5"},
    "net_pp": {"value": -0.26, "q": "E", "ref": "r6"}
  },
  "anomalies": [],
  "caveats": [
    {"id": "c1", "kind": "mode_c_intent_weight",
     "detail": "共享账户模式，目标数量取意图，执行损耗可能被低估",
     "affects": ["exec.*"]},
    {"id": "c2", "kind": "price_missing",
     "detail": "价格真缺失 0%；停牌 11 个持仓日按 Δp=0 处理，不构成假设",
     "affects": ["exec.*"]}
  ],
  "drill": [
    {"id": "d1",
     "query": "attrib.query(segment='exec', part='MM', reason='CASH_INSUFFICIENT', window='2026-03')",
     "result": {"rows": 12, "sum_pp": 0.08, "share_of_item": 0.57, "q": "M"}}
  ]
})json";
const char* NARR8_TEXT = R"narr(这次不能做收益复盘。

原因：因子数据没给全，没法把收益拆开（factor_input 缺失）；另有几笔交易记录
对不上，找不到原因 [c1][c2]。

能做的：补上 factor_input 后重跑；或者先看“找不到原因”的那几笔交易 [d1]。
（技术原因：G2b、G3 未通过；闸门与字段名见附录。）
)narr";
const char* PACK8_JSON = R"json({
  "schema": "attribution.evidence_pack/v1",
  "basis": {"period": ["2026-01-01", "2026-10-27"], "run_id": "basic-demo",
            "nest_mode": "A", "weight_basis": "target",
            "exec_basis": {"method": "gap_accrual", "gap_alloc": "chain_cut_ratio",
                           "price_gap_share": 0.0, "suspended_days": 0}},
  "gates": {"G1": "pass", "G2a": "pass", "G2b": "fail", "G3": "fail",
            "verdict": "UNUSABLE",
            "reason": "factor segment unavailable; G2b not passed"},
  "headline": null,
  "breakdown": null,
  "anomalies": null,
  "caveats": [
    {"id": "c1", "kind": "factor_segment_unavailable",
     "detail": "缺少 factor_input，因子段未运行", "affects": ["breakdown.*"]},
    {"id": "c2", "kind": "unallocated_gap",
     "detail": "存在找不到原因记录的缺口", "affects": ["exec.*"]}
  ],
  "drill": [
    {"id": "d1", "query": "attrib.query(segment='exec', part='UNALLOCATED')",
     "result": {"rows": 3, "q": "M"}}
  ]
})json";

}  // namespace

/**
 * @defgroup test_attribution_narrative test_attribution_narrative
 * @ingroup test_hikyuu_analysis
 * @{
 */

/** @par 检测点 */
TEST_CASE("test_attribution_narrative_pass") {
    ATTRIBUTION_PLUGIN_GUARD()
    /** @arg 中文叙事全文合规 → PASS */
    const auto zh = nlohmann::json::parse(validateNarrative(ZH_PASS, pass_pack()));
    CHECK_EQ(zh["verdict"].get<std::string>(), "PASS");
    CHECK_EQ(zh["lang"].get<std::string>(), "zh");
    CHECK_EQ(zh["reasons"].size(), 0);

    /** @arg 英文叙事全文合规 → PASS，语言自动识别为 en */
    const auto en = nlohmann::json::parse(validateNarrative(EN_PASS, pass_pack()));
    CHECK_EQ(en["verdict"].get<std::string>(), "PASS");
    CHECK_EQ(en["lang"].get<std::string>(), "en");

    /** @arg 闸门失败的叙事只解释原因、不引数字 → PASS */
    const auto fail_ok = nlohmann::json::parse(validateNarrative(ZH_FAIL_OK, fail_pack()));
    CHECK_EQ(fail_ok["verdict"].get<std::string>(), "PASS");
}

/** @par 检测点 */
TEST_CASE("test_attribution_narrative_design_samples") {
    ATTRIBUTION_PLUGIN_GUARD()
    /** @arg 设计合格输出原文逐字 → PASS */
    CHECK_EQ(nlohmann::json::parse(validateNarrative(NARR7_TEXT, PACK7_JSON))["verdict"]
               .get<std::string>(),
             "PASS");

    /** @arg 设计闸门失败合格回答原文逐字 → PASS */
    CHECK_EQ(nlohmann::json::parse(validateNarrative(NARR8_TEXT, PACK8_JSON))["verdict"]
               .get<std::string>(),
             "PASS");
}

/** @par 检测点 */
TEST_CASE("test_attribution_narrative_rejects") {
    ATTRIBUTION_PLUGIN_GUARD()
    /** @arg 数字不在 pack（含放大/改写）→ 拒收 */
    CHECK_UNARY(
      narr_has_check(validateNarrative("资金不够造成 2.4 个百分点损耗 [d1]。", pass_pack()), 1));

    /** @arg 数字没有 ref → 拒收 */
    CHECK_UNARY(narr_has_check(validateNarrative("你选股很厉害，贡献 +2.30。", pass_pack()), 2));

    /** @arg q=E 被说成精确（无估算措辞）→ 拒收 */
    CHECK_UNARY(narr_has_check(
      validateNarrative("持仓风格带来的收益精确为 6.10 个百分点 [h2]。", pass_pack()), 5));

    /** @arg 建议没有绑定 drill 批次 → 拒收 */
    CHECK_UNARY(narr_has_check(
      validateNarrative("你比基准多赚 8.06 个百分点 [h1]。建议把资金上限调高 [c1]。", pass_pack()),
      8));

    /** @arg 闸门失败却引用损益数字 → 拒收 */
    CHECK_UNARY(
      narr_has_check(validateNarrative("交易损耗 -0.34，但结论不可用 [c1][d1]。", fail_pack()), 6));

    /** @arg 因果断言没有“分摊”措辞 → 拒收 */
    CHECK_UNARY(
      narr_has_check(validateNarrative("这 -0.03 就是整手取整造成的 [e2]。", pass_pack()), 5));

    /** @arg 正文黑话未解释 → 拒收 */
    CHECK_UNARY(narr_has_check(
      validateNarrative("你比基准多赚 8.06 个百分点 [h1]。正文满篇 pp、因子、特质 [c1] [d1]。",
                        pass_pack()),
      10));
}

/** @par 检测点 */
TEST_CASE("test_attribution_narrative_edges") {
    ATTRIBUTION_PLUGIN_GUARD()
    /** @arg 至少转写一条 caveat，缺了整篇拒收 */
    const std::string no_caveat = R"json(
【一句话】
你比基准多赚 8.06 个百分点 [h1]。主要靠持仓风格，选股也有贡献。

【证据附录】
| 数字 | q | ref |
|---|---|---|
| 8.06 | M | h1 |
)json";
    CHECK_UNARY(narr_has_check(validateNarrative(no_caveat, pass_pack()), 7));

    /** @arg 正文超长 → 整篇拒收，且命中的是长度预算 */
    std::string long_body = "你比基准多赚 8.06 个百分点 [h1]。";
    for (int i = 0; i < 400; ++i) {
        long_body += "长";
    }
    const auto long_verdict = nlohmann::json::parse(validateNarrative(long_body, pass_pack()));
    bool budget_issue = false;
    for (const auto& reason : long_verdict["reasons"]) {
        budget_issue = budget_issue || reason["detail"].get<std::string>().find(
                                         "over the budget") != std::string::npos;
    }
    CHECK_UNARY(budget_issue);

    /** @arg 引用不存在的 ref → 拒收 */
    CHECK_UNARY(narr_has_check(
      validateNarrative("你比基准多赚 8.06 个百分点 [h9]，交易拖累 [c1] [d1]。", pass_pack()), 3));

    /** @arg 百分比改写 → 拒收 */
    CHECK_UNARY(narr_has_check(
      validateNarrative("你比基准多赚 8.06% 个百分点 [h1]，明细 [c1] [d1]。", pass_pack()), 4));

    /** @arg 引用 pack 之外的字段名 → 拒收 */
    CHECK_UNARY(narr_has_check(
      validateNarrative(
        "你比基准多赚 8.06 个百分点 [h1]，其中 suspended_days 是 11，明细 [c1] [d1]。",
        pass_pack()),
      9));

    /** @arg 全角数字捏造值 → 拒收（归一化后仍不在 pack） */
    CHECK_UNARY(narr_has_check(
      validateNarrative("你比基准多赚 ９.９９ 个百分点 [h1]，明细 [c1] [d1]。", pass_pack()), 1));

    /** @arg 附录标题必须整行匹配，正文行以“附录”开头不吞后续内容 */
    CHECK_UNARY(narr_has_check(
      validateNarrative("你 [c1]\n附录见下\n你比基准多赚 9.99 个百分点 [h1] [d1]。", pass_pack()),
      1));

    /** @arg 空 text → 拒收 */
    CHECK_EQ(
      nlohmann::json::parse(validateNarrative("", pass_pack()))["verdict"].get<std::string>(),
      "REJECT");

    /** @arg pack 无 caveats 时 check 7 豁免 */
    auto pack_no_caveats = nlohmann::json::parse(pass_pack());
    pack_no_caveats["caveats"] = nlohmann::json::array();
    CHECK_EQ(
      validateNarrative("你比基准多赚 8.06 个百分点 [h1]。", pack_no_caveats.dump()).find("PASS") !=
        std::string::npos,
      true);

    /** @arg lang 显式覆盖自动识别 */
    const auto forced = nlohmann::json::parse(validateNarrative(EN_PASS, pass_pack(), "zh"));
    CHECK_EQ(forced["lang"].get<std::string>(), "zh");
    CHECK_EQ(forced["verdict"].get<std::string>(), "REJECT");

    /** @arg 全角冒号与加粗的附录标题仍整行识别，附录不参与正文检查 */
    CHECK_EQ(nlohmann::json::parse(validateNarrative(
               "你比基准多赚 8.06 个百分点 [h1]，明细 [c1] [d1]。\n【证据附录】：\n"
               "| 9.99 | x | M | h1 |\n",
               pass_pack()))["verdict"]
               .get<std::string>(),
             "PASS");
    CHECK_EQ(nlohmann::json::parse(
               validateNarrative("你比基准多赚 8.06 个百分点 [h1]，明细 [c1] [d1]。\n**证据附录**\n"
                                 "| 9.99 | x | M | h1 |\n",
                                 pass_pack()))["verdict"]
               .get<std::string>(),
             "PASS");

    /** @arg 括号不配对 → 拒收（否则后续句子被一并吞入，ref 约束失效） */
    CHECK_UNARY(narr_has_check(
      validateNarrative(
        "你比基准多赚 8.06 个百分点 [h1]（注 [c1]。\n选股白送 2.30 个百分点 [h3]，很厉害。",
        pass_pack()),
      2));

    /** @arg 行首小数不被当序号掩掉：伪造值拒收、真实值正常 */
    CHECK_UNARY(narr_has_check(
      validateNarrative("你比基准多赚 8.06 个百分点 [h1]。\n3.12 个百分点，明细 [c1] [d1]。",
                        pass_pack()),
      1));
    CHECK_EQ(nlohmann::json::parse(validateNarrative("你 8.06 个百分点 [h1]，明细 [c1] [d1]。",
                                                     pass_pack(), "zh"))["verdict"]
               .get<std::string>(),
             "PASS");

    /** @arg 全角/Unicode 负号归一化后负值正常引用 */
    CHECK_EQ(nlohmann::json::parse(validateNarrative("你交易拖累 －0.34 [h4]，明细 [c1] [d1]。",
                                                     pass_pack(), "zh"))["verdict"]
               .get<std::string>(),
             "PASS");
    CHECK_EQ(nlohmann::json::parse(validateNarrative("你交易拖累 −0.34 [h4]，明细 [c1] [d1]。",
                                                     pass_pack(), "zh"))["verdict"]
               .get<std::string>(),
             "PASS");

    /** @arg en/em dash 负号也被归一化，负值伪装不成正值 */
    CHECK_UNARY(narr_has_check(
      validateNarrative("你交易拖累 –12 个百分点 [h4]，明细 [c1] [d1]。", pass_pack(), "zh"), 1));
    CHECK_UNARY(narr_has_check(
      validateNarrative("你交易拖累 —12 个百分点 [h4]，明细 [c1] [d1]。", pass_pack(), "zh"), 1));

    /** @arg 正文日期须落在 pack period 内 */
    CHECK_UNARY(narr_has_check(
      validateNarrative("你在 2025 年 12 月大赚 8.06 个百分点 [h1]，明细 [c1] [d1]。", pass_pack()),
      1));
    CHECK_EQ(nlohmann::json::parse(validateNarrative(
               "你查“钱不够”最集中的一批在 2026 年 3 月，合计 0.08 个百分点 [d1]，明细 [c1]。",
               pass_pack()))["verdict"]
               .get<std::string>(),
             "PASS");

    /** @arg 「本报告 / 综上所述」自指与总结措辞拒收 */
    CHECK_UNARY(narr_has_check(
      validateNarrative("本报告显示你多赚 8.06 个百分点 [h1]。综上所述，明细 [c1] [d1]。",
                        pass_pack()),
      10));

    /** @arg 敬语「您」也算面向读者 */
    CHECK_EQ(nlohmann::json::parse(validateNarrative(
               "您比基准多赚 8.06 个百分点 [h1]，明细 [c1] [d1]。", pass_pack(), "zh"))["verdict"]
               .get<std::string>(),
             "PASS");

    /** @arg 章节标题行内数字不计（章节编号豁免） */
    CHECK_EQ(nlohmann::json::parse(validateNarrative(
               "你比基准多赚 8.06 个百分点 [h1]，明细 [c1] [d1]。\n【下期重点 9.99】\n",
               pass_pack()))["verdict"]
               .get<std::string>(),
             "PASS");

    /** @arg 建议挂在「不能给建议」标题下仍须绑定 drill */
    CHECK_UNARY(narr_has_check(
      validateNarrative(
        "你比基准多赚 8.06 个百分点 [h1]。\n【现在不能给的建议】\n必须马上把仓位降下来 [c1]。",
        pass_pack()),
      8));

    /** @arg 非法 lang 显式报错，不静默回退 auto */
    CHECK_THROWS_AS(validateNarrative("你比基准多赚 8.06 个百分点 [h1]。", pass_pack(), "fr"),
                    std::runtime_error);

    /** @arg 塞进【】标题行的长正文不被预算豁免 */
    std::string long_head = "【";
    for (int i = 0; i < 400; ++i) {
        long_head += "长";
    }
    long_head += "】\n你比基准多赚 8.06 个百分点 [h1]，明细 [c1] [d1]。";
    CHECK_UNARY(narr_has_check(validateNarrative(long_head, pass_pack()), 10));

    /** @arg pack 不是 json 或缺 gates → 抛错 */
    CHECK_THROWS_AS(validateNarrative("x", "not json"), std::runtime_error);
    CHECK_THROWS_AS(validateNarrative("x", "{}"), std::runtime_error);
}

/** @} */
