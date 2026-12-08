/*
 * main.cpp
 *
 *  Created on: 2011-12-4
 *      Author: fasiondog
 */

#include <cstdint>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>
#include <hikyuu/hikyuu.h>
#include <hikyuu/lang.h>
#include <hikyuu/global/sysinfo.h>
#include <hikyuu/data_driver/ipc/ShmClientHook.h>
#include "pybind_utils.h"

using namespace hku;
namespace py = pybind11;

void export_bind_stl(py::module& m);
void export_DataType(py::module& m);
void export_Constant(py::module& m);
void export_util(py::module& m);
void export_log(py::module& m);
void export_Datetime(py::module& m);
void export_TimeDelta(py::module& m);
void export_StockManager(py::module& m);
void export_Stock(py::module& m);
void export_Block(py::module& m);
void export_MarketInfo(py::module& m);
void export_StockTypeInfo(py::module& m);
void export_StockWeight(py::module& m);
void export_KQuery(py::module& m);
void export_KRecord(py::module& m);
void export_TimeLineRecord(py::module& m);
void export_TransRecord(py::module& m);
void export_KData(py::module& m);
void export_Parameter(py::module& m);
void export_io_redirect(py::module& m);

void export_data_driver_main(py::module& m);
void export_indicator_main(py::module& m);
void export_factor_main(py::module& m);
void export_SystemPart(py::module& m);
void export_trade_manage_main(py::module& m);
void export_trade_sys_main(py::module& m);
void export_global_main(py::module& m);
void export_analysis_main(py::module& m);
void export_misc(py::module& m);

void export_StrategeContext(py::module& m);
void export_strategy_main(py::module& m);

void export_plugin(py::module& m);

void export_part_main(py::module& m);

#if PY_MINOR_VERSION == 8
PYBIND11_MODULE(core38, m) {
#elif PY_MINOR_VERSION == 9
PYBIND11_MODULE(core39, m) {
#elif PY_MINOR_VERSION == 10
PYBIND11_MODULE(core310, m) {
#elif PY_MINOR_VERSION == 11
PYBIND11_MODULE(core311, m) {
#elif PY_MINOR_VERSION == 12
// #warning "current python version: 3.12"
PYBIND11_MODULE(core312, m) {
#elif PY_MINOR_VERSION == 13
// #warning "current python version: 3.13"
PYBIND11_MODULE(core313, m) {
#elif PY_MINOR_VERSION == 14
// #warning "current python version: 3.14"
PYBIND11_MODULE(core314, m) {
#elif PY_MINOR_VERSION == 15
// #warning "current python version: 3.15"
PYBIND11_MODULE(core315, m) {
#else
#error \
  "unsupported python version; add a matching PYBIND11_MODULE(core3XX, m) branch in hikyuu_pywrap/main.cpp"
PYBIND11_MODULE(core, m) {
#endif

    HKU_INFO("current python version: {}", PY_VERSION);

    py::register_exception<hku::exception>(m, "HKUException");

    // Set the system running state
    setRunningInPython(true);

    // Register the interrupt checker for the long IPC blocking waits (e.g. waiting for the data
    // server readiness), responding to Ctrl+C; The waits happen in the C++ code that has released
    // the GIL; the GIL needs to be re-acquired here before the signals can be checked.
    ipc::setInterruptChecker([]() {
        py::gil_scoped_acquire gil;
        if (PyErr_CheckSignals() != 0) {
            // Raise the pending exception (such as KeyboardInterrupt), which pybind11 converts to a
            // Python exception
            throw py::error_already_set();
        }
        return false;
    });

#if HKU_ENABLE_SEND_FEEDBACK
    sendPythonVersionFeedBack(PY_MAJOR_VERSION, PY_MINOR_VERSION, PY_MICRO_VERSION);
#endif

    // arrow::py::import_pyarrow();

    export_bind_stl(m);
    export_DataType(m);
    export_Constant(m);
    export_util(m);
    export_log(m);
    export_Datetime(m);
    export_TimeDelta(m);

    export_MarketInfo(m);
    export_StockTypeInfo(m);
    export_StockWeight(m);
    export_StrategeContext(m);
    export_StockManager(m);
    export_KQuery(m);
    export_KRecord(m);
    export_TimeLineRecord(m);
    export_TransRecord(m);
    export_KData(m);
    export_Stock(m);
    export_Block(m);
    export_Parameter(m);
    export_misc(m);

    export_data_driver_main(m);
    export_indicator_main(m);
    export_factor_main(m);

    export_SystemPart(m);
    export_trade_manage_main(m);
    export_trade_sys_main(m);  // must after export_trade_manage_main

    export_analysis_main(m);
    export_strategy_main(m);

    export_global_main(m);
    export_io_redirect(m);

    export_part_main(m);

    export_plugin(m);

    m.def("set_python_in_jupyter", setPythonInJupyter);
    m.def("set_python_in_interactive", setPythonInInteractive);

    m.def("close_spend_time", close_spend_time,
          "Globally disable the c++ part time-spending printing");
    m.def("open_spend_time", open_spend_time,
          "Globally enable the c++ part time-spending printing");

    m.def("hikyuu_init",
          py::overload_cast<const string&, bool, const StrategyContext&>(&hikyuu_init),
          py::arg("filename"), py::arg("ignore_preload") = false,
          py::arg("context") = StrategyContext({"all"}),
          // The initialization (including the IPC negotiation, waiting for the data readiness and
          // the preloading) may take a long time; the GIL must be released, otherwise all the other
          // threads of the current process are frozen, and waiting for the master process to load
          // as an IPC client appears as a hang; meanwhile, the C++ background threads of the master
          // process (such as the log thread) also need the GIL to output to sys.stdout.
          py::call_guard<py::gil_scoped_release>());
    m.def("hikyuu_init", py::overload_cast<const StrategyContext&, bool>(&hikyuu_init),
          py::arg("context"), py::arg("ignore_preload") = false,
          py::call_guard<py::gil_scoped_release>());
    m.def("get_version", getVersion, R"(getVersion()

        :return: the current version of hikyuu
        :rtype: str)");

    m.def("get_version_with_build", getVersionWithBuild);
    m.def("get_version_git", getVersionWithGit);
    m.def("get_latest_version_info", []() {
        auto info = getLatestVersionInfo();
        py::dict ret;
        ret["version"] = info.version_str();
        ret["remark"] = info.remark;
        ret["release_date"] = info.release_date;
        return ret;
    });
    m.def("can_upgrade", CanUpgrade);

    m.def(
      "htr", [](const std::string& key) { return lang_htr(key.c_str()); }, py::arg("key"),
      R"(htr(key)

    Translate the given text into the current runtime language.

    It shares the same gettext domain with the C++ part (the msgid must be in English), so that the
    python-side text, such as the drawing labels, always appears in the same language as the C++
    output, such as Performance.report().

    The placeholders in the msgid use the python style ``{}``, and the caller formats the returned
    text itself::

        htr("Account({}) Cumulative Return").format(tm.name)

    :param str key: the text in English (the msgid)
    :return: the translated text; the original text is returned when no translation exists
    :rtype: str)");

    m.def("get_stock", getStock,
          R"(get_stock(market_code)

        Get the corresponding security instance by "market abbreviation + security code"

        :param str market_code: one of the supported formats, case-insensitive: "market abbreviation + security code", "market.code" or "code.market", e.g. "sh000001", "SH.000001", "000001.SH"; the security code never contains '/'
        :return: the corresponding security instance; if the instance does not exist, return an empty instance, i.e. Stock(), without raising an exception
        :rtype: Stock)");

    int64_t null_int64 = Null<int64_t>();
    Datetime null_date = Null<Datetime>();

    m.def("get_block", getBlock, R"(get_block(category: str, name: str)
    
    Get the predefined block

    :param str category: the block category
    :param str name: the block name
    :rtype: Block)");

    m.def("get_kdata", py::overload_cast<const string&, const KQuery&>(getKData));

    m.def(
      "get_kdata",
      py::overload_cast<const string&, int64_t, int64_t, const KQuery::KType&, KQuery::RecoverType>(
        getKData),
      py::arg("market_code"), py::arg("start") = 0, py::arg("end") = null_int64,
      py::arg("ktype") = KQuery::DAY, py::arg("recover_type") = KQuery::NO_RECOVER,
      R"(Get the K-line data within the [start, end) range by the security code and the start/end positions

    :param str market_code: the security code, e.g.: 'sh000001'
    :param int start: the start index
    :param int end: the end index
    :param Query.KType ktype: the K-line type, 'DAY'|'WEEK'|'MONTH'|'QUARTER'|'HALFYEAR'|'YEAR'|'MIN'|'MIN5'|'MIN15'|'MIN30'|'MIN60'
    :param Query.RecoverType recover_type: the recovery type)");

    m.def(
      "get_kdata",
      py::overload_cast<const string&, const Datetime&, const Datetime&, const KQuery::KType&,
                        KQuery::RecoverType>(getKData),
      py::arg("market_code"), py::arg("start") = Datetime::min(), py::arg("end") = null_date,
      py::arg("ktype") = KQuery::DAY, py::arg("recover_type") = KQuery::NO_RECOVER,
      R"(Get the K-line data within the [start, end) range by the security code and the start/end dates

    :param str market_code: the security code, e.g.: 'sh000001'
    :param int start: the start date
    :param int end: the end date
    :param Query.KType ktype: the K-line type, 'DAY'|'WEEK'|'MONTH'|'QUARTER'|'HALFYEAR'|'YEAR'|'MIN'|'MIN5'|'MIN15'|'MIN30'|'MIN60'
    :param Query.RecoverType recover_type: the recovery type)");
}
