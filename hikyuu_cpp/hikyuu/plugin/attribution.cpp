/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-06
 *      Author: fasiondog
 */

#include <filesystem>
#include <fstream>
#include <system_error>

#include "hikyuu/StockManager.h"
#include "hikyuu/analysis/attribution/Attribution.h"
#include "hikyuu/analysis/attribution/detail/FactorInput.h"
#include "hikyuu/trade_sys/system/System.h"
#include "hikyuu/trade_sys/system/imp/MultiSystem.h"
#include "hikyuu/utilities/Log.h"
#include "interface/plugins.h"

namespace hku {

static AttributionPluginInterface* attributionPluginInstance() {
    auto* plugin =
      StockManager::instance().getPlugin<AttributionPluginInterface>(HKU_PLUGIN_ATTRIBUTION, false);
    HKU_CHECK(plugin, "{} {}: {}", htr("Can not find plugin"), HKU_PLUGIN_ATTRIBUTION,
              htr("please install hikyuu-plugin"));
    return plugin;
}

// Writing the report text is not plugin work: the plugin only renders
static void writeReportText(const std::string& content, const std::string& out_path) {
    std::filesystem::path path(out_path);
    if (path.has_parent_path()) {
        std::filesystem::create_directories(path.parent_path());
    }
    // Write beside the target and rename, so a full disk leaves no half report behind
    std::filesystem::path tmp(path);
    tmp += ".tmp";
    auto discardTmp = [&tmp] {
        std::error_code ignored;
        std::filesystem::remove(tmp, ignored);
    };
    {
        std::ofstream out(tmp, std::ios::binary);
        if (!out) {
            discardTmp();
            HKU_THROW("Cannot write attribution report: {}", tmp.string());
        }
        out.write(content.data(), static_cast<std::streamsize>(content.size()));
        out.flush();
        if (!out.good()) {
            out.close();
            discardTmp();
            HKU_THROW("Cannot write attribution report: {}", tmp.string());
        }
    }
    std::error_code ec;
#ifdef _WIN32
    std::filesystem::remove(path, ec);  // rename does not replace an existing file on windows
#endif
    std::filesystem::rename(tmp, path, ec);
    if (ec) {
        discardTmp();
        HKU_THROW("Cannot write attribution report: {}", path.string());
    }
}

AttributionResult computeAttribution(const AttributionOptions& options) {
    return attributionPluginInstance()->computeAttribution(options);
}

void writeCanonicalResult(const AttributionResult& result, const std::string& out_dir) {
    attributionPluginInstance()->writeCanonicalResult(result, out_dir);
}

std::string renderAttributionReport(const std::string& source) {
    return attributionPluginInstance()->renderAttributionReport(source, false);
}

void writeAttributionReport(const std::string& source, const std::string& out_path) {
    writeReportText(attributionPluginInstance()->renderAttributionReport(source, false), out_path);
}

std::string renderAttributionPersonalReport(const std::string& source) {
    return attributionPluginInstance()->renderAttributionReport(source, true);
}

void writeAttributionPersonalReport(const std::string& source, const std::string& out_path) {
    writeReportText(attributionPluginInstance()->renderAttributionReport(source, true), out_path);
}

std::map<uint32_t, std::string> runStockCodes(const std::string& run_dir,
                                              const std::vector<std::string>& codes) {
    return attributionPluginInstance()->runStockCodes(run_dir, codes);
}

void writeBenchmarkMeta(const std::string& out_dir, bool static_current,
                        const std::string& weighting) {
    attributionPluginInstance()->writeBenchmarkMeta(out_dir, static_current, weighting);
}

void writeFactorInput(const std::string& out_dir, const FactorInputData& data) {
    attributionPluginInstance()->writeFactorInput(out_dir, data);
}

FactorInputSummary buildFactorInput(const MFPtr& mf, const FactorInputOptions& options) {
    return attributionPluginInstance()->buildFactorInput(mf, options);
}

FactorInputSummary buildFactorInputFromRaw(const std::string& run_dir, const std::string& out_dir,
                                           const FactorInputRaw& raw) {
    return attributionPluginInstance()->buildFactorInputFromRaw(run_dir, out_dir, raw);
}

RunDiff diffRuns(const std::string& run_a, const std::string& run_b) {
    return attributionPluginInstance()->diffRuns(run_a, run_b);
}

DrillResult drillAttribution(const AttributionResult& result, const DrillFilter& filter) {
    return attributionPluginInstance()->drillAttribution(result, filter);
}

std::string buildEvidencePack(const AttributionResult& result, const std::string& run_dir) {
    return attributionPluginInstance()->buildEvidencePack(result, run_dir);
}

std::string buildEvidencePackFromCanonical(const std::string& run_dir,
                                           const std::string& canonical_dir) {
    return attributionPluginInstance()->buildEvidencePackFromCanonical(run_dir, canonical_dir);
}

std::string validateNarrative(const std::string& text, const std::string& pack_json,
                              const std::string& lang) {
    return attributionPluginInstance()->validateNarrative(text, pack_json, lang);
}

std::string composeNarrativePrompt(const std::string& pack_json, const std::string& lang) {
    return attributionPluginInstance()->composeNarrativePrompt(pack_json, lang);
}

std::shared_ptr<AttributionRecorder> createSystemAttributionRecorder(System& sys,
                                                                     const KData& kdata) {
    HKU_IF_RETURN(sys.getParam<std::string>("decision_ledger_dir").empty(),
                  std::shared_ptr<AttributionRecorder>());
    try {
        return attributionPluginInstance()->createSystemRecorder(sys, kdata);
    } catch (const std::exception& e) {
        // Recording must never break the backtest: a missing or mismatched plugin only warns
        HKU_WARN("[{}] decision ledger disabled: {}", sys.name(), e.what());
        return nullptr;
    }
}

std::shared_ptr<AttributionAggregateSession> createAggregateAttributionRecorder(
  MultiSystem& sys, const KData& kdata) {
    HKU_IF_RETURN(sys.getParam<std::string>("decision_ledger_dir").empty(),
                  std::shared_ptr<AttributionAggregateSession>());
    try {
        return attributionPluginInstance()->createAggregateRecorder(sys, kdata);
    } catch (const std::exception& e) {
        HKU_WARN("[{}] decision ledger disabled: {}", sys.name(), e.what());
        return nullptr;
    }
}

}  // namespace hku
