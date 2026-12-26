/*
 * _Selector.cpp
 *
 *  Created on: 2016-03-28
 *      Author: fasiondog
 */

#include <hikyuu/trade_sys/selector/build_in.h>
#include <hikyuu/trade_sys/selector/imp/optimal/OptimalSelectorBase.h>
#include <limits>
#include <memory>
#include "../gil_policy.h"
#include "../pybind_utils.h"

namespace py = pybind11;
using namespace hku;

class PySelectorBase : public SelectorBase {
    PY_CLONE(PySelectorBase, SelectorBase)

public:
    PySelectorBase() : SelectorBase() {
        m_is_python_object = true;
    }

    PySelectorBase(const string& name) : SelectorBase(name) {
        m_is_python_object = true;
    }

    PySelectorBase(const SelectorBase& base) : SelectorBase(base) {
        m_is_python_object = true;
    }

    void _reset() override {
        PYBIND11_OVERRIDE(void, SelectorBase, _reset);
    }

    void _calculate() override {
        PYBIND11_OVERRIDE_PURE(void, SelectorBase, _calculate);
    }

    void _addSystem(const SystemPtr& sys) override {
        PYBIND11_OVERRIDE(void, SelectorBase, _addSystem, sys);
    }

    void _removeAll() override {
        PYBIND11_OVERRIDE(void, SelectorBase, _removeAll);
    }

    // The subclass interfaces that must be implemented
    SystemWeightList _getSelected(Datetime date) override {
        py::gil_scoped_acquire gil;
        py::function py_func =
          py::get_override(static_cast<const SelectorBase*>(this), "get_selected");
        if (!py_func) {
            pybind11::pybind11_fail(
              "Tried to call pure virtual function \"SelectorBase::get_selected\"");
        }

        py::sequence py_ret = py_func(date);
        auto c_ret = python_list_to_vector<SystemWeight>(py_ret);
        return c_ret;
    }

    string str() const override {
        PYBIND11_OVERRIDE_NAME(string, SelectorBase, "__str__", str, );
    }
};

#ifdef __GNUC__
#pragma GCC visibility push(hidden)
#endif
class PyOptimalSelector : public OptimalSelectorBase {
    OPTIMAL_SELECTOR_NO_PRIVATE_MEMBER_SERIALIZATION

public:
    // No default constructor: m_evaluate must be set at construction, evaluate/_clone
    // dereference it unconditionally
    explicit PyOptimalSelector(const py::function& evalfunc)
    : OptimalSelectorBase("SE_PyOptimal"), m_evaluate(make_gil_safe(evalfunc)) {
        m_is_python_object = false;
    }

    virtual ~PyOptimalSelector() = default;

public:
    virtual SelectorPtr _clone() override {
        py::gil_scoped_acquire gil;
        return std::make_shared<PyOptimalSelector>(*m_evaluate);
    }

    virtual double evaluate(const SYSPtr& sys, const Datetime& lastDate) noexcept override {
        double ret = Null<double>();
        try {
            py::gil_scoped_acquire gil;
            ret = (*m_evaluate)(sys, lastDate).cast<double>();
        } catch (const std::exception& e) {
            HKU_ERROR(e.what());
        } catch (...) {
            HKU_ERROR("Unknown error!");
        }
        return ret;
    }

private:
    // Cannot be serialized currently. The held Python object may be destroyed on a thread
    // without the GIL, so its lifetime is managed via make_gil_safe.
    std::shared_ptr<py::function> m_evaluate;
};
#ifdef __GNUC__
#pragma GCC visibility pop
#endif

SEPtr crtSEOptimal(const py::function& evalfunc) {
    return std::make_shared<PyOptimalSelector>(evalfunc);
}

void export_Selector(py::module& m) {
    py::class_<SystemWeight>(
      m, "SystemWeight", py::dynamic_attr(),
      "The system weight structure; during the asset allocation, it specifies the asset proportion "
      "coefficient of the corresponding system")
      .def(py::init<>())
      .def(py::init<const SystemPtr&, price_t>())
      .def("__str__", to_py_str<SystemWeight>)
      .def("__repr__", to_py_str<SystemWeight>)
      .def_readwrite("sys", &SystemWeight::sys, "The corresponding System instance")
      .def_readwrite("weight", &SystemWeight::weight)

        DEF_PICKLE(SystemWeight);

    m.def("systemweights_to_np", [](const SystemWeightList& swl) {
        size_t total = swl.size();

        struct alignas(8) RawData {
            int32_t sys_name[20];
            int32_t code[10];
            int32_t name[20];
            double weight;
        };

        HKU_CHECK(
          total <= static_cast<size_t>(std::numeric_limits<Py_ssize_t>::max()) / sizeof(RawData),
          "systemweights_to_np: the result is too large!");

        // Built before the empty-list return so the empty result keeps the structured dtype,
        // consistent with systemweights_to_df
        py::dtype dtype =
          py::dtype(vector_to_python_list<string>(
                      {htr("sys_name"), htr("market_code"), htr("stock_name"), htr("weight")}),
                    vector_to_python_list<string>({"U20", "U10", "U20", "d"}),
                    vector_to_python_list<int64_t>({0, 80, 120, 200}), sizeof(RawData));
        HKU_IF_RETURN(total == 0, py::array(dtype, std::vector<py::ssize_t>{0}));

        auto deleter = [](void* p) { std::free(p); };
        std::unique_ptr<RawData[], void (*)(void*)> data(
          static_cast<RawData*>(std::malloc(total * sizeof(RawData))), deleter);
        HKU_CHECK(data != nullptr, "systemweights_to_np: malloc failed!");
        for (size_t i = 0, total = swl.size(); i < total; i++) {
            const SystemWeight& sw = swl[i];
            if (sw.sys) {
                utf8_to_utf32(sw.sys->name(), data.get()[i].sys_name, 20);
                utf8_to_utf32(sw.sys->getStock().market_code(), data.get()[i].code, 10);
                utf8_to_utf32(sw.sys->getStock().name(), data.get()[i].name, 20);
                data.get()[i].weight = sw.weight;
            } else {
                memset(data.get()[i].sys_name, 0, 20 * sizeof(int32_t));
                memset(data.get()[i].code, 0, 10 * sizeof(int32_t));
                memset(data.get()[i].name, 0, 20 * sizeof(int32_t));
                // Aligned with systemweights_to_df: a null sys is a null weight
                data.get()[i].weight = Null<double>();
            }
        }

        py::capsule owner(data.get(), deleter);
        RawData* raw = data.release();
        return py::array(dtype, total, raw, owner);
    });

    m.def("systemweights_to_df", [](const SystemWeightList& sws) {
        size_t total = sws.size();

        // Create the python string object array
        py::list sysname_list(total);
        py::list code_list(total);
        py::list name_list(total);
        py::array_t<double> value_arr(total);

        // Get the buffer of the value array
        auto value_buf = value_arr.request();
        double* value_ptr = static_cast<double*>(value_buf.ptr);

        // Fill the data
        for (size_t i = 0; i < total; i++) {
            const SystemWeight& sw = sws[i];
            if (sw.sys) {
                sysname_list[i] = py::str(sw.sys->name());
                code_list[i] = py::str(sw.sys->getStock().market_code());
                name_list[i] = py::str(sw.sys->getStock().name());
                value_ptr[i] = sw.weight;
            } else {
                sysname_list[i] = py::str("");
                code_list[i] = py::str("");
                name_list[i] = py::str("");
                value_ptr[i] = Null<double>();
            }
        }

        // Build the DataFrame
        auto pandas = py::module_::import("pandas");
        py::dict columns;
        columns[htr("sys_name").c_str()] =
          pandas.attr("Series")(sysname_list, py::arg("dtype") = "string");
        columns[htr("market_code").c_str()] =
          pandas.attr("Series")(code_list, py::arg("dtype") = "string");
        columns[htr("stock_name").c_str()] =
          pandas.attr("Series")(name_list, py::arg("dtype") = "string");
        columns["weight"] = value_arr;

        return pandas.attr("DataFrame")(columns, py::arg("copy") = false);
    });

    py::class_<SelectorBase, SEPtr, PySelectorBase>(
      m, "SelectorBase",
      R"(The selector strategy base class, implementing the algorithm for evaluating and selecting the targets and the system strategies; the custom selector strategy subclass interfaces:

    - get_selected - [Required] Get the list of the system instances selected at the specified moment
    - _calculate - [Required] The calculation interface
    - _reset - [Optional] Reset the private attributes
    - _clone - [Required] The clone interface)")

      .def(py::init<>())
      .def(py::init<const SelectorBase&>())
      .def(py::init<const string&>(), R"(The initialization constructor
        
    :param str name: the name)")

      .def("__str__", to_py_str<SelectorBase>)
      .def("__repr__", to_py_str<SelectorBase>)

      .def_property("name", py::overload_cast<>(&SelectorBase::name, py::const_),
                    py::overload_cast<const string&>(&SelectorBase::name),
                    py::return_value_policy::copy, "The algorithm name")
      .def_property_readonly("proto_sys_list", &SelectorBase::getProtoSystemList,
                             py::return_value_policy::copy, "The prototype system list")
      .def_property_readonly("real_sys_list", &SelectorBase::getRealSystemList,
                             py::return_value_policy::copy,
                             "The actual running system list set by the PF at runtime")
      .def_property_readonly("scfilter", &SelectorBase::getScoresFilter, "Get the ScoresFilter")

      .def_property(
        "mf", &SelectorBase::getMF,
        [](SelectorBase& self, py::object mf) {
            py::gil_scoped_acquire gil;
            self.setMF(mf.cast<MFPtr>());
            keep_python_part_alive(py::cast(self), mf);
        },
        "Get the associated MF")

      .def("get_param", &SelectorBase::getParam<boost::any>, R"(get_param(self, name)

    Get the specified parameter

    :param str name: the parameter name
    :return: the parameter value
    :raises out_of_range: no such parameter)")

      .def("set_param",
           static_cast<void (SelectorBase::*)(const std::string&, const boost::any&)>(
             &SelectorBase::setParam),
           R"(set_param(self, name, value)

    Set the parameter

    :param str name: the parameter name
    :param value: the parameter value
    :raises logic_error: Unsupported type! The parameter type is not supported)")

      .def("have_param", &SelectorBase::haveParam, "Whether the specified parameter exists")

      .def(
        "reset",
        [](SelectorBase& self) {
            ScopeGilRelease gil(!self.hasPythonPart());
            self.reset();
        },
        "The reset operation")
      .def("clone", &SelectorBase::clone, "The clone operation")
      .def(
        "remove_all",
        [](SelectorBase& self) {
            ScopeGilRelease gil(!self.hasPythonPart());
            self.removeAll();
        },
        "Remove all the added prototype systems")

      .def(
        "add_stock",
        [](SelectorBase& self, const Stock& stock, const SYSPtr& sys) {
            ScopeGilRelease gil(!self.hasPythonPart() && !(sys && sys->hasPythonPart()));
            self.addStock(stock, sys);
        },
        py::arg("stock"), py::arg("sys"),
        R"(add_stock(self, stock, sys)

    Add the initial target and its corresponding system strategy prototype

    :param Stock stock: the initial target to add
    :param System sys: the system strategy prototype)")

      .def(
        "add_stock_list",
        [](SelectorBase& self, py::object stk_list, const SYSPtr& sys) {
            // The conversion touches Python objects, it must run before the GIL is released
            StockList stks = get_stock_list_from_python(stk_list);
            ScopeGilRelease gil(!self.hasPythonPart() && !(sys && sys->hasPythonPart()));
            self.addStockList(stks, sys);
        },
        py::arg("stk_list"), py::arg("sys"),
        R"(add_stock_list(self, stk_list, sys)

    Add the initial target list and its system strategy prototype

    :param StockList stk_list: the initial target list to add
    :param System sys: the system strategy prototype)")

      .def("get_proto_sys_list", &SelectorBase::getProtoSystemList, py::return_value_policy::copy)
      .def("get_real_sys_list", &SelectorBase::getRealSystemList, py::return_value_policy::copy)
      .def(
        "calculate",
        [](SelectorBase& self, const SystemList& sys_list, const KQuery& query) {
            ScopeGilRelease gil(!self.hasPythonPart() && !sys_list_has_python_part(sys_list));
            self.calculate(sys_list, query);
        },
        py::arg("sys_list"), py::arg("query"))

      .def("_reset", &SelectorBase::_reset, "The subclass reset operation implementation")
      .def("_calculate", &SelectorBase::_calculate,
           "[Overload interface] The subclass calculation interface. Do not call "
           "super()._calculate() in a Python override (causes infinite recursion).")

      .def("get_selected", &SelectorBase::getSelected,
           R"(get_selected(self, datetime)

    [Overload interface] Get the selected system instances at the specified moment

    :param Datetime datetime: the specified moment
    :return: the list of the selected system instances
    :rtype: SystemList)")

      .def("add_sys",
           [](SelectorBase& self, const SYSPtr& sys) {
               ScopeGilRelease gil(!self.hasPythonPart() && !(sys && sys->hasPythonPart()));
               self.addSystem(sys);
           })
      .def("add_sys_list",
           [](SelectorBase& self, const SystemList& sys_list) {
               ScopeGilRelease gil(!self.hasPythonPart() && !sys_list_has_python_part(sys_list));
               self.addSystemList(sys_list);
           })

      .def(
        "set_scores_filter",
        [](SelectorBase& self, py::object filter) {
            py::gil_scoped_acquire gil;
            if (filter.is_none()) {
                self.setScoresFilter(SCFilterPtr());
            } else {
                self.setScoresFilter(filter.cast<SCFilterPtr>());
                keep_python_part_alive(py::cast(self), filter);
            }
        },
        R"(set_scores_filter(self, filter)
           
    Set the ScoresFilter, which will replace the existing filter. It is only applicable to SE_MultiFactor
    
    :param ScoresFilter filter: ScoresFilter; passing None clears the filter)")

      .def(
        "add_scores_filter",
        [](SelectorBase& self, py::object filter) {
            py::gil_scoped_acquire gil;
            HKU_WARN_IF_RETURN(filter.is_none(), void(),
                               "add_scores_filter: the filter is None, ignored.");
            self.addScoresFilter(filter.cast<SCFilterPtr>());
            keep_python_part_alive(py::cast(self), filter);
        },
        R"(add_scores_filter(self, filter)
        
    Add a new filter on top of the existing one. It is only applicable to SE_MultiFactor    

    :param ScoresFilter filter: the new filter)")

      .def("__add__",
           [](const SelectorPtr& self, const SelectorPtr& other) { return self + other; })
      .def("__add__", [](const SelectorPtr& self, double other) { return self + other; })
      .def("__radd__", [](const SelectorPtr& self, double other) { return self + other; })

      .def("__sub__",
           [](const SelectorPtr& self, const SelectorPtr& other) { return self - other; })
      .def("__sub__", [](const SelectorPtr& self, double other) { return self - other; })
      .def("__rsub__", [](const SelectorPtr& self, double other) { return other - self; })

      .def("__mul__",
           [](const SelectorPtr& self, const SelectorPtr& other) { return self * other; })
      .def("__mul__", [](const SelectorPtr& self, double other) { return self * other; })
      .def("__rmul__", [](const SelectorPtr& self, double other) { return self * other; })

      .def("__truediv__",
           [](const SelectorPtr& self, const SelectorPtr& other) { return self / other; })
      .def("__truediv__", [](const SelectorPtr& self, double other) { return self / other; })
      .def("__rtruediv__", [](const SelectorPtr& self, double other) { return other / self; })

      .def("__and__",
           [](const SelectorPtr& self, const SelectorPtr& other) { return self & other; })
      .def("__or__", [](const SelectorPtr& self, const SelectorPtr& other) { return self | other; })

        DEF_PICKLE(SEPtr);

    m.def("SE_Fixed", [](double weight) { return SE_Fixed(weight); }, py::arg("weight") = 1.0);
    m.def(
      "SE_Fixed",
      [](const py::object& pystks, const SystemPtr& sys, double weight) {
          StockList stks = get_stock_list_from_python(pystks);
          return SE_Fixed(stks, sys, weight);
      },
      py::arg("stk_list"), py::arg("sys"), py::arg("weight") = 1.0,
      R"(SE_Fixed([stk_list, sys, weight])

    The fixed selector, i.e. always selecting the initially defined targets and their system strategy prototypes

    :param list stk_list: the initially defined targets
    :param System sys: the system strategy prototype
    :param float weight: the default weight; the value is interpreted by the downstream consumer
        (e.g. the AllocateFunds part), not restricted to [0, 1]
    :return: the SE selector instance)");

    m.def("SE_Signal", py::overload_cast<>(SE_Signal));
    m.def("SE_Signal", py::overload_cast<const StockList&, const SystemPtr&>(SE_Signal),
          R"(SE_Signal([stk_list, sys])

    The signal selector, selecting only by the system buy signals

    :param list stk_list: the initially defined targets
    :param System sys: the system strategy prototype
    :return: the SE selector instance)");

    m.def("SE_MultiFactor", py::overload_cast<const MFPtr&, int>(SE_MultiFactor), py::arg("mf"),
          py::arg("topn") = 10);
    // Add the overloads supporting the FactorSet and the Indicator sequence
    m.def(
      "SE_MultiFactor",
      [](const py::object& input, int topn, int ic_n, int ic_rolling_n, const py::object& ref_stk,
         bool spearman, const string& mode) {
          Stock c_ref_stk = ref_stk.is_none() ? Stock() : ref_stk.cast<Stock>();

          // Judge the input type
          if (py::isinstance<FactorSet>(input)) {
              // The input is a FactorSet
              FactorSet factset = input.cast<FactorSet>();
              return SE_MultiFactor(factset, topn, ic_n, ic_rolling_n, c_ref_stk, spearman, mode);
          } else if (py::isinstance<py::sequence>(input)) {
              // The input is a sequence (assumed to be an Indicator list)
              IndicatorList c_inds = python_list_to_vector<Indicator>(input);
              return SE_MultiFactor(c_inds, topn, ic_n, ic_rolling_n, c_ref_stk, spearman, mode);
          } else {
              throw std::invalid_argument(
                "First parameter must be either FactorSet or sequence of Indicator");
          }
      },
      py::arg("input"), py::arg("topn") = 10, py::arg("ic_n") = 5, py::arg("ic_rolling_n") = 120,
      py::arg("ref_stk") = py::none(), py::arg("spearman") = true,
      py::arg("mode") = "MF_ICIRWeight",
      R"(SE_MultiFactor

    Create a multi-factor scoring based selector, supporting several creation ways

    - Specify the MF directly:
      :param MultiFactorBase mf: the directly specified multi-factor composition algorithm
      :param int topn: only select the first topn systems in the cross-section

    - Use a FactorSet:
      :param FactorSet input: the factor set
      :param int topn: only select the first topn systems in the cross-section; when it is less than or equal to 0, there is no limit
      :param int ic_n: the N-day return corresponding to the default IC
      :param int ic_rolling_n: the IC rolling period
      :param Stock ref_stk: the reference security, used for the date alignment; when unspecified, the merged calendar of the constituents' markets is used
      :param bool spearman: use spearman to calculate the correlation coefficient by default, otherwise pearson
      :param str mode: "MF_ICIRWeight" | "MF_ICWeight" | "MF_EqualWeight" the factor composition algorithm name

    - Use an Indicator sequence:
      :param sequence(Indicator) input: the original factor list
      :param int topn: only select the first topn systems in the cross-section; when it is less than or equal to 0, there is no limit
      :param int ic_n: the N-day return corresponding to the default IC
      :param int ic_rolling_n: the IC rolling period
      :param Stock ref_stk: the reference security, used for the date alignment; when unspecified, the merged calendar of the constituents' markets is used
      :param bool spearman: use spearman to calculate the correlation coefficient by default, otherwise pearson
      :param str mode: "MF_ICIRWeight" | "MF_ICWeight" | "MF_EqualWeight" the factor composition algorithm name

    .. code-block:: python
    
        # Use an Indicator list (the original way)
        indicators = [MA(CLOSE(), 5), MA(CLOSE(), 10)]
        selector1 = SE_MultiFactor(indicators, topn=10)
        
        # Use a FactorSet (the new way)
        factor_set = FactorSet(indicators)
        selector2 = SE_MultiFactor(factor_set, topn=10)
        
        # Use the MultiFactor object directly
        mf = MF_ICIRWeight(factor_set, stocks, query)
        selector3 = SE_MultiFactor(mf, topn=10))");

    // The filter default must be None: a py::arg default of SCFilter_IgnoreNan() is evaluated
    // once at module load and then shared by every call that keeps the default.
    // Any non-None filter replaces SCFilter_IgnoreNan instead of chaining after it.
    m.def(
      "SE_MultiFactor2",
      [](const MFPtr& mf, const py::object& filter) {
          SCFilterPtr c_filter =
            filter.is_none() ? SCFilter_IgnoreNan() : filter.cast<SCFilterPtr>();
          return SE_MultiFactor2(mf, c_filter);
      },
      py::arg("mf"), py::arg("filter") = py::none(),
      R"(SE_MultiFactor2

    Create a multi-factor scoring based selector

    :param MultiFactorBase mf: the multi-factor composition algorithm
    :param ScoresFilterBase filter: the scores filter; when None (the default), a fresh
        SCFilter_IgnoreNan() is used

    .. note::
        A non-None filter replaces the default SCFilter_IgnoreNan() entirely instead of chaining
        after it. To keep NaN scores excluded while filtering or grouping, chain it explicitly,
        e.g. ``filter=SCFilter_IgnoreNan() | SCFilter_Group(n, i)``. The same applies to
        ``set_scores_filter``.

    .. note::
        ``set_param("mf_recover_type", recover_type)`` forces the MF factor scores to be computed
        with a fixed recovery type (``Query.NO_RECOVER`` / ``Query.FORWARD`` / ``Query.BACKWARD`` etc.;
        by default it follows the driving query's recovery). Use it to separate MF scoring from
        trading fills: SYS trading backtests should
        use non-forward prices (e.g. ``Query.NO_RECOVER`` to avoid look-ahead bias), while MF scoring
        can use forward-adjusted prices (e.g. ``mf_recover_type=Query.FORWARD``).)");
    // Add the overloads supporting the FactorSet and the Indicator sequence
    m.def(
      "SE_MultiFactor2",
      [](const py::object& input, int ic_n, int ic_rolling_n, const py::object& ref_stk,
         bool spearman, const string& mode, const py::object& filter) {
          Stock c_ref_stk = ref_stk.is_none() ? Stock() : ref_stk.cast<Stock>();
          SCFilterPtr c_filter =
            filter.is_none() ? SCFilter_IgnoreNan() : filter.cast<SCFilterPtr>();

          // Judge the input type
          if (py::isinstance<FactorSet>(input)) {
              // The input is a FactorSet
              FactorSet factset = input.cast<FactorSet>();
              return SE_MultiFactor2(factset, ic_n, ic_rolling_n, c_ref_stk, spearman, mode,
                                     c_filter);
          } else if (py::isinstance<py::sequence>(input)) {
              // The input is a sequence (assumed to be an Indicator list)
              IndicatorList c_inds = python_list_to_vector<Indicator>(input);
              return SE_MultiFactor2(c_inds, ic_n, ic_rolling_n, c_ref_stk, spearman, mode,
                                     c_filter);
          } else {
              throw std::invalid_argument(
                "First parameter must be either FactorSet or sequence of Indicator");
          }
      },
      py::arg("input"), py::arg("ic_n") = 5, py::arg("ic_rolling_n") = 120,
      py::arg("ref_stk") = py::none(), py::arg("spearman") = true,
      py::arg("mode") = "MF_ICIRWeight", py::arg("filter") = py::none(),
      R"(SE_MultiFactor2

    Create a multi-factor scoring based selector, supporting several creation ways

    - Specify the MF directly:
      :param MultiFactorBase mf: the directly specified multi-factor composition algorithm
      :param ScoresFilterBase filter: the scores filter; None (the default) uses a fresh SCFilter_IgnoreNan()

    - Use a FactorSet:
      :param FactorSet input: the factor set
      :param int ic_n: the N-day return corresponding to the default IC
      :param int ic_rolling_n: the IC rolling period
      :param Stock ref_stk: the reference security, used for the date alignment; when unspecified, the merged calendar of the constituents' markets is used
      :param bool spearman: use spearman to calculate the correlation coefficient by default, otherwise pearson
      :param str mode: "MF_ICIRWeight" | "MF_ICWeight" | "MF_EqualWeight" the factor composition algorithm name
      :param ScoresFilterBase filter: the scores filter; None (the default) uses a fresh SCFilter_IgnoreNan()

    - Use an Indicator sequence:
      :param sequence(Indicator) input: the original factor list
      :param int ic_n: the N-day return corresponding to the default IC
      :param int ic_rolling_n: the IC rolling period
      :param Stock ref_stk: the reference security, used for the date alignment; when unspecified, the merged calendar of the constituents' markets is used
      :param bool spearman: use spearman to calculate the correlation coefficient by default, otherwise pearson
      :param str mode: "MF_ICIRWeight" | "MF_ICWeight" | "MF_EqualWeight" the factor composition algorithm name
      :param ScoresFilterBase filter: the scores filter; None (the default) uses a fresh SCFilter_IgnoreNan()

    .. note::
        A non-None filter replaces the default SCFilter_IgnoreNan() entirely instead of chaining
        after it. To keep NaN scores excluded while filtering or grouping, chain it explicitly,
        e.g. ``filter=SCFilter_IgnoreNan() | SCFilter_Group(n, i)``. The same applies to
        ``set_scores_filter``.

    .. note::
        ``set_param("mf_recover_type", recover_type)`` forces the MF factor scores to be computed
        with a fixed recovery type (``Query.NO_RECOVER`` / ``Query.FORWARD`` / ``Query.BACKWARD`` etc.;
        by default it follows the driving query's recovery). Use it to separate MF scoring from
        trading fills: SYS trading backtests should
        use non-forward prices (e.g. ``Query.NO_RECOVER`` to avoid look-ahead bias), while MF scoring
        can use forward-adjusted prices (e.g. ``mf_recover_type=Query.FORWARD``).

    .. code-block:: python
    
        # Use an Indicator list
        indicators = [MA(CLOSE(), 5), MA(CLOSE(), 10)]
        selector1 = SE_MultiFactor2(indicators)
        
        # Use a FactorSet
        factor_set = FactorSet(indicators)
        selector2 = SE_MultiFactor2(factor_set)
        
        # Use the MultiFactor object directly
        mf = MF_ICIRWeight(factor_set, stocks, query)
        selector3 = SE_MultiFactor2(mf))");

    m.def("crtSEOptimal", crtSEOptimal, R"(crtSEOptimal(func)
    
    Quickly create the optimization selector with a custom performance evaluation function

    :param func: a callable object, receiving the parameters (sys, lastdate) and returning a float value)");

    m.def("SE_MaxFundsOptimal", SE_MaxFundsOptimal,
          "The optimization selector maximizing the account assets");

    m.def("SE_PerformanceOptimal", SE_PerformanceOptimal,
          py::arg("key") = "Account Avg Annual Return %", py::arg("mode") = 0,
          R"(SE_PerformanceOptimal(key="Account Avg Annual Return %", mode=0)

    The selector optimizing by the Performance statistics results

    :param string key: the Performance statistics item
    :param int mode:  0 take the system with the maximum statistics result | 1 take the system with the minimum statistics result)");

    m.def(
      "SE_EvaluateOptimal",
      [](py::object evalulate_func) {
          py::object pyfunc = evalulate_func.attr("__call__");
          check_pyfunction_arg_num(pyfunc, 2);
          // The std::function stored in the C++ core may be destroyed on a thread without the
          // GIL; keep the captured Python object gil-safe.
          auto safe_func = make_gil_safe(evalulate_func);
          return SE_EvaluateOptimal([safe_func](const SystemPtr& sys, const Datetime& enddate) {
              py::gil_scoped_acquire gil;
              py::object pyfunc = safe_func->attr("__call__");
              return pyfunc(sys, enddate).cast<double>();
          });
      },
      R"(SE_EvaluateOptimal(evalulate_func)

    The selector optimizing with a custom function

    :param func: a callable object, receiving the parameters (sys, lastdate) and returning a float value)");
}