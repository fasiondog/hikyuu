set_xmakever("3.0.0")

-- project
set_project("hikyuu")

add_rules("mode.debug", "mode.release", "mode.coverage")

-- version
set_version("3.0.3", {build = "%Y%m%d%H%M"})

set_warnings("all")

-- set language: C99, c++ standard
set_languages("c++20")

if is_plat("windows") then
    set_toolchains("clang-cl")
end

option("mysql")
    set_default(true)
    set_showmenu(true)
    set_category("hikyuu")
    set_description("Enable mysql kdata engine.")
    if is_plat("windows") then
        add_defines("NOMINMAX")
    end        
option_end()

option("hdf5", {description = "Enable hdf5 kdata engine.", default = true})
option("sqlite", {description = "Enable sqlite kdata engine.", default = true})
option("tdx", {description = "Enable tdx kdata engine.", default = true})
option("sql_trace", {description = "trace print sql", default = false})

-- Note: stacktrace seriously impacts the performance on Windows
option("stacktrace", {description = "Enable check/assert with stack trace info.", default = false})
option("spend_time", {description = "Enable spend time.", default = true})
option("feedback", {description = "Enable send feedback.", default = true})
option("low_precision", {description = "Enable low precision.", default = false})
option("log_level", {description = "set log level.", default = 2, values = {1, 2, 3, 4, 5, 6}})
option("async_log", {description = "Use async log.", default = false})
option("leak_check", {description = "Enable leak check for test", default = false})

-- openmp is disabled by default: when the data is not fully in memory the OMP threads tend
-- to spin-wait and saturate the CPU; suggested for the debugging/profiling scenarios only
option("omp", {description = "Enable openmp support.", default = false})

-- arrow is no longer included directly; kept only for the build compatibility, actually unused
option("arrow", {description = "Enable arrow support.(Obsolete, kept only for compatibility)", default = false})

-- When serialize is enabled, building as a static library is recommended: boost serialization
-- supports the DLL mode poorly
-- On Windows, serialize with a dynamic library requires the runtimes option set to "MD"
-- the "MT" mode makes serialize crash
option("serialize", {description = "Enable support serialize object and pickle in python", default = true})

-- option("http_client", {description = "use http client", default = true})
option("http_client_ssl", {description = "enable https support for http client", default = false})
option("http_client_zip", {description = "enable http support gzip", default = false})
-- option("node", {description = "enable node reqrep server/client", default = true})

-- In the synchronous mode, boost.mysql is much slower than libmysqlclient for the bulk fetch
-- of large data; configure it by the actual scenario
option("disable_libmysqlclient", {description = "Disable use libmysqlclient", default = false})
option("local", {description = "Enhance local vectorized compilation", default = false})

option("ta_lib")
    add_deps("low_precision")
    set_default(true)
    set_showmenu(true)
    set_category("hikyuu")
    set_description("Enable ta-lib support.")
    -- must be disabled with low_precision: ta-lib does not support the float output
    after_check(function (option)
      if option:dep("low_precision"):enabled() then
          cprint('${red}[warning] "low_precision" is enabled, ta-lib will be disabled')
          option:enable(false)
      end
    end)        
option_end()


-- SPDLOG_ACTIVE_LEVEL must be added separately
local log_level = get_config("log_level")
if log_level == nil then
    log_level = 2
else
    log_level = log_level + 0
end
add_defines("SPDLOG_ACTIVE_LEVEL=" .. log_level)

if is_mode("debug") then
    set_configvar("HKU_DEBUG_MODE", 1)
else
    set_configvar("HKU_DEBUG_MODE", 0)
end
set_configvar("HKU_LOCAL_VECTORIZE", get_config("local") and 1 or 0)
set_configvar("CHECK_ACCESS_BOUND", 1)
set_configvar("SUPPORT_SERIALIZATION", get_config("serialize") and 1 or 0)
set_configvar("SUPPORT_TEXT_ARCHIVE", 1)
set_configvar("SUPPORT_XML_ARCHIVE", 1)
set_configvar("SUPPORT_BINARY_ARCHIVE", 1)
set_configvar("ENABLE_MSVC_LEAK_DETECT", 0)
set_configvar("HKU_ENABLE_LEAK_DETECT", get_config("leak_check") and 1 or 0)
set_configvar("HKU_ENABLE_SEND_FEEDBACK", get_config("feedback") and 1 or 0)

set_configvar("HKU_ENABLE_HDF5_KDATA", get_config("hdf5") and 1 or 0)
set_configvar("HKU_ENABLE_MYSQL", get_config("mysql") and 1 or 0)
set_configvar("HKU_DISABLE_LIBMYSQLCLIENT", has_config("disable_libmysqlclient") and 1 or 0)
set_configvar("HKU_ENABLE_MYSQL_KDATA", get_config("mysql") and 1 or 0)
set_configvar("HKU_ENABLE_SQLITE", (get_config("sqlite") or get_config("hdf5")) and 1 or 0)
set_configvar("HKU_ENABLE_SQLITE_KDATA", get_config("sqlite") and 1 or 0)
set_configvar("HKU_ENABLE_TDX_KDATA", get_config("tdx") and 1 or 0)

set_configvar("HKU_USE_LOW_PRECISION", get_config("low_precision") and 1 or 0)
set_configvar("HKU_ENABLE_TA_LIB", get_config("ta_lib") and 1 or 0)

set_configvar("HKU_ENABLE_MIMALLOC", (not get_config("leak_check")) and is_plat("windows", "linux", "cross") and 1 or 0)

set_configvar("HKU_SUPPORT_DATETIME", 1)
set_configvar("HKU_ENABLE_SQLCIPHER", 0)
set_configvar("HKU_SQL_TRACE", get_config("sql_trace"))
set_configvar("HKU_ENABLE_INI_PARSER", 1)
set_configvar("HKU_ENABLE_STACK_TRACE", get_config("stacktrace") and 1 or 0)
set_configvar("HKU_CLOSE_SPEND_TIME", get_config("spend_time") and 0 or 1)
set_configvar("HKU_USE_SPDLOG_ASYNC_LOGGER", get_config("async_log") and 1 or 0)
set_configvar("HKU_LOG_ACTIVE_LEVEL", log_level)
set_configvar("HKU_ENABLE_HTTP_CLIENT", 1)
set_configvar("HKU_ENABLE_HTTP_CLIENT_SSL", get_config("http_client_ssl") and 1 or 0)
set_configvar("HKU_ENABLE_HTTP_CLIENT_ZIP", get_config("http_client_zip") and 1 or 0)
set_configvar("HKU_ENABLE_NODE", 1)


local hdf5_version = "1.12.2"
if is_plat("windows") then
    hdf5_version = "1.13.3"
end
local flatbuffers_version = "25.2.10"

add_repositories("hikyuu-repo https://github.com/fasiondog/hikyuu_extern_libs.git")
-- add_repositories("hikyuu-repo https://gitee.com/fasiondog/hikyuu_extern_libs.git")
if get_config("hdf5") then
    add_requires("hdf5 " .. hdf5_version, { system = false })
end

if has_config("mysql") then 
    if not has_config("disable_libmysqlclient") then 
        local mysql_version = "8.0.31"
        if is_plat("windows") or (is_plat("linux", "cross") and is_arch("aarch64", "arm64.*")) then 
            mysql_version = "8.0.21" 
        elseif is_plat("macosx") then
            mysql_version = "8.0.40"
        end
        add_requires("mysql " .. mysql_version, { system = false })
    end
end  


local boost_config = {
        version = ">=1.92.0",
        system = false,
        configs = {
            shared = true, -- is_plat("windows"),
            runtimes = get_config("runtimes"),
            multi = true,
            date_time = true,
            filesystem = false,
            serialization = true, --get_config("serialize"),
            system = true,
            python = false,
            -- the following is kept for the compatibility with arrow and the other components
            thread = true,   -- parquet need
            chrono = true,   -- parquet need
            charconv = true, -- parquet, boost.mysql need
            atomic = true,
            container = true,
            math = true,
            locale = true,
            icu = true,
            regex = true,
            random = true,
            thread = true,
            -- asio = true,  -- since boost 1.92 only a small compilable part of asio is merged into beast
            openssl = has_config("mysql"),
            mysql = has_config("mysql"),            
            cmake = false,
    }}

add_requires("boost", boost_config)

add_requires("tl_expected", {system = false})
add_requires("fmt", {system = false, configs = {header_only = true}})
add_requires("spdlog", {system = false, configs = {header_only = true, fmt_external = true}})
add_requireconfs("spdlog.fmt", {override = true, system = false, configs = {header_only = true}})
add_requires("sqlite3", {system = false, configs = {shared = true, safe_mode="2", cxflags = "-fPIC"}})
add_requires("flatbuffers v" .. flatbuffers_version, {system = false, configs = {runtimes = get_config("runtimes")}})
add_requires("nng", {system = false, configs = {cxflags = "-fPIC"}})
add_requires("nlohmann_json", {system = false})
add_requires("eigen", {system = false})
add_requires("xxhash", {system = false})
add_requires("utf8proc", {system = false})

if (not has_config("leak_check")) and is_plat("windows", "linux", "cross") then
    add_requires("mimalloc", {system = false, configs ={shared = true}})
end

if has_config("omp") then
    add_requires("openmp", {system = false})
    if is_plat("macosx") then 
        add_requires("libomp", {system = false})
    end
end

if has_config("http_client_zip") then
    add_requires("gzip-hpp", {system = false})
end

if has_config("http_client_ssl") or has_config("mysql") then
    add_requires("openssl3", {system = is_plat("linux"), configs = {shared = not is_plat("macosx")}})
end


if has_config("ta_lib") then
    add_requires("ta-lib >=0.8.4", {system = false})
end

add_defines("SPDLOG_DISABLE_DEFAULT_LOGGER") -- disable the default spdlog logger
add_defines("BOOST_ASIO_DISABLE_DEPRECATED")

set_objectdir("$(builddir)/$(mode)/$(plat)/$(arch)/.objs")
set_targetdir("$(builddir)/$(mode)/$(plat)/$(arch)/lib")

-- on windows dll, must use runtimes MD
if is_plat("windows") and get_config("kind") == "shared" then 
    set_config("runtimes", "MD")
    set_runtimes("MD")
end

-- is release now
if is_mode("release") then
  if is_plat("windows") then
    -- Unix-like systems hidden symbols will cause the link dynamic libraries to failed!
    set_symbols("hidden")
  end
end

-- for the windows platform (msvc)
if is_plat("windows") then
  -- add some defines only for windows
  add_defines("NOCRYPT", "NOGDI")
  add_cxflags("-EHsc", "/Zc:__cplusplus", "/utf-8")
  add_cxflags("-wd4819") -- template dll export warning
  add_defines("WIN32_LEAN_AND_MEAN", "_WIN32_WINNT=0x0601")
  if is_mode("debug") then
    add_cxflags("-Gs", "-RTC1", "/bigobj")
  end
end

if is_plat("linux", "cross", "macosx") then
  -- disable some compiler errors
  add_cxflags("-Wno-error=deprecated-declarations")
  add_cxflags("-fno-strict-aliasing", "-ftemplate-depth=1023", "-pthread")
  add_shflags("-pthread")
  add_ldflags("-pthread")
end

if is_plat("linux") then
    add_cxflags("-Wno-subobject-linkage")
end

if is_plat("linux", "cross") then
    add_cxflags("-fcoroutines")
end

if has_config("local") then
    add_vectorexts("all")
end

includes("./copy_dependents.lua")
includes("./hikyuu_cpp/hikyuu")
includes("./hikyuu_cpp/demo")
if not is_plat("cross") then
  includes("./hikyuu_pywrap")
  includes("./hikyuu_cpp/unit_test")
end