/*
 * detail/FactorInput.h
 *
 * Transfer types of the factor input producer plus the run-level basis metadata. Neither is part
 * of the public contract: the python bindings build them from plain dicts, the engine reads them,
 * and the basis is only used by the evidence pack.
 */

#pragma once

#include <cstdint>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>

#include "hikyuu/DataType.h"
#include "hikyuu/trade_sys/multifactor/MultiFactorBase.h"

namespace hku {

/** One benchmark/market-cap input: either a constant cross-section or a dated one. */
struct HKU_API FactorInputWeights {
    std::map<std::string, double> constant;
    std::map<uint64_t, std::map<std::string, double>> dated;

    bool empty() const noexcept {
        return constant.empty() && dated.empty();
    }

    // Dated weights win when present; a missing date is an error, never an empty cross-section
    const std::map<std::string, double>& at(uint64_t date, const std::string& label) const {
        if (!dated.empty()) {
            auto it = dated.find(date);
            if (it == dated.end()) {
                throw std::runtime_error(label + " missing for date " + std::to_string(date));
            }
            return it->second;
        }
        return constant;
    }
};

/** Options for building the factor input. An empty `dates` means the MultiFactor dates. */
struct HKU_API FactorInputOptions {
    std::string run_dir;
    std::string out_dir;
    std::vector<uint64_t> dates;
    std::vector<std::string> factor_names;
    FactorInputWeights benchmark_weights;
    bool has_market_cap{false};
    FactorInputWeights market_cap;
};

/** The factor input products, keyed by the run-local stock id. */
struct HKU_API FactorInputData {
    std::vector<uint64_t> dates;
    std::map<uint32_t, std::string> stock_codes;
    std::vector<std::string> factor_names;
    std::map<uint64_t, std::map<uint32_t, std::vector<double>>> exposures;
    std::map<uint64_t, std::map<uint32_t, double>> benchmark_weights;
    std::map<uint64_t, std::map<uint32_t, double>> market_cap;
};

struct HKU_API FactorInputSummary {
    std::vector<uint64_t> dates;
    size_t stocks{0};
    size_t factors{0};
};

/** A precomputed exposure matrix, used by the duck-typed Python adapter. */
struct HKU_API FactorInputRaw {
    std::vector<uint64_t> dates;
    std::vector<std::string> stock_codes;
    std::vector<std::string> factor_names;
    // code -> factor -> one value per date
    std::map<std::string, std::vector<std::vector<double>>> exposures;
    FactorInputWeights benchmark_weights;
    bool has_market_cap{false};
    FactorInputWeights market_cap;
};

/** Basis metadata a consumer needs to explain where the numbers came from (evidence pack). */
struct HKU_API AttributionRunBasis {
    std::string run_id;
    std::string params_hash;
    std::string data_version;
    uint32_t writer_count{0};
    // DL_NEST_MODE_A/B/C; a standalone system records as A
    uint8_t nest_mode{0};
    // False when the run directory has no readable decision_ledger.header
    bool decision_ledger_available{false};
};

/**
 * The run-local id -> market code table of `decision_ledger.header`. An empty `codes` reads it;
 * otherwise the codes are appended (existing ids untouched) and the table is returned.
 */
HKU_API std::map<uint32_t, std::string> runStockCodes(
  const std::string& run_dir, const std::vector<std::string>& codes = {});

/** Record the benchmark caliber next to the factor_input products. */
HKU_API void writeBenchmarkMeta(const std::string& out_dir, bool static_current,
                                const std::string& weighting);

/** Write factors.csv / exposures.bin / benchmark_weights.bin and optional market_cap.bin. */
HKU_API void writeFactorInput(const std::string& out_dir, const FactorInputData& data);

/**
 * Build the factor input from a configured MultiFactor and a completed run directory.
 * @note The MultiFactor is calculated here; the caller does not need to call getScores first.
 */
HKU_API FactorInputSummary buildFactorInput(const MFPtr& mf, const FactorInputOptions& options);

/** Map a precomputed code-keyed matrix onto the run-local ids and write it. */
HKU_API FactorInputSummary buildFactorInputFromRaw(const std::string& run_dir,
                                                   const std::string& out_dir,
                                                   const FactorInputRaw& raw);

}  // namespace hku
