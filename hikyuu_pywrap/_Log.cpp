/*
 * _log.cpp
 *
 *  Created on: 2019-2-11
 *      Author: fasiondog
 */

#include "hikyuu/utilities/Log.h"
#include "pybind_utils.h"

using namespace hku;
namespace py = pybind11;

void export_log(py::module& m) {
    py::enum_<LOG_LEVEL>(m, "LOG_LEVEL")
      .value("DEBUG", LOG_LEVEL::LOG_DEBUG)
      .value("TRACE", LOG_LEVEL::LOG_TRACE)
      .value("INFO", LOG_LEVEL::LOG_INFO)
      .value("WARN", LOG_LEVEL::LOG_WARN)
      .value("ERROR", LOG_LEVEL::LOG_ERROR)
      .value("FATAL", LOG_LEVEL::LOG_FATAL)
      .value("OFF", LOG_LEVEL::LOG_OFF)
      .export_values();

    m.def(
      "initLogger", initLogger, py::arg("not_use_color") = false,
      py::arg("filename") = std::string(), py::arg("multi_process") = false,
      "Initialize (or replace) the logger; not_use_color disables the colored output, and an empty "
      "filename defaults to ./hikyuu.log in the current directory. multi_process enables the "
      "cross-process safe rotating file sink (coordinated through a <filename>.lock file), so "
      "multiple processes can share the same log file.\n\n"
      "Call it once at startup, before starting worker threads. Repeated calls are thread-safe, "
      "but the replaced loggers are kept alive until process exit (their log file handles stay "
      "open), so avoid calling it in a loop. Each process has its own logger and must initialize "
      "it separately.");

    m.def("get_log_level", get_log_level, "Get the current log level");
    m.def("set_log_level", set_log_level, "Set the current log level");
}
