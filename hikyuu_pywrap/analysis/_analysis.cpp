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

void export_analysis(py::module& m) {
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
