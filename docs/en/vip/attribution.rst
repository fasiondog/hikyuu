The attribution system (decision ledger and attribution)
========================================================

hikyuu ships an event-driven attribution system: during a backtest the **decision ledger**
(DecisionLedger) is written at every decision point, and after the run a **C++ engine** reads the
``run_dir`` and computes the attribution; the Python side is a thin binding (argument assembly and
result mapping), so there is exactly one implementation of the computation and of the canonical
output. The attribution has two segments: the **execution segment** (losses attributed to system
parts) and the **factor segment** (excess return decomposed by factor, requires ``factor_input``);
both segments are computed and closed together in a single run.

.. note::

   Both the recording side (the decision ledger) and the offline engine ship as a donor plugin
   (the ``attribution`` plugin of ``hikyuu-plugin``, ``libattribution``) and require a valid plugin
   license. The core library keeps only the minimal event-hook interface and one facade
   forwarding layer; the ledger format, its writer and the parameter snapshot are not part of the
   core. Without the plugin, the attribution API is unusable (it raises
   ``Can not find plugin attribution``); with an invalid
   license, the license-checked ledger creation, attribution computation and analysis-product
   entry points return empty results/null pointers and print a warning, and enabling recording
   during a backtest turns the recording off — the backtest and trading results are unaffected.
   The Python layer ships with the core under ``hikyuu.analysis.attribution``; its underlying
   computation is resolved from the ``attribution`` plugin through ``StockManager`` by
   ``hikyuu.core`` at call time.

Recording side: the decision ledger
-----------------------------------

One top-level SYS backtest is one run and corresponds to one ``run_dir``. Recording is enabled by
setting the ``decision_ledger_dir`` parameter of a System:

.. code-block:: python

    my_sys.set_param("decision_ledger_dir", "/path/to/run_dir")

A non-empty ``decision_ledger_dir`` is the only switch (an already built recorder can also be
attached from outside through ``setAttributionRecorder``); there is no separate on/off parameter
and no environment-variable master switch.

Artifacts inside ``run_dir`` (all written by the plugin; their internal layout is an
implementation detail and may change between versions — read them through the attribution API,
never by parsing the binaries yourself):

``decision_ledger.header`` / ``decision_ledger.w<n>.<seq>.chunk``
    The decision event stream (intents, cuts, lot alignment, delays, fills, refusals, gate
    exits), sharded by writer
``target_position.w<n>.bin``
    The target position change log (absolute quantities per side, non-negative, no net amounts)
``trade_context.w<n>.bin``
    Context needed for offline re-order recomputation (fee model, per-stock trading rules such as
    the minimum trade lot, and quota snapshots), engine-only
``trade_list.csv``
    The actual fills one by one (with ``sys_sn`` / ``node_id``)
``params.json``
    The parameter snapshot with its hash, plus a structured parameter graph for comparing runs
    (see `Object-graph diff`_)
``market/``
    The account facts produced by the backtest itself: NAV ``nav.csv``, account events
    ``account_events.csv``, and an optional closing-price snapshot ``prices.csv``. By default the
    marking price is read from hikyuu KData by ``market_code``; ``prices.csv`` only serves
    fixtures and historical runs; an explicitly passed ``market_data_dir`` takes precedence.

In the records ``side=0`` is the long side and ``side=1`` the short side, closing is recorded as a
negative quantity; ``reason`` uses fixed reason codes: ``CASH_INSUFFICIENT`` / ``MAX_POSITION`` /
``LOT_SIZE`` / ``T_PLUS_1`` / ``MIN_TRADE`` / ``EV_INVALID`` / ``CN_INVALID`` / ``DELAY`` /
``DELAY_EXCEEDED`` / ``SUSPENDED`` / ``LIMIT_UP`` / ``LIMIT_DOWN``.

Usage constraints:

- When several top-level SYS run concurrently, each SYS must use its own ``run_dir`` / ``run_id``;
  ``analysisSystemList`` assigns each system its own ``run-<i>`` subdirectory and a run-unique
  ``sys_sn``, restores the systems' ``decision_ledger_*`` parameters afterwards, and may be
  called repeatedly.
- One ``run_dir`` supports multiple writers (one per SYS); run-level artifacts (``header``,
  ``params.json``, ``trade_list.csv``, ``market/``) are written when the last writer finishes.
- A ``run_dir`` belongs to exactly one top-level SYS: while the directory is being written by an
  active run, opening it a second time fails outright — it never silently joins someone else's run
  (multiple writers exist only for parent/child SYS inside one tree).
- Systems sharing one MM (``shared_mm``) must not run concurrently: the writer sits on a
  run-scoped slot of the MM, and concurrent runs would mix records.
- Recording is refused when ``max_delay_count`` is greater than 3.
- ``decision_ledger_nest_mode`` and ``decision_ledger_sys_sn`` / ``decision_ledger_node_id`` /
  ``decision_ledger_writer_id`` are framework-managed parameters; do not set them directly. They
  only need manual alignment when a sub-system is re-run standalone while writing back into the
  shared ``run_dir``.
- ``decision_ledger_run_id`` is normally best left unset: when empty the run id is generated from
  the time and the directory belongs to that run; the next run overwrites it. Setting it is an
  advanced use for pinning the directory to a fixed identity: the same id rewrites in place, an
  occupied directory refuses to open; an id that differs from the directory's or exceeds 15 bytes
  leaves the ledger off with a warning while the backtest still runs to the end.
- The decision ledger and context files must match the plugin's format version exactly (both
  ledger and context are currently version 2, incompatible with version 1): reading a directory
  recorded by a v1 plugin raises a version-mismatch ``RuntimeError`` rather than degrading
  gracefully; read such directories with the original plugin version or record a fresh run.
- Recording is an append-only event stream and never interrupts or changes the backtest result: a
  failed ledger only leaves an error log or warning; without the plugin or with an invalid
  license the recording is turned off with a warning and the backtest still completes.

Multi-system and nesting modes
------------------------------

A portfolio (``MultiSystem``) has three modes, differing in the account shape of the sub-systems,
which changes what the reader can consume:

- **Mode A**: sub-systems use shadow accounts with fixed cash (the parent aggregates signals);
  their fills are not the parent account's fills;
- **Mode B**: sub-systems use accounts refilled with a quota at each rebalance (starting at 0),
  also not the parent's account;
- **Mode C**: sub-systems share the parent's real account (the old Portfolio behavior), so their
  fills are the account's fills.

The mode marker normally needs no manual setting: a standalone SYS always records as mode A;
during ``MultiSystem::run`` the aggregation session sets it and restores it afterwards. The reader
takes its data per layer:

- **Modes A / B take the parent layer**: the parent is the only layer holding a real account; the
  shadow fills of the leaves take no part in the replay or the account closure and are not written
  to ``trade_list.csv``. In A the parent target is synthesized from the leaf signals and the leaf
  cuts are already absorbed, so the parent loss is only the second-order ordering friction,
  marked ``mode_a_sub_clip_absorbed``; in B parent and child map one-to-one and adding both layers
  would double count.
- **Mode C takes the leaf layer**: the leaves share the parent's real account, the fills are
  recorded by the leaves and the parent does not repeat them; C is the only mode where
  "parent = sum of leaves". If two leaves want to buy the same instrument and one is cut because
  the shared account ran out of cash, that is marked ``cross_node_competition`` — a single-node
  attribution charges the root cause to the parameters of the leaf that was refused.

The weight basis of the factor segment defaults to the standalone target book; a multi-system run
(mode C) defaults to "the sum of the leaf intent weights" as the portfolio exposure
(``weight_basis="intent"``, per-row ``q=E``): it still outputs factor detail, but G2b / G3 /
``closed`` fail and ``headline`` stays ``null``; only an explicit ``allow_intent_weight=true``
allows a closure verdict on that basis. Readers must look at ``weight_basis`` and ``closed``
together.

Attribution side: computation
-----------------------------

.. code-block:: python

    from hikyuu.analysis.attribution import run_attribution

    result = run_attribution(run_dir, market_data_dir,
                             out_dir="/path/to/out_dir")  # compute + the canonical eight + report.txt

    # Factor segment: pass a factor_input directory to compute both segments;
    # without it only the execution segment is produced
    result = run_attribution(run_dir, market_data_dir,
                             factor_input_dir="/path/to/factor_input",
                             out_dir="/path/to/out_dir", personal=True, evidence=True)

``run_attribution`` is the regular entry point: it computes every deliverable in one pass (the
canonical eight files and ``report.txt`` under ``out_dir``, plus ``report_personal.txt`` and
``evidence_pack.json`` on request). Arguments are passed by keyword; alternatively an
``AttributionOptions`` may be given, and ``compute_attribution`` computes without writing as the
advanced entry point. The report, evidence pack and drill are provided as methods of
``AttributionResult`` (``result.render_report()`` and so on); regular use needs no loose
functions. Both entries run the engine exactly once — writing to disk never triggers a second
computation.

``price_source`` is ``auto`` (a ``prices.csv`` snapshot when present, otherwise KData), ``csv``
(force the snapshot) or ``kdata`` (force hikyuu KData). KData uses ``NO_RECOVER`` daily closes and
is read over the run's NAV/fill date window; a suspension or holiday takes the last valid close
(``Δp=0``). ``market_data_dir`` only supplies NAV and account events and may be left empty to fall
back to ``run_dir/market``.

The human-readable report (reads canonical only, no recomputation)
-------------------------------------------------------------------

Do not hand a trader the raw ``summary.json``. ``render_report`` consumes only the canonical
output and lays it out as one page: the headline, node execution, factor contributions, execution
attribution, gates and notes. The tables and their UTF-8 column widths are rendered by the C++
core; Python only forwards the result, a summary mapping or a path to the binding and never
reformats on the Python side.

.. code-block:: python

    from hikyuu.analysis.attribution import render_report, write_report

    text = render_report(result)                   # takes the computed result directly
    text = render_report("/path/to/out_dir")       # also accepts a directory, summary.json or a mapping
    print(text)
    write_report(result, "/path/to/report.txt")

**When a gate fails, the report prints only "attribution refused + failed gate + reason" and no
P&L number at all.** This is not a layout choice: a decomposition that failed its gates must not
enter a decision, so the reader cannot pick a number out of a failed result and treat it as real.

Attribution rows are split by ``(stock_id, sys_sn, node_id, part, event, side)``: a record carries
only a run-local ``stock_id``, which the engine resolves to a ``market_code`` through the header's
stock table and returns alongside. Compare across runs with ``market_code``, never with
``stock_id``. In a multi-instrument run the same ``part`` / ``event`` occupies one row per
instrument. The fee row of ``E_FILL`` comes from the fill cost and has no decision behind it, so
its ``part`` is ``PART_INVALID`` (11) — that does not mean the record is illegal. Financing
interest and borrow/lend fees get their own rows with ``stock_id=0`` and ``market_code=ACCOUNT``
(account-only) or the matching instrument. Gaps are attributed along their chain of causes (see
the caveat ``gap_attribution=cause_chain``); a gap no record can explain gets its own row with
``part=12`` (``UNALLOCATED``, ``hikyuu.analysis.attribution.PART_UNALLOCATED`` on the Python side)
and is never folded into ``PART_INVALID`` — it means instrumentation is leaking and must stay
visible.

The gates:

=======  ==========================================================
Gate     Meaning
=======  ==========================================================
G1       Replay consistency: the fills aggregated by ``(date, stock_id, side)`` replay to the
         same result as ``trade_list`` (shadow records excluded)
G2a      Internal closure: the position path plus costs recurses to ``nav.csv`` (including
         dividends, splits, deposits and withdrawals)
G2b      Per-period identity of the factor segment, residual < 1e-9
G3       Interval closure: factor + specific + execution equals the actual excess over the
         benchmark, residual < 1e-3 pp (the field is in decimal units, i.e. 1e-5) with no true
         missing price (``price_missing``). A suspension taking the last valid close with
         ``Δp=0`` is not a missing price; an account event that cannot be valued marks
         ``account_bridge=unavailable`` and G3 is not claimed
=======  ==========================================================

G0 is an external golden regression (the canonical output matched item by item against a
baseline) and is not part of the engine's ``gates``.

``closed`` is the overall verdict of G1, G2a, G2b and G3 and is evaluated only when
``factor_input`` is given; with the execution segment alone it is always ``False``.

The factor segment needs an external ``factor_input`` (``factors.csv`` / ``exposures.bin`` /
``benchmark_weights.bin``, optionally ``market_cap.bin``; ``stock_id`` uses the run's stock
table). Given it, the engine derives weights from the target book and estimates factor returns by
cross-sectional regression (weighted by ``√free float market cap`` when ``market_cap.bin`` is
present, falling back to equal-weighted OLS with the ``factor_regression_ols`` caveat when it is
missing or incomplete; the intercept becomes its own ``MARKET`` factor, keeping the market return
and the cash drag apart). Factor contributions and the execution loss are folded to the interval
by the same multi-period linking coefficient and close at the root. ``factor_rows.csv`` carries
``static_contribution`` (the allocation) and ``timing_contribution`` (the timing) beside the total
``contribution``; their sum is the factor-timing part, and ``factor_contribution`` is already the
total — do not add them again. ``factor_rows.csv`` emits node rows by the ``node_id`` of the
records; when the account holds positions, the node rows sum per factor to the root's net
contribution, but an all-cash period or a stock held in opposite directions by two nodes breaks
that (marked ``node_rows_mismatch``, see the caveat list).

Without ``factor_input`` only the execution segment is produced: ``actual_excess`` /
``factor_contribution`` / ``specific_return`` / ``residual`` return ``None`` rather than 0, which
would read as "this segment contributed nothing".

Producing the factor input
~~~~~~~~~~~~~~~~~~~~~~~~~~

With a configured ``MultiFactor`` (factor set, attribution universe, standardization / industry /
style neutralization rules), ``build_factor_input`` exports the three required artifacts
(``factors.csv`` / ``exposures.bin`` / ``benchmark_weights.bin``) and the optional
``market_cap.bin`` directly, no hand-assembled binaries:

.. code-block:: python

    from hikyuu.analysis.attribution import build_factor_input

    result = build_factor_input(
        mf, run_dir, factor_dir,
        benchmark_weights={code: 0.2 for code in codes},  # or {date: {code: weight}}
        market_cap={code: cap for code in codes},        # optional
    )

The function checks every exposure value and reports ``non-finite exposure`` on any NaN/Inf. The
``MultiFactor`` must cover the whole cross-section of the attribution regression; do not reuse the
strategy's candidate-pool instance, otherwise the standardization and neutralization are computed
inside the candidate pool and the factor-return estimates carry a selection bias.

The command line needs one entry:

.. code-block:: bash

    hikyuu-factor-input --run-dir <dir> --out <dir> \
        --mf-factory mypkg.factories:build_attrib_mf \
        [--dates 20260101,20260102] [--factor-names F1,F2] \
        [--benchmark-block <category>:<name>] [--benchmark-weights weights.json] \
        [--market-cap cap.json] [--config hikyuu.ini]

``--mf-factory`` points at a zero-argument factory returning a fully configured ``MultiFactor``
(dates, universe and standardization rules already set). The JSON files give weights or free-float
market caps by market code. ``--benchmark-block`` takes the current constituents of
``sm.get_block(category, name)``: the constituent codes are registered into the run's stock table,
weights default to equal when not given explicitly, and the caveats
``benchmark_static_current`` / ``benchmark_lookahead`` / ``benchmark_weighting=equal`` are always
emitted; an explicit ``--benchmark-weights`` takes precedence and marks
``benchmark_weighting=provided``. This is a static-constituent benchmark, not a same-period index
excess; historical constituent weights are not used. The standalone CLI needs ``--config`` to
initialize the StockManager for block lookup; the MultiFactor universe must cover the whole stock
table after registration.

**Current boundary**: the ``stock_id`` of ``factor_input`` is a run-local ID. Without
``--benchmark-block``, benchmark weights may only cover instruments already in the run's stock
table; anything else is refused explicitly — the engine never silently produces a closure report
with a "missing benchmark".

Canonical output and result fields
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The canonical output directory holds exactly eight files: ``summary.json``, ``exec_rows.csv``,
``factor_rows.csv``, ``specific_rows.csv``, ``path_rows.csv``, ``rebalance_rows.csv``,
``gates.json``, ``caveats.json``. Rows are sorted by fixed keys and floats are kept to 12 decimal
places.

The fields of ``AttributionResult`` and of the CSVs (the reading contract):

- ``exec_rows``: ``stock_id`` / ``market_code`` / ``sys_sn`` / ``node_id`` / ``part`` /
  ``event`` / ``reason`` / ``side`` / ``loss``; ``part`` is listed under `Parts and reason
  codes`_, ``loss`` is in return units (× 100 for pp). ``reason=14`` is slippage and ``15`` is
  fees (both belong to ``SP`` and ``E_FILL``; the reason is what keeps them apart); gap rows
  carry the ``reason`` of the cause record, 0 when none was recorded.
- ``factor_rows``: ``node_id`` / ``factor_name`` / ``exposure`` / ``contribution`` /
  ``static_contribution`` / ``timing_contribution``.
- ``specific_rows``: ``node_id`` / ``contribution`` / ``q``.
- ``path_rows``: ``exit_date`` / ``exit_price`` / ``exit_qty`` / ``horizon_date`` /
  ``horizon_price`` / ``market_code`` / ``node_id`` / ``notional`` / ``opportunity`` / ``part`` /
  ``stock_id`` / ``q`` (``q`` is always ``S``, see `Shadow attribution of path-type parts`_).
- ``rebalance_rows``: ``date`` / ``node_id`` / ``trigger`` / ``source`` / ``trades`` /
  ``turnover`` / ``cost`` / ``cost_bp`` / ``target_change`` / ``gap_notional`` / ``unfinished`` /
  ``cost_pp`` / ``gap_loss`` / ``l5_effect`` / ``net_effect`` / ``q`` (see `Rebalance batches`_).
- ``q`` (measurement grade): ``M`` measured, ``A`` allocated, ``E`` estimated, ``S`` assumed;
  return fields under the ``intent`` basis are ``E``, and ``path_rows`` are ``S`` whenever path
  rows exist.
- ``summary.json`` also carries ``rebalance`` (see `Rebalance batches`_), ``part_stability``
  (see `Order stability`_), ``loss_tiers`` (see `Loss tiers`_), ``period`` (the effective window
  ``[start, end]``, right-open: the numbers cover ``(start, end]``, ``yyyymmdd`` integers),
  ``weight_basis`` (``target`` / ``intent``), ``price_gap_share`` (the gap notional that could
  not be judged for lack of a price divided by the total gap notional — it measures decidability,
  not return contribution), ``rows_consistent`` (whether the execution rows sum to
  ``execution_loss``), ``quality`` (the per-field measurement grade), ``risk_total`` and
  ``risk_rows`` (the risk contribution of the active exposure; ``risk_total`` is the sample-period
  active volatility, not annualized), ``headline`` (an object only when ``closed=true``, otherwise
  ``null``) and ``anomalies`` (``null`` together with ``headline`` when the report is refused). A
  nested run additionally emits ``node_parts`` (the execution loss matrix folded by
  ``node × part``); a standalone run emits no such field.
- ``factor_diagnostics``: ``factor_names`` / ``correlation`` (the correlation matrix under the
  weights the regression actually applied) / ``correlation_raw`` (the raw exposure correlations,
  descriptive only, not part of any verdict) / ``vif_max`` (``> 5`` marks ``factor_collinear``;
  ``-1`` when not computable) / ``collinear`` / ``weighting`` (``wls`` / ``ols`` / ``mixed``).

Parts and reason codes
~~~~~~~~~~~~~~~~~~~~~~

``part`` is the system part number (matching ``SystemPart``): ``0=EV``, ``1=CN``, ``2=SG``,
``3=ST``, ``4=TP``, ``5=MM``, ``6=PG``, ``7=SP``, ``10=SYS``, ``11=INVALID`` (e.g. fee rows),
``12=UNALLOCATED`` (a gap no record explains). ``8`` / ``9`` are retired values. The evidence pack
and the narratives use the same abbreviations for part names.

The values of ``caveats`` (fixed order):

- ``price_missing``: no valid positive price exists on or before the requested date, so a gap loss
  or fill-date slippage cannot be measured reliably;
- ``ledger_incomplete``: the chunk count or the record count differs from the header, or the
  number of writers exceeds the header (usually an interrupted run); readable records still take
  part in the computation;
- ``unallocated_gap``: rows with ``part=12`` exist, i.e. a gap no cause record explains;
- ``unallocated_before_window``: the unallocated gap formed before the first day of the window —
  a window-truncation effect rather than missing instrumentation; a wider window removes it;
- ``params_missing`` / ``params_hash_mismatch``: the parameter snapshot is missing or differs from
  the header, so reproducibility cannot be claimed;
- ``rows_mismatch``: the fee/slippage rows of ``exec_rows`` do not sum to ``execution_loss``, and
  ``closed`` becomes ``false``;
- ``node_rows_mismatch``: the node rows do not sum to the root per factor or for the specific
  return; the root numbers still stand and ``closed`` is unaffected, but the node column must not
  be summed as a total;
- ``positive_exec_contribution``: at least one execution row contributes a gain (a smaller loss).
  The sign is never preset, but every positive row must trace back to a fill; it is not an error;
- ``target_over_leverage``: the target book's gross notional exceeds ``Vpre``, usually a
  leverage or unit error on the target-generation side; the execution loss is still reported, but
  the target path cannot be called executable;
- ``multi_sys_unaggregated``: the run holds several systems without a usable node table, so the
  losses can only be added side by side;
- ``multi_sys_events_unscaled``: a multi-system run has quantity-changing account events without
  a ``sys_sn`` owner, so targets and replayed holdings cannot be rescaled per system;
- ``mode_a_sub_clip_absorbed``: in mode A the parent target is synthesized from the leaf signals,
  so the leaf cuts are already absorbed into the parent target and the parent loss reflects only
  the second-order ordering friction;
- ``mode_a_netting``: the leaves of mode A hold long and short signals on the same instrument on
  the same day; the parent synthesizes the net exposure and the two legs cancel;
- ``cross_node_competition``: in mode C several leaves were cut on the same instrument and side
  on the same day and the account refused a request for cash that day — a single-node attribution
  charges the root cause to the parameters of the leaf that was refused;
- ``gap_attribution=cause_chain``: a gap follows its chain of causes (a grown part is charged to
  the cuts and delays of the day, the rest keeps the attribution of the day before);
- ``fx_live_rate_unattributed`` / ``fx_static_rate_folded``: the fx treatment;
- ``factor_regression_ols``: ``market_cap.bin`` is missing or the period sample is incomplete, so
  factor returns are estimated by equal-weighted least squares;
- ``factor_collinear``: ``vif_max > 5`` or the VIF is not computable, so the per-factor split is
  not reliable (the total stays additive);
- ``factor_rank_deficient``: the exposure matrix is rank deficient, so the coefficients are not
  unique;
- ``risk_unavailable``: too few factor-return periods or a zero/singular covariance leaves the
  Euler risk split undefined; ``risk_total`` / ``risk_rows`` are omitted rather than shown as 0;
- ``factor_segment=unavailable``: no ``factor_input`` was given, or the segment was refused (a
  multi-system run without ``allow_intent_weight``, too small a sample, ...); the matching gate
  reason says which;
- ``account_bridge=unavailable``: an account event cannot be valued in the current period, so the
  external flow cannot be removed from the actual return; G2b may still be reported, but G3 and
  ``closed`` fail;
- ``account_bridge=legacy_assumed_external``: a historical five-column event has no ``kind`` and
  is removed as an external flow; an informational caveat that does not block G3, but the
  assumption stays visible;
- ``path_fill_unavailable=N``: N path-type exits have no decrease fill in ``trade_list`` that
  leaves holdings matching the record, so they emit no row;
- ``path_horizon_unavailable=N``: N path-type exits have no usable T+n price, so they emit no row;
- ``path_segment_shadow_excluded``: in an A/B nested run the leaf fills are shadow fills kept out
  of ``trade_list``, so path rows only cover standalone systems and mode C leaves;
- ``path_hold_days=N``: the shadow holding period in trading days (the effective value, clamped
  to at least 1).

Shadow attribution of path-type parts
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

An exit by a path-type part (ST/TP/PG) is not an execution loss: the part exited by strategy
intent, and the price path afterwards is not execution friction. The attribution reports these
exits separately as **counterfactual evidence**; they never enter the execution segment or the
closure equation.

The engine pairs each path-type exit with a decrease fill in ``trade_list`` that leaves holdings
matching the record, then holds the position in a shadow book for ``path_hold_days`` (default
``10``) trading days and computes ``opportunity = |exit_qty| × (exit_price − horizon_price)``
(long side; inverted for shorts), positive meaning "exiting was the better decision".
``notional = |exit_qty| × exit_price``; only the top ``path_top_n`` exits by notional are kept
(default ``50``, ``0`` = all, the ordering is reproducible). When path-type exits exist,
``summary.json`` carries ``path_exit_total`` / ``path_fill_unavailable`` /
``path_horizon_unavailable`` and the ``path_rows`` array (fields as in the CSV). The
``start_date`` / ``end_date`` window bounds path-type exits the same way it bounds the execution
segment.

Rebalance batches
~~~~~~~~~~~~~~~~~

A rebalance is not a fourth segment: it is the same execution loss cut by "which trade". The
engine groups the same-day orders of one node together with that day's target changes into one
batch keyed by ``(date, node, trigger)``; ``trigger`` is ``periodic`` / ``threshold`` /
``cash_flow`` / ``signal`` / ``stoploss`` / ``gate``; same-day fills without an intent are marked
``within_band`` (passive fills, not an active rebalance).

Each batch is reported in ``AttributionResult.rebalance_rows`` (mirrored by
``rebalance_rows.csv`` and the ``rebalance`` block of ``summary.json``): ``trades`` / ``turnover``
(the turnover amount) / ``cost`` (slippage plus fees) / ``cost_bp`` (the cost normalized by the
turnover, so batches stay comparable) / ``target_change`` (the notional of the target change) /
``gap_notional`` and ``unfinished`` (``|gap| / |target change|``) / ``cost_pp`` (in the return
units of the execution rows charged to it). When the factor segment ran, the row also carries
``l5_effect`` (the node timing of the period the batch opens, q=E) and
``net_effect = l5 − cost_pp − gap_loss`` (signed, may be positive); otherwise both stay ``null``
and the report claims only the cost. The report's rebalance block and the evidence pack's
``rebalance`` block share the same basis; when the gates fail the ``rebalance`` block is ``null``.

drill query
~~~~~~~~~~~

``attribDrill`` / ``hikyuu.analysis.attribution.drill`` filters and aggregates an already computed
result without recomputing it: ``segment`` is ``exec`` / ``factor`` / ``specific`` / ``path`` (an
empty string returns the execution segment only); ``node_id`` / ``stock_id`` of ``0`` and
``part`` / ``reason`` of ``0xFFFF`` mean unfiltered; ``factor_name`` is matched exactly;
``date_start`` / ``date_end`` filter path rows by ``exit_date``; ``max_rows`` caps the detail
lines (default ``100``). The result carries ``rows`` (matched count), ``sum_pp`` (the summed
contribution in return units; for the path segment the opportunity amount), ``share_of_item``
(the segment denominator: ``execution_loss`` for exec, the matching total for factor/specific,
all path rows for the path segment) and ``q`` (``M`` or ``S``).

The filter dimensions depend on the segment: exec takes ``node_id`` / ``part`` / ``reason`` /
``stock_id``; factor takes ``node_id`` / ``factor_name``; specific takes ``node_id`` only; path
takes ``node_id`` / ``part`` / ``stock_id`` / a date window. ``rows`` is the full matched count
while ``detail`` keeps the first ``max_rows`` samples, so the two differ.

The evidence pack
~~~~~~~~~~~~~~~~~

An AI consumer gets an **index**, not a report: ``basis`` → ``gates`` → the numbers, in that
fixed order. The numbers (``h1`` total excess, ``h2`` factor, ``h3`` specific, ``h4`` execution,
``eN`` execution items, ``fN`` factor items) carry a pack-unique ``ref``; ``caveats`` and
``drill`` use an ``id`` (``cN`` / ``dN``) instead. Every gate is a uniform ``{passed, reason}``
object, with ``verdict`` (``PASS`` / ``UNUSABLE``) and an aggregated ``reason`` beside it.
``basis`` exposes the basis itself: ``period`` (the effective window, ISO dates or ``null``;
right-open, the numbers cover ``(start, end]``), ``right_open=true``, ``run_id``,
``writer_count``, ``nest_mode``, ``weight_basis`` (``target`` / ``intent``, ``null`` when the
factor segment did not run), ``decision_ledger_available``, and ``exec_basis`` with ``method`` /
``gap_alloc`` / ``price_gap_share`` — the last three do not change the size of a number, only its
meaning, and without them two different bases get compared side by side.

When the gates fail, ``headline`` / ``breakdown`` / ``anomalies`` are all ``null`` and only
``basis`` / ``gates`` / ``caveats`` / ``drill`` remain: a failed pack points at what can still be
looked at (row counts, no P&L) instead of handing over something that reads like a conclusion.
When the gates pass, ``breakdown`` aggregates items by ``part × reason`` (execution) and factor
name, taking the canonical values (when a row sum disagrees with the total, the total is kept and
``rows_consistent`` says so); ``anomalies`` can only carry ``unallocated_gap``. Items are sorted
by ``|pp|`` descending, capped at 20 items and 8000 characters; over budget the pack says so via
``truncated: {shown, total, caveats_shown?, by}`` — otherwise the reader takes "these" for "all".
Unknown reason codes come out as ``UNKNOWN_<n>`` and unknown parts as ``INVALID``, never folded
into a legal enum. A passed pack also carries ``part_stability`` (``leader`` / ``gap_pp`` /
``sortable`` / ``shapley_available`` / ``covered_days`` / ``excluded_chains`` /
``untried_chains`` / ``leader_covered`` / ``flipped``; ``null`` in a failed pack) and
``loss_tiers`` (the six bucket amounts with ``rule_given_share``, refs ``t1``..``t7``, ``t1``
being the irreducible bound; ``null`` in a failed pack). One ref names one figure, so a narrative
quoting an amount or a share is never ambiguous.

Entries: ``build_evidence_pack(source)`` assembles from a computed result (options are accepted
too and computed once); ``write_evidence_pack(source, out_dir)`` writes ``evidence_pack.json``.
Replaying an archive uses ``build_evidence_pack_from_canonical(run_dir, canonical_dir)``,
byte-identical to the direct assembly.

Narrative validation (``validate_narrative``)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``validate_narrative(text, pack, lang="auto")`` is the machine gate for AI narratives: the
verdict is only ``PASS`` or ``REJECT``, never "fix and resend"; it returns
``{"verdict", "lang", "reasons": [{check, detail}]}`` (each ``detail`` names the violated
check). The language is detected by the CJK ratio and can be forced with ``lang="zh"`` /
``lang="en"``; any other value raises instead of silently falling back to auto-detection. The
check categories (the details are implementation-defined):

- **Traceable numbers**: every number in the body must be found in the pack at the same value
  (a percentage rewrite, or a number the pack does not carry, is rejected); the first sentence
  quoting a number must carry a ``[ref]``;
- **Graded wording**: numbers with ``q=E/A/S`` must say estimated / allocated / assumed
  (``estimat`` / ``allocat`` / ``assum`` in English), and a causal claim must also say
  "allocated";
- **Failed-pack discipline**: a narrative over a failed run quotes no number and carries no
  conclusion / recommendation section;
- **Caveat transcription**: at least one caveat (``[cN]``) must be transcribed;
- **Advice binding**: every suggestion must lean on a drill batch (``[dN]``; only the "no advice
  possible" heading line is exempt);
- **Vocabulary bounds**: the body must not carry field names or enums outside the pack
  (snake_case / UPPER_SNAKE identifiers must appear in the pack), and jargon (``pp`` / ``MM`` /
  ``AF`` / factor / specific / exposure / gap / closure / gate and their Chinese equivalents) is
  rejected unless the sentence carries a bracketed aside;
- **Length and address**: the body stays within 350 (hanzi for Chinese, words for English), at
  most 8 distinct numbers, a passing narrative addresses the reader (``you`` or a Chinese second-person pronoun) and
  must not open with "this report" or close with "in summary";
- **Appendix exemption**: everything after an evidence-appendix / ``appendix`` heading line is
  the appendix and is exempt from the body checks.

The standalone C++ engine (in the plugin repo ``hku_plugin``; no Python dependency):

.. code-block:: bash

    hikyuu-attribution --run-dir <dir> [--market-data-dir <dir>] \
        [--price-source auto|csv|kdata] [--config <hikyuu.ini>] \
        [--factor-input <dir>] [--start-date <yyyymmdd>] [--end-date <yyyymmdd>] --out <dir>

Without an explicit ``--market-data-dir``, the CLI uses ``run_dir/market`` for NAV and account
events. Prices follow ``--price-source auto``: use a ``prices.csv`` snapshot when present,
otherwise read hikyuu KData (an initialized StockManager is required; the standalone CLI can take
``--config``). If neither location has ``nav.csv``, the engine reports ``nav_unavailable``. The
``start_date`` / ``end_date`` window applies per side independently (``0`` leaves that side
unbounded).

Degenerate products: a missing or truncated ``target_position`` makes the execution segment
refuse to compute (``target_unavailable``); a ledger with no record at all also refuses
(``ledger_unavailable``) instead of treating "not collected" as zero; a ``params.json`` that is
missing or differs from the header's ``params_hash`` only marks a caveat and does not block the
numbers; a trade date without a ``nav.csv`` entry, or a malformed CSV row, fails loudly with the
date or the raw line instead of being skipped silently.

Narrative publishing and prompt assembly (``publish_narrative``)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The AI layer is an **optional enhancement and stays off by default**: nothing in this repo calls
it automatically, and no LLM client ships here. Two entry points:

- ``compose_narrative_prompt(pack, lang="zh")`` assembles the prompt template (rules first,
  gates and numbers last) with the serialized pack filled into ``{{PACK_JSON}}``;
- ``publish_narrative(pack, narrative=None, narrator=None, lang="auto")`` is the publish gate.
  When ``narrative`` is omitted, a ``narrator`` callable (pack → text, with the caller's own LLM
  client) may be injected; a raised exception or a non-string return is recorded as ``ERROR``.
  The result is ``{published, verdict, lang, reasons, narrative, prompt, fallback}``:

  - ``verdict`` is ``PASS`` / ``REJECT`` / ``ERROR`` / ``NO_NARRATIVE``; only on ``PASS`` is
    ``published`` true and ``narrative`` the text to send;
  - otherwise ``published`` is false and ``fallback`` is ``"human_report"`` — the caller must
    send the human report (``write_report``) instead of the AI narrative.

  When both ``narrative`` and ``narrator`` are given, ``narrative`` wins; a non-string
  ``narrative`` is recorded as ``ERROR`` instead of raising; a pack without ``gates.verdict``
  raises ``RuntimeError`` and an invalid ``lang`` raises ``ValueError``.

.. _Loss tiers:

Loss tiers and the irreducible bound
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

The ``loss_tiers`` block of ``summary.json`` splits the execution loss by which knob could have
avoided it, not by the part value:

- ``rule_given``: the rule/market tier. **Only this tier is the irreducible bound.**
- ``node_adjustable``: the node-level tier; the knobs are the quota and the node weights.
- ``part_adjustable``: the part-level tier (the MM / SP / ST / TP / PG parameters).
- ``gate_reject``: the gate refusals. A parameter or configuration could avoid them, so they
  **must not inflate the bound**.
- ``unallocated`` / ``account_cost``: the gap no record explains and the account financing cost,
  kept apart.
- Each tier carries a matching ``*_share`` (its ``|loss|`` over the summed ``|loss|`` of the six
  buckets); the report's loss-tier block prints the same split with the irreducible bound. **Do
  not read the ``PART_INVALID`` or non-part share as the bound**: only the rule/market tier
  counts. The block is absent without execution rows but is kept when the six buckets cancel out
  to zero (every share is 0, which says "measured and cancelled", not "no row").
- The denominators differ from `Order stability`_: the ranking uses the part net amount, this
  table the bucket net amount, and the two must not be added up or used to check one another.

Order stability
^^^^^^^^^^^^^^^

The ``part_stability`` block of ``summary.json`` answers whether "which part lost the most" still
holds when the trim chain is re-ordered:

- ``rows`` are sorted by absolute execution loss; ``gap`` is the difference between the first and
  the second part (ratio units, ``0.005`` is 0.5pp); ``sortable=false`` means the gap sits inside
  the error band and no ranking may be claimed.
- ``shapley_share`` is the re-order averaged loss share per part (the replay needs
  ``trade_context.w<n>.bin`` to reproduce the fee, lot-alignment and quota decisions exactly; a chain
  that cannot be reproduced counts into ``excluded_chains``, and a run without the file has
  ``shapley_available=false``). A part no chain covered is ``null`` (not measured, not zero).
- ``leader_covered=false`` means the sequential leader took part in no measured day: ``flipped``
  is then not judged and must not be read as "not flipped"; ``flipped=true`` means the
  re-order-averaged leader differs from the sequential one.

.. _Object-graph diff:

Object-graph diff (which trades changed after a parameter edit)
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Besides the ``hash`` and the ``params`` text, ``params.json`` keeps a structured ``graph``: a
node list and, per node, the ``sys`` plus the class name and parameters of each part (``tm``
(with ``margin``) / ``mm`` / ``sg`` / ``st`` / ``tp`` / ``pg`` / ``cn`` / ``ev`` / ``sp``). The
hash only tells two runs apart; the graph tells what differs.

``diff_runs(run_a, run_b)`` reads the ``params.json`` and ``trade_list.csv`` of both runs and
returns a ``RunDiff``:

- ``param_changes``: located by ``node_id`` / part / parameter name with the old and the new
  value; a value only one side carries is ``<absent>``. An older run without ``graph`` falls back
  to comparing the snapshot text per item, reported as ``graph_available=false``, where no node
  identity exists.
- ``trade_changes``: keyed by ``(date, sys_sn, market_code, side)``, classified as ``added`` /
  ``removed`` / ``changed``; a stock is identified by its market code (printed as ``#<id>``
  without a header). A damaged row is skipped per row and counted in ``trade_list_skipped``,
  never silently dropped.
- ``pointer_available``: true only when every parameter difference belongs to the same node and
  the same part; ``pointer_trades`` then carries the changed trades of that ``sys_sn``. Several
  differing nodes or parts set ``pointer_ambiguous=true`` and give no pointer: the difference
  cannot be pinned on one set of parameters and is no causal claim. A run-level field alone
  (``nest_mode``) also gives no pointer. Without ``trade_list.csv``, ``trades`` is ``null``
  instead of an empty list that would read as "no trade moved".

Read ``params_hash_equal`` together with ``params_available``: when either side has no readable
``params.json``, ``params_available=false`` and the meaning is "nothing to compare", not
"different". ``node_id`` / ``sys_sn`` are positional identities assigned in tree order: adding or
removing a sub-system renumbers the later nodes, so confirm the tree is unchanged before reading
those as strategy changes.

``diff_runs(run_a, run_b, out_dir=None)`` with an ``out_dir`` also writes ``run_diff.json``
(``schema`` is ``attribution.run_diff/v1``); ``diff.text`` is the human-readable rendering.

Personal one-page report
^^^^^^^^^^^^^^^^^^^^^^^^

``render_personal_report(source)`` / ``write_personal_report(source, path)`` render the personal
report from the same canonical ``summary.json`` (a path, the output directory or the mapping, as
``render_report``). Only the layout changes: the node tree, the risk block and the per-row ``q``
expansion are dropped and no number is recomputed. A failed gate still prints the failure without
any P&L.

Eight blocks:

- **One sentence** (q from ``actual_excess``): the excess split into factor / selection /
  execution; only components with ``q=M/A`` enter the sentence, while ``E/S`` is rewritten as
  "the split contains estimates".
- **Where the money came from**: factors aggregated by name (top 6, the rest points to the full
  report), ending with the total excluding trading.
- **What trading cost**: the six ``loss_tiers`` buckets restated as "which knob could avoid it"
  (cash, lot, part parameters, gate, unallocated, account cost); the total equals
  ``execution_loss``.
- **Was rebalancing worth it**: trigger counts per trigger, untraded days, consumption = gap +
  slippage and fees; the net effect is given only when every batch carries ``l5_effect``,
  otherwise not claimed with the number of excluded batches. It re-cuts the same loss as the
  execution block, so the two must not be added.
- **One concrete example**: the ``exec_rows`` row with the largest ``|loss|``, naming the
  instrument, the holding side, the part, the event and the reason.
- **The one thing to look at first**: guidance from the largest ``loss_tiers`` bucket — market
  constraints cannot be tuned, the node layer points at cash / quota, the part layer at its
  parameters, the gate at its switches, the unallocated bucket at data first, and the account
  cost is unrelated to strategy parameters.
- **Three things to know**: selection is not execution attribution, factor contribution is the
  return of common characteristics, and the report only covers "target → fill".
- **Verify it yourself**: open the run's ``params.json`` and check ``params_hash`` / the hikyuu
  version; drill down by date and instrument with drill; numbers with ``E/S`` are estimates or
  assumptions and stay out of the one-sentence block by default.

A block whose data is missing keeps its title and says "not collected" instead of printing 0;
``caveats`` stay under "notes". The personal page does not replace the full report:
cross-strategy comparison, sub-system / factor decomposition and the per-row ``q`` need the full
version.
