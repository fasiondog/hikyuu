/*
 *  Copyright (c) 2023 hikyuu.org
 *
 *  Created on: 2023-10-10
 *      Author: fasiondog
 */

#include <algorithm>
#include <cctype>
#include <stdexcept>
#include <hikyuu/analysis/combinate.h>
#include <hikyuu/analysis/analysis_sys.h>
#include <hikyuu/analysis/attribution/Attribution.h>
#include <hikyuu/analysis/attribution/detail/AttributionDetail.h>
#include <hikyuu/analysis/attribution/detail/FactorInput.h>
#include "../gil_policy.h"
#include "../pybind_utils.h"

using namespace hku;
namespace py = pybind11;

static py::list combinate_index(py::object seq) {
    size_t total = len(seq);
    std::vector<size_t> index_list(total);
    for (size_t i = 0; i < total; ++i) {
        index_list[i] = i;
    }

    py::list result;
    std::vector<std::vector<size_t>> comb = combinateIndex(index_list);
    for (size_t i = 0, count = comb.size(); i < count; i++) {
        py::list tmp = vector_to_python_list<size_t>(comb[i]);
        result.append(tmp);
    }
    return result;
}

static py::list combinate_indicator(const py::sequence& seq, int n) {
    size_t total = len(seq);
    std::vector<Indicator> inds(total);
    for (size_t i = 0; i < total; ++i) {
        inds[i] = seq[i].cast<Indicator>();
    }

    auto comb = combinateIndicator(inds, n);
    return vector_to_python_list(comb);
}

static py::dict combinate_ind_analysis(const Stock& stk, const KQuery& query, TradeManagerPtr tm,
                                       SystemPtr sys, py::sequence buy_inds, py::sequence sell_inds,
                                       int n) {
    std::vector<Indicator> c_buy_inds;
    for (size_t i = 0, total = len(buy_inds); i < total; i++) {
        c_buy_inds.emplace_back(buy_inds[i].cast<Indicator>());
    }

    std::vector<Indicator> c_sell_inds;
    for (size_t i = 0, total = len(sell_inds); i < total; i++) {
        c_sell_inds.emplace_back(sell_inds[i].cast<Indicator>());
    }

    std::map<std::string, Performance> pers;
    {
        ScopeGilRelease gil(!(sys && sys->hasPythonPart()));
        pers = combinateIndicatorAnalysis(stk, query, tm, sys, c_buy_inds, c_sell_inds, n);
    }

    py::dict result;
    for (auto iter = pers.begin(); iter != pers.end(); ++iter) {
        result[iter->first.c_str()] = std::move(iter->second);
    }
    return result;
}

static py::dict combinate_ind_analysis_with_block(const Block& blk, const KQuery& query,
                                                  TradeManagerPtr tm, SystemPtr sys,
                                                  const py::sequence& buy_inds,
                                                  const py::sequence& sell_inds, int n) {
    std::vector<Indicator> c_buy_inds;
    for (size_t i = 0, total = len(buy_inds); i < total; i++) {
        c_buy_inds.emplace_back(buy_inds[i].cast<Indicator>());
    }

    std::vector<Indicator> c_sell_inds;
    for (size_t i = 0, total = len(sell_inds); i < total; i++) {
        c_sell_inds.emplace_back(sell_inds[i].cast<Indicator>());
    }

    vector<CombinateAnalysisOutput> records;
    {
        ScopeGilRelease gil(!(sys && sys->hasPythonPart()));
        records =
          combinateIndicatorAnalysisWithBlock(blk, query, tm, sys, c_buy_inds, c_sell_inds, n);
    }

    std::vector<py::list> tmp;

    StringList names{"组合名称", "证券代码", "证券名称"};  // The public contract column names, kept
    Performance per;
    auto keys = per.names();
    for (const auto& key : keys) {
        names.emplace_back(key);
    }

    for (size_t i = 0, len = names.size(); i < len; i++) {
        tmp.emplace_back(py::list());
    }

    for (size_t i = 0, total = records.size(); i < total; i++) {
        CombinateAnalysisOutput& record = records[i];
        if (names.size() != record.values.size() + 3) {
            HKU_WARN(
              "combinate_ind_analysis_with_block: record values size ({}) != keys size ({}), "
              "skipping {}",
              record.values.size(), names.size() - 3, record.market_code);
            continue;
        }
        tmp[0].append(record.combinateName);
        tmp[1].append(record.market_code);
        tmp[2].append(record.name);
        for (size_t j = 3, len = names.size(); j < len; j++) {
            tmp[j].append(record.values[j - 3]);
        }
    }

    py::dict result;
    for (size_t i = 0, total = names.size(); i < total; i++) {
        result[names[i].c_str()] = tmp[i];
    }

    return result;
}

static py::dict analysis_sys_list(const py::object& pystk_list, const KQuery& query,
                                  SystemPtr sys_proto) {
    HKU_CHECK(sys_proto, "sys_proto is null!");

    auto sys_copy = sys_proto->clone();
    sys_copy->forceResetAll();
    SystemList sys_list;
    StockList stk_list = get_stock_list_from_python(pystk_list);
    for (size_t i = 0, total = stk_list.size(); i < total; i++) {
        sys_list.emplace_back(sys_copy->clone());
    }

    vector<AnalysisSystemOutput> records;
    {
        ScopeGilRelease gil(!sys_list_has_python_part(sys_list));
        records = analysisSystemList(sys_list, stk_list, query);
    }

    Performance per;
    auto keys = per.names();
    std::vector<py::list> tmp(keys.size() + 2);
    for (size_t i = 0, total = records.size(); i < total; i++) {
        const auto& record = records[i];
        if (record.values.size() != keys.size()) {
            HKU_WARN("analysis_sys_list: record values size (" +
                     std::to_string(record.values.size()) + ") != keys size (" +
                     std::to_string(keys.size()) + "), skipping " + record.market_code);
            continue;
        }
        tmp[0].append(record.market_code);
        tmp[1].append(record.name);
        for (size_t j = 0, len = keys.size(); j < len; j++) {
            tmp[j + 2].append(record.values[j]);
        }
    }

    py::dict result;
    result["证券代码"] = tmp[0];
    result["证券名称"] = tmp[1];
    for (size_t i = 0, total = keys.size(); i < total; i++) {
        result[keys[i].c_str()] = tmp[i + 2];
    }
    return result;
}

static std::pair<double, SYSPtr> find_optimal_system(const SystemList& sys_list, const Stock& stk,
                                                     const KQuery& query, const string& sort_key,
                                                     int sort_mode) {
    std::pair<double, SYSPtr> result;
    {
        ScopeGilRelease gil(!sys_list_has_python_part(sys_list));
        result = findOptimalSystem(sys_list, stk, query, sort_key, sort_mode);
    }
    return result;
}

static std::pair<double, SYSPtr> find_optimal_system_multi(const SystemList& sys_list,
                                                           const Stock& stk, const KQuery& query,
                                                           const string& sort_key, int sort_mode) {
    std::pair<double, SYSPtr> result;
    {
        ScopeGilRelease gil(!sys_list_has_python_part(sys_list));
        result = findOptimalSystemMulti(sys_list, stk, query, sort_key, sort_mode);
    }
    return result;
}

static uint64_t py_ymd(py::handle value) {
    if (py::isinstance<py::int_>(value)) {
        return value.cast<uint64_t>();
    }
    if (py::isinstance<py::str>(value)) {
        std::string text = value.cast<std::string>();
        while (!text.empty() && std::isspace(static_cast<unsigned char>(text.front()))) {
            text.erase(text.begin());
        }
        while (!text.empty() && std::isspace(static_cast<unsigned char>(text.back()))) {
            text.pop_back();
        }
        if (text.size() >= 10 && text[4] == '-' && text[7] == '-') {
            text = text.substr(0, 10);
            text.erase(std::remove(text.begin(), text.end(), '-'), text.end());
        }
        if (text.size() == 8 && std::all_of(text.begin(), text.end(), [](char ch) {
                return std::isdigit(static_cast<unsigned char>(ch));
            })) {
            return static_cast<uint64_t>(std::stoull(text));
        }
        throw std::runtime_error("unsupported date value: " + text);
    }
    if (py::hasattr(value, "ymd")) {
        return value.attr("ymd")().cast<uint64_t>();
    }
    if (py::hasattr(value, "strftime")) {
        std::string text = value.attr("strftime")("%Y%m%d").cast<std::string>();
        return static_cast<uint64_t>(std::stoull(text));
    }
    throw std::runtime_error("unsupported date value");
}

static std::vector<uint64_t> py_dates(const py::object& value) {
    std::vector<uint64_t> dates;
    if (value.is_none()) {
        return dates;
    }
    for (const auto& item : py::cast<py::sequence>(value)) {
        dates.push_back(py_ymd(item));
    }
    return dates;
}

static std::vector<std::string> py_strings(const py::object& value) {
    std::vector<std::string> result;
    if (value.is_none()) {
        return result;
    }
    for (const auto& item : py::cast<py::sequence>(value)) {
        result.push_back(item.cast<std::string>());
    }
    return result;
}

static FactorInputWeights py_weights(const py::dict& values) {
    FactorInputWeights result;
    // The value tells the form apart: date -> {code: weight} for a dated table, code -> weight for
    // a constant one. Deciding per entry keeps an unusual key from flipping the whole dict
    for (const auto& item : values) {
        py::handle key = item.first;
        py::handle raw = item.second;
        if (py::isinstance<py::dict>(raw)) {
            py::dict inner = py::cast<py::dict>(raw);
            auto& day = result.dated[py_ymd(key)];
            for (const auto& sub : inner) {
                day[sub.first.cast<std::string>()] = sub.second.cast<double>();
            }
        } else {
            result.constant[key.cast<std::string>()] = raw.cast<double>();
        }
    }
    return result;
}

static std::map<uint32_t, std::string> py_stock_codes(const py::dict& values) {
    std::map<uint32_t, std::string> result;
    for (const auto& item : values) {
        result[item.first.cast<uint32_t>()] = item.second.cast<std::string>();
    }
    return result;
}

static std::map<uint64_t, std::map<uint32_t, double>> py_id_weights(const py::dict& values) {
    std::map<uint64_t, std::map<uint32_t, double>> result;
    for (const auto& item : values) {
        py::dict inner = py::cast<py::dict>(item.second);
        auto& day = result[py_ymd(item.first)];
        for (const auto& sub : inner) {
            day[sub.first.cast<uint32_t>()] = sub.second.cast<double>();
        }
    }
    return result;
}

static std::map<uint64_t, std::map<uint32_t, std::vector<double>>> py_exposures(
  const py::dict& values) {
    std::map<uint64_t, std::map<uint32_t, std::vector<double>>> result;
    for (const auto& item : values) {
        py::dict inner = py::cast<py::dict>(item.second);
        auto& day = result[py_ymd(item.first)];
        for (const auto& sub : inner) {
            std::vector<double> row;
            for (const auto& value : py::cast<py::sequence>(sub.second)) {
                row.push_back(value.cast<double>());
            }
            day[sub.first.cast<uint32_t>()] = std::move(row);
        }
    }
    return result;
}

static std::map<std::string, std::vector<std::vector<double>>> py_raw_exposures(
  const py::dict& values) {
    std::map<std::string, std::vector<std::vector<double>>> result;
    for (const auto& item : values) {
        std::vector<std::vector<double>> by_factor;
        for (const auto& factor_row : py::cast<py::sequence>(item.second)) {
            std::vector<double> row;
            for (const auto& value : py::cast<py::sequence>(factor_row)) {
                row.push_back(value.cast<double>());
            }
            by_factor.push_back(std::move(row));
        }
        result[item.first.cast<std::string>()] = std::move(by_factor);
    }
    return result;
}

static void export_attribution(py::module& m) {
    py::class_<GateResult>(m, "GateResult")
      .def_readonly("id", &GateResult::id)
      .def_readonly("passed", &GateResult::passed)
      .def_readonly("reason", &GateResult::reason);

    py::class_<AttributionOptions>(m, "AttributionOptions")
      .def(py::init<>())
      .def_readwrite("run_dir", &AttributionOptions::run_dir)
      .def_readwrite("market_data_dir", &AttributionOptions::market_data_dir)
      .def_readwrite("price_source", &AttributionOptions::price_source)
      .def_readwrite("start_date", &AttributionOptions::start_date)
      .def_readwrite("end_date", &AttributionOptions::end_date)
      .def_readwrite("factor_input_dir", &AttributionOptions::factor_input_dir)
      .def_readwrite("allow_intent_weight", &AttributionOptions::allow_intent_weight)
      .def_readwrite("expect_params_hash", &AttributionOptions::expect_params_hash)
      .def_readwrite("expect_data_version", &AttributionOptions::expect_data_version)
      .def_readwrite("path_hold_days", &AttributionOptions::path_hold_days)
      .def_readwrite("path_top_n", &AttributionOptions::path_top_n);

    py::class_<ExecAttributionRow>(m, "ExecAttributionRow")
      .def_readonly("stock_id", &ExecAttributionRow::stock_id)
      .def_readonly("market_code", &ExecAttributionRow::market_code)
      .def_readonly("sys_sn", &ExecAttributionRow::sys_sn)
      .def_readonly("node_id", &ExecAttributionRow::node_id)
      .def_readonly("part", &ExecAttributionRow::part)
      .def_readonly("event", &ExecAttributionRow::event)
      .def_readonly("reason", &ExecAttributionRow::reason)
      .def_readonly("side", &ExecAttributionRow::side)
      .def_readonly("loss", &ExecAttributionRow::loss);

    py::class_<NodePartRow>(m, "NodePartRow")
      .def_readonly("node_id", &NodePartRow::node_id)
      .def_readonly("parent_id", &NodePartRow::parent_id)
      .def_readonly("mode", &NodePartRow::mode)
      .def_readonly("part", &NodePartRow::part)
      .def_readonly("loss", &NodePartRow::loss);

    py::class_<FactorAttributionRow>(m, "FactorAttributionRow")
      .def_readonly("node_id", &FactorAttributionRow::node_id)
      .def_readonly("factor_id", &FactorAttributionRow::factor_id)
      .def_readonly("factor_name", &FactorAttributionRow::factor_name)
      .def_readonly("exposure", &FactorAttributionRow::exposure)
      .def_readonly("contribution", &FactorAttributionRow::contribution)
      .def_readonly("static_contribution", &FactorAttributionRow::static_contribution)
      .def_readonly("timing_contribution", &FactorAttributionRow::timing_contribution);

    py::class_<SpecificAttributionRow>(m, "SpecificAttributionRow")
      .def_readonly("node_id", &SpecificAttributionRow::node_id)
      .def_readonly("contribution", &SpecificAttributionRow::contribution);

    py::class_<PathAttributionRow>(m, "PathAttributionRow")
      .def_readonly("stock_id", &PathAttributionRow::stock_id)
      .def_readonly("market_code", &PathAttributionRow::market_code)
      .def_readonly("node_id", &PathAttributionRow::node_id)
      .def_readonly("part", &PathAttributionRow::part)
      .def_readonly("exit_date", &PathAttributionRow::exit_date)
      .def_readonly("exit_qty", &PathAttributionRow::exit_qty)
      .def_readonly("exit_price", &PathAttributionRow::exit_price)
      .def_readonly("horizon_date", &PathAttributionRow::horizon_date)
      .def_readonly("horizon_price", &PathAttributionRow::horizon_price)
      .def_readonly("opportunity", &PathAttributionRow::opportunity)
      .def_readonly("notional", &PathAttributionRow::notional);

    py::class_<DrillFilter>(m, "DrillFilter")
      .def(py::init<>())
      .def_readwrite("segment", &DrillFilter::segment)
      .def_readwrite("node_id", &DrillFilter::node_id)
      .def_readwrite("part", &DrillFilter::part)
      .def_readwrite("reason", &DrillFilter::reason)
      .def_readwrite("stock_id", &DrillFilter::stock_id)
      .def_readwrite("factor_name", &DrillFilter::factor_name)
      .def_readwrite("date_start", &DrillFilter::date_start)
      .def_readwrite("date_end", &DrillFilter::date_end)
      .def_readwrite("max_rows", &DrillFilter::max_rows);

    py::class_<DrillResult>(m, "DrillResult")
      .def_readonly("rows", &DrillResult::rows)
      .def_readonly("sum_pp", &DrillResult::sum_pp)
      .def_readonly("share_of_item", &DrillResult::share_of_item)
      .def_readonly("q", &DrillResult::q)
      .def_readonly("detail", &DrillResult::detail);

    py::class_<RiskAttributionRow>(m, "RiskAttributionRow")
      .def_readonly("factor_id", &RiskAttributionRow::factor_id)
      .def_readonly("factor_name", &RiskAttributionRow::factor_name)
      .def_readonly("contribution", &RiskAttributionRow::contribution)
      .def_readonly("share", &RiskAttributionRow::share);

    py::class_<FactorDiagnostics>(m, "FactorDiagnostics")
      .def_readonly("factor_names", &FactorDiagnostics::factor_names)
      .def_readonly("vif", &FactorDiagnostics::vif)
      .def_readonly("vif_max", &FactorDiagnostics::vif_max)
      .def_readonly("collinear", &FactorDiagnostics::collinear)
      .def_readonly("weighting", &FactorDiagnostics::weighting)
      .def_readonly("correlation", &FactorDiagnostics::correlation)
      .def_readonly("correlation_raw", &FactorDiagnostics::correlation_raw);

    py::class_<RebalanceBatchRow>(m, "RebalanceBatchRow")
      .def_readonly("date", &RebalanceBatchRow::date)
      .def_readonly("node_id", &RebalanceBatchRow::node_id)
      .def_readonly("trigger", &RebalanceBatchRow::trigger)
      .def_readonly("source", &RebalanceBatchRow::source)
      .def_readonly("trades", &RebalanceBatchRow::trades)
      .def_readonly("turnover", &RebalanceBatchRow::turnover)
      .def_readonly("cost", &RebalanceBatchRow::cost)
      .def_readonly("cost_bp", &RebalanceBatchRow::cost_bp)
      .def_readonly("target_change", &RebalanceBatchRow::target_change)
      .def_readonly("gap_notional", &RebalanceBatchRow::gap_notional)
      .def_readonly("unfinished", &RebalanceBatchRow::unfinished)
      .def_readonly("cost_pp", &RebalanceBatchRow::cost_pp)
      .def_readonly("gap_loss", &RebalanceBatchRow::gap_loss)
      .def_readonly("l5_effect", &RebalanceBatchRow::l5_effect)
      .def_readonly("net_effect", &RebalanceBatchRow::net_effect);

    py::class_<PartStabilityRow>(m, "PartStabilityRow")
      .def_readonly("part", &PartStabilityRow::part)
      .def_readonly("loss", &PartStabilityRow::loss)
      .def_readonly("share", &PartStabilityRow::share)
      .def_readonly("shapley_share", &PartStabilityRow::shapley_share);

    py::class_<PartStability>(m, "PartStability")
      .def_readonly("rows", &PartStability::rows)
      .def_readonly("gap", &PartStability::gap)
      .def_readonly("sortable", &PartStability::sortable)
      .def_readonly("shapley_available", &PartStability::shapley_available)
      .def_readonly("shapley_days", &PartStability::shapley_days)
      .def_readonly("excluded_chains", &PartStability::excluded_chains)
      .def_readonly("untried_chains", &PartStability::untried_chains)
      .def_readonly("leader_covered", &PartStability::leader_covered)
      .def_readonly("flipped", &PartStability::flipped);

    py::class_<LossTiers>(m, "LossTiers")
      .def_readonly("rule_given", &LossTiers::rule_given)
      .def_readonly("rule_given_share", &LossTiers::rule_given_share)
      .def_readonly("node_adjustable", &LossTiers::node_adjustable)
      .def_readonly("node_adjustable_share", &LossTiers::node_adjustable_share)
      .def_readonly("part_adjustable", &LossTiers::part_adjustable)
      .def_readonly("part_adjustable_share", &LossTiers::part_adjustable_share)
      .def_readonly("gate_reject", &LossTiers::gate_reject)
      .def_readonly("gate_reject_share", &LossTiers::gate_reject_share)
      .def_readonly("unallocated", &LossTiers::unallocated)
      .def_readonly("unallocated_share", &LossTiers::unallocated_share)
      .def_readonly("account_cost", &LossTiers::account_cost)
      .def_readonly("account_cost_share", &LossTiers::account_cost_share);

    py::class_<AttributionResult>(m, "AttributionResult")
      .def_readonly("run_id", &AttributionResult::run_id)
      .def_readonly("period_start", &AttributionResult::period_start)
      .def_readonly("period_end", &AttributionResult::period_end)
      .def_readonly("actual_excess", &AttributionResult::actual_excess)
      .def_readonly("factor_contribution", &AttributionResult::factor_contribution)
      .def_readonly("specific_return", &AttributionResult::specific_return)
      .def_readonly("execution_loss", &AttributionResult::execution_loss)
      .def_readonly("residual", &AttributionResult::residual)
      .def_readonly("closed", &AttributionResult::closed)
      .def_readonly("weight_basis", &AttributionResult::weight_basis)
      .def_readonly("price_gap_share", &AttributionResult::price_gap_share)
      .def_readonly("rows_consistent", &AttributionResult::rows_consistent)
      .def_readonly("risk_total", &AttributionResult::risk_total)
      .def_readonly("trading_days", &AttributionResult::trading_days)
      .def_readonly("path_exit_total", &AttributionResult::path_exit_total)
      .def_readonly("path_fill_unavailable", &AttributionResult::path_fill_unavailable)
      .def_readonly("path_horizon_unavailable", &AttributionResult::path_horizon_unavailable)
      .def_readonly("gates", &AttributionResult::gates)
      .def_readonly("caveats", &AttributionResult::caveats)
      .def_readonly("summary_json", &AttributionResult::summary_json)
      // The row detail is not part of the public C++ contract; python keeps the familiar
      // attributes for the reports and the drill query
      .def_property_readonly(
        "risk_rows", [](const AttributionResult& r) { return attributionDetail(r).risk_rows; })
      .def_property_readonly(
        "exec_rows", [](const AttributionResult& r) { return attributionDetail(r).exec_rows; })
      .def_property_readonly(
        "node_rows", [](const AttributionResult& r) { return attributionDetail(r).node_rows; })
      .def_property_readonly(
        "factor_rows", [](const AttributionResult& r) { return attributionDetail(r).factor_rows; })
      .def_property_readonly(
        "specific_rows",
        [](const AttributionResult& r) { return attributionDetail(r).specific_rows; })
      .def_property_readonly(
        "path_rows", [](const AttributionResult& r) { return attributionDetail(r).path_rows; })
      .def_property_readonly(
        "rebalance_rows",
        [](const AttributionResult& r) { return attributionDetail(r).rebalance_rows; })
      .def_property_readonly(
        "part_stability",
        [](const AttributionResult& r) { return attributionDetail(r).part_stability; })
      .def_property_readonly(
        "loss_tiers", [](const AttributionResult& r) { return attributionDetail(r).loss_tiers; })
      .def_property_readonly("factor_diagnostics", [](const AttributionResult& r) {
          return attributionDetail(r).factor_diagnostics;
      });

    // The engine is pure C++ and can run for a while: the GIL is released while it works.
    // `out_dir` non-empty writes the canonical archive from the same result, so the caller never
    // pays for a second run just to persist it
    m.def(
      "compute_attribution",
      [](const AttributionOptions& options, const std::string& out_dir) {
          auto result = computeAttribution(options);
          if (!out_dir.empty()) {
              writeCanonicalResult(result, out_dir);
          }
          return result;
      },
      py::arg("options"), py::arg("out_dir") = "", py::call_guard<py::gil_scoped_release>());

    // The report renderer is canonical-only C++: `source` is the summary JSON text, a summary
    // path or an output directory, and the python layer forwards it as is.
    m.def("render_attribution_report", renderAttributionReport, py::arg("source"));
    m.def("write_attribution_report", writeAttributionReport, py::arg("source"),
          py::arg("out_path"));
    m.def("render_attribution_personal_report", renderAttributionPersonalReport, py::arg("source"));
    m.def("write_attribution_personal_report", writeAttributionPersonalReport, py::arg("source"),
          py::arg("out_path"));

    m.def("run_stock_codes", runStockCodes, py::arg("run_dir"),
          py::arg("codes") = std::vector<std::string>{});
    m.def("write_benchmark_meta", writeBenchmarkMeta, py::arg("out_dir"), py::arg("static_current"),
          py::arg("weighting"));

    py::class_<ParamChange>(m, "ParamChange")
      .def_readonly("node_id", &ParamChange::node_id)
      .def_readonly("sys_sn", &ParamChange::sys_sn)
      .def_readonly("node_label", &ParamChange::node_label)
      .def_readonly("part", &ParamChange::part)
      .def_readonly("key", &ParamChange::key)
      .def_readonly("old_value", &ParamChange::old_value)
      .def_readonly("new_value", &ParamChange::new_value);

    py::class_<TradeChange>(m, "TradeChange")
      .def_readonly("date", &TradeChange::date)
      .def_readonly("sys_sn", &TradeChange::sys_sn)
      .def_readonly("market_code", &TradeChange::market_code)
      .def_readonly("side", &TradeChange::side)
      .def_readonly("kind", &TradeChange::kind)
      .def_readonly("old_qty", &TradeChange::old_qty)
      .def_readonly("new_qty", &TradeChange::new_qty)
      .def_readonly("old_price", &TradeChange::old_price)
      .def_readonly("new_price", &TradeChange::new_price)
      .def_readonly("old_cost", &TradeChange::old_cost)
      .def_readonly("new_cost", &TradeChange::new_cost);

    py::class_<RunDiff>(m, "RunDiff")
      .def_readonly("run_a", &RunDiff::run_a)
      .def_readonly("run_b", &RunDiff::run_b)
      .def_readonly("params_hash_a", &RunDiff::params_hash_a)
      .def_readonly("params_hash_b", &RunDiff::params_hash_b)
      .def_readonly("params_hash_equal", &RunDiff::params_hash_equal)
      .def_readonly("params_available", &RunDiff::params_available)
      .def_readonly("graph_available", &RunDiff::graph_available)
      .def_readonly("param_changes", &RunDiff::param_changes)
      .def_readonly("trade_list_available", &RunDiff::trade_list_available)
      .def_readonly("trades_skipped_a", &RunDiff::trades_skipped_a)
      .def_readonly("trades_skipped_b", &RunDiff::trades_skipped_b)
      .def_readonly("trade_changes", &RunDiff::trade_changes)
      .def_readonly("pointer_available", &RunDiff::pointer_available)
      .def_readonly("pointer_ambiguous", &RunDiff::pointer_ambiguous)
      .def_readonly("pointer_node", &RunDiff::pointer_node)
      .def_readonly("pointer_part", &RunDiff::pointer_part)
      .def_readonly("pointer_trades", &RunDiff::pointer_trades)
      .def_readonly("json", &RunDiff::json)
      .def_readonly("text", &RunDiff::text);

    // The diff only reads two run directories: releasing the GIL keeps a batch of comparisons
    // from blocking other python threads
    m.def("diff_runs", diffRuns, py::arg("run_a"), py::arg("run_b"),
          py::call_guard<py::gil_scoped_release>());

    m.def("drill_attribution", drillAttribution, py::arg("result"), py::arg("filter"));

    // The evidence pack is assembled from the same result; both entries must yield the same text
    m.def("build_evidence_pack", buildEvidencePack, py::arg("result"), py::arg("run_dir"));
    m.def("build_evidence_pack_from_canonical", buildEvidencePackFromCanonical, py::arg("run_dir"),
          py::arg("canonical_dir"));
    m.def("validate_narrative", validateNarrative, py::arg("text"), py::arg("pack"),
          py::arg("lang") = "auto");

    m.def(
      "write_factor_input",
      [](const std::string& out_dir, const py::object& dates, const py::dict& stock_codes,
         const py::object& factor_names, const py::dict& exposures,
         const py::dict& benchmark_weights, const py::object& market_cap) {
          FactorInputData data;
          data.dates = py_dates(dates);
          data.stock_codes = py_stock_codes(stock_codes);
          data.factor_names = py_strings(factor_names);
          data.exposures = py_exposures(exposures);
          data.benchmark_weights = py_id_weights(benchmark_weights);
          if (!market_cap.is_none()) {
              data.market_cap = py_id_weights(py::cast<py::dict>(market_cap));
          }
          writeFactorInput(out_dir, data);
      },
      py::arg("out_dir"), py::arg("dates"), py::arg("stock_codes"), py::arg("factor_names"),
      py::arg("exposures"), py::arg("benchmark_weights"), py::arg("market_cap") = py::none());

    m.def(
      "build_factor_input",
      [](const MFPtr& mf, const std::string& run_dir, const std::string& out_dir,
         const py::dict& benchmark_weights, const py::object& dates, const py::object& market_cap,
         const py::object& factor_names) {
          FactorInputOptions options;
          options.run_dir = run_dir;
          options.out_dir = out_dir;
          options.dates = py_dates(dates);
          options.factor_names = py_strings(factor_names);
          options.benchmark_weights = py_weights(benchmark_weights);
          if (!market_cap.is_none()) {
              options.has_market_cap = true;
              options.market_cap = py_weights(py::cast<py::dict>(market_cap));
          }
          auto summary = buildFactorInput(mf, options);
          py::dict result;
          result["dates"] = summary.dates;
          result["stocks"] = summary.stocks;
          result["factors"] = summary.factors;
          return result;
      },
      py::arg("mf"), py::arg("run_dir"), py::arg("out_dir"), py::arg("benchmark_weights"),
      py::arg("dates") = py::none(), py::arg("market_cap") = py::none(),
      py::arg("factor_names") = py::none());

    m.def(
      "build_factor_input_from_raw",
      [](const std::string& run_dir, const std::string& out_dir, const py::object& dates,
         const py::object& stock_codes, const py::object& factor_names, const py::dict& exposures,
         const py::dict& benchmark_weights, const py::object& market_cap) {
          FactorInputRaw raw;
          raw.dates = py_dates(dates);
          raw.stock_codes = py_strings(stock_codes);
          raw.factor_names = py_strings(factor_names);
          raw.exposures = py_raw_exposures(exposures);
          raw.benchmark_weights = py_weights(benchmark_weights);
          if (!market_cap.is_none()) {
              raw.has_market_cap = true;
              raw.market_cap = py_weights(py::cast<py::dict>(market_cap));
          }
          auto summary = buildFactorInputFromRaw(run_dir, out_dir, raw);
          py::dict result;
          result["dates"] = summary.dates;
          result["stocks"] = summary.stocks;
          result["factors"] = summary.factors;
          return result;
      },
      py::arg("run_dir"), py::arg("out_dir"), py::arg("dates"), py::arg("stock_codes"),
      py::arg("factor_names"), py::arg("exposures"), py::arg("benchmark_weights"),
      py::arg("market_cap") = py::none());
}

void export_analysis(py::module& m) {
    export_attribution(m);

    m.def("combinate_index", combinate_index, R"(combinate_index(seq)

    Get the index of the sequence combination; the length of the input sequence is at most 15, otherwise an exception is raised

    :param inds: an iterable object that can be indexed, such as a list or a tuple
    :return: return the combination index, which can be used to get the values at the corresponding index positions in the input
    :rtype: list)");

    m.def("combinate_ind", combinate_indicator, py::arg("inds"), py::arg("n") = 7,
          R"(combinate_ind(inds[, n=7])

    Combine the input indicator sequence, e.g. if the input is [ind1, ind2], the output is [EXIST(ind1,n), EXIST(ind2,n),
    EXIST(ind1,n)&EXIST(ind2,n)]

    :param list|tuple|seq inds: the indicator list to combine
    :param int n: the indicator exists within the n periods
    :return: the combined indicator list
    :rtype: list)");

    m.def("inner_combinate_ind_analysis", combinate_ind_analysis);
    m.def("inner_combinate_ind_analysis_with_block", combinate_ind_analysis_with_block);

    m.def("inner_analysis_sys_list", analysis_sys_list);

    m.def("find_optimal_system", find_optimal_system, py::arg("sys_list"), py::arg("stock"),
          py::arg("query"), py::arg("sort_key") = string(), py::arg("sort_mode") = 0);
    m.def("find_optimal_system_multi", find_optimal_system_multi, py::arg("sys_list"),
          py::arg("stock"), py::arg("query"), py::arg("sort_key") = string(),
          py::arg("sort_mode") = 0);
}
