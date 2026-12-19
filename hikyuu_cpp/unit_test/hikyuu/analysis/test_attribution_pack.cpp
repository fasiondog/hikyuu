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

#include <chrono>
#include <filesystem>
#include <fstream>
#include <set>
#include <string>
#include <fmt/format.h>
#include <nlohmann/json.hpp>

using namespace hku;

namespace {

std::string pack_unique_dir(const std::string& tag) {
    return (std::filesystem::temp_directory_path() /
            fmt::format("hiku_pack_{}_{}", tag,
                        std::chrono::steady_clock::now().time_since_epoch().count()))
      .string();
}

std::string read_text(const std::string& path) {
    std::ifstream in(path);
    REQUIRE(in.good());
    return std::string(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
}

void write_text(const std::filesystem::path& path, const std::string& text) {
    std::filesystem::create_directories(path.parent_path());
    std::ofstream out(path);
    out << text;
}

}  // namespace

/**
 * @defgroup test_attribution_pack test_attribution_pack
 * @ingroup test_hikyuu_analysis_suite
 * @{
 */

/** @par 检测点 */
TEST_CASE("test_attribution_pack_fail_carries_no_numbers") {
    ATTRIBUTION_PLUGIN_GUARD()
    AttributionOptions options;
    options.run_dir = "test_data/attribution/basic";
    options.market_data_dir = "test_data/attribution/basic/market";

    /** @arg 闸门未通过时结论区整体为 null，且仍给出一条可下钻的句柄 */
    const auto pack =
      nlohmann::json::parse(buildEvidencePack(computeAttribution(options), options.run_dir));
    CHECK_EQ(pack["schema"].get<std::string>(), "attribution.evidence_pack/v1");
    CHECK_EQ(pack["gates"]["verdict"].get<std::string>(), "UNUSABLE");
    CHECK_UNARY(pack["gates"]["G1"]["passed"].get<bool>());
    CHECK_UNARY(pack["gates"]["G1"].contains("reason"));
    CHECK_UNARY(pack["headline"].is_null());
    CHECK_UNARY(pack["breakdown"].is_null());
    CHECK_UNARY(pack["anomalies"].is_null());
    CHECK_UNARY(!pack.contains("truncated"));
    CHECK_UNARY(!pack["drill"].empty());
    CHECK_UNARY(pack["drill"][0]["result"].contains("rows"));
    CHECK_UNARY(!pack["drill"][0]["result"].contains("sum_pp"));

    /** @arg 两个入口逐字节一致：结果入口与 canonical 回放入口 */
    const std::string dir = pack_unique_dir("fail");
    writeCanonicalResult(computeAttribution(options), dir);
    const std::string from_result = buildEvidencePack(computeAttribution(options), options.run_dir);
    const std::string from_canonical = buildEvidencePackFromCanonical(options.run_dir, dir);
    CHECK_EQ(from_result, from_canonical);

    /** @arg 与冻结的 golden 一致 */
    CHECK_EQ(from_result, read_text("test_data/attribution/basic/golden/evidence_pack.json"));
    std::filesystem::remove_all(dir);
}

/** @par 检测点 */
TEST_CASE("test_attribution_pack_pass_carries_refs") {
    ATTRIBUTION_PLUGIN_GUARD()
    AttributionOptions options;
    options.run_dir = "test_data/attribution/factor";
    options.market_data_dir = "test_data/attribution/factor/market";
    options.factor_input_dir = "test_data/attribution/factor/factor_input";

    const std::string dir = pack_unique_dir("pass");
    const auto result = computeAttribution(options);
    writeCanonicalResult(result, dir);
    const std::string from_result = buildEvidencePack(result, options.run_dir);
    const std::string from_canonical = buildEvidencePackFromCanonical(options.run_dir, dir);
    const auto pack = nlohmann::json::parse(from_result);

    /** @arg 通过闸门的包给出 headline 与分解，每个数字带 q/ref */
    CHECK_EQ(pack["gates"]["verdict"].get<std::string>(), "PASS");
    CHECK_EQ(pack["headline"]["ref"].get<std::string>(), "h1");
    CHECK_EQ(pack["headline"]["q"].get<std::string>(), "M");
    CHECK_EQ(pack["breakdown"]["factor"]["ref"].get<std::string>(), "h2");
    CHECK_EQ(pack["breakdown"]["specific"]["ref"].get<std::string>(), "h3");
    CHECK_EQ(pack["breakdown"]["exec"]["ref"].get<std::string>(), "h4");
    CHECK_UNARY(!pack["breakdown"]["factor_items"].empty());
    CHECK_UNARY(pack["breakdown"]["factor_items"][0].contains("q"));
    CHECK_UNARY(pack["breakdown"]["factor_items"][0].contains("ref"));

    /** @arg 分解与 engine 结果同源，不重算总额 */
    CHECK(std::abs(pack["breakdown"]["factor"]["pp"].get<double>() - *result.factor_contribution) <
          1e-12);
    CHECK(std::abs(pack["headline"]["pp"].get<double>() - *result.actual_excess) < 1e-12);

    /** @arg 两个入口与 golden 逐字节一致 */
    CHECK_EQ(from_result, from_canonical);
    CHECK_EQ(from_result, read_text("test_data/attribution/factor/golden/evidence_pack.json"));
    std::filesystem::remove_all(dir);
}

/** @par 检测点 */
TEST_CASE("test_attribution_pack_pass_chain_golden") {
    ATTRIBUTION_PLUGIN_GUARD()
    // The third golden: a PASS pack whose part_stability and loss_tiers are non-null
    AttributionOptions options;
    options.run_dir = "test_data/attribution/chain";
    options.market_data_dir = "test_data/attribution/chain/market";
    options.factor_input_dir = "test_data/attribution/chain/factor_input";

    const std::string dir = pack_unique_dir("chain");
    const auto result = computeAttribution(options);
    writeCanonicalResult(result, dir);

    /** @arg 四门全过且结果闭合 */
    CHECK_UNARY(result.closed);
    for (const auto& [id, gate] : result.gates) {
        CHECK_MESSAGE(gate.passed, id << " failed: " << gate.reason);
    }

    /** @arg canonical 输出与冻结 golden 逐字节一致 */
    CHECK_EQ(read_text(dir + "/summary.json"),
             read_text("test_data/attribution/chain/golden/summary.json"));

    /** @arg evidence pack 判 PASS 且 part_stability/loss_tiers 非空 */
    const auto pack = nlohmann::json::parse(buildEvidencePack(result, options.run_dir));
    CHECK_EQ(pack["gates"]["verdict"].get<std::string>(), "PASS");
    CHECK_UNARY(!pack["part_stability"].is_null());
    CHECK_UNARY(!pack["loss_tiers"].is_null());
    CHECK_EQ(pack["part_stability"]["excluded_chains"].get<int>(), 1);
    CHECK_EQ(pack["part_stability"]["untried_chains"].get<int>(), 0);
    std::filesystem::remove_all(dir);
}

/** @par 检测点 */
TEST_CASE("test_attribution_pack_truncates_explicitly") {
    ATTRIBUTION_PLUGIN_GUARD()
    const std::filesystem::path dir(pack_unique_dir("truncate"));
    std::string exec_csv = "stock_id,market_code,sys_sn,node_id,part,event,reason,side,loss,q\n";
    for (int i = 0; i < 60; ++i) {
        exec_csv += fmt::format("1,\"SH600000\",1,1,{},0,{},0,{:.12f},M\n", i % 10, i / 10,
                                -0.0001 * (i + 1));
    }
    write_text(dir / "summary.json",
               "{\n  \"execution_loss\": -0.183,\n  \"price_gap_share\": 0.0,\n"
               "  \"rows_consistent\": true,\n  \"weight_basis\": \"target\",\n"
               "  \"closed\": true,\n  \"run_id\": \"truncate\",\n"
               "  \"actual_excess\": -0.2,\n  \"factor_contribution\": -0.01,\n"
               "  \"specific_return\": -0.007,\n"
               "  \"period\": [20240101, 20241231]\n}\n");
    write_text(dir / "gates.json",
               "{\n  \"G1\": {\"passed\": true, \"reason\": \"\"},\n"
               "  \"G2a\": {\"passed\": true, \"reason\": \"\"},\n"
               "  \"G2b\": {\"passed\": true, \"reason\": \"\"},\n"
               "  \"G3\": {\"passed\": true, \"reason\": \"\"}\n}\n");
    write_text(dir / "caveats.json", "[\n]\n");
    write_text(dir / "exec_rows.csv", exec_csv);
    write_text(dir / "factor_rows.csv",
               "node_id,factor_id,factor_name,exposure,contribution,static_contribution,"
               "timing_contribution,q\n");

    /** @arg 通过包的子项数超过上限时按绝对贡献截断，并显式记录 shown/total */
    const auto pack =
      nlohmann::json::parse(buildEvidencePackFromCanonical(dir.string(), dir.string()));
    CHECK_EQ(pack["gates"]["verdict"].get<std::string>(), "PASS");
    CHECK_UNARY(pack.contains("truncated"));
    CHECK_EQ(pack["truncated"]["total"].get<int>(), 60);
    CHECK_EQ(pack["truncated"]["shown"].get<int>(), 20);
    CHECK_EQ(pack["truncated"]["by"].get<std::string>(), "abs_contribution");
    CHECK_EQ(pack["breakdown"]["exec_items"].size(), 20);

    /** @arg 无 header 时 basis 标注不可用，不冒充已采集 */
    CHECK_UNARY(!pack["basis"]["decision_ledger_available"].get<bool>());
    CHECK_EQ(pack["basis"]["period"][0].get<std::string>(), "2024-01-01");

    /** @arg 失败包不写 truncated：子项一项未展示，不能声明“展示了 20 项” */
    write_text(dir / "summary.json",
               "{\n  \"execution_loss\": -0.183,\n  \"price_gap_share\": 0.0,\n"
               "  \"rows_consistent\": true,\n  \"weight_basis\": \"target\",\n"
               "  \"closed\": false,\n  \"run_id\": \"truncate\",\n"
               "  \"period\": [20240101, 20241231]\n}\n");
    const auto failed_pack =
      nlohmann::json::parse(buildEvidencePackFromCanonical(dir.string(), dir.string()));
    CHECK_EQ(failed_pack["gates"]["verdict"].get<std::string>(), "UNUSABLE");
    CHECK_UNARY(!failed_pack.contains("truncated"));
    std::filesystem::remove_all(dir);
}

/** @par 检测点 */
TEST_CASE("test_attribution_pack_quotes_loss_tiers") {
    ATTRIBUTION_PLUGIN_GUARD()
    const std::filesystem::path dir(pack_unique_dir("tiers"));
    write_text(dir / "summary.json",
               "{\n  \"execution_loss\": -0.005,\n  \"price_gap_share\": 0.0,\n"
               "  \"rows_consistent\": true,\n  \"weight_basis\": \"\",\n"
               "  \"closed\": true,\n  \"run_id\": \"tiers\",\n"
               "  \"actual_excess\": -0.005,\n  \"factor_contribution\": 0.0,\n"
               "  \"specific_return\": 0.0,\n"
               "  \"period\": [20240101, 20241231],\n"
               "  \"loss_tiers\": {\n"
               "    \"rule_given\": -0.001,\n    \"rule_given_share\": 0.25,\n"
               "    \"node_adjustable\": -0.002,\n    \"node_adjustable_share\": 0.5,\n"
               "    \"part_adjustable\": -0.001,\n    \"part_adjustable_share\": 0.25,\n"
               "    \"gate_reject\": 0.0,\n    \"gate_reject_share\": 0.0,\n"
               "    \"unallocated\": 0.0,\n    \"unallocated_share\": 0.0,\n"
               "    \"account_cost\": 0.0,\n    \"account_cost_share\": 0.0\n  }\n}\n");
    write_text(dir / "gates.json",
               "{\n  \"G1\": {\"passed\": true, \"reason\": \"\"},\n"
               "  \"G2a\": {\"passed\": true, \"reason\": \"\"},\n"
               "  \"G2b\": {\"passed\": true, \"reason\": \"\"},\n"
               "  \"G3\": {\"passed\": true, \"reason\": \"\"}\n}\n");
    write_text(dir / "caveats.json", "[\n]\n");
    write_text(dir / "exec_rows.csv",
               "stock_id,market_code,sys_sn,node_id,part,event,reason,side,loss,q\n"
               "1,\"SH600000\",1,1,11,6,0,0,-0.001000000000,M\n");
    write_text(dir / "factor_rows.csv",
               "node_id,factor_id,factor_name,exposure,contribution,static_contribution,"
               "timing_contribution,q\n");

    const auto pack =
      nlohmann::json::parse(buildEvidencePackFromCanonical(dir.string(), dir.string()));
    const auto& tiers = pack["loss_tiers"];

    /** @arg 六档金额以 pp 下发，份额单独带 ref，一个 ref 只对应一个数 */
    CHECK(std::abs(tiers["rule_given_pp"]["pp"].get<double>() + 0.1) < 1e-9);
    CHECK(std::abs(tiers["node_adjustable_pp"]["pp"].get<double>() + 0.2) < 1e-9);
    CHECK(std::abs(tiers["part_adjustable_pp"]["pp"].get<double>() + 0.1) < 1e-9);
    CHECK_EQ(tiers["rule_given_pp"]["ref"].get<std::string>(), "t1");
    CHECK_EQ(tiers["rule_given_share"]["ref"].get<std::string>(), "t7");
    CHECK(std::abs(tiers["rule_given_share"]["share"].get<double>() - 0.25) < 1e-12);
    std::set<std::string> refs;
    for (const auto* key :
         {"rule_given_pp", "rule_given_share", "node_adjustable_pp", "part_adjustable_pp",
          "gate_reject_pp", "unallocated_pp", "account_cost_pp"}) {
        refs.insert(tiers[key]["ref"].get<std::string>());
    }
    CHECK_EQ(refs.size(), 7u);
    std::filesystem::remove_all(dir);
}

/** @par 检测点 */
TEST_CASE("test_attribution_pack_without_period") {
    ATTRIBUTION_PLUGIN_GUARD()
    const std::filesystem::path dir(pack_unique_dir("noperiod"));
    write_text(dir / "summary.json",
               "{\n  \"execution_loss\": -0.001,\n  \"price_gap_share\": 0.0,\n"
               "  \"rows_consistent\": true,\n  \"weight_basis\": \"\",\n"
               "  \"closed\": false,\n  \"run_id\": \"legacy\"\n}\n");
    write_text(dir / "gates.json",
               "{\n  \"G1\": {\"passed\": true, \"reason\": \"\"},\n"
               "  \"G2b\": {\"passed\": false, \"reason\": \"factor segment unavailable\"}\n}\n");
    write_text(dir / "caveats.json", "[\n]\n");
    write_text(dir / "exec_rows.csv",
               "stock_id,market_code,sys_sn,node_id,part,event,reason,side,loss,q\n"
               "1,\"SH600000\",1,1,5,2,0,0,-0.001000000000,M\n");
    write_text(dir / "factor_rows.csv",
               "node_id,factor_id,factor_name,exposure,contribution,static_contribution,"
               "timing_contribution,q\n");

    /** @arg 旧 canonical 无 period 时 basis.period 为 null 并补 caveat，不输出空日期 */
    const auto pack =
      nlohmann::json::parse(buildEvidencePackFromCanonical(dir.string(), dir.string()));
    CHECK_UNARY(pack["basis"]["period"].is_null());
    CHECK_UNARY(pack["basis"]["weight_basis"].is_null());
    bool has_period_caveat = false;
    for (const auto& caveat : pack["caveats"]) {
        has_period_caveat =
          has_period_caveat || caveat["kind"].get<std::string>() == "period_unavailable";
    }
    CHECK_UNARY(has_period_caveat);
    std::filesystem::remove_all(dir);
}

/** @par 检测点 */
TEST_CASE("test_attribution_pack_uses_row_q") {
    ATTRIBUTION_PLUGIN_GUARD()
    const std::filesystem::path dir(pack_unique_dir("rowq"));
    write_text(dir / "summary.json",
               "{\n  \"execution_loss\": -0.001,\n  \"price_gap_share\": 0.0,\n"
               "  \"rows_consistent\": true,\n  \"weight_basis\": \"\",\n"
               "  \"closed\": true,\n  \"run_id\": \"rowq\",\n"
               "  \"actual_excess\": -0.005,\n  \"factor_contribution\": -0.004,\n"
               "  \"specific_return\": 0.0,\n"
               "  \"period\": [20240101, 20241231]\n}\n");
    write_text(dir / "gates.json",
               "{\n  \"G1\": {\"passed\": true, \"reason\": \"\"},\n"
               "  \"G2a\": {\"passed\": true, \"reason\": \"\"},\n"
               "  \"G2b\": {\"passed\": true, \"reason\": \"\"},\n"
               "  \"G3\": {\"passed\": true, \"reason\": \"\"}\n}\n");
    write_text(dir / "caveats.json", "[\n]\n");
    write_text(dir / "exec_rows.csv",
               "stock_id,market_code,sys_sn,node_id,part,event,reason,side,loss,q\n"
               "1,\"SH600000\",1,1,5,2,0,0,-0.001000000000,M\n");
    write_text(dir / "factor_rows.csv",
               "node_id,factor_id,factor_name,exposure,contribution,static_contribution,"
               "timing_contribution,q\n"
               "1,2,\"MARKET\",1.0,-0.004000000000,-0.004000000000,0.0,E\n");

    /** @arg summary 丢失 weight_basis 时，以行上一致的 q 列为准，不默认标 M */
    const auto pack =
      nlohmann::json::parse(buildEvidencePackFromCanonical(dir.string(), dir.string()));
    CHECK_UNARY(pack["basis"]["weight_basis"].is_null());
    CHECK_EQ(pack["headline"]["q"].get<std::string>(), "E");
    CHECK_EQ(pack["breakdown"]["factor_items"][0]["q"].get<std::string>(), "E");
    std::filesystem::remove_all(dir);
}

/** @} */
