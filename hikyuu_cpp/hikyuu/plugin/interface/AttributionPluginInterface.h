/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-06
 *      Author: fasiondog
 */

#pragma once

#include <cstdint>
#include <map>
#include <string>
#include <vector>

#include "hikyuu/analysis/attribution/Attribution.h"
#include "hikyuu/analysis/attribution/detail/FactorInput.h"
#include "hikyuu/plugin/interface/AttributionRecorderInterface.h"
#include "hikyuu/utilities/plugin/PluginBase.h"

namespace hku {

/**
 * The offline attribution engine. The core library only declares the API and forwards to this
 * plugin: the algorithm lives outside the core so it can change without rebuilding the backtest.
 */
class HKU_API AttributionPluginInterface : public PluginBase {
public:
    AttributionPluginInterface() = default;
    virtual ~AttributionPluginInterface() = default;

    /** Open the runtime decision recorder of a standalone system. */
    virtual std::shared_ptr<AttributionRecorder> createSystemRecorder(System& sys,
                                                                      const KData& kdata) = 0;

    /** Open the runtime decision recorder of an aggregate system. */
    virtual std::shared_ptr<AttributionAggregateSession> createAggregateRecorder(
      MultiSystem& sys, const KData& kdata) = 0;

    /** Compute the attribution of a completed run directory. */
    virtual AttributionResult computeAttribution(const AttributionOptions& options) = 0;

    /** Write the canonical result compared against the golden in the regression check. */
    virtual void writeCanonicalResult(const AttributionResult& result,
                                      const std::string& out_dir) = 0;

    /**
     * Render the report from canonical JSON text, a summary path or an output directory.
     * `personal` selects the one-page layout; writing the text out is the caller's job.
     */
    virtual std::string renderAttributionReport(const std::string& source, bool personal) = 0;

    /**
     * The run-local id -> market code table of `decision_ledger.header`. An empty `codes` reads
     * it; otherwise the codes are appended (existing ids untouched) and the table is returned.
     */
    virtual std::map<uint32_t, std::string> runStockCodes(
      const std::string& run_dir, const std::vector<std::string>& codes) = 0;

    /** Record the benchmark caliber next to the factor_input products. */
    virtual void writeBenchmarkMeta(const std::string& out_dir, bool static_current,
                                    const std::string& weighting) = 0;

    /** Write factors.csv / exposures.bin / benchmark_weights.bin and optional market_cap.bin. */
    virtual void writeFactorInput(const std::string& out_dir, const FactorInputData& data) = 0;

    /** Build the factor input from a configured MultiFactor and a completed run directory. */
    virtual FactorInputSummary buildFactorInput(const MFPtr& mf,
                                                const FactorInputOptions& options) = 0;

    /** Map a precomputed code-keyed matrix onto the run-local ids and write it. */
    virtual FactorInputSummary buildFactorInputFromRaw(const std::string& run_dir,
                                                       const std::string& out_dir,
                                                       const FactorInputRaw& raw) = 0;

    /** Diff two completed run directories; the result carries its canonical and human text. */
    virtual RunDiff diffRuns(const std::string& run_a, const std::string& run_b) = 0;

    /** Run a drill query against an already-computed attribution result. */
    virtual DrillResult drillAttribution(const AttributionResult& result,
                                         const DrillFilter& filter) = 0;

    /** Build the evidence pack JSON from an already computed result. */
    virtual std::string buildEvidencePack(const AttributionResult& result,
                                          const std::string& run_dir) = 0;

    /** Build the evidence pack JSON from a canonical output directory. */
    virtual std::string buildEvidencePackFromCanonical(const std::string& run_dir,
                                                       const std::string& canonical_dir) = 0;

    /** Validate an AI narrative against its evidence pack. */
    virtual std::string validateNarrative(const std::string& text, const std::string& pack_json,
                                          const std::string& lang = "auto") = 0;

    /** Assemble the narrative prompt from the pack JSON: rules first, gates and numbers last. */
    virtual std::string composeNarrativePrompt(const std::string& pack_json,
                                               const std::string& lang) = 0;
};

}  // namespace hku
