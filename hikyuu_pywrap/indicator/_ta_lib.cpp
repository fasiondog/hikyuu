/*
 *  Copyright (c) 2024 hikyuu.org
 *
 *  Created on: 2024-12-18
 *      Author: fasiondog
 */

#include "hikyuu/config.h"
#include "../pybind_utils.h"

namespace py = pybind11;
using namespace hku;

#if HKU_ENABLE_TA_LIB
#include <hikyuu/indicator_talib/ta_crt.h>

#define TA_IN1_OUT_PY(func, doc)                             \
    m.def(#func, py::overload_cast<>(func));                 \
    m.def(#func, py::overload_cast<const Indicator&>(func)); \
    m.def(#func, py::overload_cast<Indicator::value_t>(func), doc);

#define TA_IN1_OUT_N_PY(func, period, doc)                                        \
    m.def(#func, py::overload_cast<int>(func), py::arg("n") = period);            \
    m.def(#func, py::overload_cast<const IndParam&>(func));                       \
    m.def(#func, py::overload_cast<const Indicator&, const IndParam&>(func));     \
    m.def(#func, py::overload_cast<const Indicator&, const Indicator&>(func));    \
    m.def(#func, py::overload_cast<const Indicator&, int>(func), py::arg("data"), \
          py::arg("n") = period, doc);

#define TA_IN2_OUT_PY(func, description)                                            \
    m.def(#func, py::overload_cast<bool>(func), py::arg("fill_null") = true);       \
    m.def(#func, py::overload_cast<const Indicator&, const Indicator&, bool>(func), \
          py::arg("ind1"), py::arg("ind2"), py::arg("fill_null") = true,            \
          description "\n\n:param Indicator ind1: input1\n:param Indicator ind2: input2");

#define TA_IN2_OUT_N_PY(func, period, description)                                              \
    m.def(#func, py::overload_cast<int, bool>(func), py::arg("n") = period,                     \
          py::arg("fill_null") = true);                                                         \
    m.def(#func, py::overload_cast<const Indicator&, const Indicator&, int, bool>(func),        \
          py::arg("ind1"), py::arg("ind2"), py::arg("n") = period, py::arg("fill_null") = true, \
          description);

#define TA_K_OUT_PY(func, doc)               \
    m.def(#func, py::overload_cast<>(func)); \
    m.def(#func, py::overload_cast<const KData&>(func), py::arg("data"), doc);

#define TA_K_OUT_N_PY(func, period, doc)                                      \
    m.def(#func, py::overload_cast<int>(func), py::arg("n") = period);        \
    m.def(#func, py::overload_cast<const KData&, int>(func), py::arg("data"), \
          py::arg("n") = period, doc);

#define TA_K_OUT_P_D_PY(func, param, param_val, doc)                             \
    m.def(#func, py::overload_cast<double>(func), py::arg(#param) = param_val);  \
    m.def(#func, py::overload_cast<const KData&, double>(func), py::arg("data"), \
          py::arg(#param) = param_val, doc);

void export_Indicator_ta_lib(py::module& m) {
    TA_K_OUT_N_PY(TA_ACCBANDS, 20, R"(TA_ACCBANDS - Acceleration Bands

:param KData data: input KData
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_PY(TA_ACOS, "TA_ACOS - Vector Trigonometric ACos")
    TA_K_OUT_PY(TA_AD, "TA_AD - Chaikin A/D Line")
    TA_IN2_OUT_PY(TA_ADD, "TA_ADD - Vector Arithmetic Add")

    m.def("TA_ADOSC", py::overload_cast<int, int>(TA_ADOSC), py::arg("fast_n") = 3,
          py::arg("slow_n") = 10);
    m.def("TA_ADOSC", py::overload_cast<const KData&, int, int>(TA_ADOSC), py::arg("data"),
          py::arg("fast_n") = 3, py::arg("slow_n") = 10, R"(TA_ADOSC - Chaikin A/D Oscillator

:param KData data: input KData
:param int fast_n: Number of period for the fast MA (From 2 to 100000)
:param int slow_n: Number of period for the slow MA (From 2 to 100000))");

    TA_K_OUT_N_PY(TA_ADX, 14, R"(TA_ADX - Average Directional Movement Index

:param KData data: input KData
:param int n: Number of period (From 2 to 100000))")

    TA_K_OUT_N_PY(TA_ADXR, 14, R"(TA_ADXR - Average Directional Movement Index Rating

:param KData data: input KData
:param int n: Number of period (From 2 to 100000))")

    m.def("TA_APO", py::overload_cast<int, int, int>(TA_APO), py::arg("fast_n") = 12,
          py::arg("slow_n") = 26, py::arg("matype") = 0);
    m.def("TA_APO", py::overload_cast<const Indicator&, int, int, int>(TA_APO), py::arg("data"),
          py::arg("fast_n") = 12, py::arg("slow_n") = 26, py::arg("matype") = 0,
          R"(TA_APO - Absolute Price Oscillator

:param Indicator data: input data
:param int fast_n: Number of period for the fast MA (From 2 to 100000)
:param int slow_n: Number of period for the slow MA (From 2 to 100000)    
:param int matype: Type of Moving Average)");

    TA_K_OUT_N_PY(TA_AROON, 14, R"(TA_AROON - Aroon

:param KData data: input KData
:param int n: Number of period (From 2 to 100000)
:return: result(0) - Aroon down
         result(1) - Aroon up")

    TA_K_OUT_N_PY(TA_AROONOSC, 14, R"(TA_AROONOSC - Aroon Oscillator

:param KData data: input KData
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_PY(TA_ASIN, "TA_ASIN - Vector Trigonometric ASin")
    TA_IN1_OUT_PY(TA_ATAN, "TA_ATAN - Vector Trigonometric ATan")

    TA_K_OUT_N_PY(TA_ATR, 14, R"(TA_ATR - Average True Range
    
:param KData data: input KData
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_N_PY(TA_AVGDEV, 14, R"(TA_AVGDEV - Average Deviation

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000))")

    TA_K_OUT_PY(TA_AVGPRICE, "TA_AVGPRICE - Average Price")

    m.def("TA_BBANDS", py::overload_cast<int, double, double, int>(TA_BBANDS), py::arg("n") = 5,
          py::arg("nbdevup") = 2., py::arg("nbdevdn") = 2., py::arg("matype") = 0);
    m.def("TA_BBANDS", py::overload_cast<const Indicator&, int, double, double, int>(TA_BBANDS),
          py::arg("data"), py::arg("n") = 5, py::arg("nbdevup") = 2., py::arg("nbdevdn") = 2.,
          py::arg("matype") = 0, R"(TA_BBANDS - Bollinger Bands
          
:param Indicator data: input data
:param int n: Number of periode (From 1 to 100000)
:param float nbdevup: Deviation multiplier for upper band
:param float nbdevdn: Deviation multiplier for lower band
:rtype: an Indicator with three result sets

    * result(0): Upper Band
    * result(1): Middle Band
    * result(2): Lower Band)");

    TA_IN2_OUT_N_PY(TA_BETA, 5, R"(TA_BETA - Beta

:param Indicator ind1: input1
:param Indicator ind2: input2
:param int n: Number of periode (From 1 to 100000))")

    TA_K_OUT_PY(TA_BOP, "TA_BOP - Balance Of Power")

    TA_K_OUT_N_PY(TA_CCI, 14, R"(TA_CCI - Commodity Channel Index

:param KData data: input KData
:param int n: Number of period (From 2 to 100000))")

    TA_K_OUT_PY(TA_CDL2CROWS, "TA_CDL2CROWS - Two Crows")
    TA_K_OUT_PY(TA_CDL3BLACKCROWS, "TA_CDL3BLACKCROWS - Three Black Crows")
    TA_K_OUT_PY(TA_CDL3INSIDE, "TA_CDL3INSIDE - Three Inside Up/Down")
    TA_K_OUT_PY(TA_CDL3LINESTRIKE, "TA_CDL3LINESTRIKE - Three-Line Strike")
    TA_K_OUT_PY(TA_CDL3OUTSIDE, "TA_CDL3OUTSIDE - Three Outside Up/Down")
    TA_K_OUT_PY(TA_CDL3STARSINSOUTH, "TA_CDL3STARSINSOUTH - Three Stars In The South")
    TA_K_OUT_PY(TA_CDL3WHITESOLDIERS, "TA_CDL3WHITESOLDIERS - Three Advancing White Soldiers")
    TA_K_OUT_P_D_PY(TA_CDLABANDONEDBABY, penetration, 3.000000e-1,
                    R"(TA_CDLABANDONEDBABY - Abandoned Baby

:param KData data: input KData
:param float penetration: Percentage of penetration of a candle within another candle (>=0))")

    TA_K_OUT_PY(TA_CDLADVANCEBLOCK, "TA_CDLADVANCEBLOCK - Advance Block")
    TA_K_OUT_PY(TA_CDLBELTHOLD, "TA_CDLBELTHOLD - Belt-hold")
    TA_K_OUT_PY(TA_CDLBREAKAWAY, "TA_CDLBREAKAWAY - Breakaway")
    TA_K_OUT_PY(TA_CDLCLOSINGMARUBOZU, "TA_CDLCLOSINGMARUBOZU - Closing Marubozu")
    TA_K_OUT_PY(TA_CDLCONCEALBABYSWALL, "TA_CDLCONCEALBABYSWALL - Concealing Baby Swallow")
    TA_K_OUT_PY(TA_CDLCOUNTERATTACK, "TA_CDLCOUNTERATTACK - Counterattack")
    TA_K_OUT_P_D_PY(TA_CDLDARKCLOUDCOVER, penetration, 5.000000e-1,
                    R"(TA_CDLDARKCLOUDCOVER - Dark Cloud Cover

:param KData data: input KData
:param float penetration: Percentage of penetration of a candle within another candle (>=0))")

    TA_K_OUT_PY(TA_CDLDOJI, "TA_CDLDOJI - Doji")
    TA_K_OUT_PY(TA_CDLDOJISTAR, "TA_CDLDOJISTAR - Doji Star")
    TA_K_OUT_PY(TA_CDLDRAGONFLYDOJI, "TA_CDLDRAGONFLYDOJI - Dragonfly Doji")
    TA_K_OUT_PY(TA_CDLENGULFING, "TA_CDLENGULFING - Engulfing Pattern")
    TA_K_OUT_P_D_PY(TA_CDLEVENINGDOJISTAR, penetration, 3.000000e-1,
                    R"(TA_CDLEVENINGDOJISTAR - Evening Doji Star

:param KData data: input KData
:param float penetration: Percentage of penetration of a candle within another candle (>=0))")

    TA_K_OUT_P_D_PY(TA_CDLEVENINGSTAR, penetration, 3.000000e-1,
                    R"(TA_CDLEVENINGSTAR - Evening Star
            
:param KData data: input KData
:param float penetration: Percentage of penetration of a candle within another candle (>=0))")

    TA_K_OUT_PY(TA_CDLGAPSIDESIDEWHITE,
                "TA_CDLGAPSIDESIDEWHITE - Up/Down-gap side-by-side white lines")
    TA_K_OUT_PY(TA_CDLGRAVESTONEDOJI, "TA_CDLGRAVESTONEDOJI - Gravestone Doji")
    TA_K_OUT_PY(TA_CDLHAMMER, "TA_CDLHAMMER - Hammer")
    TA_K_OUT_PY(TA_CDLHANGINGMAN, "TA_CDLHANGINGMAN - Hanging Man")
    TA_K_OUT_PY(TA_CDLHARAMI, "TA_CDLHARAMI - Harami Pattern")
    TA_K_OUT_PY(TA_CDLHARAMICROSS, "TA_CDLHARAMICROSS - Harami Cross Pattern")
    TA_K_OUT_PY(TA_CDLHIGHWAVE, "TA_CDLHIGHWAVE - High-Wave Candle")
    TA_K_OUT_PY(TA_CDLHIKKAKE, "TA_CDLHIKKAKE - Hikkake Pattern")
    TA_K_OUT_PY(TA_CDLHIKKAKEMOD, "TA_CDLHIKKAKEMOD - Modified Hikkake Pattern")
    TA_K_OUT_PY(TA_CDLHOMINGPIGEON, "TA_CDLHOMINGPIGEON - Homing Pigeon")
    TA_K_OUT_PY(TA_CDLIDENTICAL3CROWS, "TA_CDLIDENTICAL3CROWS - Identical Three Crows")
    TA_K_OUT_PY(TA_CDLINNECK, "TA_CDLINNECK - In-Neck Pattern")
    TA_K_OUT_PY(TA_CDLINVERTEDHAMMER, "TA_CDLINVERTEDHAMMER - Inverted Hammer")
    TA_K_OUT_PY(TA_CDLKICKING, "TA_CDLKICKING - Kicking")
    TA_K_OUT_PY(TA_CDLKICKINGBYLENGTH,
                "TA_CDLKICKINGBYLENGTH - Kicking - bull/bear determined by the longer marubozu")
    TA_K_OUT_PY(TA_CDLLADDERBOTTOM, "TA_CDLLADDERBOTTOM - Ladder Bottom")
    TA_K_OUT_PY(TA_CDLLONGLEGGEDDOJI, "TA_CDLLONGLEGGEDDOJI - Long Legged Doji")
    TA_K_OUT_PY(TA_CDLLONGLINE, "TA_CDLLONGLINE - Long Line Candle")
    TA_K_OUT_PY(TA_CDLMARUBOZU, "TA_CDLMARUBOZU - Marubozu")
    TA_K_OUT_PY(TA_CDLMATCHINGLOW, "TA_CDLMATCHINGLOW - Matching Low")
    TA_K_OUT_P_D_PY(TA_CDLMATHOLD, penetration, 5.000000e-1, R"(TA_CDLMATHOLD - Mat Hold

:param KData data: input KData
:param float penetration: Percentage of penetration of a candle within another candle (>=0))")

    TA_K_OUT_P_D_PY(TA_CDLMORNINGDOJISTAR, penetration, 3.000000e-1,
                    R"(TA_CDLMORNINGDOJISTAR - Morning Doji Star

:param KData data: input KData
:param float penetration: Percentage of penetration of a candle within another candle (>=0))")

    TA_K_OUT_P_D_PY(TA_CDLMORNINGSTAR, penetration, 3.000000e-1,
                    R"(TA_CDLMORNINGSTAR - Morning Star

:param KData data: input KData
:param float penetration: Percentage of penetration of a candle within another candle (>=0))")

    TA_K_OUT_PY(TA_CDLONNECK, "TA_CDLONNECK - On-Neck Pattern")
    TA_K_OUT_PY(TA_CDLPIERCING, "TA_CDLPIERCING - Piercing Pattern")
    TA_K_OUT_PY(TA_CDLRICKSHAWMAN, "TA_CDLRICKSHAWMAN - Rickshaw Man")
    TA_K_OUT_PY(TA_CDLRISEFALL3METHODS, "TA_CDLRISEFALL3METHODS - Rising/Falling Three Methods")
    TA_K_OUT_PY(TA_CDLSEPARATINGLINES, "TA_CDLSEPARATINGLINES - Separating Lines")
    TA_K_OUT_PY(TA_CDLSHOOTINGSTAR, "TA_CDLSHOOTINGSTAR - Shooting Star")
    TA_K_OUT_PY(TA_CDLSHORTLINE, "TA_CDLSHORTLINE - Short Line Candle")
    TA_K_OUT_PY(TA_CDLSPINNINGTOP, "TA_CDLSPINNINGTOP - Spinning Top")
    TA_K_OUT_PY(TA_CDLSTALLEDPATTERN, "TA_CDLSTALLEDPATTERN - Stalled Pattern")
    TA_K_OUT_PY(TA_CDLSTICKSANDWICH, "TA_CDLSTICKSANDWICH - Stick Sandwich")
    TA_K_OUT_PY(TA_CDLTAKURI, "TA_CDLTAKURI - Takuri (Dragonfly Doji with very long lower shadow)")
    TA_K_OUT_PY(TA_CDLTASUKIGAP, "TA_CDLTASUKIGAP - Tasuki Gap")
    TA_K_OUT_PY(TA_CDLTHRUSTING, "TA_CDLTHRUSTING - Thrusting Pattern")
    TA_K_OUT_PY(TA_CDLTRISTAR, "TA_CDLTRISTAR - Tristar Pattern")
    TA_K_OUT_PY(TA_CDLUNIQUE3RIVER, "TA_CDLUNIQUE3RIVER - Unique 3 River")
    TA_K_OUT_PY(TA_CDLUPSIDEGAP2CROWS, "TA_CDLUPSIDEGAP2CROWS - Upside Gap Two Crows")
    TA_K_OUT_PY(TA_CDLXSIDEGAP3METHODS,
                "TA_CDLXSIDEGAP3METHODS - Upside/Downside Gap Three Methods")

    TA_IN1_OUT_PY(TA_CEIL, "TA_CEIL - Vector Ceil")

    TA_IN1_OUT_N_PY(TA_CMO, 14, R"(TA_CMO - Chande Momentum Oscillator

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000))")

    TA_IN2_OUT_N_PY(TA_CORREL, 30, R"(TA_CORREL - Pearson's Correlation Coefficient (r)
    
:param Indicator ind1: input1
:param Indicator ind2: input2
:param int n: Number of periode (From 1 to 100000))")

    TA_IN1_OUT_PY(TA_COS, "TA_COS - Vector Trigonometric Cos")
    TA_IN1_OUT_PY(TA_COSH, "TA_COSH - Vector Trigonometric Cosh")
    TA_IN1_OUT_N_PY(TA_DEMA, 30, R"(TA_DEMA - Double Exponential Moving Average

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000))")

    TA_IN2_OUT_PY(TA_DIV, "TA_DIV - Vector Arithmetic Div")
    TA_K_OUT_N_PY(TA_DX, 14, R"(TA_DX - Directional Movement Index

:param KData data: input KData
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_N_PY(TA_EMA, 30, R"(TA_EMA - Exponential Moving Average

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_PY(TA_EXP, "TA_EXP - Vector Arithmetic Exp")
    TA_IN1_OUT_PY(TA_FLOOR, "TA_FLOOR - Vector Floor")
    TA_IN1_OUT_PY(TA_HT_DCPERIOD, "TA_HT_DCPERIOD - Hilbert Transform - Dominant Cycle Period")
    TA_IN1_OUT_PY(TA_HT_DCPHASE, "TA_HT_DCPHASE - Hilbert Transform - Dominant Cycle Phase")
    TA_IN1_OUT_PY(TA_HT_PHASOR, R"(TA_HT_PHASOR - Hilbert Transform - Phasor Components

:return: result(0) - outInPhase
         result(1) - outQuadrature)")

    TA_IN1_OUT_PY(TA_HT_SINE, R"(TA_HT_SINE - Hilbert Transform - SineWave
:return: result(0) - outSine
         result(1) - outLeadSine)")

    TA_IN1_OUT_PY(TA_HT_TRENDLINE, "TA_HT_TRENDLINE - Hilbert Transform - Instantaneous Trendline")
    TA_IN1_OUT_PY(TA_HT_TRENDMODE, "TA_HT_TRENDMODE - Hilbert Transform - Trend vs Cycle Mode")
    TA_K_OUT_N_PY(TA_IMI, 14, R"(TA_IMI - Intraday Momentum Index

:param KData data: input KData
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_N_PY(TA_KAMA, 30, R"(TA_KAMA - Kaufman Adaptive Moving Average

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_N_PY(TA_LINEARREG_ANGLE, 14, R"(TA_LINEARREG_ANGLE - Linear Regression Angle

:param KData data: input KData
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_N_PY(TA_LINEARREG_INTERCEPT, 14,
                    R"(TA_LINEARREG_INTERCEPT - Linear Regression Intercept

:param KData data: input KData
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_N_PY(TA_LINEARREG_SLOPE, 14, R"(TA_LINEARREG_SLOPE - Linear Regression Slope

:param KData data: input KData
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_N_PY(TA_LINEARREG, 14, R"(TA_LINEARREG - Linear Regression

:param KData data: input KData
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_PY(TA_LN, "TA_LN - Vector Log Natural")
    TA_IN1_OUT_PY(TA_LOG10, "TA_LOG10 - Vector Log10")

    m.def("TA_MA", py::overload_cast<int, int>(TA_MA), py::arg("n") = 30, py::arg("matype") = 0);
    m.def("TA_MA", py::overload_cast<const Indicator&, int, int>(TA_MA), py::arg("data"),
          py::arg("n") = 30, py::arg("matype") = 0, R"(TA_MA - Moving average

:param Indicator data: input data
:param int n: Number of periode (From 1 to 100000)
:param int matype: Type of Moving Average)");

    m.def("TA_MACD", py::overload_cast<int, int, int>(TA_MACD), py::arg("fast_n") = 12,
          py::arg("slow_n") = 26, py::arg("signal_n") = 9);
    m.def("TA_MACD", py::overload_cast<const Indicator&, int, int, int>(TA_MACD), py::arg("data"),
          py::arg("fast_n") = 12, py::arg("slow_n") = 26, py::arg("signal_n") = 9,
          R"(TA_MACD - Moving Average Convergence/Divergence

:param Indicator data: input data
:param int fast_n: Number of periode for fast MA (From 2 to 100000)
:param int slow_n: Number of periode for slow MA (From 2 to 100000)
:param int signal_n: Smoothing for the signal line (nb of period) (From 1 to 100000))");

    m.def("TA_MACDEXT", py::overload_cast<int, int, int, int, int, int>(TA_MACDEXT),
          py::arg("fast_n") = 12, py::arg("slow_n") = 26, py::arg("signal_n") = 9,
          py::arg("fast_matype") = 0, py::arg("slow_matype") = 0, py::arg("signal_matype") = 0);
    m.def("TA_MACDEXT",
          py::overload_cast<const Indicator&, int, int, int, int, int, int>(TA_MACDEXT),
          py::arg("data"), py::arg("fast_n") = 12, py::arg("slow_n") = 26, py::arg("signal_n") = 9,
          py::arg("fast_matype") = 0, py::arg("slow_matype") = 0, py::arg("signal_matype") = 0,
          R"(TA_MACDEXT - MACD with controllable MA type

:param Indicator data: input data
:param int fast_n: Number of periode for fast MA (From 2 to 100000)
:param int slow_n: Number of periode for slow MA (From 2 to 100000)
:param int signal_n: Smoothing for the signal line (nb of period) (From 1 to 100000)
:param int fast_matype: Type of Moving Average for fast MA
:param int slow_matype: Type of Moving Average for slow MA
:param int signal_matype: Type of Moving Average for signal line)");

    TA_IN1_OUT_N_PY(TA_MACDFIX, 9, R"(TA_MACDFIX - Moving Average Convergence/Divergence Fix 12/26

:param Indicator data: input data
:param int n: Smoothing for the signal line (nb of period) (From 1 to 100000)
:return: result(0) - outMACD
         result(1) - outMACDSignal
         result(2) - outMACDHist)")

    m.def("TA_MAMA", py::overload_cast<double, double>(TA_MAMA),
          py::arg("fast_limit") = 5.000000e-1, py::arg("slow_limit") = 5.000000e-2);
    m.def("TA_MAMA", py::overload_cast<const Indicator&, double, double>(TA_MAMA), py::arg("data"),
          py::arg("fast_limit") = 5.000000e-1, py::arg("slow_limit") = 5.000000e-2,
          R"(TA_MAMA - MESA Adaptive Moving Average

:param Indicator data: input data
:param float fast_limit: Fast limit (From 0.01 to 0.99)
:param float slow_limit: Slow limit (From 0.01 to 0.99))");

    m.def("TA_MAVP", py::overload_cast<const Indicator&, int, int, int, bool>(TA_MAVP),
          py::arg("ref_ind"), py::arg("min_n") = 2, py::arg("max_n") = 30, py::arg("matype") = 0,
          py::arg("fill_null") = true);
    m.def("TA_MAVP",
          py::overload_cast<const Indicator&, const Indicator&, int, int, int, bool>(TA_MAVP),
          py::arg("ind1"), py::arg("ind2"), py::arg("min_n") = 2, py::arg("max_n") = 30,
          py::arg("matype") = 0, py::arg("fill_null") = true,
          R"(TA_MAVP - Moving average with variable period

:param Indicator ind1: input1
:param Indicator ind2: input2
:param int min_n: Value less than minimum will be changed to Minimum period (From 2 to 100000)
:param int max_n: Value higher than maximum will be changed to Maximum period (From 2 to 100000)
:param int matype: Type of Moving Average
:param bool fill_null: fill the missing date data with the nan values during the date alignment)");

    TA_IN1_OUT_N_PY(TA_MAX, 30, R"(TA_MAX - Highest value over a specified period

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_N_PY(TA_MAXINDEX, 30,
                    R"(TA_MAXINDEX - Index of highest value over a specified period

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000))")

    TA_K_OUT_PY(TA_MEDPRICE, "TA_MEDPRICE - Median Price")
    TA_K_OUT_N_PY(TA_MFI, 14, R"(TA_MFI - Money Flow Index

:param KData data: input KData
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_N_PY(TA_MIDPOINT, 14, R"(TA_MIDPOINT - MidPoint over period

:param Indicator data: input
:param int n: Number of period (From 2 to 100000))")

    TA_K_OUT_N_PY(TA_MIDPRICE, 14, R"(TA_MIDPRICE - Midpoint Price over period

:param KData data: input KData
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_N_PY(TA_MIN, 30, R"(TA_MIN - Lowest value over a specified period

:param Indicator data: input
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_N_PY(TA_MININDEX, 30, R"(TA_MININDEX - Index of lowest value over a specified period

:param Indicator data: input
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_N_PY(TA_MINMAX, 30, R"(TA_MINMAX - Lowest and highest values over a specified period

:param Indicator data: input
:param int n: Number of period (From 2 to 100000)
:return: result(0) - outMin
         result(1) - outMax)")

    TA_IN1_OUT_N_PY(
      TA_MINMAXINDEX, 30,
      R"(TA_MINMAXINDEX - Indexes of lowest and highest values over a specified period
    
:param Indicator data: input
:param int n: Number of period (From 2 to 100000)
:return: result(0) - outMinIdx
         result(1) - outMaxIdx)")

    TA_K_OUT_N_PY(TA_MINUS_DI, 14, R"(TA_MINUS_DI - Minus Directional Indicator

:param KData data: input KData
:param int n: Number of period (From 1 to 100000))")

    TA_K_OUT_N_PY(TA_MINUS_DM, 14, R"(TA_MINUS_DM - Minus Directional Movement

:param KData data: input KData
:param int n: Number of period (From 1 to 100000))")

    m.def("TA_PPO", py::overload_cast<int, int, int>(TA_PPO), py::arg("fast_n") = 12,
          py::arg("slow_n") = 26, py::arg("matype") = 0);
    m.def("TA_PPO", py::overload_cast<const Indicator&, int, int, int>(TA_PPO), py::arg("data"),
          py::arg("fast_n") = 12, py::arg("slow_n") = 26, py::arg("matype") = 0,
          R"(TA_PPO - Percentage Price Oscillator

:param Indicator data: input data
:param int fast_n: Number of periode for fast MA (From 2 to 100000)
:param int slow_n: Number of periode for slow MA (From 2 to 100000)
:param int matype: Type of Moving Average)");

    TA_IN1_OUT_N_PY(TA_MOM, 10, R"(TA_MOM - Momentum
    
:param Indicator data: input data
:param int n: Number of period (From 1 to 100000))")

    TA_IN2_OUT_PY(TA_MULT, "TA_MULT - Vector Arithmetic Mult")
    TA_K_OUT_N_PY(TA_NATR, 14, R"(TA_NATR - Normalized Average True Range

:param KData data: input KData
:param int n: Number of period (From 1 to 100000))")

    TA_K_OUT_PY(TA_OBV, "TA_OBV - On Balance Volume")
    TA_K_OUT_N_PY(TA_PLUS_DI, 14, R"(TA_PLUS_DI - Plus Directional Indicator

:param KData data: input KData
:param int n: Number of period (From 1 to 100000))")

    TA_K_OUT_N_PY(TA_PLUS_DM, 14, R"(TA_PLUS_DM - Plus Directional Movement

:param KData data: input KData
:param int n: Number of period (From 1 to 100000))")

    TA_IN1_OUT_N_PY(TA_ROC, 10, R"(TA_ROC - Rate of change : ((price/prevPrice)-1)*100
    
:param Indicator data: input data
:param int n: Number of period (From 1 to 100000))")

    TA_IN1_OUT_N_PY(TA_ROCP, 10,
                    R"(TA_ROCP - Rate of change Percentage: (price-prevPrice)/prevPrice

:param Indicator data: input data
:param int n: Number of period (From 1 to 100000))")

    TA_IN1_OUT_N_PY(TA_ROCR, 10, R"(TA_ROCR - Rate of change ratio: (price/prevPrice)

:param Indicator data: input data
:param int n: Number of period (From 1 to 100000))")

    TA_IN1_OUT_N_PY(TA_ROCR100, 10,
                    R"(TA_ROCR100 - Rate of change ratio 100 scale: (price/prevPrice)*100

:param Indicator data: input data
:param int n: Number of period (From 1 to 100000))")

    TA_IN1_OUT_N_PY(TA_RSI, 14, R"(TA_RSI - Relative Strength Index

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000))")

    m.def("TA_SAR", py::overload_cast<double, double>(TA_SAR), py::arg("acceleration") = 0.02,
          py::arg("maximum") = 0.2);
    m.def("TA_SAR", py::overload_cast<const KData&, double, double>(TA_SAR), py::arg("data"),
          py::arg("acceleration") = 0.02, py::arg("maximum") = 0.2, R"(TA_SAR - Parabolic SAR

:param KData data: input KData object
:param float acceleration: Acceleration Factor used up to the Maximum value (>= 0.0)
:param float maximum: Acceleration Factor Maximum value (>= 0.0))");

    m.def(
      "TA_SAREXT",
      py::overload_cast<double, double, double, double, double, double, double, double>(TA_SAREXT),
      py::arg("startvalue") = 0.0, py::arg("offsetonreverse") = 0.0,
      py::arg("accelerationinitlong") = 0.02, py::arg("accelerationlong") = 0.02,
      py::arg("accelerationmaxlong") = 0.2, py::arg("accelerationinitshort") = 0.02,
      py::arg("accelerationshort") = 0.02, py::arg("accelerationmaxshort") = 0.2);
    m.def("TA_SAREXT",
          py::overload_cast<const KData&, double, double, double, double, double, double, double,
                            double>(TA_SAREXT),
          py::arg("data"), py::arg("startvalue") = 0.0, py::arg("offsetonreverse") = 0.0,
          py::arg("accelerationinitlong") = 0.02, py::arg("accelerationlong") = 0.02,
          py::arg("accelerationmaxlong") = 0.2, py::arg("accelerationinitshort") = 0.02,
          py::arg("accelerationshort") = 0.02, py::arg("accelerationmaxshort") = 0.2,
          R"(TA_SAREXT - Parabolic SAR - Extended

:param KData data: input KData object
:param float startvalue: Start value and direction. 0 for Auto, >0 for Long, <0 for Short
:param float offsetonreverse: Percent offset added/removed to initial stop on short/long reversal (>= 0.0)
:param float accelerationinitlong: Acceleration Factor initial value for the Long direction (>= 0.0)
:param float accelerationlong: Acceleration Factor for the Long direction (>= 0.0)
:param float accelerationmaxlong: Acceleration Factor maximum value for the Long direction (>= 0.0)
:param float accelerationinitshort: Acceleration Factor initial value for the Short direction (>= 0.0)
:param float accelerationshort: Acceleration Factor for the Short direction (>= 0.0)
:param float accelerationmaxshort: Acceleration Factor maximum value for the Short direction(>= 0.0))");

    TA_IN1_OUT_PY(TA_SIN, "TA_SIN - Vector Trigonometric Sin")
    TA_IN1_OUT_PY(TA_SINH, "TA_SINH - Vector Trigonometric Sinh")

    TA_IN1_OUT_N_PY(TA_SMA, 30, R"(TA_SMA - Simple Moving Average
    
:param Indicator data: input data
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_PY(TA_SQRT, "TA_SQRT - Vector Square Root")

    m.def("TA_STDDEV", py::overload_cast<int, double>(TA_STDDEV), py::arg("n") = 5,
          py::arg("nbdev") = 1.0);
    m.def("TA_STDDEV", py::overload_cast<const Indicator&, int, double>(TA_STDDEV), py::arg("data"),
          py::arg("n") = 5, py::arg("nbdev") = 1.0, R"(TA_STDDEV - Standard Deviation

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000)
:param float nbdev: Nb of deviations)");

    m.def("TA_STOCH", py::overload_cast<int, int, int, int, int>(TA_STOCH), py::arg("fastk_n") = 5,
          py::arg("slowk_n") = 3, py::arg("slowk_matype") = 0, py::arg("slowd_n") = 3,
          py::arg("slowd_matype") = 0);
    m.def("TA_STOCH", py::overload_cast<const KData&, int, int, int, int, int>(TA_STOCH),
          py::arg("data"), py::arg("fastk_n") = 5, py::arg("slowk_n") = 3,
          py::arg("slowk_matype") = 0, py::arg("slowd_n") = 3, py::arg("slowd_matype") = 0,
          R"(TA_STOCH - Stochastic
          
:parma KData data: KData object
:param int fastk_n: Time period for building the Fast-K line (From 1 to 100000)
:param int slowk_n: Smoothing for making the Slow-K line. Usually set to 3 (From 1 to 100000)
:param int slowk_matype: Type of Moving Average for Slow K (From 0 to 8)
:param int slowd_n: Smoothing for making the Slow-D line (From 1 to 100000)
:param int slowd_matype: Type of Moving Average for Slow D (From 0 to 8))  
:return: result0 - slow K 
         result1 - slow D)");

    m.def("TA_STOCHF", py::overload_cast<int, int, int>(TA_STOCHF), py::arg("fastk_n") = 5,
          py::arg("fastd_n") = 3, py::arg("fastd_matype") = 0);
    m.def("TA_STOCHF", py::overload_cast<const KData&, int, int, int>(TA_STOCHF), py::arg("data"),
          py::arg("fastk_n") = 5, py::arg("fastd_n") = 3, py::arg("fastd_matype") = 0,
          R"(TA_STOCHF - Stochastic Fast

:param KData data: input KData object
:param int fastk_n: Time period for building the Fast-K line (From 1 to 100000)
:param int fastd_n: Smoothing for making the Fast-D line. Usually set to 3 (From 1 to 100000)
:param int fastd_matype: Type of Moving Average for Fast D (From 0 to 8))
:return: result0 - fast K 
         result1 - fast D)");

    m.def("TA_STOCHRSI", py::overload_cast<int, int, int, int>(TA_STOCHRSI), py::arg("n") = 14,
          py::arg("fastk_n") = 5, py::arg("fastd_n") = 3, py::arg("matype") = 0);
    m.def("TA_STOCHRSI", py::overload_cast<const Indicator&, int, int, int, int>(TA_STOCHRSI),
          py::arg("data"), py::arg("n") = 14, py::arg("fastk_n") = 5, py::arg("fastd_n") = 3,
          py::arg("matype") = 0, R"(TA_STOCHRSI - Stochastic Relative Strength Index

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000)
:param int fastk_n: Time period for building the Fast-K line (From 1 to 100000)
:param int fastd_n: Smoothing for making the Fast-D line. Usually set to 3 (From 1 to 100000)
:param int matype: Type of Moving Average for Fast D (From 0 to 8))
:return: result0 - fast K 
         result1 - fast D)");

    TA_IN2_OUT_PY(TA_SUB, "TA_SUB - Vector Arithmetic Subtraction")
    TA_IN1_OUT_N_PY(TA_SUM, 30, R"(TA_SUM - Summation

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000))")

    m.def("TA_T3", py::overload_cast<int, double>(TA_T3), py::arg("n") = 5,
          py::arg("vfactor") = 7.000000e-1);
    m.def("TA_T3", py::overload_cast<const Indicator&, int, double>(TA_T3), py::arg("data"),
          py::arg("n") = 5, py::arg("vfactor") = 7.000000e-1,
          R"(TA_T3 - Triple Exponential Moving Average (T3)

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000)
:param float vfactor: Volume Factor (From 0 to 1))");

    TA_IN1_OUT_PY(TA_TAN, "TA_TAN - Vector Trigonometric Tan")
    TA_IN1_OUT_PY(TA_TANH, "TA_TANH - Vector Trigonometric Tanh")
    TA_IN1_OUT_N_PY(TA_TEMA, 30, R"(TA_TEMA - Triple Exponential Moving Average

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000))")

    TA_K_OUT_PY(TA_TRANGE, "TA_TRANGE - True Range")
    TA_IN1_OUT_N_PY(TA_TRIMA, 30, R"(TA_TRIMA - Triangular Moving Average

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_N_PY(TA_TRIX, 30, R"(TA_TRIX - 1-day Rate-Of-Change (ROC) of a Triple Smooth EMA

:param Indicator data: input data
:param int n: Number of period (From 1 to 100000))")

    TA_IN1_OUT_N_PY(TA_TSF, 14, R"(TA_TSF - Time Series Forecast

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000))")

    TA_K_OUT_PY(TA_TYPPRICE, "TA_TYPPRICE - Typical Price")

    m.def("TA_ULTOSC", py::overload_cast<int, int, int>(TA_ULTOSC), py::arg("n1") = 7,
          py::arg("n2") = 14, py::arg("n3") = 28);
    m.def("TA_ULTOSC", py::overload_cast<const KData&, int, int, int>(TA_ULTOSC), py::arg("data"),
          py::arg("n1") = 7, py::arg("n2") = 14, py::arg("n3") = 28,
          R"(TA_ULTOSC - Ultimate Oscillator

:param KData data: input KData object
:param int n1: Number of bars for 1st period (From 1 to 100000)
:param int n2: Number of bars fro 2nd period (From 1 to 100000)
:param int n3: Number of bars for 3rd period (From 1 to 100000))");

    m.def("TA_VAR", py::overload_cast<int, double>(TA_VAR), py::arg("n") = 5,
          py::arg("nbdev") = 1.0);
    m.def("TA_VAR", py::overload_cast<const Indicator&, int, double>(TA_VAR), py::arg("data"),
          py::arg("n") = 5, py::arg("nbdev") = 1.0, R"(TA_VAR - Variance

:param Indicator data: input data
:param int n: Number of period (From 1 to 100000)
:param float nbdev: Nb of deviations)");

    TA_K_OUT_PY(TA_WCLPRICE, "TA_WCLPRICE - Weighted Close Price")
    TA_K_OUT_N_PY(TA_WILLR, 14, R"(TA_WILLR - Williams' %R
    
:param KData data: input KData object
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_N_PY(TA_WMA, 30, R"(TA_WMA - Weighted Moving Average
    
:param Indicator data: input data
:param int n: Number of period (From 2 to 100000))")

    // ta-lib 0.8.x new indicators
    TA_IN1_OUT_PY(TA_CUMSUM, "TA_CUMSUM - Cumulative Sum")

    TA_IN1_OUT_N_PY(
      TA_CG, 10,
      R"(TA_CG - Center of Gravity Oscillator

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_N_PY(
      TA_DPO, 20,
      R"(TA_DPO - Detrended Price Oscillator

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_N_PY(
      TA_ER, 10,
      R"(TA_ER - Kaufman Efficiency Ratio

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_N_PY(
      TA_FOSC, 5,
      R"(TA_FOSC - Forecast Oscillator

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_N_PY(
      TA_HMA, 20,
      R"(TA_HMA - Hull Moving Average

:param Indicator data: input data
:param int n: Number of period (From 1 to 100000))")

    TA_IN1_OUT_N_PY(
      TA_KURTOSIS, 30,
      R"(TA_KURTOSIS - Rolling Excess Kurtosis

:param Indicator data: input data
:param int n: Number of period (From 4 to 10000))")

    TA_IN1_OUT_N_PY(
      TA_MCGD, 14,
      R"(TA_MCGD - McGinley Dynamic

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_N_PY(
      TA_MEDIAN, 30,
      R"(TA_MEDIAN - Rolling Median

:param Indicator data: input data
:param int n: Number of period (From 2 to 10000))")

    TA_IN1_OUT_N_PY(
      TA_PERCENTRANK, 100,
      R"(TA_PERCENTRANK - Percent Rank

:param Indicator data: input data
:param int n: Number of period (From 2 to 10000))")

    TA_IN1_OUT_N_PY(
      TA_RMA, 30,
      R"(TA_RMA - Wilder's Smoothed Moving Average

:param Indicator data: input data
:param int n: Number of period (From 1 to 100000))")

    TA_IN1_OUT_N_PY(
      TA_SKEW, 30,
      R"(TA_SKEW - Rolling Skewness

:param Indicator data: input data
:param int n: Number of period (From 3 to 100000))")

    TA_IN1_OUT_N_PY(
      TA_SSF, 10,
      R"(TA_SSF - Ehlers SuperSmoother Filter

:param Indicator data: input data
:param int n: Number of period (From 1 to 10000))")

    TA_IN1_OUT_N_PY(
      TA_SWAK_2PHP, 20,
      R"(TA_SWAK_2PHP - Swiss Army Knife - Two-Pole High-Pass Filter

:param Indicator data: input data
:param int n: Number of period (From 2 to 10000))")

    TA_IN1_OUT_N_PY(
      TA_SWAK_BUTTER, 20,
      R"(TA_SWAK_BUTTER - Swiss Army Knife - Butterworth Filter

:param Indicator data: input data
:param int n: Number of period (From 2 to 10000))")

    TA_IN1_OUT_N_PY(
      TA_SWAK_GAUSS, 20,
      R"(TA_SWAK_GAUSS - Swiss Army Knife - Gaussian Filter

:param Indicator data: input data
:param int n: Number of period (From 2 to 10000))")

    TA_IN1_OUT_N_PY(
      TA_SWAK_HP, 20,
      R"(TA_SWAK_HP - Swiss Army Knife - High-Pass Filter

:param Indicator data: input data
:param int n: Number of period (From 5 to 100000))")

    TA_IN1_OUT_N_PY(
      TA_VHF, 28,
      R"(TA_VHF - Vertical Horizontal Filter

:param Indicator data: input data
:param int n: Number of period (From 2 to 100000))")

    TA_IN1_OUT_N_PY(
      TA_ZLEMA, 30,
      R"(TA_ZLEMA - Zero-Lag Exponential Moving Average

:param Indicator data: input data
:param int n: Number of period (From 1 to 100000))")

    TA_IN2_OUT_N_PY(
      TA_VWMA, 30,
      R"(TA_VWMA - Volume Weighted Moving Average

:param Indicator ind1: price data
:param Indicator ind2: volume data
:param int n: Number of period (From 1 to 100000))")

    TA_K_OUT_N_PY(
      TA_ADR, 14,
      R"(TA_ADR - Average Day Range

:param KData data: input KData
:param int n: Number of period (From 1 to 100000))")

    TA_K_OUT_N_PY(
      TA_CHOP, 14,
      R"(TA_CHOP - Choppiness Index

:param KData data: input KData
:param int n: Number of period (From 2 to 100000))")

    TA_K_OUT_N_PY(
      TA_CHOPTR, 14,
      R"(TA_CHOPTR - Choppiness Index (True Range Box)

:param KData data: input KData
:param int n: Number of period (From 2 to 100000))")

    TA_K_OUT_N_PY(
      TA_CMF, 20,
      R"(TA_CMF - Chaikin Money Flow

:param KData data: input KData
:param int n: Number of period (From 2 to 100000))")

    TA_K_OUT_N_PY(
      TA_DONCHIAN, 20,
      R"(TA_DONCHIAN - Donchian Channels

:param KData data: input KData
:param int n: Number of period (From 2 to 100000))")

    TA_K_OUT_N_PY(
      TA_EFI, 13,
      R"(TA_EFI - Elder's Force Index

:param KData data: input KData
:param int n: Number of period (From 1 to 100000))")

    TA_K_OUT_N_PY(
      TA_ERI, 13,
      R"(TA_ERI - Elder Ray Index (Bull Power / Bear Power)

:param KData data: input KData
:param int n: Number of period (From 1 to 100000))")

    TA_K_OUT_N_PY(
      TA_FISHER, 10,
      R"(TA_FISHER - Fisher Transform

:param KData data: input KData
:param int n: Number of period (From 2 to 100000))")

    TA_K_OUT_N_PY(
      TA_FRAMA, 16,
      R"(TA_FRAMA - Fractal Adaptive Moving Average

:param KData data: input KData
:param int n: Number of period (From 2 to 100000))")

    TA_K_OUT_N_PY(
      TA_RVOL, 20,
      R"(TA_RVOL - Relative Volume

:param KData data: input KData
:param int n: Number of period (From 1 to 100000))")

    TA_K_OUT_N_PY(
      TA_VORTEX, 14,
      R"(TA_VORTEX - Vortex Indicator

:param KData data: input KData
:param int n: Number of period (From 1 to 100000))")

    TA_K_OUT_PY(TA_CPR, "TA_CPR - Central Pivot Range")

    TA_K_OUT_PY(TA_HA, "TA_HA - Heikin-Ashi Candles")

    TA_K_OUT_PY(TA_IBS, "TA_IBS - Internal Bar Strength")

    TA_K_OUT_PY(TA_MARKETFI, "TA_MARKETFI - Market Facilitation Index")

    TA_K_OUT_PY(TA_NVI, "TA_NVI - Negative Volume Index")

    TA_K_OUT_PY(TA_PVI, "TA_PVI - Positive Volume Index")

    TA_K_OUT_PY(TA_PVT, "TA_PVT - Price Volume Trend")

    TA_K_OUT_PY(TA_VWAP, "TA_VWAP - Volume Weighted Average Price")

    TA_K_OUT_PY(TA_WAD, "TA_WAD - Williams' Accumulation/Distribution")

    m.def("TA_SUPERTREND", py::overload_cast<int, double>(TA_SUPERTREND), py::arg("n") = 10,
          py::arg("multiplier") = 3.0);
    m.def(
      "TA_SUPERTREND", py::overload_cast<const KData&, int, double>(TA_SUPERTREND), py::arg("data"),
      py::arg("n") = 10, py::arg("multiplier") = 3.0,
      R"(TA_SUPERTREND - SuperTrend

:param KData data: input KData
:param int n: Number of period (From 2 to 100000)
:param double multiplier: Multiplier (From 0 to MAXIMUM)
:return: result(0) - Supertrend line
         result(1) - Trend direction: 1 is up, -1 is down)");

    m.def("TA_AC", py::overload_cast<int, int, int>(TA_AC), py::arg("fast_n") = 5,
          py::arg("slow_n") = 34, py::arg("signal_n") = 5);
    m.def(
      "TA_AC", py::overload_cast<const KData&, int, int, int>(TA_AC), py::arg("data"),
      py::arg("fast_n") = 5, py::arg("slow_n") = 34, py::arg("signal_n") = 5,
      R"(TA_AC - Accelerator/Decelerator Oscillator

:param KData data: input KData
:param int fast_n: Number of period
:param int slow_n: Number of period
:param int signal_n: Number of period)");

    m.def("TA_ALLIGATOR", py::overload_cast<int, int, int, int, int, int>(TA_ALLIGATOR),
          py::arg("jaw_n") = 13, py::arg("jaw_shift") = 8, py::arg("teeth_n") = 8,
          py::arg("teeth_shift") = 5, py::arg("lips_n") = 5, py::arg("lips_shift") = 3);
    m.def(
      "TA_ALLIGATOR", py::overload_cast<const KData&, int, int, int, int, int, int>(TA_ALLIGATOR),
      py::arg("data"), py::arg("jaw_n") = 13, py::arg("jaw_shift") = 8, py::arg("teeth_n") = 8,
      py::arg("teeth_shift") = 5, py::arg("lips_n") = 5, py::arg("lips_shift") = 3,
      R"(TA_ALLIGATOR - Williams Alligator

:param KData data: input KData
:param int jaw_n: Number of period
:param int jaw_shift: Parameter
:param int teeth_n: Number of period
:param int teeth_shift: Parameter
:param int lips_n: Number of period
:param int lips_shift: Parameter)");

    m.def("TA_ALMA", py::overload_cast<int, double, double>(TA_ALMA), py::arg("n") = 9,
          py::arg("sigma") = 6.0, py::arg("offset") = 0.85);
    m.def(
      "TA_ALMA", py::overload_cast<const Indicator&, int, double, double>(TA_ALMA), py::arg("data"),
      py::arg("n") = 9, py::arg("sigma") = 6.0, py::arg("offset") = 0.85,
      R"(TA_ALMA - Arnaud Legoux Moving Average

:param Indicator data: input data
:param int n: Number of period
:param double sigma: Parameter
:param double offset: Parameter)");

    m.def("TA_AO", py::overload_cast<int, int>(TA_AO), py::arg("fast_n") = 5,
          py::arg("slow_n") = 34);
    m.def(
      "TA_AO", py::overload_cast<const KData&, int, int>(TA_AO), py::arg("data"),
      py::arg("fast_n") = 5, py::arg("slow_n") = 34,
      R"(TA_AO - Awesome Oscillator

:param KData data: input KData
:param int fast_n: Number of period
:param int slow_n: Number of period)");

    m.def("TA_BBW", py::overload_cast<int, double, double, int>(TA_BBW), py::arg("n") = 20,
          py::arg("nbdevup") = 2.0, py::arg("nbdevdn") = 2.0, py::arg("matype") = 0);
    m.def(
      "TA_BBW", py::overload_cast<const Indicator&, int, double, double, int>(TA_BBW),
      py::arg("data"), py::arg("n") = 20, py::arg("nbdevup") = 2.0, py::arg("nbdevdn") = 2.0,
      py::arg("matype") = 0,
      R"(TA_BBW - Bollinger BandWidth

:param Indicator data: input data
:param int n: Number of period
:param double nbdevup: Parameter
:param double nbdevdn: Number of period
:param int matype: Parameter)");

    m.def("TA_CE", py::overload_cast<int, double>(TA_CE), py::arg("n") = 22,
          py::arg("multiplier") = 3.0);
    m.def(
      "TA_CE", py::overload_cast<const KData&, int, double>(TA_CE), py::arg("data"),
      py::arg("n") = 22, py::arg("multiplier") = 3.0,
      R"(TA_CE - Chandelier Exit

:param KData data: input KData
:param int n: Number of period
:param double multiplier: Parameter)");

    m.def("TA_CKSP", py::overload_cast<int, double, int>(TA_CKSP), py::arg("n") = 10,
          py::arg("multiplier") = 1.0, py::arg("stop_n") = 9);
    m.def(
      "TA_CKSP", py::overload_cast<const KData&, int, double, int>(TA_CKSP), py::arg("data"),
      py::arg("n") = 10, py::arg("multiplier") = 1.0, py::arg("stop_n") = 9,
      R"(TA_CKSP - Chande Kroll Stop

:param KData data: input KData
:param int n: Number of period
:param double multiplier: Parameter
:param int stop_n: Number of period)");

    m.def("TA_DOSC", py::overload_cast<int, int, int, int>(TA_DOSC), py::arg("n") = 14,
          py::arg("first_n") = 5, py::arg("second_n") = 3, py::arg("signal_n") = 9);
    m.def(
      "TA_DOSC", py::overload_cast<const Indicator&, int, int, int, int>(TA_DOSC), py::arg("data"),
      py::arg("n") = 14, py::arg("first_n") = 5, py::arg("second_n") = 3, py::arg("signal_n") = 9,
      R"(TA_DOSC - Derivative Oscillator

:param Indicator data: input data
:param int n: Number of period
:param int first_n: Number of period
:param int second_n: Number of period
:param int signal_n: Number of period)");

    m.def("TA_EMV", py::overload_cast<int, double>(TA_EMV), py::arg("n") = 14,
          py::arg("volume_divisor") = 10000.0);
    m.def(
      "TA_EMV", py::overload_cast<const KData&, int, double>(TA_EMV), py::arg("data"),
      py::arg("n") = 14, py::arg("volume_divisor") = 10000.0,
      R"(TA_EMV - Arms Ease of Movement

:param KData data: input KData
:param int n: Number of period
:param double volume_divisor: Parameter)");

    m.def("TA_GATOR", py::overload_cast<int, int, int, int, int, int>(TA_GATOR),
          py::arg("jaw_n") = 13, py::arg("jaw_shift") = 8, py::arg("teeth_n") = 8,
          py::arg("teeth_shift") = 5, py::arg("lips_n") = 5, py::arg("lips_shift") = 3);
    m.def(
      "TA_GATOR", py::overload_cast<const KData&, int, int, int, int, int, int>(TA_GATOR),
      py::arg("data"), py::arg("jaw_n") = 13, py::arg("jaw_shift") = 8, py::arg("teeth_n") = 8,
      py::arg("teeth_shift") = 5, py::arg("lips_n") = 5, py::arg("lips_shift") = 3,
      R"(TA_GATOR - Gator Oscillator

:param KData data: input KData
:param int jaw_n: Number of period
:param int jaw_shift: Parameter
:param int teeth_n: Number of period
:param int teeth_shift: Parameter
:param int lips_n: Number of period
:param int lips_shift: Parameter)");

    m.def("TA_ICHIMOKU", py::overload_cast<int, int, int>(TA_ICHIMOKU), py::arg("tenkan_n") = 9,
          py::arg("kijun_n") = 26, py::arg("senkou_b_n") = 52);
    m.def(
      "TA_ICHIMOKU", py::overload_cast<const KData&, int, int, int>(TA_ICHIMOKU), py::arg("data"),
      py::arg("tenkan_n") = 9, py::arg("kijun_n") = 26, py::arg("senkou_b_n") = 52,
      R"(TA_ICHIMOKU - Ichimoku Kinko Hyo

:param KData data: input KData
:param int tenkan_n: Number of period
:param int kijun_n: Number of period
:param int senkou_b_n: Number of period)");

    m.def("TA_KC", py::overload_cast<int, int, double>(TA_KC), py::arg("n") = 20,
          py::arg("atr_n") = 10, py::arg("nbdev") = 2.0);
    m.def(
      "TA_KC", py::overload_cast<const KData&, int, int, double>(TA_KC), py::arg("data"),
      py::arg("n") = 20, py::arg("atr_n") = 10, py::arg("nbdev") = 2.0,
      R"(TA_KC - Keltner Channels

:param KData data: input KData
:param int n: Number of period
:param int atr_n: Number of period
:param double nbdev: Parameter)");

    m.def("TA_KDJ", py::overload_cast<int, int, int, int, int>(TA_KDJ), py::arg("fastk_n") = 9,
          py::arg("slowk_n") = 3, py::arg("slowk_matype") = 13, py::arg("slowd_n") = 3,
          py::arg("slowd_matype") = 13);
    m.def(
      "TA_KDJ", py::overload_cast<const KData&, int, int, int, int, int>(TA_KDJ), py::arg("data"),
      py::arg("fastk_n") = 9, py::arg("slowk_n") = 3, py::arg("slowk_matype") = 13,
      py::arg("slowd_n") = 3, py::arg("slowd_matype") = 13,
      R"(TA_KDJ - KDJ Stochastic

:param KData data: input KData
:param int fastk_n: Number of period
:param int slowk_n: Number of period
:param int slowk_matype: Parameter
:param int slowd_n: Number of period
:param int slowd_matype: Parameter)");

    m.def("TA_KVO", py::overload_cast<int, int, int>(TA_KVO), py::arg("fast_n") = 34,
          py::arg("slow_n") = 55, py::arg("signal_n") = 13);
    m.def(
      "TA_KVO", py::overload_cast<const KData&, int, int, int>(TA_KVO), py::arg("data"),
      py::arg("fast_n") = 34, py::arg("slow_n") = 55, py::arg("signal_n") = 13,
      R"(TA_KVO - Klinger Volume Oscillator

:param KData data: input KData
:param int fast_n: Number of period
:param int slow_n: Number of period
:param int signal_n: Number of period)");

    m.def("TA_MACDV", py::overload_cast<int, int, int>(TA_MACDV), py::arg("fast_n") = 12,
          py::arg("slow_n") = 26, py::arg("signal_n") = 9);
    m.def(
      "TA_MACDV", py::overload_cast<const KData&, int, int, int>(TA_MACDV), py::arg("data"),
      py::arg("fast_n") = 12, py::arg("slow_n") = 26, py::arg("signal_n") = 9,
      R"(TA_MACDV - MACD-V, Volatility Normalised Momentum

:param KData data: input KData
:param int fast_n: Number of period
:param int slow_n: Number of period
:param int signal_n: Number of period)");

    m.def("TA_MAENV", py::overload_cast<int, double, double, int>(TA_MAENV), py::arg("n") = 20,
          py::arg("percent_up") = 10.0, py::arg("percent_dn") = 10.0, py::arg("matype") = 0);
    m.def(
      "TA_MAENV", py::overload_cast<const Indicator&, int, double, double, int>(TA_MAENV),
      py::arg("data"), py::arg("n") = 20, py::arg("percent_up") = 10.0,
      py::arg("percent_dn") = 10.0, py::arg("matype") = 0,
      R"(TA_MAENV - Moving Average Envelope

:param Indicator data: input data
:param int n: Number of period
:param double percent_up: Parameter
:param double percent_dn: Number of period
:param int matype: Parameter)");

    m.def("TA_PERCENTB", py::overload_cast<int, double, double, int>(TA_PERCENTB),
          py::arg("n") = 20, py::arg("nbdevup") = 2.0, py::arg("nbdevdn") = 2.0,
          py::arg("matype") = 0);
    m.def(
      "TA_PERCENTB", py::overload_cast<const Indicator&, int, double, double, int>(TA_PERCENTB),
      py::arg("data"), py::arg("n") = 20, py::arg("nbdevup") = 2.0, py::arg("nbdevdn") = 2.0,
      py::arg("matype") = 0,
      R"(TA_PERCENTB - Bollinger Bands %B

:param Indicator data: input data
:param int n: Number of period
:param double nbdevup: Parameter
:param double nbdevdn: Number of period
:param int matype: Parameter)");

    m.def("TA_PERCENTILE", py::overload_cast<int, double>(TA_PERCENTILE), py::arg("n") = 100,
          py::arg("percentile") = 50.0);
    m.def(
      "TA_PERCENTILE", py::overload_cast<const Indicator&, int, double>(TA_PERCENTILE),
      py::arg("data"), py::arg("n") = 100, py::arg("percentile") = 50.0,
      R"(TA_PERCENTILE - Percentile (nearest rank)

:param Indicator data: input data
:param int n: Number of period
:param double percentile: Parameter)");

    m.def("TA_PVO", py::overload_cast<int, int, int>(TA_PVO), py::arg("fast_n") = 12,
          py::arg("slow_n") = 26, py::arg("matype") = 1);
    m.def(
      "TA_PVO", py::overload_cast<const KData&, int, int, int>(TA_PVO), py::arg("data"),
      py::arg("fast_n") = 12, py::arg("slow_n") = 26, py::arg("matype") = 1,
      R"(TA_PVO - Percentage Volume Oscillator

:param KData data: input KData
:param int fast_n: Number of period
:param int slow_n: Number of period
:param int matype: Parameter)");

    m.def("TA_SMI", py::overload_cast<int, int, int, int>(TA_SMI), py::arg("n") = 13,
          py::arg("fast_n") = 2, py::arg("slow_n") = 25, py::arg("signal_n") = 9);
    m.def(
      "TA_SMI", py::overload_cast<const KData&, int, int, int, int>(TA_SMI), py::arg("data"),
      py::arg("n") = 13, py::arg("fast_n") = 2, py::arg("slow_n") = 25, py::arg("signal_n") = 9,
      R"(TA_SMI - Stochastic Momentum Index

:param KData data: input KData
:param int n: Number of period
:param int fast_n: Number of period
:param int slow_n: Number of period
:param int signal_n: Number of period)");

    m.def("TA_STC", py::overload_cast<int, int, int>(TA_STC), py::arg("fast_n") = 23,
          py::arg("slow_n") = 50, py::arg("cycle_n") = 10);
    m.def(
      "TA_STC", py::overload_cast<const Indicator&, int, int, int>(TA_STC), py::arg("data"),
      py::arg("fast_n") = 23, py::arg("slow_n") = 50, py::arg("cycle_n") = 10,
      R"(TA_STC - Schaff Trend Cycle

:param Indicator data: input data
:param int fast_n: Number of period
:param int slow_n: Number of period
:param int cycle_n: Number of period)");

    m.def("TA_SWAK_BP", py::overload_cast<int, double>(TA_SWAK_BP), py::arg("n") = 20,
          py::arg("delta") = 0.1);
    m.def(
      "TA_SWAK_BP", py::overload_cast<const Indicator&, int, double>(TA_SWAK_BP), py::arg("data"),
      py::arg("n") = 20, py::arg("delta") = 0.1,
      R"(TA_SWAK_BP - Swiss Army Knife - Band-Pass Filter

:param Indicator data: input data
:param int n: Number of period
:param double delta: Parameter)");

    m.def("TA_TSI", py::overload_cast<int, int>(TA_TSI), py::arg("first_n") = 25,
          py::arg("second_n") = 13);
    m.def(
      "TA_TSI", py::overload_cast<const Indicator&, int, int>(TA_TSI), py::arg("data"),
      py::arg("first_n") = 25, py::arg("second_n") = 13,
      R"(TA_TSI - True Strength Index

:param Indicator data: input data
:param int first_n: Number of period
:param int second_n: Number of period)");

    m.def("TA_VIDYA", py::overload_cast<int, int>(TA_VIDYA), py::arg("n") = 12,
          py::arg("cmo_n") = 9);
    m.def(
      "TA_VIDYA", py::overload_cast<const Indicator&, int, int>(TA_VIDYA), py::arg("data"),
      py::arg("n") = 12, py::arg("cmo_n") = 9,
      R"(TA_VIDYA - Variable Index Dynamic Average

:param Indicator data: input data
:param int n: Number of period
:param int cmo_n: Number of period)");

    m.def("TA_WAVETREND", py::overload_cast<int, int, int>(TA_WAVETREND), py::arg("channel_n") = 10,
          py::arg("average_n") = 21, py::arg("signal_n") = 4);
    m.def(
      "TA_WAVETREND", py::overload_cast<const KData&, int, int, int>(TA_WAVETREND), py::arg("data"),
      py::arg("channel_n") = 10, py::arg("average_n") = 21, py::arg("signal_n") = 4,
      R"(TA_WAVETREND - WaveTrend Oscillator

:param KData data: input KData
:param int channel_n: Number of period
:param int average_n: Number of period
:param int signal_n: Number of period)");
}

#else

void export_Indicator_ta_lib(py::module& m) {}

#endif /* HKU_ENABLE_TA_LIB */