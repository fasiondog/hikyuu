/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-10-17
 *      Author: fasiondog
 */

#include <hikyuu/misc.h>
#include <hikyuu/utilities/thread/algorithm.h>
#include <pybind11/numpy.h>
#include <algorithm>
#include <atomic>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <optional>
#include <unordered_map>
#include "gil_policy.h"
#include "pybind_utils.h"

using namespace hku;
namespace py = pybind11;

static vector<SystemCurve> run_sys_curves(const SystemList& sys_list, const KQuery& query,
                                          bool reset, bool reset_all) {
    bool pure_cpp = !sys_list_has_python_part(sys_list);
    ScopeGilRelease gil(pure_cpp);
    return parallel_run_sys_curves(sys_list, query, reset, reset_all);
}

// The dispatch of the global pool costs several microseconds; keep the row-copy loops serial
// until the total copied rows can amortize it (measured break-even ~1e5 rows)
static size_t system_fill_threshold(size_t systems, size_t total_rows) {
    const size_t avg_rows = systems > 0 ? total_rows / systems : 0;
    return std::max<size_t>(2, 100000 / std::max<size_t>(1, avg_rows));
}

struct WideLayout {
    vector<Datetime> dates;
    bool same_dates{false};
};

static WideLayout build_wide_layout(const vector<SystemCurve>& result) {
    WideLayout layout;
    const vector<Datetime>* base = nullptr;
    for (const auto& item : result) {
        if (!item.dates.empty()) {
            base = &item.dates;
            break;
        }
    }
    if (!base) {
        return layout;
    }
    // One comparison covers base->size() elements; keep serial until the total compared elements
    // can amortize the dispatch (measured break-even ~2e5 elements)
    const size_t threshold = std::max<size_t>(2, 200000 / std::max<size_t>(1, base->size()));
    std::atomic<bool> same_flag{true};
    global_parallel_for_index_void(
      0, result.size(),
      [&](size_t i) {
          if (same_flag.load(std::memory_order_relaxed) && result[i].dates != *base) {
              same_flag.store(false, std::memory_order_relaxed);
          }
      },
      threshold);
    if (same_flag.load()) {
        layout.dates = *base;
        layout.same_dates = true;
        return layout;
    }
    size_t total = 0;
    for (const auto& item : result) {
        total += item.dates.size();
    }
    layout.dates.reserve(total);
    for (const auto& item : result) {
        layout.dates.insert(layout.dates.end(), item.dates.begin(), item.dates.end());
    }
    std::sort(layout.dates.begin(), layout.dates.end());
    layout.dates.erase(std::unique(layout.dates.begin(), layout.dates.end()), layout.dates.end());
    return layout;
}

// out is laid out by row, each row has row_stride doubles and holds one total_assets value per
// system; missing dates must already be initialized to NaN by the caller.
void fill_wide_values(const vector<SystemCurve>& result, const WideLayout& layout, double* out,
                      size_t row_stride) {
    const size_t n_sys = result.size();
    const size_t n_dates = layout.dates.size();
    if (n_sys == 0 || n_dates == 0) {
        return;
    }

    constexpr size_t BLOCK = 64;
    const size_t n_blocks = (n_sys + BLOCK - 1) / BLOCK;

    if (layout.same_dates) {
        auto fill_block = [&](size_t block) {
            const size_t i0 = block * BLOCK;
            const size_t i1 = std::min(n_sys, i0 + BLOCK);
            for (size_t j = 0; j < n_dates; ++j) {
                double* row = out + j * row_stride;
                for (size_t i = i0; i < i1; ++i) {
                    row[i] = result[i].total_assets[j];
                }
            }
        };
        global_parallel_for_index_void(0, n_blocks, fill_block);
        return;
    }

    auto fill_system_block = [&](size_t block) {
        const size_t i0 = block * BLOCK;
        const size_t i1 = std::min(n_sys, i0 + BLOCK);
        for (size_t i = i0; i < i1; ++i) {
            const auto& dates = result[i].dates;
            const auto& assets = result[i].total_assets;
            size_t row = 0;
            for (size_t j = 0; j < dates.size(); ++j) {
                const Datetime& d = dates[j];
                while (row < n_dates && layout.dates[row] < d) {
                    ++row;
                }
                if (row == n_dates) {
                    break;
                }
                if (layout.dates[row] == d) {
                    out[row * row_stride + i] = assets[j];
                }
            }
        }
    };
    global_parallel_for_index_void(0, n_blocks, fill_system_block);
}

void export_misc(py::module& m) {
    m.def(
      "parallel_run_sys",
      [](const SystemList& sys_list, const KQuery& query, bool reset, bool reset_all) {
          bool pure_cpp = !sys_list_has_python_part(sys_list);
          vector<FundsList> result;
          {
              ScopeGilRelease gil(pure_cpp);
              result = parallel_run_sys(sys_list, query, reset, reset_all);
          }
          return result;
      },
      py::arg("sys_list"), py::arg("query"), py::arg("reset") = false, py::arg("reset_all") = false,
      R"(parallel_run_sys(sys_list, query[, reset=False, reset_all=False])

  Run multiple systems or portfolios (e.g. PF_Simple) in parallel, and return a list of FundsList, the assets of each account (within the query time range)

  :param sys_list: the system or portfolio list
  :param query: the query condition
  :param bool reset: whether to reset according to the sharing attributes of the system parts before executing
  :param bool reset_all: forcibly reset all the parts

  Note: returning the full FundsList converts every daily record into a Python object, which is
  expensive for large batches. If you only need each account's daily total assets curve, prefer
  parallel_run_sys_np (a single numpy structured array) or parallel_run_sys_df (a single pandas
  DataFrame), which avoid per-record Python objects.

  The GIL is released during execution.)");

    m.def(
      "parallel_run_sys_np",
      [](const SystemList& sys_list, const KQuery& query, bool reset, bool reset_all, bool wide) {
          vector<SystemCurve> result = run_sys_curves(sys_list, query, reset, reset_all);
          if (wide) {
              WideLayout layout;
              {
                  ScopeGilRelease gil(true);
                  layout = build_wide_layout(result);
              }
              const size_t n_dates = layout.dates.size();
              const size_t n_sys = result.size();
              py::list fields;
              fields.append(py::make_tuple("datetime", "datetime64[ms]"));
              fields.append(py::make_tuple("total_assets", "d", py::make_tuple(n_sys)));
              py::dtype dtype = py::dtype::from_args(fields);
              if (n_dates == 0) {
                  return py::array(dtype, 0);
              }
              const size_t row_bytes = sizeof(int64_t) + n_sys * sizeof(double);
              char* buffer = static_cast<char*>(std::malloc(n_dates * row_bytes));
              HKU_CHECK(buffer != nullptr, "parallel_run_sys_np: malloc failed!");
              {
                  ScopeGilRelease gil(true);
                  for (size_t r = 0; r < n_dates; ++r) {
                      int64_t ts = layout.dates[r].timestamp() / 1000LL;
                      std::memcpy(buffer + r * row_bytes, &ts, sizeof(ts));
                      if (!layout.same_dates) {
                          double* row_assets =
                            reinterpret_cast<double*>(buffer + r * row_bytes + sizeof(int64_t));
                          std::fill(row_assets, row_assets + n_sys,
                                    std::numeric_limits<double>::quiet_NaN());
                      }
                  }
                  double* first_assets = reinterpret_cast<double*>(buffer + sizeof(int64_t));
                  fill_wide_values(result, layout, first_assets, n_sys + 1);
              }
              return py::array(dtype, n_dates, buffer,
                               py::capsule(buffer, [](void* p) { std::free(p); }));
          }

          vector<size_t> offsets(result.size() + 1, 0);
          for (size_t i = 0; i < result.size(); ++i) {
              offsets[i + 1] = offsets[i] + result[i].total_assets.size();
          }
          const size_t total_rows = offsets.back();
          py::dtype dtype =
            py::dtype(vector_to_python_list<string>({"datetime", "total_assets", "system_index"}),
                      vector_to_python_list<string>({"datetime64[ms]", "d", "i"}),
                      vector_to_python_list<int64_t>({0, 8, 16}), 24);
          if (total_rows == 0) {
              return py::array(dtype, 0);
          }
          struct alignas(8) RawData {
              int64_t datetime;
              double total_assets;
              int32_t system_index;
              int32_t reserved;
          };
          static_assert(sizeof(RawData) == 24, "unexpected RawData size");
          RawData* data = static_cast<RawData*>(std::malloc(total_rows * sizeof(RawData)));
          HKU_CHECK(data != nullptr, "parallel_run_sys_np: malloc failed!");
          auto fill_system = [&](size_t i) {
              size_t pos = offsets[i];
              const auto& dates = result[i].dates;
              const auto& assets = result[i].total_assets;
              const size_t total = assets.size();
              for (size_t j = 0; j < total; ++j) {
                  data[pos].datetime = dates[j].timestamp() / 1000LL;
                  data[pos].total_assets = assets[j];
                  data[pos].system_index = static_cast<int32_t>(i);
                  data[pos].reserved = 0;
                  ++pos;
              }
          };
          {
              ScopeGilRelease gil(true);
              global_parallel_for_index_void(0, result.size(), fill_system,
                                             system_fill_threshold(result.size(), total_rows));
          }
          return py::array(dtype, total_rows, data,
                           py::capsule(data, [](void* p) { std::free(p); }));
      },
      py::arg("sys_list"), py::arg("query"), py::arg("reset") = false, py::arg("reset_all") = false,
      py::arg("wide") = false,
      R"(parallel_run_sys_np(sys_list, query[, reset=False, reset_all=False, wide=False]) -> np.ndarray

  Run multiple systems in parallel, and return all accounts' daily total assets curves as one 1-D
  structured numpy array.

  When ``wide`` is False (default), the fields are ``datetime`` (datetime64[ms]),
  ``total_assets`` (float64) and ``system_index`` (int32, index into sys_list), ordered by the
  input system list and then date.

  When ``wide`` is True, the array has one row per date (the sorted union of all dates) with
  fields ``datetime`` (datetime64[ms]) and ``total_assets`` (float64, shape ``(len(sys_list),)``,
  columns ordered by sys_list); missing dates are NaN.

  :param sys_list: the system or portfolio list
  :param query: the query condition
  :param bool reset: whether to reset according to the sharing attributes of the system parts before executing
  :param bool reset_all: forcibly reset all the parts
  :param bool wide: return the wide format instead of the long format

  The GIL is released during execution.)");

    m.def(
      "parallel_run_sys_df",
      [](const SystemList& sys_list, const KQuery& query, bool reset, bool reset_all, bool wide) {
          vector<SystemCurve> result = run_sys_curves(sys_list, query, reset, reset_all);
          size_t total_rows = 0;
          for (const auto& item : result) {
              total_rows += item.total_assets.size();
          }

          if (wide) {
              vector<string> labels(result.size());
              for (size_t i = 0; i < result.size(); ++i) {
                  Stock stock = sys_list[i] ? sys_list[i]->getStock() : Stock();
                  string market_code = stock.isNull() ? "" : stock.market_code();
                  if (!market_code.empty()) {
                      labels[i] = market_code;
                  } else if (sys_list[i] && !sys_list[i]->name().empty()) {
                      labels[i] = sys_list[i]->name();
                  } else {
                      labels[i] = std::to_string(i);
                  }
              }

              WideLayout layout;
              {
                  ScopeGilRelease gil(true);
                  layout = build_wide_layout(result);
              }
              const size_t n_dates = layout.dates.size();
              const size_t n_sys = result.size();
              py::array_t<double> values({n_dates, n_sys});
              double* data = values.mutable_data();
              py::array_t<int64_t> idx_dates(n_dates);
              int64_t* idx_data = idx_dates.mutable_data();
              {
                  ScopeGilRelease gil(true);
                  if (!layout.same_dates) {
                      std::fill(data, data + n_dates * n_sys,
                                std::numeric_limits<double>::quiet_NaN());
                  }
                  fill_wide_values(result, layout, data, n_sys);
                  for (size_t r = 0; r < n_dates; ++r) {
                      idx_data[r] = layout.dates[r].timestamp() / 1000LL;
                  }
              }

              py::module_ pandas = py::module_::import("pandas");
              py::list columns(n_sys);
              for (size_t i = 0; i < n_sys; ++i) {
                  columns[i] = py::str(labels[i]);
              }
              py::object df = pandas.attr("DataFrame")(
                values, py::arg("index") = idx_dates.attr("view")("datetime64[ms]"),
                py::arg("columns") = columns, py::arg("copy") = false);
              py::setattr(df.attr("index"), "name", py::str("datetime"));
              return df;
          }

          py::array_t<int64_t> dates(total_rows);
          py::array_t<double> assets(total_rows);
          py::array_t<int32_t> sys_codes(total_rows);
          py::array_t<int32_t> code_codes(total_rows);
          py::array_t<int32_t> name_codes(total_rows);
          int64_t* date_data = dates.mutable_data();
          double* asset_data = assets.mutable_data();
          int32_t* sys_code_data = sys_codes.mutable_data();
          int32_t* code_code_data = code_codes.mutable_data();
          int32_t* name_code_data = name_codes.mutable_data();

          std::unordered_map<string, int32_t> sys_map, code_map, name_map;
          vector<string> sys_cats, code_cats, name_cats;
          vector<int32_t> sys_ids(result.size()), code_ids(result.size()), name_ids(result.size());
          auto intern = [](std::unordered_map<string, int32_t>& map, vector<string>& cats,
                           const string& value) {
              auto iter = map.find(value);
              if (iter != map.end()) {
                  return iter->second;
              }
              int32_t id = static_cast<int32_t>(cats.size());
              cats.push_back(value);
              map.emplace(value, id);
              return id;
          };
          for (size_t i = 0; i < result.size(); ++i) {
              string sys_name = sys_list[i] ? sys_list[i]->name() : "";
              Stock stock = sys_list[i] ? sys_list[i]->getStock() : Stock();
              string market_code = stock.isNull() ? "" : stock.market_code();
              string stock_name = stock.isNull() ? "" : stock.name();
              sys_ids[i] = intern(sys_map, sys_cats, sys_name);
              code_ids[i] = intern(code_map, code_cats, market_code);
              name_ids[i] = intern(name_map, name_cats, stock_name);
          }

          vector<size_t> offsets(result.size() + 1, 0);
          for (size_t i = 0; i < result.size(); ++i) {
              offsets[i + 1] = offsets[i] + result[i].total_assets.size();
          }
          auto fill_system = [&](size_t i) {
              size_t pos = offsets[i];
              const auto& dates = result[i].dates;
              const auto& assets = result[i].total_assets;
              const size_t total = assets.size();
              for (size_t j = 0; j < total; ++j) {
                  date_data[pos] = dates[j].timestamp() / 1000LL;
                  asset_data[pos] = assets[j];
                  sys_code_data[pos] = sys_ids[i];
                  code_code_data[pos] = code_ids[i];
                  name_code_data[pos] = name_ids[i];
                  ++pos;
              }
          };
          {
              ScopeGilRelease gil(true);
              global_parallel_for_index_void(0, result.size(), fill_system,
                                             system_fill_threshold(result.size(), total_rows));
          }

          auto to_py_list = [](const vector<string>& values) {
              py::list result_list(values.size());
              for (size_t i = 0; i < values.size(); ++i) {
                  result_list[i] = py::str(values[i]);
              }
              return result_list;
          };
          py::module_ pandas = py::module_::import("pandas");
          auto categorical = [&](py::array_t<int32_t>& codes, const vector<string>& categories) {
              return pandas.attr("Categorical")
                .attr("from_codes")(codes, py::arg("categories") = to_py_list(categories));
          };
          py::dict columns;
          columns["sys_name"] = categorical(sys_codes, sys_cats);
          columns["market_code"] = categorical(code_codes, code_cats);
          columns["stock_name"] = categorical(name_codes, name_cats);
          columns["datetime"] = dates.attr("view")("datetime64[ms]");
          columns["total_assets"] = assets;
          return pandas.attr("DataFrame")(columns, py::arg("copy") = false);
      },
      py::arg("sys_list"), py::arg("query"), py::arg("reset") = false, py::arg("reset_all") = false,
      py::arg("wide") = false,
      R"(parallel_run_sys_df(sys_list, query[, reset=False, reset_all=False, wide=False]) -> pandas.DataFrame

  Run multiple systems in parallel, and return all accounts' daily total assets curves as one
  pandas DataFrame.

  When ``wide`` is False (default), return the long format with columns ``sys_name``,
  ``market_code``, ``stock_name``, ``datetime`` (datetime64[ms]) and ``total_assets`` (float64),
  ordered by the input system list and then date. The three string columns are pandas Categorical
  columns.

  When ``wide`` is True, return the wide format with a ``datetime`` index (sorted union of all
  dates), one column per system (labelled by ``market_code`` when available, otherwise
  ``sys_name`` or the system index), and ``total_assets`` values; missing dates are NaN.

  :param sys_list: the system or portfolio list
  :param query: the query condition
  :param bool reset: whether to reset according to the sharing attributes of the system parts before executing
  :param bool reset_all: forcibly reset all the parts
  :param bool wide: return the wide format instead of the long format

  The GIL is released during execution.)");

    m.def(
      "get_funds_list",
      [](const vector<TMPtr>& tm_list, const DatetimeList& ref_dates) {
          vector<FundsList> result;
          {
              ScopeGilRelease gil(!tm_list_has_python_part(tm_list));
              result = getFundsList(tm_list, ref_dates);
          }
          return result;
      },
      R"(get_funds_list(tm_list: list, ref_dates: DatetimeList) -> list[Funds]
    
    Get the account fund information of multiple specified moments from multiple accounts at once

    :param list tm_list: the account list
    :param DatetimeList ref_dates: the list of the moments to get
    :return: the list of the account funds

    The GIL is released during execution.)");

    m.def(
      "get_performance_list",
      [](const vector<TMPtr>& tm_list, std::optional<Datetime> datetime, const KQuery::KType& ktype,
         bool ext) {
          vector<Performance> result;
          {
              ScopeGilRelease gil(!tm_list_has_python_part(tm_list));
              result = getPerformanceList(tm_list, datetime.value_or(Datetime::now()), ktype, ext);
          }
          return result;
      },
      py::arg("tm_list"), py::arg("datetime") = py::none(), py::arg("ktype") = KQuery::DAY,
      py::arg("ext") = true,
      R"(get_performance_list(tm_list: list, datetime: Datetime = None, ktype: KType = DAY, ext: bool = True) -> list[Performance]
    
    Get the account performance of multiple accounts at the specified moment at once

    :param list tm_list: the account list
    :param Datetime datetime: the specified moment
    :param KType ktype: the specified K-line type
    :param bool ext: whether to count the extended information (requiring the donating user permission; otherwise, they are still the basic statistics items)

    The GIL is released during execution.)");
}
