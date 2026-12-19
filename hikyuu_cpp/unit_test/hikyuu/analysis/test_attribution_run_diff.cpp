/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-05
 *      Author: fasiondog
 */

#include "../test_config.h"

#include <hikyuu/analysis/attribution/Attribution.h>
#include "attribution_test_plugin.h"

#include <algorithm>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <map>
#include <string>

#include <fmt/format.h>
#include <hikyuu/StockManager.h>
#include <hikyuu/indicator/crt/KDATA.h>
#include <hikyuu/trade_manage/crtTM.h>
#include <hikyuu/trade_manage/tradecost/crt/TC_Zero.h>
#include <hikyuu/trade_sys/moneymanager/crt/MM_FixedCount.h>
#include <hikyuu/trade_sys/portfolio/crt/PF_WithoutAF.h>
#include <hikyuu/trade_sys/selector/crt/SE_Fixed.h>
#include <hikyuu/trade_sys/signal/crt/SG_Bool.h>
#include <hikyuu/trade_sys/system/crt/SYS_Simple.h>
#include <nlohmann/json.hpp>

using namespace hku;

namespace {

std::filesystem::path diff_dir(const std::string& tag) {
    const auto dir = std::filesystem::temp_directory_path() /
                     fmt::format("hikyuu_rundiff_{}_{}", tag,
                                 std::chrono::steady_clock::now().time_since_epoch().count());
    std::filesystem::remove_all(dir);
    std::filesystem::create_directories(dir);
    return dir;
}

void diff_write_text(const std::filesystem::path& path, const std::string& text) {
    std::ofstream out(path);
    out << text;
}

nlohmann::json diff_make_graph(const std::string& max_loss, const std::string& st_name) {
    nlohmann::json node = nlohmann::json::object();
    node["node_id"] = 1;
    node["parent"] = 0;
    node["sys_sn"] = 1;
    node["label"] = "SYS:main";
    node["kind"] = "sys";
    node["mode"] = "A";
    node["init_cash"] = 8500.0;
    node["sys"] = {{"name", "SYS_Simple"}, {"params", {{"max_delay_count", "3"}}}};
    nlohmann::json parts = nlohmann::json::object();
    parts["tm"] = {{"name", "TC_Zero"},
                   {"params", nlohmann::json::object()},
                   {"margin", {{"name", "MG_None"}, {"params", nlohmann::json::object()}}}};
    parts["mm"] = {{"name", "MM_FixedPercent"}, {"params", {{"max_loss", max_loss}}}};
    parts["st"] = st_name.empty() ? nlohmann::json(nullptr)
                                  : nlohmann::json{{"name", st_name}, {"params", {{"n", "3"}}}};
    parts["sg"] = nullptr;
    parts["tp"] = nullptr;
    parts["pg"] = nullptr;
    parts["cn"] = nullptr;
    parts["ev"] = nullptr;
    parts["sp"] = nullptr;
    node["parts"] = std::move(parts);
    return {{"nest_mode", "A"}, {"nodes", nlohmann::json::array({node})}};
}

void diff_write_params(const std::filesystem::path& dir, const std::string& hash,
                       const std::string& max_loss, const std::string& st_name, bool with_graph) {
    nlohmann::json params = {
      {"hash", hash},
      {"data_version", "v1"},
      {"params", "sys:max_delay_count=3|mm:max_loss=" + max_loss + "|nest_mode:A"}};
    if (with_graph) {
        params["graph"] = diff_make_graph(max_loss, st_name);
    }
    diff_write_text(dir / "params.json", params.dump() + "\n");
}

void diff_write_trades(const std::filesystem::path& dir, const std::string& rows) {
    diff_write_text(dir / "trade_list.csv",
                    "date,sys_sn,node_id,stock_id,side,qty,price,cost\n" + rows);
}

// An older run only carries the snapshot text, without the structured graph
void diff_write_legacy_params(const std::filesystem::path& dir, const std::string& hash,
                              const std::string& text) {
    nlohmann::json params = {{"hash", hash}, {"data_version", "v1"}, {"params", text}};
    diff_write_text(dir / "params.json", params.dump() + "\n");
}

void diff_run_e2e(const std::filesystem::path& dir, double count) {
    const auto stock = getStock("sh600000");
    REQUIRE(!stock.isNull());
    auto tm = crtTM(Datetime(199911100000LL), 100000.0);
    auto sys = SYS_Simple(tm, MM_FixedCount(count), EnvironmentPtr(), ConditionPtr(),
                          SG_Bool(CLOSE() > OPEN(), CLOSE() < 0), StoplossPtr());
    sys->setParam<bool>("buy_delay", false);
    sys->setParam<bool>("decision_ledger_enabled", true);
    sys->setParam<string>("decision_ledger_dir", dir.string());
    sys->setParam<string>("decision_ledger_run_id", "diff-e2e");
    sys->setParam<int>("decision_ledger_sys_sn", 1);
    sys->setParam<int>("decision_ledger_node_id", 0);
    sys->setParam<int>("decision_ledger_writer_id", 0);
    sys->run(stock, KQueryByDate(Datetime(199911100000LL), Datetime(200002250000LL)));
}

// A mode C tree: the two leaves trade the shared account, so neither owns capital of its own
void diff_run_tree(const std::filesystem::path& dir, double leaf_count) {
    const auto stock = getStock("sh600000");
    REQUIRE(!stock.isNull());
    auto tm = crtTM(Datetime(199911100000LL), 300000.0);
    auto pf = PF_WithoutAF(tm, SE_Fixed(), 1, "query");
    pf->setParam<bool>("decision_ledger_enabled", true);
    pf->setParam<string>("decision_ledger_dir", dir.string());
    pf->setParam<string>("decision_ledger_run_id", "diff-tree");
    for (int i = 0; i < 2; ++i) {
        auto sub = SYS_Simple(crtTM(Datetime(199911100000LL), 100000.0),
                              MM_FixedCount(i == 0 ? leaf_count : 100.0), EnvironmentPtr(),
                              ConditionPtr(), SG_Bool(CLOSE() > OPEN(), CLOSE() < 0));
        sub->setStock(stock);
        sub->setParam<bool>("buy_delay", false);
        pf->add(sub);
    }
    pf->run(stock.getKData(KQueryByDate(Datetime(199911100000LL), Datetime(200002250000LL))));
}

nlohmann::json diff_read_json(const std::filesystem::path& path) {
    std::ifstream in(path);
    return nlohmann::json::parse(
      std::string(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>()));
}

}  // namespace

/**
 * @defgroup test_attribution_run_diff test_attribution_run_diff
 * @ingroup test_hikyuu_analysis_suite
 * @{
 */

/** @par 检测点 */
TEST_CASE("test_run_diff_identical_runs") {
    ATTRIBUTION_PLUGIN_GUARD()
    const auto a = diff_dir("same_a");
    const auto b = diff_dir("same_b");
    for (const auto& dir : {a, b}) {
        diff_write_params(dir, "aaaa", "0.02", "ST_FixedPercent", true);
        diff_write_trades(dir, "20240102,1,1,1,0,1000.000000,10.000000,0.000000\n");
    }

    const auto diff = diffRuns(a.string(), b.string());
    /** @arg 同一快照与同一成交流水没有任何差异 */
    CHECK_UNARY(diff.params_available);
    CHECK_UNARY(diff.graph_available);
    CHECK_UNARY(diff.params_hash_equal);
    CHECK_UNARY(diff.param_changes.empty());
    CHECK_UNARY(diff.trade_list_available);
    CHECK_UNARY(diff.trade_changes.empty());
    CHECK_UNARY(!diff.pointer_available);
    CHECK_UNARY(!diff.pointer_ambiguous);
}

/** @par 检测点 */
TEST_CASE("test_run_diff_reports_the_changed_parameter") {
    ATTRIBUTION_PLUGIN_GUARD()
    const auto a = diff_dir("mm_a");
    const auto b = diff_dir("mm_b");
    diff_write_params(a, "aaaa", "0.02", "ST_FixedPercent", true);
    diff_write_params(b, "bbbb", "0.01", "ST_FixedPercent", true);
    diff_write_trades(a, "20240102,1,1,1,0,1000.000000,10.000000,0.000000\n");
    diff_write_trades(b, "20240102,1,1,1,0,800.000000,10.000000,0.000000\n");

    const auto diff = diffRuns(a.string(), b.string());
    /** @arg 只有 mm 的一个参数变化被定位到部件、节点与参数名 */
    REQUIRE_EQ(diff.param_changes.size(), 1u);
    const auto& change = diff.param_changes.front();
    CHECK_EQ(change.node_id, 1u);
    CHECK_EQ(change.sys_sn, 1u);
    CHECK_EQ(change.node_label, std::string("SYS:main"));
    CHECK_EQ(change.part, std::string("mm"));
    CHECK_EQ(change.key, std::string("max_loss"));
    CHECK_EQ(change.old_value, std::string("0.02"));
    CHECK_EQ(change.new_value, std::string("0.01"));
    CHECK_UNARY(!diff.params_hash_equal);

    /** @arg 唯一节点/部件变化时给出成交指针，指向该 sys 的差异成交 */
    CHECK_UNARY(diff.pointer_available);
    CHECK_UNARY(!diff.pointer_ambiguous);
    CHECK_EQ(diff.pointer_node, 1u);
    CHECK_EQ(diff.pointer_part, std::string("mm"));
    REQUIRE_EQ(diff.pointer_trades.size(), 1u);
    CHECK_EQ(diff.pointer_trades.front().kind, std::string("changed"));
    CHECK_EQ(diff.pointer_trades.front().date, 20240102u);
    CHECK(std::abs(diff.pointer_trades.front().old_qty - 1000.0) < 1e-9);
    CHECK(std::abs(diff.pointer_trades.front().new_qty - 800.0) < 1e-9);
}

/** @par 检测点 */
TEST_CASE("test_run_diff_ambiguous_pointer") {
    ATTRIBUTION_PLUGIN_GUARD()
    const auto a = diff_dir("amb_a");
    const auto b = diff_dir("amb_b");
    diff_write_params(a, "aaaa", "0.02", "ST_FixedPercent", true);
    diff_write_params(b, "bbbb", "0.01", "ST_ATR", true);

    const auto diff = diffRuns(a.string(), b.string());
    /** @arg 两个部件同时变化时不给指针，只标 ambiguous */
    REQUIRE_EQ(diff.param_changes.size(), 2u);
    CHECK_UNARY(!diff.pointer_available);
    CHECK_UNARY(diff.pointer_ambiguous);
    CHECK_UNARY(diff.pointer_trades.empty());
}

/** @par 检测点 */
TEST_CASE("test_run_diff_component_removed_and_added") {
    ATTRIBUTION_PLUGIN_GUARD()
    const auto a = diff_dir("comp_a");
    const auto b = diff_dir("comp_b");
    diff_write_params(a, "aaaa", "0.02", "ST_FixedPercent", true);
    diff_write_params(b, "aaaa", "0.02", "", true);

    const auto diff = diffRuns(a.string(), b.string());
    /** @arg 去掉一个部件时报告其 name 与参数一起变为 absent */
    REQUIRE_EQ(diff.param_changes.size(), 2u);
    std::map<std::string, ParamChange> by_key;
    for (const auto& change : diff.param_changes) {
        CHECK_EQ(change.part, std::string("st"));
        CHECK_EQ(change.new_value, std::string("<absent>"));
        by_key[change.key] = change;
    }
    REQUIRE_EQ(by_key.count("name"), 1u);
    CHECK_EQ(by_key["name"].old_value, std::string("ST_FixedPercent"));
    REQUIRE_EQ(by_key.count("n"), 1u);
    CHECK_EQ(by_key["n"].old_value, std::string("3"));
}

/** @par 检测点 */
TEST_CASE("test_run_diff_without_graph") {
    ATTRIBUTION_PLUGIN_GUARD()
    const auto a = diff_dir("old_a");
    const auto b = diff_dir("old_b");
    diff_write_params(a, "aaaa", "0.02", "ST_FixedPercent", false);
    diff_write_params(b, "bbbb", "0.01", "ST_FixedPercent", false);

    const auto diff = diffRuns(a.string(), b.string());
    /** @arg 旧版快照只有文本时按部件比对，并标记无参数图 */
    CHECK_UNARY(!diff.graph_available);
    CHECK_UNARY(diff.params_available);
    REQUIRE_EQ(diff.param_changes.size(), 1u);
    CHECK_EQ(diff.param_changes.front().part, std::string("mm"));
    CHECK_EQ(diff.param_changes.front().key, std::string("max_loss"));
    /** @arg 文本级路径无节点身份，不给指针 */
    CHECK_UNARY(!diff.pointer_available);
    CHECK_UNARY(diff.pointer_ambiguous);
}

/** @par 检测点 */
TEST_CASE("test_run_diff_trade_kinds") {
    ATTRIBUTION_PLUGIN_GUARD()
    const auto a = diff_dir("trade_a");
    const auto b = diff_dir("trade_b");
    diff_write_params(a, "aaaa", "0.02", "", true);
    diff_write_params(b, "aaaa", "0.02", "", true);
    diff_write_trades(a,
                      "20240102,1,1,1,0,1000.000000,10.000000,0.000000\n"
                      "20240103,1,1,1,1,500.000000,11.000000,5.000000\n"
                      "20240104,1,1,1,0,200.000000,10.500000,0.000000\n");
    diff_write_trades(b,
                      "20240102,1,1,1,0,1000.000000,10.000000,0.000000\n"
                      "20240103,1,1,1,1,500.000000,11.500000,5.000000\n"
                      "20240105,1,1,1,0,300.000000,10.800000,0.000000\n");

    const auto diff = diffRuns(a.string(), b.string());
    /** @arg 成交差异按新增 / 删除 / 变更分类，未变化的行不入差异 */
    REQUIRE_EQ(diff.trade_changes.size(), 3u);
    std::map<std::string, TradeChange> by_kind;
    for (const auto& change : diff.trade_changes) {
        by_kind[change.kind] = change;
    }
    REQUIRE_EQ(by_kind.count("changed"), 1u);
    CHECK_EQ(by_kind["changed"].date, 20240103u);
    CHECK(std::abs(by_kind["changed"].old_price - 11.0) < 1e-9);
    CHECK(std::abs(by_kind["changed"].new_price - 11.5) < 1e-9);
    REQUIRE_EQ(by_kind.count("removed"), 1u);
    CHECK_EQ(by_kind["removed"].date, 20240104u);
    REQUIRE_EQ(by_kind.count("added"), 1u);
    CHECK_EQ(by_kind["added"].date, 20240105u);
    CHECK(std::abs(by_kind["added"].new_qty - 300.0) < 1e-9);
    /** @arg 没有 ledger 头时股票以 run 内 id 显示，不冒充持有代码 */
    CHECK_EQ(by_kind["added"].market_code, std::string("#1"));
}

/** @par 检测点 */
TEST_CASE("test_run_diff_same_key_pairs_in_order") {
    ATTRIBUTION_PLUGIN_GUARD()
    const auto a = diff_dir("pair_a");
    const auto b = diff_dir("pair_b");
    diff_write_params(a, "aaaa", "0.02", "", true);
    diff_write_params(b, "aaaa", "0.02", "", true);
    diff_write_trades(a,
                      "20240102,1,1,1,0,100.000000,10.000000,0.000000\n"
                      "20240102,1,1,1,0,200.000000,10.500000,0.000000\n");
    diff_write_trades(b,
                      "20240102,1,1,1,0,100.000000,10.000000,0.000000\n"
                      "20240102,1,1,1,0,250.000000,10.500000,0.000000\n");

    const auto diff = diffRuns(a.string(), b.string());
    /** @arg 同日同键多笔按文件顺序配对，只报告真正变化的那一笔 */
    REQUIRE_EQ(diff.trade_changes.size(), 1u);
    CHECK_EQ(diff.trade_changes.front().kind, std::string("changed"));
    CHECK(std::abs(diff.trade_changes.front().old_qty - 200.0) < 1e-9);
    CHECK(std::abs(diff.trade_changes.front().new_qty - 250.0) < 1e-9);
}

/** @par 检测点 */
TEST_CASE("test_run_diff_without_trade_list") {
    ATTRIBUTION_PLUGIN_GUARD()
    const auto a = diff_dir("notrade_a");
    const auto b = diff_dir("notrade_b");
    diff_write_params(a, "aaaa", "0.02", "", true);
    diff_write_params(b, "aaaa", "0.02", "", true);
    diff_write_trades(a, "20240102,1,1,1,0,100.000000,10.000000,0.000000\n");

    const auto diff = diffRuns(a.string(), b.string());
    /** @arg 任一侧缺 trade_list.csv 时标记未比对，不谎报“成交无差异” */
    CHECK_UNARY(!diff.trade_list_available);
    CHECK_UNARY(diff.params_hash_equal);
}

/** @par 检测点 */
TEST_CASE("test_run_diff_outputs") {
    ATTRIBUTION_PLUGIN_GUARD()
    const auto a = diff_dir("out_a");
    const auto b = diff_dir("out_b");
    const auto out = diff_dir("out_json");
    diff_write_params(a, "aaaa", "0.02", "", true);
    diff_write_params(b, "bbbb", "0.01", "", true);
    diff_write_trades(a, "20240102,1,1,1,0,1000.000000,10.000000,0.000000\n");
    diff_write_trades(b, "20240102,1,1,1,0,800.000000,10.000000,0.000000\n");

    const auto diff = diffRuns(a.string(), b.string());
    diff_write_text(out / "run_diff.json", diff.json);
    REQUIRE(std::filesystem::exists(out / "run_diff.json"));
    std::ifstream in(out / "run_diff.json");
    const auto json = nlohmann::json::parse(
      std::string(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>()));
    /** @arg canonical 差异文件带 schema、参数差异、成交差异与指针块 */
    CHECK_EQ(json["schema"].get<std::string>(), "attribution.run_diff/v1");
    CHECK_EQ(json["param_changes"].size(), 1u);
    CHECK_EQ(json["param_changes"][0]["part"].get<std::string>(), "mm");
    CHECK_EQ(json["trade_changes"].size(), 1u);
    CHECK_UNARY(json["pointer"]["available"].get<bool>());
    CHECK_EQ(json["pointer"]["part"].get<std::string>(), "mm");
    CHECK_EQ(json["pointer"]["trades"].size(), 1u);

    /** @arg 人读报表点名部件、新旧值与指向 */
    const auto text = diff.text;
    CHECK_NE(text.find("mm.max_loss"), std::string::npos);
    CHECK_NE(text.find("0.02 -> 0.01"), std::string::npos);
    CHECK_NE(text.find("唯一变化"), std::string::npos);
}

/** @par 检测点 */
TEST_CASE("test_run_diff_text_fallback_aligns_part_names") {
    ATTRIBUTION_PLUGIN_GUARD()
    const auto a = diff_dir("text_a");
    const auto b = diff_dir("text_b");
    diff_write_legacy_params(a, "aaaa",
                             "sys:trace=false|tm:precision=2|mg:MG_None()|mm:p=0.02|nest_mode:A");
    diff_write_legacy_params(
      b, "bbbb", "sys:trace=false|tm:precision=2|mg:MG_Fixed(n=0.0001)|mm:p=0.03|nest_mode:B");

    const auto diff = diffRuns(a.string(), b.string());
    /** @arg 文本回退与图路径使用同一部件名：保证金模型归 tm 且 name(params) 拆开解析 */
    REQUIRE_EQ(diff.param_changes.size(), 4u);
    std::map<std::string, ParamChange> by_key;
    for (const auto& change : diff.param_changes) {
        by_key[change.part + "." + change.key] = change;
    }
    REQUIRE_EQ(by_key.count("tm.name"), 1u);
    CHECK_EQ(by_key["tm.name"].old_value, std::string("MG_None"));
    CHECK_EQ(by_key["tm.name"].new_value, std::string("MG_Fixed"));
    REQUIRE_EQ(by_key.count("tm.n"), 1u);
    CHECK_EQ(by_key["tm.n"].old_value, std::string("<absent>"));
    CHECK_EQ(by_key["tm.n"].new_value, std::string("0.0001"));
    REQUIRE_EQ(by_key.count("nest_mode.nest_mode"), 1u);
    CHECK_EQ(by_key["nest_mode.nest_mode"].node_id, 0u);
    CHECK_EQ(by_key["nest_mode.nest_mode"].old_value, std::string("A"));
    CHECK_EQ(by_key["mm.p"].old_value, std::string("0.02"));
    CHECK_EQ(by_key["mm.p"].new_value, std::string("0.03"));
    /** @arg 文本回退无节点身份，不给指向 */
    CHECK_UNARY(!diff.pointer_available);
    CHECK_UNARY(diff.pointer_ambiguous);
}

/** @par 检测点 */
TEST_CASE("test_run_diff_missing_params_side") {
    ATTRIBUTION_PLUGIN_GUARD()
    const auto a = diff_dir("noparams_a");
    const auto b = diff_dir("noparams_b");
    diff_write_params(a, "aaaa", "0.02", "", true);
    diff_write_trades(a, "20240102,1,1,1,0,100.000000,10.000000,0.000000\n");
    diff_write_trades(b, "20240102,1,1,1,0,100.000000,10.000000,0.000000\n");

    const auto diff = diffRuns(a.string(), b.string());
    /** @arg 任一侧缺 params.json 时标参数未比对，不谎报“参数无差异” */
    CHECK_UNARY(!diff.params_available);
    CHECK_UNARY(!diff.graph_available);
    CHECK_UNARY(diff.param_changes.empty());
    CHECK_UNARY(!diff.pointer_available);
    CHECK_UNARY(!diff.pointer_ambiguous);
    /** @arg 成交仍可正常比对 */
    CHECK_UNARY(diff.trade_list_available);
    CHECK_UNARY(diff.trade_changes.empty());
}

/** @par 检测点 */
TEST_CASE("test_run_diff_one_side_graph") {
    ATTRIBUTION_PLUGIN_GUARD()
    const auto a = diff_dir("onegraph_a");
    const auto b = diff_dir("onegraph_b");
    diff_write_params(a, "aaaa", "0.02", "", true);
    diff_write_params(b, "bbbb", "0.01", "", false);

    const auto diff = diffRuns(a.string(), b.string());
    /** @arg 仅一侧有图时退回文本比对，并标明无结构化图 */
    CHECK_UNARY(diff.params_available);
    CHECK_UNARY(!diff.graph_available);
    REQUIRE_EQ(diff.param_changes.size(), 1u);
    CHECK_EQ(diff.param_changes.front().part, std::string("mm"));
    CHECK_EQ(diff.param_changes.front().key, std::string("max_loss"));
    CHECK_UNARY(diff.pointer_ambiguous);
}

/** @par 检测点 */
TEST_CASE("test_run_diff_both_sides_without_params") {
    ATTRIBUTION_PLUGIN_GUARD()
    const auto a = diff_dir("noparams_both_a");
    const auto b = diff_dir("noparams_both_b");
    diff_write_trades(a, "20240102,1,1,1,0,100.000000,10.000000,0.000000\n");
    diff_write_trades(b, "20240102,1,1,1,0,100.000000,10.000000,0.000000\n");

    const auto diff = diffRuns(a.string(), b.string());
    /** @arg 两侧都缺 params.json 时 hash_equal 不得误报为真 */
    CHECK_UNARY(!diff.params_available);
    CHECK_UNARY(!diff.params_hash_equal);
    CHECK_UNARY(diff.param_changes.empty());
}

/** @par 检测点 */
TEST_CASE("test_run_diff_skips_malformed_trade_rows") {
    ATTRIBUTION_PLUGIN_GUARD()
    const auto a = diff_dir("badrow_a");
    const auto b = diff_dir("badrow_b");
    diff_write_params(a, "aaaa", "0.02", "", true);
    diff_write_params(b, "bbbb", "0.02", "", true);
    diff_write_trades(a, "20240102,1,1,1,0,100.000000,10.000000,0.000000\n");
    diff_write_trades(b,
                      "short,line\n"
                      "20240102,1,1,1,0,not-a-number,10.000000,0.000000\n"
                      "20240102,1,1,1,0,200.000000,10.000000,0.000000\n");

    const auto diff = diffRuns(a.string(), b.string());
    /** @arg 畸形行只跳过自身，其余成交差异照常给出 */
    CHECK_UNARY(diff.trade_list_available);
    CHECK_EQ(diff.trades_skipped_a, 0u);
    CHECK_EQ(diff.trades_skipped_b, 2u);
    REQUIRE_EQ(diff.trade_changes.size(), 1u);
    CHECK_EQ(diff.trade_changes.front().kind, std::string("changed"));
    CHECK(std::abs(diff.trade_changes.front().new_qty - 200.0) < 1e-9);
    /** @arg 跳过的行数随差异一起上报，调用方可知计数偏小 */
    const auto text = diff.text;
    CHECK_NE(text.find("跳过畸形成交行 A 0 行、B 2 行"), std::string::npos);
}

/** @par 检测点 */
TEST_CASE("test_run_diff_pointer_without_trade_list") {
    ATTRIBUTION_PLUGIN_GUARD()
    const auto a = diff_dir("notrades_a");
    const auto b = diff_dir("notrades_b");
    diff_write_params(a, "aaaa", "0.02", "", true);
    diff_write_params(b, "bbbb", "0.01", "", true);

    const auto diff = diffRuns(a.string(), b.string());
    /** @arg 缺成交流水时指向不报“0 笔”，而是明确未比对 */
    CHECK_UNARY(diff.pointer_available);
    CHECK_UNARY(!diff.trade_list_available);
    const auto text = diff.text;
    CHECK_NE(text.find("对应成交差异：未比对（缺 trade_list.csv）"), std::string::npos);
    /** @arg canonical 产物同样区分“未比对”与“无变化”：trades 为 null 而非空数组 */
    const auto out = diff_dir("notrades_out");
    diff_write_text(out / "run_diff.json", diff.json);
    const auto written = diff_read_json(out / "run_diff.json");
    CHECK_UNARY(!written["pointer"]["trades_available"].get<bool>());
    CHECK_UNARY(written["pointer"]["trades"].is_null());
}

/** @par 检测点 */
TEST_CASE("test_run_diff_real_runs_point_at_the_changed_part") {
    ATTRIBUTION_PLUGIN_GUARD()
    const auto a = diff_dir("e2e_a");
    const auto b = diff_dir("e2e_b");
    diff_run_e2e(a, 100.0);
    diff_run_e2e(b, 200.0);

    const auto diff = diffRuns(a.string(), b.string());
    /** @arg 真实落盘的两份快照只差 mm.n：记录参数不会冒充策略差异 */
    REQUIRE_UNARY(diff.params_available);
    REQUIRE_UNARY(diff.graph_available);
    REQUIRE_EQ(diff.param_changes.size(), 1u);
    const auto& change = diff.param_changes.front();
    CHECK_EQ(change.node_id, 1u);
    CHECK_EQ(change.part, std::string("mm"));
    CHECK_EQ(change.key, std::string("n"));
    CHECK_EQ(change.old_value, std::string("100"));
    CHECK_EQ(change.new_value, std::string("200"));
    CHECK_UNARY(!diff.params_hash_equal);

    /** @arg 单一部件变化时指向真实账户的成交差异 */
    CHECK_UNARY(diff.pointer_available);
    CHECK_UNARY(!diff.pointer_ambiguous);
    CHECK_EQ(diff.pointer_part, std::string("mm"));
    REQUIRE_UNARY(!diff.trade_changes.empty());
    CHECK_EQ(diff.pointer_trades.size(), diff.trade_changes.size());
}

/** @par 检测点 */
TEST_CASE("test_run_diff_unreadable_snapshot_falls_back") {
    ATTRIBUTION_PLUGIN_GUARD()
    const auto a = diff_dir("badtype_a");
    const auto b = diff_dir("badtype_b");
    /** @arg 语法合法但字段类型错误的快照按未比对处理，不抛异常 */
    diff_write_text(a / "params.json",
                    nlohmann::json({{"hash", nullptr}, {"params", "mm:max_loss=0.02"}}).dump());
    diff_write_params(b, "bbbb", "0.01", "", true);

    const auto diff = diffRuns(a.string(), b.string());
    CHECK_UNARY(!diff.params_available);
    CHECK_UNARY(!diff.params_hash_equal);
    CHECK_UNARY(diff.param_changes.empty());
}

/** @par 检测点 */
TEST_CASE("test_run_diff_malformed_graph_degrades_to_text") {
    ATTRIBUTION_PLUGIN_GUARD()
    const auto a = diff_dir("badgraph_a");
    const auto b = diff_dir("badgraph_b");
    auto graph = diff_make_graph("0.02", "ST_FixedPercent");
    graph["nodes"][0]["sys_sn"] = "1";
    diff_write_text(
      a / "params.json",
      nlohmann::json({{"hash", "aaaa"},
                      {"data_version", "v1"},
                      {"params", "sys:max_delay_count=3|mm:max_loss=0.02|nest_mode:A"},
                      {"graph", graph}})
        .dump());
    diff_write_params(b, "bbbb", "0.01", "ST_FixedPercent", true);

    const auto diff = diffRuns(a.string(), b.string());
    /** @arg 图字段类型错误时降级到快照文本，不中断整个 diff */
    CHECK_UNARY(diff.params_available);
    CHECK_UNARY(!diff.graph_available);
    REQUIRE_EQ(diff.param_changes.size(), 1u);
    CHECK_EQ(diff.param_changes.front().part, std::string("mm"));
    CHECK_EQ(diff.param_changes.front().key, std::string("max_loss"));
}

/** @par 检测点 */
TEST_CASE("test_run_diff_tree_graph_matches_the_header") {
    ATTRIBUTION_PLUGIN_GUARD()
    const auto a = diff_dir("tree_a");
    const auto b = diff_dir("tree_b");
    diff_run_tree(a, 100.0);
    diff_run_tree(b, 200.0);

    const auto params = diff_read_json(a / "params.json");
    const auto& graph = params["graph"];
    /** @arg 树形图落全部节点：根 + 两个叶子，父子链与 header 一致 */
    REQUIRE_EQ(graph["nodes"].size(), 3u);
    CHECK_EQ(graph["nodes"][0]["node_id"].get<int>(), 1);
    CHECK_EQ(graph["nodes"][0]["parent"].get<int>(), 0);
    CHECK_EQ(graph["nodes"][0]["kind"].get<std::string>(), std::string("sys"));
    CHECK(std::abs(graph["nodes"][0]["init_cash"].get<double>() - 300000.0) < 1e-9);
    for (size_t i = 1; i < 3; ++i) {
        CHECK_EQ(graph["nodes"][i]["parent"].get<int>(), 1);
        CHECK_EQ(graph["nodes"][i]["kind"].get<std::string>(), std::string("sys"));
        /** @arg 共享账户叶子不持有本金，与 header 节点表同口径 */
        CHECK(std::abs(graph["nodes"][i]["init_cash"].get<double>()) < 1e-9);
    }

    const auto diff = diffRuns(a.string(), b.string());
    /** @arg 只改第一个叶子的 MM：指向该叶子节点，而非整棵树 */
    REQUIRE_EQ(diff.param_changes.size(), 1u);
    CHECK_EQ(diff.param_changes.front().part, std::string("mm"));
    CHECK_EQ(diff.param_changes.front().key, std::string("n"));
    CHECK_UNARY(diff.pointer_available);
    CHECK_EQ(diff.pointer_node, 2u);
    CHECK_UNARY(!diff.pointer_trades.empty());
    const auto leaf_sys_sn = diff.param_changes.front().sys_sn;
    CHECK_UNARY(leaf_sys_sn != 0);
    CHECK(
      std::all_of(diff.pointer_trades.begin(), diff.pointer_trades.end(),
                  [leaf_sys_sn](const TradeChange& trade) { return trade.sys_sn == leaf_sys_sn; }));
}

/** @} */
