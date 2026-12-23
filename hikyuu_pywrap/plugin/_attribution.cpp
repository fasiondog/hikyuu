/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-23
 *      Author: fasiondog
 */

#include <algorithm>
#include <cctype>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <string>
#include <system_error>

#include <pybind11/pybind11.h>

#include <hikyuu/analysis/attribution/Attribution.h>
#include <hikyuu/analysis/attribution/detail/AttributionDetail.h>
#include <hikyuu/analysis/attribution/detail/FactorInput.h>
#include "../pybind_utils.h"

namespace py = pybind11;

using namespace hku;
static void writeTextAtomically(const std::string& path, const std::string& content) {
    // Write beside the target and rename: a failed write leaves no half file
    std::filesystem::path target(path);
    if (target.has_parent_path()) {
        std::filesystem::create_directories(target.parent_path());
    }
    std::filesystem::path tmp(target);
    tmp += ".tmp";
    auto discardTmp = [&tmp] {
        std::error_code ignored;
        std::filesystem::remove(tmp, ignored);
    };
    {
        std::ofstream out(tmp, std::ios::binary);
        if (!out) {
            discardTmp();
            throw std::runtime_error("Cannot write attribution output: " + tmp.string());
        }
        out.write(content.data(), static_cast<std::streamsize>(content.size()));
        out.flush();
        if (!out.good()) {
            out.close();
            discardTmp();
            throw std::runtime_error("Cannot write attribution output: " + tmp.string());
        }
    }
    std::error_code ec;
#ifdef _WIN32
    std::filesystem::remove(target, ec);  // rename does not replace a file on windows
#endif
    std::filesystem::rename(tmp, target, ec);
    if (ec) {
        discardTmp();
        throw std::runtime_error("Cannot write attribution output: " + target.string());
    }
}

static py::object jsonLoads(const std::string& text) {
    return py::module_::import("json").attr("loads")(text);
}

static AttributionOptions makeOptions(const std::string& run_dir,
                                      const std::string& market_data_dir, int start_date,
                                      int end_date, const std::string& factor_input_dir,
                                      bool allow_intent_weight,
                                      const std::string& expect_params_hash,
                                      const std::string& price_source, int path_hold_days,
                                      int path_top_n) {
    AttributionOptions options;
    options.run_dir = run_dir;
    options.market_data_dir = market_data_dir;
    options.start_date = start_date;
    options.end_date = end_date;
    options.factor_input_dir = factor_input_dir;
    options.allow_intent_weight = allow_intent_weight;
    options.expect_params_hash = expect_params_hash;
    options.price_source = price_source;
    options.path_hold_days = path_hold_days;
    options.path_top_n = path_top_n;
    return options;
}

// Compute with the engine and stamp the run directory the numbers came from; a non-empty
// `out_dir` also writes the canonical archive from the same result (no second run)
static AttributionResult computeAndPersist(const AttributionOptions& options,
                                           const std::optional<std::string>& out_dir) {
    AttributionResult result = computeAttribution(options);
    result.run_dir = options.run_dir;
    if (out_dir && !out_dir->empty()) {
        writeCanonicalResult(result, *out_dir);
    }
    return result;
}

// Shared body of the two run_attribution entries: compute without the GIL, then write the
// requested deliverables once an out_dir is there
static AttributionResult runAndWrite(const AttributionOptions& options,
                                     const std::optional<std::string>& out_dir,
                                     const py::object& report, bool personal, bool evidence) {
    const std::string out = out_dir.value_or("");
    bool want_report = report.is_none() ? true : report.cast<bool>();
    bool want_deliverables = (!report.is_none() && report.cast<bool>()) || personal || evidence;
    AttributionResult result;
    {
        py::gil_scoped_release release;
        result = computeAndPersist(options, out_dir);
    }
    if (out.empty()) {
        if (want_deliverables) {
            throw py::value_error("run_attribution: out_dir is required to write the deliverables");
        }
        return result;
    }
    if (want_report) {
        writeAttributionReport(result.summary_json, out + "/report.txt");
    }
    if (personal) {
        writeAttributionPersonalReport(result.summary_json, out + "/report_personal.txt");
    }
    if (evidence) {
        writeTextAtomically(out + "/evidence_pack.json",
                            buildEvidencePack(result, options.run_dir));
    }
    return result;
}

// The report source: a computed result, a summary mapping or a summary.json path / output
// directory
static std::string attributionSourceText(const py::object& source) {
    if (py::isinstance<AttributionResult>(source)) {
        return source.attr("summary_json").cast<std::string>();
    }
    if (py::isinstance<py::dict>(source)) {
        py::object dumps = py::module_::import("json").attr("dumps");
        return dumps(source).cast<std::string>();
    }
    return py::module_::import("os").attr("fspath")(source).cast<std::string>();
}

// A computed result, or the options that produce one
static AttributionResult resolveResult(const py::object& source) {
    if (py::isinstance<AttributionResult>(source)) {
        return source.cast<AttributionResult>();
    }
    if (py::isinstance<AttributionOptions>(source)) {
        AttributionOptions options = source.cast<AttributionOptions>();
        py::gil_scoped_release release;
        return computeAndPersist(options, std::nullopt);
    }
    throw py::type_error("attribution: the source must be a result or options, not " +
                         std::string(py::str(py::type::of(source))));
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

void export_plugin_attribution(py::module& m) {
    // Mirrors the plugin's DL_PART_UNALLOCATED sentinel: a gap no cause record explains
    m.attr("PART_UNALLOCATED") = 12;
    py::class_<GateResult>(m, "GateResult")
      .def_readonly("id", &GateResult::id)
      .def_readonly("passed", &GateResult::passed)
      .def_readonly("reason", &GateResult::reason)
      .def(py::pickle([](const GateResult& g) { return py::make_tuple(g.id, g.passed, g.reason); },
                      [](py::tuple t) {
                          if (t.size() != 3) {
                              throw std::runtime_error("invalid attribution pickle state");
                          }
                          GateResult g;
                          g.id = t[0].cast<std::string>();
                          g.passed = t[1].cast<bool>();
                          g.reason = t[2].cast<std::string>();
                          return g;
                      }));

    py::class_<AttributionOptions>(m, "AttributionOptions")
      .def(py::init<>())
      .def(py::init([](const std::string& run_dir, const std::string& market_data_dir,
                       int start_date, int end_date, const std::string& factor_input_dir,
                       bool allow_intent_weight, const std::string& expect_params_hash,
                       const std::string& price_source, int path_hold_days, int path_top_n) {
               return makeOptions(run_dir, market_data_dir, start_date, end_date, factor_input_dir,
                                  allow_intent_weight, expect_params_hash, price_source,
                                  path_hold_days, path_top_n);
           }),
           py::arg("run_dir"), py::arg("market_data_dir") = "", py::arg("start_date") = 0,
           py::arg("end_date") = 0, py::arg("factor_input_dir") = "",
           py::arg("allow_intent_weight") = false, py::arg("expect_params_hash") = "",
           py::arg("price_source") = "auto", py::arg("path_hold_days") = 10,
           py::arg("path_top_n") = 50)
      .def_readwrite("run_dir", &AttributionOptions::run_dir)
      .def_readwrite("market_data_dir", &AttributionOptions::market_data_dir)
      .def_readwrite("price_source", &AttributionOptions::price_source)
      .def_readwrite("start_date", &AttributionOptions::start_date)
      .def_readwrite("end_date", &AttributionOptions::end_date)
      .def_readwrite("factor_input_dir", &AttributionOptions::factor_input_dir)
      .def_readwrite("allow_intent_weight", &AttributionOptions::allow_intent_weight)
      .def_readwrite("expect_params_hash", &AttributionOptions::expect_params_hash)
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
      .def_readonly("loss", &ExecAttributionRow::loss)
      .def(py::pickle(
        [](const ExecAttributionRow& r) {
            return py::make_tuple(r.stock_id, r.market_code, r.sys_sn, r.node_id, r.part, r.event,
                                  r.reason, r.side, r.loss);
        },
        [](py::tuple t) {
            if (t.size() != 9) {
                throw std::runtime_error("invalid attribution pickle state");
            }
            ExecAttributionRow r;
            r.stock_id = t[0].cast<uint32_t>();
            r.market_code = t[1].cast<std::string>();
            r.sys_sn = t[2].cast<uint64_t>();
            r.node_id = t[3].cast<uint32_t>();
            r.part = t[4].cast<uint16_t>();
            r.event = t[5].cast<uint16_t>();
            r.reason = t[6].cast<uint16_t>();
            r.side = t[7].cast<uint8_t>();
            r.loss = t[8].cast<double>();
            return r;
        }));

    py::class_<NodePartRow>(m, "NodePartRow")
      .def_readonly("node_id", &NodePartRow::node_id)
      .def_readonly("parent_id", &NodePartRow::parent_id)
      .def_readonly("mode", &NodePartRow::mode)
      .def_readonly("part", &NodePartRow::part)
      .def_readonly("loss", &NodePartRow::loss)
      .def(py::pickle(
        [](const NodePartRow& r) {
            return py::make_tuple(r.node_id, r.parent_id, r.mode, r.part, r.loss);
        },
        [](py::tuple t) {
            if (t.size() != 5) {
                throw std::runtime_error("invalid attribution pickle state");
            }
            NodePartRow r;
            r.node_id = t[0].cast<uint32_t>();
            r.parent_id = t[1].cast<uint32_t>();
            r.mode = t[2].cast<uint8_t>();
            r.part = t[3].cast<uint16_t>();
            r.loss = t[4].cast<double>();
            return r;
        }));

    py::class_<FactorAttributionRow>(m, "FactorAttributionRow")
      .def_readonly("node_id", &FactorAttributionRow::node_id)
      .def_readonly("factor_id", &FactorAttributionRow::factor_id)
      .def_readonly("factor_name", &FactorAttributionRow::factor_name)
      .def_readonly("exposure", &FactorAttributionRow::exposure)
      .def_readonly("contribution", &FactorAttributionRow::contribution)
      .def_readonly("static_contribution", &FactorAttributionRow::static_contribution)
      .def_readonly("timing_contribution", &FactorAttributionRow::timing_contribution)
      .def(py::pickle(
        [](const FactorAttributionRow& r) {
            return py::make_tuple(r.node_id, r.factor_id, r.factor_name, r.exposure, r.contribution,
                                  r.static_contribution, r.timing_contribution);
        },
        [](py::tuple t) {
            if (t.size() != 7) {
                throw std::runtime_error("invalid attribution pickle state");
            }
            FactorAttributionRow r;
            r.node_id = t[0].cast<uint32_t>();
            r.factor_id = t[1].cast<uint16_t>();
            r.factor_name = t[2].cast<std::string>();
            r.exposure = t[3].cast<double>();
            r.contribution = t[4].cast<double>();
            r.static_contribution = t[5].cast<double>();
            r.timing_contribution = t[6].cast<double>();
            return r;
        }));

    py::class_<SpecificAttributionRow>(m, "SpecificAttributionRow")
      .def_readonly("node_id", &SpecificAttributionRow::node_id)
      .def_readonly("contribution", &SpecificAttributionRow::contribution)
      .def(py::pickle(
        [](const SpecificAttributionRow& r) { return py::make_tuple(r.node_id, r.contribution); },
        [](py::tuple t) {
            if (t.size() != 2) {
                throw std::runtime_error("invalid attribution pickle state");
            }
            SpecificAttributionRow r;
            r.node_id = t[0].cast<uint32_t>();
            r.contribution = t[1].cast<double>();
            return r;
        }));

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
      .def_readonly("notional", &PathAttributionRow::notional)
      .def(py::pickle(
        [](const PathAttributionRow& r) {
            return py::make_tuple(r.stock_id, r.market_code, r.node_id, r.part, r.exit_date,
                                  r.exit_qty, r.exit_price, r.horizon_date, r.horizon_price,
                                  r.opportunity, r.notional);
        },
        [](py::tuple t) {
            if (t.size() != 11) {
                throw std::runtime_error("invalid attribution pickle state");
            }
            PathAttributionRow r;
            r.stock_id = t[0].cast<uint32_t>();
            r.market_code = t[1].cast<std::string>();
            r.node_id = t[2].cast<uint32_t>();
            r.part = t[3].cast<uint16_t>();
            r.exit_date = t[4].cast<int>();
            r.exit_qty = t[5].cast<int32_t>();
            r.exit_price = t[6].cast<double>();
            r.horizon_date = t[7].cast<int>();
            r.horizon_price = t[8].cast<double>();
            r.opportunity = t[9].cast<double>();
            r.notional = t[10].cast<double>();
            return r;
        }));

    py::class_<DrillFilter>(m, "DrillFilter")
      .def(py::init<>())
      .def(py::init([](const std::string& segment, uint32_t node_id, uint16_t part, uint16_t reason,
                       uint32_t stock_id, const std::string& factor_name, int date_start,
                       int date_end, int max_rows) {
               DrillFilter filter;
               filter.segment = segment;
               filter.node_id = node_id;
               filter.part = part;
               filter.reason = reason;
               filter.stock_id = stock_id;
               filter.factor_name = factor_name;
               filter.date_start = date_start;
               filter.date_end = date_end;
               filter.max_rows = max_rows;
               return filter;
           }),
           py::arg("segment") = "", py::arg("node_id") = 0, py::arg("part") = 0xFFFF,
           py::arg("reason") = 0xFFFF, py::arg("stock_id") = 0, py::arg("factor_name") = "",
           py::arg("date_start") = 0, py::arg("date_end") = 0, py::arg("max_rows") = 100)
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
      .def_readonly("share", &RiskAttributionRow::share)
      .def(py::pickle(
        [](const RiskAttributionRow& r) {
            return py::make_tuple(r.factor_id, r.factor_name, r.contribution, r.share);
        },
        [](py::tuple t) {
            if (t.size() != 4) {
                throw std::runtime_error("invalid attribution pickle state");
            }
            RiskAttributionRow r;
            r.factor_id = t[0].cast<uint16_t>();
            r.factor_name = t[1].cast<std::string>();
            r.contribution = t[2].cast<double>();
            r.share = t[3].cast<double>();
            return r;
        }));

    py::class_<FactorDiagnostics>(m, "FactorDiagnostics")
      .def_readonly("factor_names", &FactorDiagnostics::factor_names)
      .def_readonly("vif", &FactorDiagnostics::vif)
      .def_readonly("vif_max", &FactorDiagnostics::vif_max)
      .def_readonly("collinear", &FactorDiagnostics::collinear)
      .def_readonly("weighting", &FactorDiagnostics::weighting)
      .def_readonly("correlation", &FactorDiagnostics::correlation)
      .def_readonly("correlation_raw", &FactorDiagnostics::correlation_raw)
      .def(py::pickle(
        [](const FactorDiagnostics& r) {
            return py::make_tuple(r.factor_names, r.vif, r.vif_max, r.collinear, r.weighting,
                                  r.correlation, r.correlation_raw);
        },
        [](py::tuple t) {
            if (t.size() != 7) {
                throw std::runtime_error("invalid attribution pickle state");
            }
            FactorDiagnostics r;
            r.factor_names = t[0].cast<std::vector<std::string>>();
            r.vif = t[1].cast<std::vector<double>>();
            r.vif_max = t[2].cast<double>();
            r.collinear = t[3].cast<bool>();
            r.weighting = t[4].cast<std::string>();
            r.correlation = t[5].cast<std::vector<std::vector<double>>>();
            r.correlation_raw = t[6].cast<std::vector<std::vector<double>>>();
            return r;
        }));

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
      .def_readonly("net_effect", &RebalanceBatchRow::net_effect)
      .def(py::pickle(
        [](const RebalanceBatchRow& r) {
            return py::make_tuple(r.date, r.node_id, r.trigger, r.source, r.trades, r.turnover,
                                  r.cost, r.cost_bp, r.target_change, r.gap_notional, r.unfinished,
                                  r.cost_pp, r.gap_loss, py::cast(r.l5_effect),
                                  py::cast(r.net_effect));
        },
        [](py::tuple t) {
            if (t.size() != 15) {
                throw std::runtime_error("invalid attribution pickle state");
            }
            RebalanceBatchRow r;
            r.date = t[0].cast<int>();
            r.node_id = t[1].cast<uint32_t>();
            r.trigger = t[2].cast<uint16_t>();
            r.source = t[3].cast<uint8_t>();
            r.trades = t[4].cast<int>();
            r.turnover = t[5].cast<double>();
            r.cost = t[6].cast<double>();
            r.cost_bp = t[7].cast<double>();
            r.target_change = t[8].cast<double>();
            r.gap_notional = t[9].cast<double>();
            r.unfinished = t[10].cast<double>();
            r.cost_pp = t[11].cast<double>();
            r.gap_loss = t[12].cast<double>();
            r.l5_effect = t[13].cast<std::optional<double>>();
            r.net_effect = t[14].cast<std::optional<double>>();
            return r;
        }));

    py::class_<PartStabilityRow>(m, "PartStabilityRow")
      .def_readonly("part", &PartStabilityRow::part)
      .def_readonly("loss", &PartStabilityRow::loss)
      .def_readonly("share", &PartStabilityRow::share)
      .def_property_readonly("shapley_share",
                             [](const PartStabilityRow& r) {
                                 // NaN marks "not computable"; python callers expect None
                                 return std::isfinite(r.shapley_share) ? py::cast(r.shapley_share)
                                                                       : py::none();
                             })
      .def(py::pickle(
        [](const PartStabilityRow& r) {
            return py::make_tuple(r.part, r.loss, r.share, r.shapley_share);
        },
        [](py::tuple t) {
            if (t.size() != 4) {
                throw std::runtime_error("invalid attribution pickle state");
            }
            PartStabilityRow r;
            r.part = t[0].cast<uint16_t>();
            r.loss = t[1].cast<double>();
            r.share = t[2].cast<double>();
            r.shapley_share = t[3].cast<double>();
            return r;
        }));

    py::class_<PartStability>(m, "PartStability")
      .def_readonly("rows", &PartStability::rows)
      .def_readonly("gap", &PartStability::gap)
      .def_readonly("sortable", &PartStability::sortable)
      .def_readonly("shapley_available", &PartStability::shapley_available)
      .def_readonly("shapley_days", &PartStability::shapley_days)
      .def_readonly("excluded_chains", &PartStability::excluded_chains)
      .def_readonly("untried_chains", &PartStability::untried_chains)
      .def_readonly("leader_covered", &PartStability::leader_covered)
      .def_readonly("flipped", &PartStability::flipped)
      .def(py::pickle(
        [](const PartStability& r) {
            return py::make_tuple(r.rows, r.gap, r.sortable, r.shapley_available, r.shapley_days,
                                  r.excluded_chains, r.untried_chains, r.leader_covered, r.flipped);
        },
        [](py::tuple t) {
            if (t.size() != 9) {
                throw std::runtime_error("invalid attribution pickle state");
            }
            PartStability r;
            r.rows = t[0].cast<std::vector<PartStabilityRow>>();
            r.gap = t[1].cast<double>();
            r.sortable = t[2].cast<bool>();
            r.shapley_available = t[3].cast<bool>();
            r.shapley_days = t[4].cast<int>();
            r.excluded_chains = t[5].cast<int>();
            r.untried_chains = t[6].cast<int>();
            r.leader_covered = t[7].cast<bool>();
            r.flipped = t[8].cast<bool>();
            return r;
        }));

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
      .def_readonly("account_cost_share", &LossTiers::account_cost_share)
      .def(py::pickle(
        [](const LossTiers& r) {
            return py::make_tuple(r.rule_given, r.node_adjustable, r.part_adjustable, r.gate_reject,
                                  r.unallocated, r.account_cost, r.rule_given_share,
                                  r.node_adjustable_share, r.part_adjustable_share,
                                  r.gate_reject_share, r.unallocated_share, r.account_cost_share);
        },
        [](py::tuple t) {
            if (t.size() != 12) {
                throw std::runtime_error("invalid attribution pickle state");
            }
            LossTiers r;
            r.rule_given = t[0].cast<double>();
            r.node_adjustable = t[1].cast<double>();
            r.part_adjustable = t[2].cast<double>();
            r.gate_reject = t[3].cast<double>();
            r.unallocated = t[4].cast<double>();
            r.account_cost = t[5].cast<double>();
            r.rule_given_share = t[6].cast<double>();
            r.node_adjustable_share = t[7].cast<double>();
            r.part_adjustable_share = t[8].cast<double>();
            r.gate_reject_share = t[9].cast<double>();
            r.unallocated_share = t[10].cast<double>();
            r.account_cost_share = t[11].cast<double>();
            return r;
        }));

    py::class_<AttributionResult>(m, "AttributionResult")
      .def(py::init([](const std::string& run_id) {
               AttributionResult r;
               r.run_id = run_id;
               return r;
           }),
           py::arg("run_id") = "")
      .def_readonly("run_id", &AttributionResult::run_id)
      .def_readonly("run_dir", &AttributionResult::run_dir)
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
      .def_property_readonly(
        "factor_diagnostics",
        [](const AttributionResult& r) { return attributionDetail(r).factor_diagnostics; })
      .def(
        "drill",
        [](const AttributionResult& r, const DrillFilter& filter) {
            if (!r.detail) {
                throw py::value_error("the result carries no row detail");
            }
            return drillAttribution(r, filter);
        },
        py::arg("filter"))
      .def("render_report",
           [](const AttributionResult& r) { return renderAttributionReport(r.summary_json); })
      .def(
        "write_report",
        [](const AttributionResult& r, const std::string& path) {
            writeAttributionReport(r.summary_json, path);
        },
        py::arg("path"))
      .def(
        "render_personal_report",
        [](const AttributionResult& r) { return renderAttributionPersonalReport(r.summary_json); })
      .def(
        "write_personal_report",
        [](const AttributionResult& r, const std::string& path) {
            writeAttributionPersonalReport(r.summary_json, path);
        },
        py::arg("path"))
      .def("evidence_pack",
           [](const AttributionResult& r) { return jsonLoads(buildEvidencePack(r, r.run_dir)); })
      .def(
        "write_evidence_pack",
        [](const AttributionResult& r, const std::string& out_dir) {
            std::string path = out_dir + "/evidence_pack.json";
            writeTextAtomically(path, buildEvidencePack(r, r.run_dir));
            return path;
        },
        py::arg("out_dir"))
      .def(py::pickle(
        [](const AttributionResult& r) {
            py::object detail_state = py::none();
            if (r.detail) {
                py::dict d;
                d["risk_rows"] = py::cast(r.detail->risk_rows);
                d["exec_rows"] = py::cast(r.detail->exec_rows);
                d["node_rows"] = py::cast(r.detail->node_rows);
                d["factor_rows"] = py::cast(r.detail->factor_rows);
                d["specific_rows"] = py::cast(r.detail->specific_rows);
                d["path_rows"] = py::cast(r.detail->path_rows);
                d["rebalance_rows"] = py::cast(r.detail->rebalance_rows);
                d["part_stability"] = py::cast(r.detail->part_stability);
                d["loss_tiers"] = py::cast(r.detail->loss_tiers);
                d["factor_diagnostics"] = py::cast(r.detail->factor_diagnostics);
                detail_state = d;
            }
            return py::make_tuple(
              r.run_id, r.run_dir, r.period_start, r.period_end, py::cast(r.actual_excess),
              py::cast(r.factor_contribution), py::cast(r.specific_return), r.execution_loss,
              py::cast(r.residual), r.closed, r.weight_basis, r.price_gap_share, r.rows_consistent,
              py::cast(r.risk_total), r.trading_days, r.path_exit_total, r.path_fill_unavailable,
              r.path_horizon_unavailable, py::cast(r.gates), py::cast(r.caveats), r.summary_json,
              detail_state);
        },
        [](py::tuple t) {
            if (t.size() != 22) {
                throw std::runtime_error("invalid attribution result state");
            }
            AttributionResult r;
            r.run_id = t[0].cast<std::string>();
            r.run_dir = t[1].cast<std::string>();
            r.period_start = t[2].cast<int>();
            r.period_end = t[3].cast<int>();
            r.actual_excess = t[4].cast<std::optional<double>>();
            r.factor_contribution = t[5].cast<std::optional<double>>();
            r.specific_return = t[6].cast<std::optional<double>>();
            r.execution_loss = t[7].cast<double>();
            r.residual = t[8].cast<std::optional<double>>();
            r.closed = t[9].cast<bool>();
            r.weight_basis = t[10].cast<std::string>();
            r.price_gap_share = t[11].cast<double>();
            r.rows_consistent = t[12].cast<bool>();
            r.risk_total = t[13].cast<std::optional<double>>();
            r.trading_days = t[14].cast<int>();
            r.path_exit_total = t[15].cast<int>();
            r.path_fill_unavailable = t[16].cast<int>();
            r.path_horizon_unavailable = t[17].cast<int>();
            r.gates = t[18].cast<std::map<std::string, GateResult>>();
            r.caveats = t[19].cast<std::vector<std::string>>();
            r.summary_json = t[20].cast<std::string>();
            if (!t[21].is_none()) {
                py::dict d = t[21].cast<py::dict>();
                auto detail = std::make_shared<AttributionDetail>();
                detail->risk_rows = d["risk_rows"].cast<std::vector<RiskAttributionRow>>();
                detail->exec_rows = d["exec_rows"].cast<std::vector<ExecAttributionRow>>();
                detail->node_rows = d["node_rows"].cast<std::vector<NodePartRow>>();
                detail->factor_rows = d["factor_rows"].cast<std::vector<FactorAttributionRow>>();
                detail->specific_rows =
                  d["specific_rows"].cast<std::vector<SpecificAttributionRow>>();
                detail->path_rows = d["path_rows"].cast<std::vector<PathAttributionRow>>();
                detail->rebalance_rows = d["rebalance_rows"].cast<std::vector<RebalanceBatchRow>>();
                detail->part_stability = d["part_stability"].cast<std::optional<PartStability>>();
                detail->loss_tiers = d["loss_tiers"].cast<std::optional<LossTiers>>();
                detail->factor_diagnostics =
                  d["factor_diagnostics"].cast<std::optional<FactorDiagnostics>>();
                r.detail = detail;
            }
            return r;
        }));

    // The engine is pure C++: release the GIL while it works. `out_dir` non-empty also
    // writes the canonical archive from the same result (no second run)
    m.def(
      "compute_attribution",
      [](const AttributionOptions& options, const std::optional<std::string>& out_dir) {
          return computeAndPersist(options, out_dir);
      },
      py::arg("options"), py::arg("out_dir") = py::none(),
      py::call_guard<py::gil_scoped_release>());

    // The same engine entry with the options expanded into named arguments
    m.def(
      "compute_attribution",
      [](const std::string& run_dir, const std::string& market_data_dir, int start_date,
         int end_date, const std::string& factor_input_dir, bool allow_intent_weight,
         const std::string& expect_params_hash, const std::string& price_source, int path_hold_days,
         int path_top_n, const std::optional<std::string>& out_dir) {
          return computeAndPersist(
            makeOptions(run_dir, market_data_dir, start_date, end_date, factor_input_dir,
                        allow_intent_weight, expect_params_hash, price_source, path_hold_days,
                        path_top_n),
            out_dir);
      },
      py::arg("run_dir"), py::arg("market_data_dir") = "", py::arg("start_date") = 0,
      py::arg("end_date") = 0, py::arg("factor_input_dir") = "",
      py::arg("allow_intent_weight") = false, py::arg("expect_params_hash") = "",
      py::arg("price_source") = "auto", py::arg("path_hold_days") = 10, py::arg("path_top_n") = 50,
      py::arg("out_dir") = py::none(), py::call_guard<py::gil_scoped_release>());

    // One entry for the whole deliverable set: compute, the canonical archive and optionally
    // the report, the personal report and the evidence pack
    m.def(
      "run_attribution",
      [](const AttributionOptions& options, const std::optional<std::string>& out_dir,
         py::object report, bool personal,
         bool evidence) { return runAndWrite(options, out_dir, report, personal, evidence); },
      py::arg("options"), py::arg("out_dir") = py::none(), py::arg("report") = py::none(),
      py::arg("personal") = false, py::arg("evidence") = false);

    // The same entry with the run described by name; registered last so the positional
    // run_dir form wins over the options-object overload
    m.def(
      "run_attribution",
      [](const std::string& run_dir, const std::string& market_data_dir, int start_date,
         int end_date, const std::string& factor_input_dir, bool allow_intent_weight,
         const std::string& expect_params_hash, const std::string& price_source, int path_hold_days,
         int path_top_n, const std::optional<std::string>& out_dir, py::object report,
         bool personal, bool evidence) {
          return runAndWrite(makeOptions(run_dir, market_data_dir, start_date, end_date,
                                         factor_input_dir, allow_intent_weight, expect_params_hash,
                                         price_source, path_hold_days, path_top_n),
                             out_dir, report, personal, evidence);
      },
      py::arg("run_dir"), py::arg("market_data_dir") = "", py::arg("start_date") = 0,
      py::arg("end_date") = 0, py::arg("factor_input_dir") = "",
      py::arg("allow_intent_weight") = false, py::arg("expect_params_hash") = "",
      py::arg("price_source") = "auto", py::arg("path_hold_days") = 10, py::arg("path_top_n") = 50,
      py::arg("out_dir") = py::none(), py::arg("report") = py::none(), py::arg("personal") = false,
      py::arg("evidence") = false);

    // The report renderer is canonical-only C++: `source` is a computed result, a summary
    // mapping or a summary.json path / output directory
    m.def(
      "render_report",
      [](const py::object& source) {
          return renderAttributionReport(attributionSourceText(source));
      },
      py::arg("source"));
    m.def(
      "write_report",
      [](const py::object& source, const std::string& path) {
          writeAttributionReport(attributionSourceText(source), path);
      },
      py::arg("source"), py::arg("path"));
    m.def(
      "render_personal_report",
      [](const py::object& source) {
          return renderAttributionPersonalReport(attributionSourceText(source));
      },
      py::arg("source"));
    m.def(
      "write_personal_report",
      [](const py::object& source, const std::string& path) {
          writeAttributionPersonalReport(attributionSourceText(source), path);
      },
      py::arg("source"), py::arg("path"));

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
      // The absent side of an added/removed row reads as None, like the null the JSON emits
      // there; the struct itself keeps 0.0
      .def_property_readonly("old_qty",
                             [](const TradeChange& c) {
                                 return c.kind == "added" ? py::object(py::none())
                                                          : py::cast(c.old_qty);
                             })
      .def_property_readonly("new_qty",
                             [](const TradeChange& c) {
                                 return c.kind == "removed" ? py::object(py::none())
                                                            : py::cast(c.new_qty);
                             })
      .def_property_readonly("old_price",
                             [](const TradeChange& c) {
                                 return c.kind == "added" ? py::object(py::none())
                                                          : py::cast(c.old_price);
                             })
      .def_property_readonly("new_price",
                             [](const TradeChange& c) {
                                 return c.kind == "removed" ? py::object(py::none())
                                                            : py::cast(c.new_price);
                             })
      .def_property_readonly("old_cost",
                             [](const TradeChange& c) {
                                 return c.kind == "added" ? py::object(py::none())
                                                          : py::cast(c.old_cost);
                             })
      .def_property_readonly("new_cost", [](const TradeChange& c) {
          return c.kind == "removed" ? py::object(py::none()) : py::cast(c.new_cost);
      });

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

    // Reading two run directories blocks: release the GIL so a batch of comparisons does not
    // stall other threads. `out_dir` non-empty also writes run_diff.json
    m.def(
      "diff_runs",
      [](const std::string& run_a, const std::string& run_b,
         const std::optional<std::string>& out_dir) {
          auto diff = diffRuns(run_a, run_b);
          if (out_dir && !out_dir->empty()) {
              writeTextAtomically(*out_dir + "/run_diff.json", diff.json);
          }
          return diff;
      },
      py::arg("run_a"), py::arg("run_b"), py::arg("out_dir") = py::none(),
      py::call_guard<py::gil_scoped_release>());

    m.def(
      "drill",
      [](const AttributionResult& result, const DrillFilter& filter) {
          // API-level refusal, not an engine failure: the contract is ValueError
          if (!result.detail) {
              throw py::value_error("the result carries no row detail");
          }
          return drillAttribution(result, filter);
      },
      py::arg("result"), py::arg("filter"));

    // Same pack as build_evidence_pack_from_canonical; `source` is a result or the options
    // that produce one
    m.def(
      "build_evidence_pack",
      [](const py::object& source) {
          AttributionResult result = resolveResult(source);
          return jsonLoads(buildEvidencePack(result, result.run_dir));
      },
      py::arg("source"));
    m.def(
      "build_evidence_pack_from_canonical",
      [](const std::string& run_dir, const std::string& canonical_dir) {
          return jsonLoads(buildEvidencePackFromCanonical(run_dir, canonical_dir));
      },
      py::arg("run_dir"), py::arg("canonical_dir"));
    m.def(
      "write_evidence_pack",
      [](const py::object& source, const std::string& out_dir) {
          AttributionResult result = resolveResult(source);
          std::string path = out_dir + "/evidence_pack.json";
          writeTextAtomically(path, buildEvidencePack(result, result.run_dir));
          return path;
      },
      py::arg("source"), py::arg("out_dir"));
    m.def(
      "validate_narrative",
      [](const std::string& text, const py::object& pack, const std::string& lang) {
          py::object dumps = py::module_::import("json").attr("dumps");
          std::string verdict = validateNarrative(text, dumps(pack).cast<std::string>(), lang);
          return jsonLoads(verdict);
      },
      py::arg("text"), py::arg("pack"), py::arg("lang") = "auto");

    // The pack JSON is serialized on the python side (the same form as the evidence pack);
    // the binding only forwards it to the plugin, which fills the template.
    m.def(
      "compose_narrative_prompt",
      [](const std::string& pack_json, const std::string& lang) {
          return composeNarrativePrompt(pack_json, lang);
      },
      py::arg("pack_json"), py::arg("lang"));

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
