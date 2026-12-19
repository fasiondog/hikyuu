/*
 * AttributionDetail.h
 *
 * Row-level detail of an attribution result. Not part of the public contract: only the engine, the
 * python bindings and the tests reach it; callers use the headline fields of AttributionResult,
 * the canonical CSV products or the drill query.
 */

#pragma once

#include <cstdint>
#include <limits>
#include <optional>
#include <string>
#include <vector>

#include "hikyuu/analysis/attribution/Attribution.h"
#include "hikyuu/utilities/Log.h"

namespace hku {

/** One part of the execution-loss ranking, with the order-stability verdict */
struct HKU_API PartStabilityRow {
    uint16_t part{0};
    // Signed execution loss of the part over the window (negative = loss)
    double loss{0.0};
    // |loss| over the sum of |loss| of the ranked parts
    double share{0.0};
    // The permutation-averaged share; NaN until the Shapley pass covers the part
    double shapley_share{std::numeric_limits<double>::quiet_NaN()};
};

/** P2: is "which part lost the most" stable under the trim-chain order? */
struct HKU_API PartStability {
    // Ranked by |loss| descending, PART_SYSTEM and the unallocated bucket excluded
    std::vector<PartStabilityRow> rows;
    // |loss| gap between the first and the second part (ratio units, 0.005 = 0.5pp)
    double gap{0.0};
    // False when the gap is inside the 0.5pp allocation error: no ranking may be claimed
    bool sortable{false};
    // The order-sensitivity pass: absent when no chain could be re-run
    bool shapley_available{false};
    // Days with a measurable loss actually replayed: a zero-loss day carries no ordering
    // information and is neither covered nor excluded
    int shapley_days{0};
    // Chains dropped from the measurement: the replay disagreed with the record, needed missing
    // state, or the loss day carries no measurable contribution in the window
    int excluded_chains{0};
    // Requests never replayed because the run carries no trim context
    int untried_chains{0};
    // The sequential leader took part in a measured day: false leaves the flip undefined
    bool leader_covered{false};
    // The Shapley leader differs from the sequential leader (meaningful only when covered)
    bool flipped{false};
};

/** P3: the execution loss split by which knob could have avoided it */
struct HKU_API LossTiers {
    // Tier 1: rule/market given (lot size, minimum trade, suspension, price limit); the
    // irreducible bound. Only these rows carry no knob at all
    double rule_given{0.0};
    // Tier 2: node-level knobs (quota, node weight); the AF layer-3 size constraints land here
    double node_adjustable{0.0};
    // Tier 3: part-level knobs (MM / SP / ST / TP / PG parameters)
    double part_adjustable{0.0};
    // Gate refusals (cash, delay, EV/CN, ...): a parameter could avoid them, so they must not
    // inflate the bound, but they are not part knobs either
    double gate_reject{0.0};
    // Not a part: rows no record explains, kept apart so a recording gap stays visible
    double unallocated{0.0};
    // Account financing / interest rows: not a part friction either
    double account_cost{0.0};
    // |loss| over the summed bucket |loss|
    double rule_given_share{0.0};
    double node_adjustable_share{0.0};
    double part_adjustable_share{0.0};
    double gate_reject_share{0.0};
    double unallocated_share{0.0};
    double account_cost_share{0.0};
};

struct HKU_API ExecAttributionRow {
    // The run-local stock id from the ledger plus the market code resolved through the header
    // stock table: the id alone is not stable across runs
    uint32_t stock_id{0};
    std::string market_code;
    uint64_t sys_sn{0};
    uint32_t node_id{0};
    uint16_t part{0};
    uint16_t event{0};
    // A gap row carries the reason of the cause record it is charged to (0 when the record has
    // none); the two parts of `cost` use DL_R_COST_SLIPPAGE / DL_R_COST_FEE
    uint16_t reason{0};
    uint8_t side{0};
    double loss{0.0};
};

/**
 * One cell of the node x part matrix: the execution loss the attribution charges to a part of the
 * decision chain at one node. It is the aggregate of the exec rows of that node, so the matrix and
 * the detailed rows always agree.
 */
struct HKU_API NodePartRow {
    uint32_t node_id{0};
    // The node of the layer above in the nesting tree, 0 for the root
    uint32_t parent_id{0};
    // The mode of the node: 0 A / 1 B / 2 C
    uint8_t mode{0};
    uint16_t part{0};
    double loss{0.0};
};

// One row of C[node][factor]: the interval contribution of a factor at the root node
struct HKU_API FactorAttributionRow {
    uint32_t node_id{0};
    uint16_t factor_id{0};
    std::string factor_name;
    // Net exposure of the portfolio over the benchmark at the first period
    double exposure{0.0};
    // Carino-linked interval contribution, equal to static + timing
    double contribution{0.0};
    // L3: the first-period exposure carried through the interval's factor return (allocation)
    double static_contribution{0.0};
    // L5: the exposure change of each period against that period's factor return (timing / drift)
    double timing_contribution{0.0};
};

// One row of the specific column of the node table: the Carino-linked interval residual a node
// owns, derived with the same target-notional share as the factor rows. There is no static/timing
// split: the root specific never had one
struct HKU_API SpecificAttributionRow {
    uint32_t node_id{0};
    double contribution{0.0};
};

// E6: one path-type (ST/TP/PG) exit with its shadow counterfactual
struct HKU_API PathAttributionRow {
    uint32_t stock_id{0};
    std::string market_code;
    uint32_t node_id{0};
    // PART_STOPLOSS(3) / PART_TAKEPROFIT(4) / PART_PROFITGOAL(6), decoded from the target flags;
    // DL_PART_INVALID when the run predates the flag encoding
    uint16_t part{0};
    int exit_date{0};     // yyyymmdd
    int32_t exit_qty{0};  // shares sold/covered
    double exit_price{0.0};
    int horizon_date{0};  // yyyymmdd of T+n
    double horizon_price{0.0};
    // Opportunity: positive = exit was good (price would have dropped), negative = exit was bad
    double opportunity{0.0};
    // Position notional at exit: |exit_qty * exit_price|
    double notional{0.0};
};

/**
 * One Euler risk contribution of a factor. Risk is reported next to, never mixed with, the return
 * attribution: the contributions sum to the portfolio tracking volatility in factor space.
 */
struct HKU_API RiskAttributionRow {
    uint16_t factor_id{0};
    std::string factor_name;
    // x_k * (Sigma x)_k / sigma, in the same return units as the factor exposures
    double contribution{0.0};
    // contribution / sigma, so the rows sum to 1
    double share{0.0};
};

// Collinearity diagnostics of the exposure matrix: additive contributions stay correct, but the
// per-factor split is arbitrary once the factors are close to dependent
struct HKU_API FactorDiagnostics {
    std::vector<std::string> factor_names;
    std::vector<double> vif;
    double vif_max{0.0};
    bool collinear{false};
    // The weights the regression actually applied: "wls" when every period had a complete market
    // cap column, "ols" when none did, "mixed" in between
    std::string weighting{"wls"};
    // K x K correlation matrix of the weighted exposures, in the same order as factor_names. VIF
    // is its inverted diagonal, so the gate and the reported matrix describe the same estimator
    std::vector<std::vector<double>> correlation;
    // K x K correlation of the raw exposures: descriptive only, the split gate ignores it
    std::vector<std::vector<double>> correlation_raw;
};

/**
 * P1: one rebalance batch, the same-day orders of one node grouped under the trigger of the
 * same-day target updates. Costs are measured (q=M), the L5 effect is an estimate (q=E) taken
 * from the node timing of the period the batch opens.
 */
struct HKU_API RebalanceBatchRow {
    int date{0};  // yyyymmdd trade/target date
    uint32_t node_id{0};
    // DecisionLedgerTargetTrigger; DL_T_WITHIN_BAND marks passive/delayed fills with no
    // same-day intent target
    uint16_t trigger{0};
    // DecisionLedgerTargetSource of the first same-day target, 0xFF when the day had none
    uint8_t source{0xFF};
    int trades{0};
    // Currency amounts: turnover is sum |qty*price|, cost is slippage + fee
    double turnover{0.0};
    double cost{0.0};
    // cost / turnover * 1e4, the design's bp normalization across batch sizes
    double cost_bp{0.0};
    // Currency notional of the target change that motivated the batch
    double target_change{0.0};
    // Currency notional of the gap left after the day's fills
    double gap_notional{0.0};
    // gap_notional / target_change; 0 when nothing was targeted
    double unfinished{0.0};
    // Slippage + fee in return units of the charging period (positive = paid)
    double cost_pp{0.0};
    // Opportunity loss of the leftover gap (positive = loss), the "not bought" part the design
    // keeps inside the batch cost
    double gap_loss{0.0};
    // Node timing of the period the batch opens; empty when the factor segment did not run
    std::optional<double> l5_effect;
    // l5_effect - cost_pp - gap_loss, signed: positive means the rebalance paid off
    std::optional<double> net_effect;
};

/**
 * The row detail of one attribution result. Filled by the engine; consumers use the canonical CSV
 * products, the drill query or the python bindings instead of this structure directly.
 */
struct HKU_API AttributionDetail {
    std::vector<RiskAttributionRow> risk_rows;
    std::vector<ExecAttributionRow> exec_rows;
    // The node x part matrix: empty for a standalone run, where the rows already carry the only
    // node of the run
    std::vector<NodePartRow> node_rows;
    std::vector<FactorAttributionRow> factor_rows;
    // The specific column of the node table; the rows sum to specific_return over the nodes
    std::vector<SpecificAttributionRow> specific_rows;
    // E6: path-type exit counterfactual rows (q=S, not in closure equation)
    std::vector<PathAttributionRow> path_rows;
    // P1: rebalance batches keyed (date, node, trigger)
    std::vector<RebalanceBatchRow> rebalance_rows;
    // P2: part ranking and the order-stability verdict; absent without execution rows
    std::optional<PartStability> part_stability;
    // P3: the loss split by knob (the rule/market tier is the irreducible lower bound); absent
    // without execution rows
    std::optional<LossTiers> loss_tiers;
    std::optional<FactorDiagnostics> factor_diagnostics;
};

/** The row detail of a result; throws when the engine produced none (e.g. a plugin error). */
inline const AttributionDetail& attributionDetail(const AttributionResult& result) {
    HKU_CHECK(result.detail, "attribution result carries no row detail");
    return *result.detail;
}

/** Mutable row detail, allocated on first use (engine output and tests). */
inline AttributionDetail& attributionDetail(AttributionResult& result) {
    if (!result.detail) {
        result.detail = std::make_shared<AttributionDetail>();
    }
    return *result.detail;
}

}  // namespace hku
