/*
 * arithmetic.h
 *
 *  Copyright (c) 2019 hikyuu.org
 *
 *  Created on: 2019-7-15
 *      Author: fasiondog
 */

#pragma once
#ifndef HIKYUU_UTILITIES_ARITHMETIC_H
#define HIKYUU_UTILITIES_ARITHMETIC_H

#include <cmath>
#include <cctype>
#include <cstdint>
#include <limits>
#include <vector>
#include <string>
#include <algorithm>

#include "Null.h"
#include "string_view.h"

#ifndef HKU_UTILS_API
#define HKU_UTILS_API
#endif

namespace hku {

/**
 * @ingroup Utilities
 * @{
 */

#if defined(_MSC_VER)
std::string HKU_UTILS_API utf8_to_gb(const char *szinput);
std::string HKU_UTILS_API utf8_to_gb(const std::string &szinput);
std::string HKU_UTILS_API gb_to_utf8(const char *szinput);
std::string HKU_UTILS_API gb_to_utf8(const std::string &szinput);
#else
std::string HKU_UTILS_API utf8_to_gb(const std::string &szinput);
std::string HKU_UTILS_API gb_to_utf8(const std::string &szinput);
#endif

#define UTF8ToGB hku::utf8_to_gb
#define GBToUTF8 hku::gb_to_utf8

/**
 * Under Windows it is used to convert a string from UTF8 to the GB2312 encoding (for the printing
 * only; use HKU_PATH if it is needed for a path),
 * Under Linux it does nothing
 * @note Currently Visual Studio 2019 has fixed the UTF8 problem, so it is not needed in most cases;
 * HKU_STR/HKU_CSTR,
 *       but the paths and file names under Windows are still GB and need the conversion processing.
 */
#if defined(_MSC_VER) && _MSC_VER < 1928  // 1928 (Visual Studio 2019)
// Convert a UTF8 encoded string to the GB2312 encoding
#define HKU_STR(s) UTF8ToGB(s)
#define HKU_CSTR(s) UTF8ToGB(s)
#else
#define HKU_STR(s) (s)
#define HKU_CSTR(s) (s)
#endif

/**
 * Used to process the path file names, compatible with the Chinese Windows platform
 * HKU_PATH is for std::string
 * HKU_CPATH is for char *
 */
#if defined(_MSC_VER)
#define HKU_PATH(s) UTF8ToGB(s)
#define HKU_CPATH(s) UTF8ToGB(s)
#else
#define HKU_PATH(s) (s)
#define HKU_CPATH(s) (s)
#endif

#if defined(_MSC_VER)
#pragma warning(push)
#pragma warning(disable : 4244)
#endif

/**
 * Round half away from zero (the Chinese traditional 四舍五入) to the given number of decimal
 * places
 * @param number  the data to be rounded
 * @param ndigits the number of decimal places to keep; a negative value rounds to the left of the
 *                decimal point (e.g. -2 rounds to hundreds)
 * @return the processed data
 */
template <typename ValueT>
ValueT roundEx(ValueT number, int ndigits = 0) {
    // Switch to: ROUND_HALF_EVEN, the banker's rounding method
    // ValueT pow1, pow2, y, z;
    // ValueT x = number;
    // if (ndigits >= 0) {
    //     pow1 = pow(ValueT(10.0), ValueT(ndigits));
    //     pow2 = 1.0;
    //     y = (x * pow1) * pow2;
    // } else {
    //     pow1 = pow(ValueT(10.0), ValueT(-ndigits));
    //     pow2 = 1.0;
    //     y = x / pow1;
    // }

    // z = std::round(y);
    // if (std::fabs(y - z) == 0.5)
    //     /* halfway between two integers; use round-half-even */
    //     z = 2.0 * std::round(y / 2.0);

    // if (ndigits >= 0)
    //     z = (z / pow2) / pow1;
    // else
    //     z *= pow1;

    // In China the traditional rounding method is generally used. A negative ndigits rounds to the
    // left of the decimal point (e.g. ndigits = -2 rounds to hundreds), consistent with
    // roundUp / roundDown; there the value is scaled by dividing so the result keeps an exact
    // power-of-ten boundary.
    //
    // The magnitude is clamped so that 10^|ndigits| stays representable (max_exponent10 is the
    // largest decimal exponent within the type's range); this also keeps the negation below free
    // of the INT_MIN UB
    const int max_digits = std::numeric_limits<ValueT>::max_exponent10;
    const int mag = std::min(std::max(ndigits, -max_digits), max_digits);
    const bool to_integer_place = mag < 0;
    const double factor = std::pow(10.0, to_integer_place ? -mag : mag);
    const double scaled = to_integer_place ? static_cast<double>(number) / factor
                                           : static_cast<double>(number) * factor;
    // A tiny tolerance that recovers a value a binary representation put a hair below an exact .5
    // boundary. It must stay negligible against the 1.0 spacing of the scaled grid, and each
    // branch needs its own scale: the multiply branch loses the decimal tail of the original
    // number (a fixed 1e-10 offset there, capped, since an uncapped 1e-10 * factor swamps the 0.5
    // threshold at ndigits >= 10), while the divide branch is exact to within a couple of ULPs of
    // the quotient
    const double epsilon =
      to_integer_place
        ? std::min(std::fabs(scaled) * std::numeric_limits<double>::epsilon() * 4.0, 0.25)
        : std::min(1e-10 * factor, 1e-6);

    const double rounded =
      scaled >= 0.0 ? std::floor(scaled + 0.5 + epsilon) : std::ceil(scaled - 0.5 - epsilon);
    return static_cast<ValueT>(to_integer_place ? rounded * factor : rounded / factor);
}

extern template double HKU_UTILS_API roundEx(double number, int ndigits);

template <>
float HKU_UTILS_API roundEx(float number, int ndigits);

/**
 * Truncate upward, e.g. 10.1 is truncated to 11
 * @param number  the data to be processed
 * @param ndigits the number of the decimal places to keep
 * @return the processed data
 */
template <typename ValueT>
ValueT roundUp(ValueT number, int ndigits = 0) {
    ValueT f;
    int i;
    f = 1.0;
    i = std::abs(ndigits);
    while (--i >= 0) {
        f = f * 10.0;
    }

    if (ndigits < 0) {
        number /= f;
    } else {
        number *= f;
    }

    if (number >= 0.0) {
        number = std::ceil(number);
    } else {
        number = std::floor(number);
    }

    if (ndigits < 0) {
        number *= f;
    } else {
        number /= f;
    }

    return number;
}

/**
 * Truncate downward, e.g. 10.1 is truncated to 10
 * @param number  the data to be processed
 * @param ndigits the number of the decimal places to keep
 * @return the processed data
 */
template <typename ValueT>
ValueT roundDown(ValueT number, int ndigits = 0) {
    ValueT f;
    int i;
    f = 1.0;
    i = std::abs(ndigits);
    while (--i >= 0) {
        f = f * 10.0;
    }

    if (ndigits < 0) {
        number /= f;
    } else {
        number *= f;
    }

    if (number >= 0.0) {
        number = std::floor(number);
    } else {
        number = std::ceil(number);
    }

    if (ndigits < 0) {
        number *= f;
    } else {
        number /= f;
    }

    return number;
}

extern template double HKU_UTILS_API roundUp(double number, int ndigits);
extern template float HKU_UTILS_API roundUp(float number, int ndigits);
extern template double HKU_UTILS_API roundDown(double number, int ndigits);
extern template float HKU_UTILS_API roundDown(float number, int ndigits);

#if defined(_MSC_VER)
#pragma warning(pop)
#endif

/**
 * Compare two floating-point values within a relative tolerance of a few ULPs. An absolute
 * epsilon is scale-sensitive: it misses equal-by-intent values at large magnitudes (the ULP of
 * 1e20 is much larger than 1e-9) while falsely matching tiny non-zero values near 0. NaN never
 * matches; infinities are equal only via ==, otherwise the tolerance band becomes inf.
 */
template <typename ValueT>
inline bool nearly_equal(ValueT a, ValueT b) {
    static_assert(std::numeric_limits<ValueT>::is_iec559,
                  "nearly_equal requires a floating-point type");
    if (a == b)
        return true;  // bitwise equal, including +0.0 == -0.0
    if (std::isnan(a) || std::isnan(b) || std::isinf(a) || std::isinf(b))
        return false;
    ValueT scale = std::max(std::fabs(a), std::fabs(b));
    return std::fabs(a - b) <= 8 * std::numeric_limits<ValueT>::epsilon() * scale;
}

/**
 * Guard an element-wise math result for math indicators (LN/LOG/SQRT/ACOS/ASIN/EXP/POW, etc.):
 * a non-finite value (NaN / +-inf) is mapped to the framework null, so that -inf from LN(0)/LOG(0)
 * or +inf from EXP/POW overflow is not leaked downstream and does not pollute later bars; NaN is
 * already the framework's null representation.
 */
template <typename ValueT>
inline ValueT safe_math(ValueT v) {
    static_assert(std::numeric_limits<ValueT>::is_iec559,
                  "safe_math requires a floating-point type");
    return std::isfinite(v) ? v : Null<ValueT>();
}

/**
 * Truncate a number to an integer multiple of the given unit (toward zero). Returns NaN when the
 * result is not representable (a NaN input, or the quotient beyond the int64 range); callers must
 * reject the order then, instead of clamping a garbage number into a max-size trade.
 */
inline double truncToMultiple(double number, double unit) {
    double quotient = number / unit;
    if (!(quotient < static_cast<double>(std::numeric_limits<int64_t>::max()))) [[unlikely]] {
        return Null<double>();
    }
    return static_cast<int64_t>(quotient) * unit;
}

/**
 * Round a non-negative quantity down to an integer multiple of unit, tolerating a few ULPs of
 * quotient error (e.g. 0.7 / 0.1). Returns NaN when the quotient is non-finite or beyond the
 * int64 range; callers must reject the order then. The result is the grid value units * unit,
 * which may slightly exceed number by a few ULPs.
 */
inline double floorToMultiple(double number, double unit) {
    double ratio = number / unit;
    if (!std::isfinite(ratio) ||
        !(ratio < static_cast<double>(std::numeric_limits<int64_t>::max()))) [[unlikely]] {
        return Null<double>();
    }
    double units = std::floor(ratio);
    if (units + 1.0 > units && nearly_equal(ratio, units + 1.0)) {
        units += 1.0;
    }
    return units * unit;
}

/**
 * Round a non-negative quantity up to an integer multiple of unit, tolerating a few ULPs of
 * quotient error (e.g. 3 * 0.1 / 0.1). Returns NaN on a non-finite or out-of-range quotient.
 */
inline double ceilToMultiple(double number, double unit) {
    double ratio = number / unit;
    if (!std::isfinite(ratio) ||
        !(ratio < static_cast<double>(std::numeric_limits<int64_t>::max()))) [[unlikely]] {
        return Null<double>();
    }
    double units = std::ceil(ratio);
    if (units > 0.0 && nearly_equal(ratio, units - 1.0)) {
        units -= 1.0;
    }
    return units * unit;
}

/**
 * Round a non-negative number up to ndigits decimal places, tolerating a few ULPs above an exact
 * boundary (e.g. 11.000000000000002 at 2 digits stays 11.00 instead of becoming 11.01). Returns NaN
 * when the scaled quotient is non-finite or beyond the int64 range.
 */
inline double roundUpEx(double number, int ndigits) {
    return ceilToMultiple(number, std::pow(10.0, -ndigits));
}

/** Convert an ASCII string to lowercase */
inline void to_lower(std::string &s) noexcept {
    std::transform(s.begin(), s.end(), s.begin(), [](unsigned char c) { return std::tolower(c); });
}

/** Convert a string to uppercase */
inline void to_upper(std::string &s) noexcept {
    std::transform(s.begin(), s.end(), s.begin(), [](unsigned char c) { return std::toupper(c); });
}

/** Convert a UTF-8 string to lowercase */
std::string HKU_UTILS_API utf8_to_lower(const std::string &s) noexcept;

/** Convert a UTF-8 string to uppercase */
std::string HKU_UTILS_API utf8_to_upper(const std::string &s) noexcept;

/** Case folding comparison of UTF-8 strings */
bool HKU_UTILS_API utf8_fold_equal(const std::string &s1, const std::string &s2) noexcept;

/** Whether a UTF-8 string contains a substring */
bool HKU_UTILS_API utf8_contains(const std::string &s, const std::string &sub) noexcept;

/** Remove the blanks (spaces, tabs and CRLF) at both ends of a string */
inline void trim(std::string &s) {
    if (s.empty()) {
        return;
    }

    s.erase(0, s.find_first_not_of(" \t\r\n"));
    s.erase(s.find_last_not_of(" \t\r\n") + 1);
}

#if CPP_STANDARD >= CPP_STANDARD_17
/**
 * Split a string
 * @param str the string to be split
 * @param c the separator
 */
inline std::vector<std::string_view> split(const std::string &str, char c) {
    std::vector<std::string_view> result;
    std::string_view view(str);
    size_t prepos = 0;
    size_t pos = view.find_first_of(c);
    while (pos != std::string::npos) {
        result.emplace_back(view.substr(prepos, pos - prepos));
        prepos = pos + 1;
        pos = view.find_first_of(c, prepos);
    }

    result.emplace_back(view.substr(prepos));
    return result;
}

/**
 * Split a string
 * @param str the string_view to be split
 * @param c the separator character
 * @return a vector composed of string_view
 * @note Note that the lifetime of the returned result should be shorter than that of the input
 *       string!
 */
inline std::vector<std::string_view> split(const std::string_view &view, char c) {
    std::vector<std::string_view> result;
    size_t prepos = 0;
    size_t pos = view.find_first_of(c);
    while (pos != std::string::npos) {
        result.emplace_back(view.substr(prepos, pos - prepos));
        prepos = pos + 1;
        pos = view.find_first_of(c, prepos);
    }

    result.emplace_back(view.substr(prepos));
    return result;
}

inline std::vector<std::string_view> split(const std::string_view &str,
                                           const std::string &split_str) {
    std::vector<std::string_view> result;
    size_t split_str_len = split_str.size();
    if (split_str_len == 0) {
        result.emplace_back(str);
        return result;
    }

    size_t prepos = 0;
    size_t pos = str.find(split_str);
    while (pos != std::string::npos) {
        result.emplace_back(str.substr(prepos, pos - prepos));
        prepos = pos + split_str_len;
        pos = str.find(split_str, prepos);
    }

    result.emplace_back(str.substr(prepos));
    return result;
}

#else
/**
 * Split a string
 * @param str the string to be split
 * @param c the separator
 */
inline std::vector<std::string> split(const std::string &str, char c) {
    std::vector<std::string> result;
    size_t prepos = 0;
    size_t pos = str.find_first_of(c);
    while (pos != std::string::npos) {
        result.emplace_back(str.substr(prepos, pos - prepos));
        prepos = pos + 1;
        pos = str.find_first_of(c, prepos);
    }

    result.emplace_back(str.substr(prepos));
    return result;
}

inline std::vector<std::string> split(const std::string &str, const std::string &split_str) {
    std::vector<std::string> result;
    size_t split_str_len = split_str.size();
    if (split_str_len == 0) {
        result.emplace_back(str);
        return result;
    }

    size_t prepos = 0;
    size_t pos = str.find(split_str);
    while (pos != std::string::npos) {
        result.emplace_back(str.substr(prepos, pos - prepos));
        prepos = pos + split_str_len;
        pos = str.find(split_str, prepos);
    }

    result.emplace_back(str.substr(prepos));
    return result;
}
#endif /* #if CPP_STANDARD >= CPP_STANDARD_17 */

/**
 * Convert bytes to a hexadecimal string, e.g. "abcd" is converted to "61626364"
 * @param bytes the input byte array
 * @param in_len the length of the byte array
 */
inline std::string byteToHexStr(const char *bytes, size_t in_len) {
    std::string hexstr;
    const unsigned char *in_byte = (const unsigned char *)bytes;
    if (in_byte == nullptr) {
        return hexstr;
    }

    // build directly into the returned string instead of a raw new[]/delete[] buffer, whose
    // std::string copy could throw bad_alloc before the delete and leak it
    hexstr.resize(2 * in_len);
    size_t buf_ix = 0;
    for (size_t i = 0; i < in_len; ++i) {
        unsigned char high = in_byte[i] >> 4;
        unsigned char low = in_byte[i] & 0x0F;

        hexstr[buf_ix++] = high <= 9 ? high + 0x30 : high + 87;
        hexstr[buf_ix++] = low <= 9 ? low + 0x30 : low + 87;
    }
    return hexstr;
}

/**
 * Convert bytes to a hexadecimal string, e.g. "abcd" is converted to "61626364"
 * @param bytes the input in the std::string format
 */
inline std::string byteToHexStr(const std::string &bytes) {
    return byteToHexStr(bytes.c_str(), bytes.size());
}

/**
 * Convert bytes to a hexadecimal string, e.g. "abcd" is converted to "0x61 0x62 0x63 0x64"
 * @param bytes the input byte array
 * @param in_len the length of the byte array
 */
inline std::string byteToHexStrForPrint(const char *bytes, size_t in_len) {
    std::string hexstr;
    const unsigned char *in_byte = (const unsigned char *)bytes;
    if (in_byte == nullptr || in_len == 0) {
        return hexstr;
    }

    // build directly into the returned string instead of a raw new[]/delete[] buffer, whose
    // std::string copy could throw bad_alloc before the delete and leak it
    hexstr.reserve(5 * in_len);
    for (size_t i = 0; i < in_len; ++i) {
        unsigned char high = in_byte[i] >> 4;
        unsigned char low = in_byte[i] & 0x0F;

        hexstr.push_back('0');
        hexstr.push_back('x');
        hexstr.push_back(static_cast<char>(high <= 9 ? high + 0x30 : high + 87));
        hexstr.push_back(static_cast<char>(low <= 9 ? low + 0x30 : low + 87));
        hexstr.push_back(' ');
    }

    // drop the separator of the last byte, matching the original trailing-space removal
    hexstr.pop_back();
    return hexstr;
}

/**
 * Convert bytes to a hexadecimal string, e.g. "abcd" is converted to "61626364"
 * @param bytes the input byte array
 */
inline std::string byteToHexStrForPrint(const std::string &bytes) {
    return byteToHexStrForPrint(bytes.c_str(), bytes.size());
}

/** Judge whether a double is an integer */
bool HKU_UTILS_API isInteger(double num);

/** Judge whether a float is an integer */
bool HKU_UTILS_API isInteger(float num);

/**
 * @brief Get the value of the given quantile in a sorted vector
 * @param vec the sorted array
 * @param quantile
 * @return Indicator::value_t
 */
template <typename T>
T get_quantile(const std::vector<T> &vec, double quantile) {
    if (vec.empty()) {
        return std::numeric_limits<T>::quiet_NaN();
    }

    if (quantile <= 0.0) {
        return vec.front();
    } else if (quantile >= 1.0) {
        return vec.back();
    }

    T ret;
    double qpos = vec.size() * quantile;
    if (qpos <= 1.0) {
        ret = vec[0];
    } else if (isInteger(qpos)) {
        size_t pos = static_cast<size_t>(qpos);
        ret = (vec[pos - 1] + vec[pos]) / 2;
    } else {
        size_t pos = static_cast<size_t>(qpos);
        T x = qpos - pos;
        ret = vec[pos - 1] + x * (vec[pos] - vec[pos - 1]);
    }
    return ret;
}

extern template double HKU_UTILS_API get_quantile(const std::vector<double> &vec, double quantile);
extern template float HKU_UTILS_API get_quantile(const std::vector<float> &vec, double quantile);

HKU_UTILS_API std::ostream &operator<<(std::ostream &os, const std::vector<double> &p);
HKU_UTILS_API std::ostream &operator<<(std::ostream &os, const std::vector<float> &p);

/** @} */
} /* namespace hku */

#endif /* HIKYUU_UTILITIES_ARITHMETIC_H */
