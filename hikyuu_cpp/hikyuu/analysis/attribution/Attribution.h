/*
 * Attribution.h
 *
 * Public API of the offline attribution: the options a caller sets, the headline result, the query
 * types (drill / run diff) and the entry points. Row-level detail lives in
 * detail/AttributionDetail.h and is not part of this contract.
 */

#pragma once

#include <cstdint>
#include <map>
#include <memory>
#include <optional>
#include <string>
#include <vector>
#include "hikyuu/DataType.h"

namespace hku {

struct AttributionDetail;
using AttributionDetailPtr = std::shared_ptr<AttributionDetail>;

struct HKU_API GateResult {
    std::string id;
    bool passed{false};
    std::string reason;
};

struct HKU_API AttributionOptions {
    std::string run_dir;
    std::string market_data_dir;
    // auto: use a CSV snapshot when present, otherwise read hikyuu KData; csv/kdata force one
    std::string price_source{"auto"};
    // yyyymmdd bounds, the same form as the dates in the run directory; 0 leaves that side open
    int start_date{0};
    int end_date{0};
    // Empty means "execution segment only": the factor segment needs the benchmark weights and
    // the exposure library
    std::string factor_input_dir;
    // A run with several systems (Mode C leaves sharing one account) has no single target book:
    // the leaf targets are intents, not a portfolio target, so the factor segment is refused unless
    // the caller explicitly accepts the intent caliber (weight_basis=intent, q=E)
    bool allow_intent_weight{false};
    // Optional external expectation: a params hash copied from the intended run. It catches
    // "same run directory, wrong parameters" which the internal header/params self-check cannot
    std::string expect_params_hash;
    // E6: shadow holding period in trading days for path-type (ST/TP/PG) counterfactual
    int path_hold_days{10};
    // E6: max path exits to compute (by |qty*price| descending); 0 = all
    int path_top_n{50};
};

/**
 * The headline result: the numbers a caller reports, the gate verdicts and the caveats. The
 * row-level detail (exec rows, node matrix, loss tiers, ...) is reached through the opaque handle
 * below; the canonical JSON is the same content in its frozen text form.
 */
struct HKU_API AttributionResult {
    std::string run_id;
    // The run directory the numbers came from; the bindings fill it for the evidence pack
    std::string run_dir;
    // The effective window the numbers cover (yyyymmdd), after the option bounds are applied
    int period_start{0};
    int period_end{0};
    // Empty instead of 0.0 while the factor segment is unavailable: a zero would read as "this
    // segment contributed nothing", which is a different statement
    std::optional<double> actual_excess;
    std::optional<double> factor_contribution;
    std::optional<double> specific_return;
    double execution_loss{0.0};
    std::optional<double> residual;
    bool closed{false};
    // The caliber the portfolio weights were taken from: "target" (normal) or "intent" (Mode C
    // opt-in). Empty when the factor segment did not run
    std::string weight_basis;
    // Missing gap notional divided by the total gap notional (notional = abs(gap) * p). G3
    // requires zero: undecidable money must be weighed by its size, not counted per cell
    double price_gap_share{0.0};
    // Sum of the exec rows against execution_loss; false means the canonical rows and the headline
    // disagree and the output is not trustworthy
    bool rows_consistent{false};
    // Euler risk decomposition total, independent of the return attribution
    std::optional<double> risk_total;
    // Number of trading days in the effective window, the denominator of the idle-day count
    int trading_days{0};
    // Path-exit targets inside the date window; the total counts every target, including the ones
    // that produced no row
    int path_exit_total{0};
    // Exits without a matching fill in trade_list
    int path_fill_unavailable{0};
    // Exits without a usable T+n price (missing series, horizon past the end, missing price)
    int path_horizon_unavailable{0};
    std::map<std::string, GateResult> gates;
    std::vector<std::string> caveats;
    // Canonical `summary.json` content, produced together with the numbers
    std::string summary_json;
    // Opaque row detail filled by the engine; see detail/AttributionDetail.h
    AttributionDetailPtr detail;
};

struct HKU_API DrillFilter {
    // "exec", "factor", "specific", "path"; empty = exec segment only
    std::string segment;
    uint32_t node_id{0};
    uint16_t part{0xFFFF};
    uint16_t reason{0xFFFF};
    uint32_t stock_id{0};
    std::string factor_name;
    // yyyymmdd bounds; 0 = open on that side (meaningful for path rows)
    int date_start{0};
    int date_end{0};
    int max_rows{100};
};

struct HKU_API DrillResult {
    int rows{0};
    double sum_pp{0.0};
    double share_of_item{0.0};
    // Quality of the sum: "M" measured, "S" assumption (path rows)
    std::string q{"M"};
    // Detail rows (limited by max_rows)
    std::vector<std::string> detail;
};

/**
 * One difference of the parameter snapshot. The path is positional (node id, part tag and key),
 * so a change is readable on its own: the hash can only tell two runs apart.
 */
struct HKU_API ParamChange {
    // 0 for a run-level field (the nesting mode)
    uint32_t node_id{0};
    uint64_t sys_sn{0};
    std::string node_label;
    // sys / tm / mm / sg / st / tp / pg / cn / ev / sp, "name" of a component for a class swap
    std::string part;
    std::string key;
    std::string old_value;
    std::string new_value;
};

/** One difference of the trade list; the market code is the cross-run identity of a stock */
struct HKU_API TradeChange {
    uint32_t date{0};
    uint64_t sys_sn{0};
    std::string market_code;
    int side{0};
    // added / removed / changed
    std::string kind;
    double old_qty{0.0};
    double new_qty{0.0};
    double old_price{0.0};
    double new_price{0.0};
    double old_cost{0.0};
    double new_cost{0.0};
};

/** The object-graph and trade-list diff of two completed run directories */
struct HKU_API RunDiff {
    std::string run_a;
    std::string run_b;
    std::string params_hash_a;
    std::string params_hash_b;
    bool params_hash_equal{true};
    bool params_available{true};
    // False when one run predates the structured graph: the diff is then unreadable
    bool graph_available{true};
    std::vector<ParamChange> param_changes;
    bool trade_list_available{true};
    uint32_t trades_skipped_a{0};
    uint32_t trades_skipped_b{0};
    std::vector<TradeChange> trade_changes;
    // A unique (node, part) pair the changed trades belong to; ambiguous stays unlabeled
    bool pointer_available{false};
    bool pointer_ambiguous{false};
    uint32_t pointer_node{0};
    std::string pointer_part;
    std::vector<TradeChange> pointer_trades;
    // Canonical `run_diff.json` content and its human rendering, produced together with the diff
    std::string json;
    std::string text;
};

/**
 * Compute attribution from a completed run directory. The engine itself ships as a plugin; the
 * core forwards to it and throws when it is not installed. A non-finite number is rejected at the
 * end of the computation, before anything is written.
 */
HKU_API AttributionResult computeAttribution(const AttributionOptions& options);

/** Write the canonical output (summary.json plus the row CSVs) under `out_dir`. */
HKU_API void writeCanonicalResult(const AttributionResult& result, const std::string& out_dir);

/**
 * Render the report; never recomputes, a failed gate is reported as a failure. `source` is the
 * canonical `summary.json` content, a `summary.json` path or an output directory: the form is
 * detected, so callers never pick between two entry points.
 */
HKU_API std::string renderAttributionReport(const std::string& source);

HKU_API void writeAttributionReport(const std::string& source, const std::string& out_path);

/** Render the one-page personal report from the same source. */
HKU_API std::string renderAttributionPersonalReport(const std::string& source);

HKU_API void writeAttributionPersonalReport(const std::string& source, const std::string& out_path);

/** Build the evidence pack JSON from an already computed result. */
HKU_API std::string buildEvidencePack(const AttributionResult& result, const std::string& run_dir);

/** Build the evidence pack JSON from a canonical output directory. */
HKU_API std::string buildEvidencePackFromCanonical(const std::string& run_dir,
                                                   const std::string& canonical_dir);

/**
 * Validate an AI narrative against its evidence pack.
 * @return JSON {"verdict": "PASS"|"REJECT", "lang": ..., "reasons": [{check, detail}]}
 */
HKU_API std::string validateNarrative(const std::string& text, const std::string& pack_json,
                                      const std::string& lang = "auto");

/** Assemble the narrative prompt from the pack JSON: rules first, gates and numbers last. */
HKU_API std::string composeNarrativePrompt(const std::string& pack_json, const std::string& lang);

/** Run a drill query against an already-computed attribution result. */
HKU_API DrillResult drillAttribution(const AttributionResult& result, const DrillFilter& filter);

/** Diff two completed run directories (each keeps its params.json and trade_list.csv). */
HKU_API RunDiff diffRuns(const std::string& run_a, const std::string& run_b);

}  // namespace hku
