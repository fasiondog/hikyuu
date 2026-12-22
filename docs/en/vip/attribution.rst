Attribution (Decision Ledger and Execution Attribution)
========================================================

hikyuu ships an event-driven attribution system: while a backtest runs, the decision points are
recorded into a **decision ledger** (DecisionLedger); after the run finishes, the **C++ engine**
reads the ``run_dir`` and computes the execution segment. The python layer is a thin binding
(option assembly and result mapping); calculation and the canonical output have a single
implementation.

.. note::

   Both the recording side (decision ledger) and the offline engine ship as a donor plugin (the
   ``attribution`` plugin of the ``hikyuu-plugin`` package, ``libattribution``) and require a
   valid plugin license. The core library keeps only the minimal event-hook interface and a
   forwarding facade, without the ledger format, writer or parameter snapshot implementation.
   Without the plugin or with a mismatched interface version the attribution APIs are unavailable
   (a missing plugin raises ``Can not find plugin attribution``); with an invalid license the
   licensed recorder creation, attribution computation and analysis-product APIs return an empty
   result or null pointer and log a warning, and recording requested during a backtest is
   disabled while the backtest continues unaffected. The attribution python layer ships with the core
   library as ``hikyuu.analysis.attribution``; its computation is resolved by ``hikyuu.core``
   from the ``attribution`` plugin through ``StockManager`` at call time.

Recording side: the decision ledger
-----------------------------------

One top-level SYS backtest is one run, corresponding to one ``run_dir``. Enable it by setting the
``decision_ledger_dir`` parameter on the System:

.. code-block:: python

    my_sys.set_param("decision_ledger_dir", "/path/to/run_dir")

A non-empty ``decision_ledger_dir`` is the only switch (a recorder attached from outside through
``setAttributionRecorder`` also opens the ledger); there is no separate enable parameter and no
global environment override.

The raw fact products inside ``run_dir``:

``decision_ledger.header``
    256B header: version, run_id, params_hash, base currency and fx mode
    (``base_currency`` / ``fx_mode``, the former currently fixed at ``CNY``), the writer count,
    the node table and the shared stock table. Every writer of one run feeds the same tables, so
    a ``stock_id`` is unique run-wide.
``decision_ledger.w<n>.<seq>.chunk``
    Fixed 56B decision records (sharded per writer, CRC32); one writer per SYS
``target_position.w<n>.bin``
    Target position ``q_target`` change log (long and short legs, CRC32); one per writer. Each leg
    is an absolute quantity and must be non-negative — never a net figure. Every record carries a
    trigger (``0`` periodic / ``1`` threshold / ``2`` cash flow / ``3`` within band / ``4`` signal /
    ``5`` MM stop-loss liquidation / ``6`` gate / ``7`` path-type exit) and flags. ``trigger=7`` is
    written by ST/TP/PG after a fill actually reduced or closed the position; the flags upper nibble
    encodes the part (``1`` stop-loss / ``2`` take-profit / ``3`` profit goal) while the lower nibble
    stays reserved for shadow-fill markers. Path-type records are evidence for the shadow
    attribution only and never enter the target state or the gap chain (see "Path-type exit shadow
    attribution" below).
``trade_context.w<n>.bin``
    Trim re-run context (CRC32): the cost-model snapshot (account precision and the built-in rate
    params), per-stock ``{lot, unit, precision, type}`` rules, and per-trading-day
    ``(date, node_id, sys_sn)`` ``quota`` / weight / score / cumulative return / sub-account funds.
    A mode B rebalancing day lands the quota-calibration row and a mode A rebalancing day a
    zero-quota mirror row; every other day lands the mirror row. The file only serves the offline
    trim re-run and never enters the attribution closure.
``trade_list.csv``
    Every real account trade (with ``sys_sn`` / ``node_id``), merged and written by the run
``params.json``
    Parameter snapshot, hash and the structured parameter graph ``graph`` used by the run diff
    (including ``nest_mode``: the same parameters in A/B/C are different runs; the hash can only
    tell two runs apart, the graph can tell what differs, see "Object-graph diff")
``market/``
    Account facts written by the backtest: NAV ``nav.csv``, account events ``account_events.csv``,
    and an optional close-price snapshot ``prices.csv``. Production marking prices are read from
    hikyuu KData by ``market_code``; ``prices.csv`` only serves fixtures and historical runs, and
    ``price_source="csv"`` forces the snapshot. An explicit external ``market_data_dir`` takes
    precedence and the two must agree; the directory only carries the account owner's curve, never
    a shadow book's NAV of modes A/B

New ``account_events.csv`` files use six columns: ``date,stock_id,side,qty_change,cash,kind``.
The ``kind`` distinguishes dividends, dividend compensation, gifts/consolidations, short holding
adjustments, cash/stock deposits and withdrawals, financing interest, and borrowing/return fees.
``cash`` is a **net-asset bridge**, not necessarily a change in the cash balance: accrued interest
adds to the cash liability, while borrowing or returning principal offsets the cash movement and
only its fee reduces NAV. An adjustment to borrowed shares is not an open short holding; a margin
settlement record carries snapshots, not incremental cash or quantity. Historical five-column
files can still be read; untyped events are removed as external flows and marked
``account_bridge=legacy_assumed_external`` (see G3). Stock deposits/withdrawals are removed from
the interval return at the same valuation G2a uses, changing the actual holding without rescaling
the strategy target as a share gift would; a short-holding adjustment is the ex-rights change of
the shares a short holder owes and enters ``r_p`` as corporate-action income.

The recorded chain: ``E_INTENT`` (the raw money-manager intent) → ``E_CUT`` / ``E_LOT_ROUND``
(the MM clipping and the lot alignment) → ``E_DELAY`` (carrying in ``part`` the decision which
asked for the trade) → ``E_FILL`` / ``E_REJECT``, plus ``E_GATE_EXIT`` (the EV/CN gate exit, which
only rewrites ``q_target`` and never produces a loss term). An aggregate parent also records the
final rewrite the AF synthesis (L1 weighting, then the L2 conversion) applied to the parent
suggestions as an ``E_CUT``: ``part=PART_SYSTEM`` is only a provenance label and ``layer=2`` marks
it as belonging to the node axis. The attribution never charges it to a part or to the gap cause
chain — it answers "how the parent target was built", not "how much the execution lost". The L1
quota only funds the sub-system books, so its effect already shows in the leaf fills. ``layer=3``
(the parent L3 second-ordering size constraints) is different: it is real execution friction, so
it enters the gap cause chain (a ``PART_SYSTEM`` row on the node axis) while staying out of the
part ranking.

Record semantics:

- Quantities are encoded as a **position change**: in ``(side, qty)`` the ``side=0`` leg is long
  and ``side=1`` is short, and closing is negative. A sell intent is therefore ``(0, -qty)`` and
  a short cover is ``(1, -qty)``.
- ``intent_id`` is a ring over ``1~65535`` and **``0`` always means "no intent"**. Every money
  manager entry starts a new intent; a request dropped by an outer layer (delay budget spent,
  EV/CN forced clean, gate) closes that intent with an ``E_REJECT`` / ``E_DELAY`` on the terminal
  point, so no intent is left dangling.
- When the whole position is sold (the MM returns ``MAX_DOUBLE``), ``qty`` records the position
  that was actually liquidated instead of a clamped sentinel.
- ``reason`` only carries a code which has a producer: ``CASH_INSUFFICIENT`` / ``MAX_POSITION`` /
  ``LOT_SIZE`` / ``T_PLUS_1`` / ``MIN_TRADE`` / ``EV_INVALID`` / ``CN_INVALID``, plus ``DELAY`` /
  ``DELAY_EXCEEDED`` on the deferral records; when the parent order path cannot fill a leg it
  writes ``SUSPENDED`` / ``LIMIT_UP`` / ``LIMIT_DOWN`` (part ``PART_INVALID``). ``AF_REJECT`` has
  no producer yet and only reserves its code.
- ``params_hash`` is the XXH64 (16 hex digits) of the parameter snapshot: stable across platforms
  and usable for cross-version reconciliation. The snapshot covers the TM scalar parameters
  (``margin_accounting`` / ``currency_rates`` / ``precision`` ...) plus the margin model ``MG``
  name and parameters (``|mg:name(params)`` — MG hangs off the TM as an object, not a scalar);
  market registry attributes (``dataLag`` etc.) are dataset state and stay out of the snapshot.

Notes:

- When several top-level SYS run concurrently, every SYS must use its own ``run_dir`` /
  ``run_id``; ``analysisSystemList`` assigns a ``run-<i>`` subdirectory and a run-scoped
  ``sys_sn`` per system automatically, restores the ``decision_ledger_*`` parameters of those
  systems when it returns, and can be called again.
- A ``run_dir`` holds **several writers, one per SYS**: each writer owns only its
  ``decision_ledger.w<n>.<seq>.chunk``, ``target_position.w<n>.bin`` and
  ``trade_context.w<n>.bin``, while the ``stock_id``
  comes from the run-level allocator. ``decision_ledger.header``, ``params.json``,
  ``trade_list.csv`` and ``market/`` are run-level singletons written when the last writer ends;
  a single-writer run keeps its existing artifacts byte-for-byte identical to the
  earlier version.
- One ``run_dir`` belongs to one top-level system: opening a directory a live run is still writing
  is refused outright, never silently joined (several writers exist only for the parent and the
  children of one tree).
- Systems sharing one money manager (``shared_mm``) must not run concurrently: the writer hangs
  on a runtime slot of the MM, so concurrent runs would send records into another run. Sub-systems
  sharing an MM inside one aggregate cannot be recorded separately either; the occupied slot is
  reported and the writer attached first keeps it.
- A ``max_delay_count`` above 3 refuses to start the ledger (the intent ids could alias inside
  the ring).
- ``decision_ledger_nest_mode`` and ``decision_ledger_sys_sn`` / ``decision_ledger_node_id`` /
  ``decision_ledger_writer_id`` are framework-managed parameters the user must not set directly:
  the aggregate session overwrites nest_mode with the aggregate mode while it runs and restores
  it afterwards, and the run-level allocator assigns the three identity coordinates; they only
  need aligning by hand when a sub-system reruns alone into a shared ``run_dir`` to its identity
  inside the aggregate.
- A recorder attached from outside through ``setAttributionRecorder`` is not dropped when the
  backtest ends; its owner calls ``finish``.
- ``decision_ledger_run_id`` should normally stay unset: the run id is then derived from the clock
  and the directory belongs to that run alone, so the next run overwrites it. Pinning an explicit
  id is advanced usage — the same id rewrites that directory in place while a directory held by
  another run refuses to open. An explicit ``run_id`` which differs from the one the directory
  already holds, or which is longer than 15 bytes, leaves the ledger disabled with a warning
  logged while the backtest completes; an unwritable directory is handled the same way.
- The ledger is an append-only event stream; it must never interrupt or change the backtest
  results: a ledger which fails to start only leaves an error or warning log; a missing plugin or
  an invalid license disables recording with a warning and the backtest completes as usual.

Multi-system and nested modes
-----------------------------

An aggregate (``MultiSystem``) runs in one of three modes, and the account form of the sub-systems
differs between them, which changes what a record means:

- **Mode A**: the sub-systems trade on a shadow account with fixed funds while the parent
  aggregates the signals, so their fills are not account fills and must carry the shadow flag;
- **Mode B**: the sub-systems trade on a quota account filled at each rebalance, starting from
  zero; their fills are not account fills either and need the same flag;
- **Mode C**: the sub-systems share the parent's real account (the legacy Portfolio behaviour),
  so their fills are account fills directly.

The recorded mode marker normally needs no manual setup: a standalone SYS always records as mode A,
``MultiSystem::run`` lets the aggregate session overwrite ``decision_ledger_nest_mode`` with the
aggregate's own mode and restore it when the run finishes, and a sub-system's mode is stamped from
the parent tree. Only re-running a sub-system alone into a shared ``run_dir`` requires setting the
parameter to the aggregate's actual mode, otherwise the records would be read under the wrong mode.

Attribution holds at every node, but not every pair of nodes can be added, so the reader takes one
layer:

- **Modes A and B read the parent**: the parent is the only layer holding the real account. The
  shadow fills of the leaves carry ``SHADOW``, take no part in the replay or the account closure,
  and never enter ``trade_list.csv``. In mode A the parent builds its net target from the sub-system
  signals, so the leaf cuts are already absorbed and the parent loss is only the friction of the
  second ordering (flagged ``mode_a_sub_clip_absorbed``); in mode B the parent mirrors the children
  one to one, so adding the two layers double counts.
- **Mode C reads the leaves**: the sub-systems share the parent account and record the fills
  themselves, so the parent records nothing of its own. C is the only mode where the parent equals
  the sum of the leaves, so the leaf numbers add up and ``multi_sys_unaggregated`` is **not**
  flagged; when two leaves want the same instrument on the same day and the shared cash cuts one of
  them, the report flags ``cross_node_competition`` instead, because the per-node view charges the
  cut to the wrong leaf's parameters.

On the record side, ``MultiSystem::run`` creates one writer per SYS of the parent and the whole
sub-tree (a ``sys_sn`` never spans writers), writes the node table of the entire tree as fixed 64B
entries (``node_id`` / ``parent_id`` / ``kind`` / ``mode`` / ``sub_init_cash`` / ``name`` /
``sys_sn``) with ``writer_count`` and ``node_count`` matching reality. ``sys_sn`` is the only key
which maps a record back to a node; ``mode`` is the mode of the aggregate owning the node (an inner
layer may differ from the top one); ``sub_init_cash`` is non-zero only for a node with a book of its
own — a leaf sharing the parent account carries 0. ``kind`` is ``SYS=1`` for a subsystem and
``PF=2`` for an inner aggregate of a nested tree; ``mode`` is encoded ``A=0 / B=1 / C=2``, the same
encoding as the header's ``nest_mode``. Header flags bit0 (``parent_mm_overridden``) states that the
caller gave the parent a real money manager (a preset aggregate keeps ``MM_Nothing`` and leaves the
bit clear). The flag is informational only: the parent never decides through a money manager in any
mode (L2 synthesis in A, quota in B, the leaves' own MM in C), so an empty parent MM row is expected
and never reported as a caveat; a standalone system keeps the bit clear. The parent target is
recorded from the netted suggestions and the current books before any leg is placed; the parent
fills are replayed from the account delta when the run ends, so the parent G1 matches
``trade_list``. The parent's second ordering is an execution stage too: an untradable leg or a trade
manager refusal is booked as ``E_REJECT``, and a size clipped by cash, margin buying power or the
board lot as ``E_CUT``, all with ``part=PART_SYSTEM`` and ``layer=3`` (an L3 synthesis constraint:
it belongs to the node axis and never enters the part ranking, while its loss still counts in the
execution total). An inner aggregate of a
nested tree only enters the node table: it is a shadow signal source for the outer layer and its
parent-level decisions are not booked, so the intermediate layer carries no fills or targets.

Only the real account owner writes account events. In a standalone system, quantity events replay
the holdings and corporate actions rescale the targets; shadow leaves of modes A/B write none.
A multi-system run flags ``multi_sys_events_unscaled`` only for quantity-changing events. Interest
or financing fees are recorded once at account level and do not trigger that flag. The factor
segment uses the single system's target book by default. A multi-system run (Mode C) switches to
the sum of the leaf intent weights (``weight_basis="intent"`` in ``summary.json``, ``q=E`` on every
factor row) and still emits the factor detail, but G2b/G3/``closed`` stay false and ``headline``
stays ``null``: the intent book is not the account book, so it cannot support a closure verdict
until the caller passes ``allow_intent_weight=true``. The parent's second-order friction stays in
the execution segment only, and a reader must look at both ``weight_basis`` and ``closed``.

Attribution side: the engine
----------------------------

.. code-block:: python

    from hikyuu.analysis.attribution import run_attribution

    result = run_attribution(run_dir, market_data_dir,
                             out_dir="/path/to/out_dir")  # compute + the eight canonical files + report.txt

    # Factor segment: pass a factor_input directory to compute it as well
    result = run_attribution(run_dir, market_data_dir,
                             factor_input_dir="/path/to/factor_input",
                             out_dir="/path/to/out_dir", personal=True, evidence=True)

``run_attribution`` is the usual entry: one call produces every deliverable (the eight canonical
files and ``report.txt`` under ``out_dir``, plus ``report_personal.txt`` and ``evidence_pack.json``
on request). The run is described with keyword arguments directly, no options assembly; an
``AttributionOptions`` is also accepted, and ``compute_attribution`` computes without writing and
stays as the advanced entry. The reports, the evidence pack and drill hang off ``AttributionResult``
as methods (``result.render_report()`` and friends), so the usual caller imports nothing else.
Both run the engine once: persisting the output never triggers a second computation.

``price_source`` is ``auto`` (use ``prices.csv`` when present, otherwise KData), ``csv`` (force
the snapshot), or ``kdata`` (force hikyuu KData). Both sources are quantized to the ``×1e4`` fixed
point on read; when ``prices.csv`` covers every stock the run needs, both modes produce the same
output. KData uses ``NO_RECOVER`` daily closes queried over the run's NAV/trade date window,
backfills the last close before the window when a stock has no bar on its first day, and carries
the last valid price across suspensions; ``market_data_dir`` still supplies only NAV and account
events and may be left empty to fall back to ``run_dir/market``.

Human-readable report (canonical only, no recomputation)
--------------------------------------------------------

Do not hand a trader ``summary.json``. ``render_report`` consumes the canonical output only and
lays it out as one page: the headline, node execution, factor contributions, execution buckets,
gates and caveats. The tables and the UTF-8 column widths are rendered by the C++ core; Python
only forwards a result, a summary mapping or a path to the binding and never re-implements the
layout.

.. code-block:: python

    from hikyuu.analysis.attribution import render_report, write_report

    text = render_report(result)                   # the computed result
    text = render_report("/path/to/out_dir")       # or a directory, summary.json or summary mapping
    print(text)
    write_report(result, "/path/to/report.txt")

**When a gate fails the report prints only the Chinese failure banner ("attribution not
established"), the failed gates and the reasons; it prints no P&L number.** The report text is
emitted in Chinese. That is not a layout choice: a decomposition which failed a gate must not
enter a decision, and a reader must not pick a number out of it. The node table's
factor column comes from the ``node_id`` of ``factor_rows.csv`` and the specific column from
``specific_rows.csv``; each set of node rows sums to the root per factor and for the specific
column, but only while the account held a non-zero target notional at the start of every period and
no stock is held in opposite directions by two nodes: the node share is the node's gross notional
over the account's, so an all-cash period has no node to own the benchmark leg and the rows stop
adding up, marked ``node_rows_mismatch``. A node without target exposures gets ``—`` and an
explicit note.

The reader walks the chunks **through a reused buffer**: the fixed 56B records are parsed by
offset after reading about 1MB at a time, with no whole-block copy and no materialisation of the
raw records into a container. A single pass only builds the ``(date, stock, side)`` cause index
(cuts, lot rounding, rejects and delayed requests) and the fill index, so the footprint follows the
number of fills and causes rather than the total record count, and it does not grow with the size of
a single chunk.

Rows are split by ``(stock_id, sys_sn, node_id, part, event, side)``: a record only carries the
run-local ``stock_id`` (from 1, assigned in first-seen order, not stable across runs), and the
engine resolves it to ``market_code`` through the header stock table and returns both. Compare
runs by ``market_code``, never by ``stock_id``. The same ``part``/``event`` of several
instruments occupies one row each instead of being merged. ``node_id`` comes from the records
themselves (one writer records one node), so a nested run can be checked per node. A fee row
(``E_FILL``) comes from the trade cost and has no deciding component, so its ``part`` is
``PART_INVALID`` (11); that does not make the record invalid.

A gap is attributed along a **chain of causes**. The part of a gap which grew compared with the
day before goes to the cause records of that day: the cuts (``E_CUT`` / ``E_LOT_ROUND``), the
requests which were thrown away (``E_REJECT``, settled once at the terminal point by the quantity it
refused) and the delayed requests (``E_DELAY``) share it by the quantity each of them withheld, so
the cost of a delayed stop-loss exit lands on the stop-loss, a delayed signal on the signal and a
request refused for lack of cash on ``PART_MONEYMANAGER``. A gap which did
not grow keeps the attribution of the day before: the shares a cash shortfall kept out of the
position stay on the cut which caused them for every day it costs. When a gap shrinks the cause
which joined last leaves first, so once the delayed request fills, what is left returns to the cut
underneath it. A gap which already exists at the start of a window is traced back to the latest
day its stock and side had a cause, and keeps that attribution when it has not moved since; when
it did move, the cause is not carried over and the run is flagged ``unallocated_before_window``.
What no record can explain gets a row of its own with ``part=12`` (``UNALLOCATED``, exposed as
``hikyuu.analysis.attribution.PART_UNALLOCATED``) instead of being folded into ``PART_INVALID``:
it means a recording gap, and it has to stay visible.

Two boundaries of ``q_target``: a stop-loss or forced liquidation (a price already through the
stop, a margin call, an outside ``sellForce``) records the target as **0**, a liquidation intent.
When T+1, a suspension or a price limit lets only part of it fill that day, the unfilled holding
becomes a gap and the cause chain books it to the market rule (``T_PLUS_1`` and so on) instead of
rewriting the target to the residual, which would charge the later P&L of "wanted out but could not
get out" to an active holding decision. A share gift, a consolidation or a split rescales the
holding, so it rescales the target with it instead of leaving a phantom gap (single-system runs
only: in a nested multi-system run the account events cannot be split per system, see
"Multi-system and nested modes").

The execution closure formula (long/short accounted separately, netting forbidden)::

    gap[t-1][d] = q_target[t-1][d] − q_actual[t-1][d]    d ∈ {long, short}
    L[t]        = Σ gap[t-1]·Δp + cost[t]                the short leg flips Δp
    cost[t]     = slippage + fee                         slippage = Σ|Δq|·|p_fill − p_close|
    Vpre[t-1]   = NAV[t-1]                               post-close net assets; fee from trade_list.csv
    exec[t]     = −L[t] / Vpre[t-1]

``cost[t]`` is the friction of the interval's last date (the fills of date ``t``) and belongs to
the ``(t-1, t]`` interval's closing side: it already shows up as the difference between the date-``t`` post-close NAV and
the previous one (the fill-versus-close gap is the slippage, the ``fee`` leaves with the
cash), the same interval the G2a NAV recursion covers. Never charge it to ``(t-2, t-1]``.
The ``price`` column of ``trade_list.csv`` is the actual fill price (the same source as the
``price_out`` of the FILL record), not the marking close.

Financing interest and borrowing/return fees enter the account-cost term in the NAV interval
containing their ``account_events.csv`` date. The canonical output has an ``event=7`` cost row
for the account (``stock_id=0``, ``market_code=ACCOUNT``) or the instrument. This is **not** an
eighth decision-ledger event. The factor and execution contributions use the same Carino scale.

Gates:

=======  ==========================================================
Gate      Meaning
=======  ==========================================================
G1       Replay consistency: the fills replayed from the ledger match ``trade_list`` when summed
         per ``(date, stock_id, side)``; shadow records take no part
G2a      Internal closure: the position path plus the costs recurses onto ``nav.csv``, with the
         account events (dividends, share gifts, deposits and withdrawals) included
G2b      Factor single-period identity: Σ(x_p−x_b)·f + u = r_p−r_b, residual < 1e-9
G3       Interval closure: factor + specific + execution = actual excess, residual < 1e-3 pp
         (1e-5 in fraction units) and no genuine price hole (``price_missing``). A trading
         suspension carries the latest valid close (zero price change), so it is not a hole.
         A genuine hole reports ``price_missing: undecidable``. External transfers and stock
         deposits/withdrawals are removed from ``ra`` at the G2a valuation; short-holding
         adjustments enter ``r_p`` as corporate-action income, and legacy five-column events are
         removed as external flows and marked ``account_bridge=legacy_assumed_external``. Only a
         price hole that makes the bridge undecidable reports ``account_bridge=unavailable`` and
         blocks G3; a single-system cash dividend or share gift is bridged
=======  ==========================================================

G0 is the external golden regression (the canonical output matches the baseline item by item); it
is not part of the engine's ``gates``.

``closed`` is the overall verdict that G1, G2a, G2b and G3 all passed, and it is only evaluated when
``factor_input`` is given; without it the value stays ``False``.

G2a needs ``market/account_events.csv``: dividends and cash deposits or withdrawals are NAV
bridge amounts, while gifts, consolidations and stock transfers change the held quantity. Events
between two NAV dates belong to the ``(previous, current]`` interval. Its tolerance in account
currency is ``1e-6 × max(1, max|NAV|/1e5)`` (the CSV keeps six decimals). A suspension or market
holiday carries the last valid close; a security without any earlier valid price instead makes
G2a report ``price missing at <date>``. Non-finite NAV or account events are rejected.

The factor segment removes external flows from the NAV-based interval return (TWR):
``ra[t] = (NAV[t] − NAV[t−1] − Σflow[t]) / NAV[t−1]``, where ``flow`` is the event's ``cash`` plus
``signed_qty × close(t)`` for quantity events, where ``t`` is the interval's end NAV date, valued
exactly as in G2a. Quantity events are netted by stock and side before they are priced, so a
zero net (a deposit and a withdrawal on the same day) needs no price and adds no flow. Dividends
and share gifts stay in ``r_p`` as investment income and are not removed; a price hole on a
non-zero net flow makes the bridge undecidable and G3 fails.
The current five/six-column event files do not carry a contract multiplier or per-instrument FX
rate: a non-unit contract or a non-preconverted currency cannot be reconciled by simply
multiplying share quantity by the raw close. A G2a failure there does not by itself prove a
fault in the attribution algorithm; supply account-currency valuations or extend the contract.

The factor segment needs an external ``factor_input`` directory (``factors.csv`` /
``exposures.bin`` / ``benchmark_weights.bin`` and the optional ``market_cap.bin``, with ``stock_id``
taken from the run's stock table). When given, the weights are derived from the target position and
the factor returns are estimated by a cross-sectional regression: with ``market_cap.bin`` the fit is
weighted by ``√free float market cap``, otherwise it degrades to equal weights and is marked
``factor_regression_ols``. The intercept is reported as its own ``MARKET`` factor, so the market
return and the cash drag stay separate. The five layers expand per period as L1 portfolio weight ×
factor return, L2 benchmark weight × factor return, L3 opening active exposure × factor return,
L5 exposure change × factor return, and L4 trading/cost (reported separately by the execution
segment); the first four are Carino-linked to the interval with the same ``k_t/K`` the execution
segment uses. Besides the total ``contribution``, ``factor_rows.csv`` carries
``static_contribution`` (L3) and ``timing_contribution`` (L5); the two add up to the timing part,
while ``factor_contribution`` stays the total including L1/L2 and must not be summed again.
``factor_rows.csv`` is keyed by the ``node_id`` of the decision records (one writer records exactly
one node; a system the ledger has no record for falls back to ``trade_list.csv``, and the
``node_id`` in ``target_position`` only checks the writer): each node's share of target notional
also splits the benchmark exposure, the factor returns and the Carino scale stay the root's for the
whole tree, and while the account holds positions the node rows sum per factor to the net root
contribution. No extra root aggregate row is written. ``specific_rows.csv`` uses the same share to
split the per-stock residuals and the account-level corporate-action income; the node rows then sum
to the root specific return, and the specific column has no static/timing split (the root never had
one either).

**When the node rows do not add up to the root.** The share is the node's gross notional over the
account's, so ① a period that starts entirely in cash (including the first period before any target
exists) has no node holding anything — the shares are absent or zero — and leaves the benchmark leg
``−x_b·f`` and ``−Σw_b·u`` without an owner; ② a stock held in opposite directions by two nodes
makes ``Σ|node net|`` exceed
``|account net|``, so the shares sum above one. Each row is still correct in both cases, but the
column no longer adds up: the engine marks ``node_rows_mismatch``, the report keeps the root
numbers, and the node column must not be summed as a total.

Production side of the factor input
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
When a configured ``MultiFactor`` already exists (factor set, attribution universe, and the
normalization / industry / style neutralization rules), ``build_factor_input`` writes the three
required products (``factors.csv`` / ``exposures.bin`` / ``benchmark_weights.bin``) plus the optional
``market_cap.bin`` instead of hand-assembling the binaries:

.. code-block:: python

    from hikyuu.analysis.attribution import build_factor_input

    result = build_factor_input(
        mf, run_dir, factor_dir,
        benchmark_weights={code: 0.2 for code in codes},  # or {date: {code: weight}}
        market_cap={code: cap for code in codes},        # optional
    )

The C++ core calls ``mf.get_all_scores()`` to trigger the calculation, reads
``get_all_src_factors()`` (the processed, neutralized original factors), and
``buildFactorInputFromRaw`` performs the run-local ``stock_id`` mapping and the writes against
``decision_ledger.header``.  The Python layer only forwards; it keeps no second mapping or writer.
The ``MultiFactor`` must cover the full cross-section used by the regression; do not reuse the
strategy instance that only holds a candidate pool, otherwise the normalization and neutralization
are performed inside that pool and the factor-return estimate is selection-biased.

The same export is available as one command:

.. code-block:: bash

    hikyuu-factor-input --run-dir <dir> --out <dir> \
        --mf-factory mypkg.factories:build_attrib_mf \
        [--dates 20260101,20260102] [--factor-names F1,F2] \
        [--benchmark-block index:CSI300] [--benchmark-weights weights.json] \
        [--market-cap cap.json] [--config hikyuu.ini]

``--mf-factory`` names a no-argument factory returning a fully configured real ``MultiFactor``;
the JSON files map market codes to weights or free-float capitalization. The command only parses
arguments and calls ``build_factor_input``; it does not duplicate mapping, validation or writing.

``--benchmark-block`` reads the current constituents straight from ``sm.get_block(category, name)``:
their codes are registered in the run stock table (identity only; prices still come from KData by
``market_code``), equal weights are used unless explicit weights are given, and the output always
carries ``benchmark_static_current`` / ``benchmark_lookahead`` / ``benchmark_weighting=equal``
caveats. Explicit ``--benchmark-weights`` wins and marks ``benchmark_weighting=provided``. This is
a current-static benchmark, not a contemporaneous index excess; historical constituents are out of
scope. A standalone CLI needs ``--config`` to initialize the StockManager before the block lookup,
and the MultiFactor universe must cover the whole stock table after registration.

**Current boundary**: the factor input ``stock_id`` is a run-local id. Without a benchmark Block,
benchmark weights may only cover instruments already in the run's stock table; other inputs are
rejected instead of silently producing a "closed" report against a partial benchmark.

The canonical directory holds eight files: ``summary.json``, ``exec_rows.csv``, ``factor_rows.csv``,
``specific_rows.csv``, ``path_rows.csv``, ``rebalance_rows.csv``, ``gates.json`` and
``caveats.json``. Rows are sorted by fixed keys and floats keep 12 decimals. ``specific_rows.csv`` has the columns ``node_id`` /
``contribution`` / ``q`` (``q`` is ``M`` or ``E`` with ``weight_basis``). ``path_rows.csv`` has the
columns ``exit_date`` / ``exit_price`` / ``exit_qty`` / ``horizon_date`` / ``horizon_price`` /
``market_code`` / ``node_id`` / ``notional`` / ``opportunity`` / ``part`` / ``stock_id`` / ``q``,
with ``q`` always ``S`` (the shadow holding rests on assumptions, see below). ``rebalance_rows.csv``
has the columns ``date`` / ``node_id`` / ``trigger`` / ``source`` / ``trades`` / ``turnover`` /
``cost`` / ``cost_bp`` / ``target_change`` / ``gap_notional`` / ``unfinished`` / ``cost_pp`` /
``gap_loss`` / ``l5_effect`` / ``net_effect`` / ``q`` (the row ``q`` is ``E`` when the batch carries
the L5 effects and ``M`` otherwise; both columns stay empty without the factor segment), see
`Rebalance batches`_. ``exec_rows.csv`` adds ``reason`` after ``part``/``event``
(``14`` slippage, ``15`` fee — both belong to ``SP`` / ``E_FILL`` and are kept apart by the reason;
gap rows carry the ``reason`` of the cause record, 0 when none was recorded) and ends with ``q=M``. The final ``q`` column of ``factor_rows.csv`` is ``M`` under
``weight_basis="target"`` and ``E`` under ``"intent"``. Besides ``factor_diagnostics``, ``summary.json`` also carries ``rebalance`` (the batch rows and
``trading_days``, see `Rebalance batches`_), ``part_stability`` (the ranking stability and the order check, see `Order stability (trim re-run)`_), ``loss_tiers`` (the loss split by knob and the irreducible bound, see `Loss tiers`_), ``period`` (the effective window as ``[start, end]``, right-open: the numbers cover ``(start, end]``, ``yyyymmdd`` integers), ``weight_basis`` (``target`` /
``intent``), ``price_gap_share`` (the missing gap notional divided by the total gap notional, with notional
= ``abs(gap) × p``, 0..1; it measures decidability, not return contribution, and is not a count
of price cells), ``rows_consistent`` (whether the execution rows sum to ``execution_loss``),
``quality`` (a per-field measurement grade: ``M`` measured, ``A`` allocated, ``E`` estimated,
``S`` assumed; the return fields are ``E`` under the ``intent`` basis, ``node_rows`` is ``A`` for a
nested run and ``M`` for a standalone node, ``risk_total`` is ``E``, and ``path_rows`` is ``S``
whenever path rows exist), ``risk_total`` and
``risk_rows`` (the Euler risk split of the average active exposure × the sample covariance of factor
returns, with ``risk_total`` the sample-period active volatility, not annualized), ``headline`` (an
object only when ``closed=true``, otherwise ``null``) and
``anomalies`` (built from ``unallocated_gap`` / ``rows_mismatch`` / ``price_missing``; it becomes
``null`` together with ``headline`` when the report is refused — the diagnostic numbers come from
the same failed decomposition and must not stay quotable). A nested run additionally writes ``node_parts`` into
``summary.json``: the execution loss folded along the node axis of the tree (``node_id`` /
``parent_id`` / ``mode`` / ``part`` / ``loss``), derived from the same rows as ``exec_rows``. A
standalone run emits no such field.

``factor_diagnostics`` carries two views. ``correlation`` uses the weights the regression actually
applied (``√free float market cap``) and ``vif`` is its inverted diagonal, so ``vif_max > 5`` marks
``factor_collinear`` against the estimator itself; ``correlation_raw`` is the raw exposure matrix,
descriptive only and ignored by the gate. ``weighting`` records the basis actually used: ``wls`` when
every period was weighted, ``ols`` when none was (``market_cap.bin`` absent everywhere, where both
matrices coincide), ``mixed`` when only some periods were. A zero-variance factor leaves the matrix
singular, so ``vif`` becomes ``-1`` and ``correlation`` is empty.

Without ``factor_input`` only the execution segment is produced: ``actual_excess`` /
``factor_contribution`` / ``specific_return`` / ``residual`` return ``None`` rather than 0, which
would read as "this segment contributed nothing".

The values of ``caveats`` (fixed order):

- ``price_missing``: no finite positive close exists on or before the requested date, so a gap
  loss or fill-date slippage cannot be measured. A missing bar or zero-price placeholder on a
  suspension/holiday uses the previous valid close instead and does not set this caveat;
- ``ledger_incomplete``: the chunk count or the record count differs from the header, or the
  number of writers exceeds the header (usually an interrupted run whose header was never
  filled in); the readable records still take part;
- ``unallocated_gap``: rows with ``part=12`` exist, i.e. a gap which no cause record explains;
- ``unallocated_before_window``: the unallocated gap formed before the first date asked for: the
  stock and side do have a cause outside the window, but the gap has moved since and cannot be
  carried over, so this is a window effect rather than a missing record; a wider window removes it;
- ``params_missing`` / ``params_hash_mismatch``: the snapshot is missing, differs from the header,
  does not hash back to the recorded value, or the caller's ``expect_params_hash`` differs, so
  reproducibility cannot be claimed;
- ``rows_mismatch``: the fees and slippage in ``exec_rows`` do not sum to ``execution_loss``,
  usually a truncated fill row or a double-counted allocation; ``closed`` becomes ``false``;
- ``node_rows_mismatch``: the node rows no longer sum to the root per factor or for the specific
  column — an all-cash period leaves the benchmark leg with no node owner, or a stock held in
  opposite directions by two nodes pushes the shares above one. The root numbers still stand and
  ``closed`` is unaffected, but the node column must not be summed as a total;
- ``positive_exec_contribution``: at least one execution row contributes a gain (a cut position lost
  less). The sign is never preset, but every positive row must trace back to a fill; it is not an
  error, only a warning not to treat "execution loss must be negative" as a test;
- ``target_over_leverage``: the target book's gross notional (``Σ|q| × p``) exceeds ``Vpre``,
  usually a leverage or unit error on the target side; the execution loss is still reported, but
  the target path cannot be called executable;
- ``multi_sys_unaggregated``: the run holds several systems but has no usable node table (an older
  run, or a truncated one), so the loss is their plain sum, not net of the parent/child relation;
  mode C is exactly additive and never carries this flag;
- ``multi_sys_events_unscaled``: a multi-system run has quantity-changing account events without
  ``sys_sn``, so targets and holdings cannot be rescaled per system. Account-only interest or
  financing fees are reported once as costs and do not trigger this caveat;
- ``mode_a_sub_clip_absorbed``: in mode A the parent target is synthesized from the leaf signals, so
  the leaf cuts are already absorbed into the parent target and the parent loss reflects only the
  friction of the second ordering, not the leaf cuts themselves;
- ``mode_a_netting``: the leaves of mode A hold a long and a short on the same instrument on the
  same day; the parent synthesizes the net exposure, so the two legs cancel (a negative net is
  clamped to 0 without short selling) and the parent never places them as the leaves meant;
- ``cross_node_competition``: in mode C several leaves were cut on the same instrument and side on
  the same day and the account refused a request for cash that day; the per-node view charges the
  cut to the leaf that was refused, while the cash had already gone to another leaf;
- ``gap_attribution=cause_chain``: a gap follows its chain of causes (a grown part goes to the cuts
  and delays of the day, the rest keeps the attribution of the day before);
- ``fx_live_rate_unattributed`` / ``fx_static_rate_folded``: the fx treatment;
- ``factor_regression_ols``: ``market_cap.bin`` is missing or incomplete for the period, so the
  factor returns are estimated by equal-weighted least squares;
- ``factor_collinear``: ``vif_max > 5``, or the VIF is not computable (a zero-variance factor or
  a singular matrix, ``vif_max = -1``), so the per-factor split is not reliable (the total stays
  additive);
- ``factor_rank_deficient``: the exposure matrix is rank deficient, so the coefficients are not
  unique;
- ``risk_unavailable``: too few factor-return periods, or a zero/singular covariance, leaves the
  Euler risk split undefined; ``risk_total`` / ``risk_rows`` are omitted rather than shown as 0;
- ``factor_segment=unavailable``: no ``factor_input`` was given, or the segment was refused
  (multi-system without ``allow_intent_weight``, too small a sample, ...); the gate reason says
  which;
- ``account_bridge=unavailable``: an account event cannot be valued in the current period (its
  stock has no close), so the external flow cannot be removed from ``ra``. G2b may still be
  reported, but neither G3 nor ``closed`` can pass; this must not be read as a successful bridge;
- ``account_bridge=legacy_assumed_external``: a historical five-column event has no ``kind``, so
  cash dividends, fees and transfers cannot be told apart. It is removed as an external flow — an
  informational caveat that does not block G3, but the assumption stays visible instead of claiming
  the event was classified; it is emitted only when the factor segment closes. A single-system cash
  dividend or share gift is bridged and sets neither flag;
- ``path_fill_unavailable=N``: N path-type exits have no decrease fill in ``trade_list`` that leaves
  the recorded post-fill holdings (usually a refused sell or an incomplete ledger), so they emit no row;
- ``path_horizon_unavailable=N``: N path-type exits have no usable T+n price (no price series, the
  horizon runs past the end, or the price is missing), so they emit no row;
- ``path_segment_shadow_excluded``: in an A/B nested run the leaf fills are shadow fills kept out of
  ``trade_list``, so path rows only cover standalone systems and mode C leaves; this is a structural
  note and leaves the other segments untouched;
- ``path_hold_days=N``: the shadow holding period in trading days (the effective value, clamped to
  at least 1).

Path-type exit shadow attribution
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

An exit by a path-type part (ST/TP/PG) is not an execution loss: the part exited by strategy
intent, and the price path afterwards is not execution friction. The attribution reports these
exits separately as **counterfactual evidence**; they never enter the execution segment or the
closure equation.

Evidence chain: after a fill, ST/TP/PG writes a ``trigger=7`` target record (the post-fill holdings
plus the triggering part). The engine replays the ``trade_list`` fill prefix per ``(stock, sys_sn)``
and claims a decrease fill only when the holdings it leaves equal one of those records — multiple
same-day exits are told apart by their distinct post-fill levels, regardless of file order. Once
claimed, the shadow holds for ``path_hold_days`` (default ``10``) trading days and
``opportunity = |exit_qty| × (exit_price − horizon_price)`` (inverted for shorts), positive meaning
"exiting was the better decision". ``notional = |exit_qty| × exit_price``; only the top
``path_top_n`` exits by notional (default ``50``, ``0`` = all, total order by notional descending
then exit date and ``stock_id`` ascending, so the sample is reproducible) are kept. Path-type
targets are excluded from the target state, ``lookback`` and the node axis: they are evidence, and
letting them into the target chain would erase real gaps such as the T+1 lock-in.

When path-type exits exist, ``summary.json`` carries ``path_exit_total`` (the in-window path-type
target count, including those that produced no row), ``path_fill_unavailable`` (no matching fill),
``path_horizon_unavailable`` (no T+n price) and the ``path_rows`` array (fields as in the CSV).
The ``start_date`` / ``end_date`` window bounds path exits the same way it bounds the execution
segment. A/B leaf fills are shadow fills kept out of ``trade_list``, so path rows only cover
standalone systems and mode C leaves; A/B nested runs always set ``path_segment_shadow_excluded``.

Rebalance batches
~~~~~~~~~~~~~~~~~

A rebalance is not a fourth segment: it is the same execution loss cut by "which trade". The engine
groups the same-day orders of one node together with that day's target changes into one batch keyed
by ``(date, node, trigger)``. ``trigger`` comes from the first intent ``target`` record of the day
(``periodic`` / ``threshold`` / ``cash_flow`` / ``signal`` / ``stoploss`` / ``gate``); same-day fills
without an intent ``target`` stay ``within_band`` (passive fills: delayed orders, dividend reinvest,
not an active rebalance); a maintenance day with neither trades nor an actual target
change emits no batch.

Each batch is reported in ``AttributionResult.rebalance_rows`` (mirrored by ``rebalance_rows.csv``
and the ``rebalance`` block of ``summary.json``): ``trades`` / ``turnover`` (the turnover amount) /
``cost`` (slippage plus fee) / ``cost_bp`` (the cost normalized by the turnover, so batches stay
comparable) / ``target_change`` (the notional of the target change) / ``gap_notional`` and
``unfinished`` (``|gap| / |target change|``, counting only the instruments that day's records
actually moved) / ``cost_pp`` (in the return units of the period the exec rows charge it to). When
the factor segment ran, the row also carries ``l5_effect`` (the node timing of the period the batch
opens, q=E) and ``net_effect = l5 − cost_pp − gap_loss`` (signed, may be positive); otherwise both
stay ``null`` and the report claims only the cost.

Reconciliation: the batch ``cost_pp`` sums never exceed the execution cost rows; ``gap_loss`` (the
opportunity loss of the unfilled part) is booked to the period the batch opens, and the gap itself
stays in the execution segment under daily marking. The report gains the rebalance block (triggers /
idle days / consumption = gap + slippage&fee / L5 effect / net effect / counts by
``trigger_reason``); a passing evidence pack gains the ``rebalance`` block (``batches`` /
``passive`` / ``cost_pp`` ``r1`` / ``gap_loss_pp`` ``r2`` / ``l5_pp`` ``r3`` / ``net_pp`` ``r4``),
``null`` again when the gates fail. The L5 and net effects aggregate only over the batches a
timing period covers: a batch on the last date has no later period, its costs stay out of these
numbers (the report states the excluded count, the pack writes ``excluded_batches``), so the four
numbers keep closing.

drill query
~~~~~~~~~~~

``attribDrill`` / ``hikyuu.analysis.attribution.drill`` filters and aggregates an already computed
result without recomputing it: ``segment`` is ``exec`` / ``factor`` / ``specific`` / ``path`` (an
empty string returns the execution segment only); ``node_id`` / ``stock_id`` of ``0`` and ``part`` /
``reason`` of ``0xFFFF`` mean unfiltered; ``factor_name`` is matched exactly; ``date_start`` /
``date_end`` filter path rows by ``exit_date``; ``max_rows`` caps the detail lines (default
``100``). The result carries ``rows`` (matched count), ``sum_pp`` (the summed contribution in
return units; for the path segment the opportunity amount), ``share_of_item`` (the segment
denominator: ``execution_loss`` for exec, the matching total for factor/specific, all path rows for
the path segment) and ``q`` (``M`` or ``S``).

The filter dimensions depend on the segment: exec takes ``node_id`` / ``part`` / ``reason`` /
``stock_id``; factor takes ``node_id`` / ``factor_name``; specific takes ``node_id`` only; path
takes ``node_id`` / ``part`` / ``stock_id`` / a date window. ``date_start`` / ``date_end`` only
apply to the path segment and are ignored elsewhere. ``rows`` is the full matched count while
``detail`` keeps the first ``max_rows`` samples, so the two differ. The Python ``drill`` only
assembles the filter and forwards to C++ ``drill_attribution``: one filtering implementation.

evidence pack
~~~~~~~~~~~~~

An AI consumer gets an **index**, not a report: ``basis`` → ``gates`` → the numbers, in that
fixed order. The numbers (``h1`` total excess, ``h2`` factor, ``h3`` specific, ``h4`` execution,
``eN`` execution items, ``fN`` factor items) carry a pack-unique ``ref``; ``caveats`` and ``drill``
use an ``id`` (``cN`` / ``dN``) instead. Every gate is a uniform ``{passed, reason}`` object, with
``verdict`` (``PASS`` / ``UNUSABLE``) and an aggregated ``reason`` beside it. ``basis`` exposes the
basis itself: ``period`` (the effective window, ISO dates or ``null``; the interval is right-open,
the numbers cover ``(start, end]``), ``right_open=true``, ``run_id``, ``writer_count``,
``nest_mode``, ``weight_basis`` (``target`` / ``intent``, ``null`` when the factor segment did not
run), ``decision_ledger_available`` and ``exec_basis`` (``method`` / ``gap_alloc`` /
``price_gap_share``) — the last three do not change the size of a number, only its meaning, and
without them two different bases get compared side by side; ``price_gap_share=0`` is still emitted.
An archived canonical without ``period`` yields ``null`` plus a ``period_unavailable`` caveat
rather than empty dates.

When the gates fail, ``headline`` / ``breakdown`` / ``anomalies`` are all ``null`` and only
``basis`` / ``gates`` / ``caveats`` / ``drill`` remain: a failed pack points at what can still be
looked at (row counts, no P&L) instead of handing over something that reads like a conclusion, and
it carries no ``truncated`` (nothing is shown, so nothing was cut). When the gates pass,
``breakdown`` aggregates items by ``part × reason`` (execution) and factor name; numbers are the
canonical values (the builder never recomputes a total; a row sum that disagrees keeps the total
and shows up through ``rows_consistent``); ``anomalies`` can only carry ``unallocated_gap`` — the
other canonical codes imply a failed gate, and their explanation is read from ``gates``. Items are
sorted by ``|pp|`` descending, capped at 20 and 8000 characters; over budget the items are cut
first and the caveats after, and the pack says so via
``truncated: {shown, total, caveats_shown?, by}`` (``by`` is ``abs_contribution`` or
``abs_contribution+caveats``) — otherwise the reader takes "these" for "all". Unknown reason codes
come out as ``UNKNOWN_<n>`` and unknown parts as ``INVALID``, never folded into a legal enum. A
passed pack also carries ``part_stability``: ``leader`` / ``gap_pp`` / ``sortable`` /
``shapley_available`` / ``covered_days`` / ``excluded_chains`` / ``untried_chains`` /
``leader_covered`` / ``flipped``; a failed pack keeps the block ``null`` — no half ranking verdict.
A passed pack also carries ``loss_tiers``: the six bucket amounts in pp (``t1``..``t6``, ``t1`` the
rule/market amount, i.e. the irreducible bound) plus ``rule_given_share`` (``t7``); a failed pack
keeps it ``null``. One ref names one figure, so a narrative quoting an amount or a share is never
ambiguous; a repeated ref fails the pack validation.

Entries: ``build_evidence_pack(source)`` assembles from a computed result (options are accepted
too and computed once); ``write_evidence_pack(source, out_dir)`` writes ``evidence_pack.json``.
Replaying an archive uses ``build_evidence_pack_from_canonical(run_dir, canonical_dir)``, byte
identical to the direct assembly (same 12-decimal quantization). ``writer_count`` /
``nest_mode`` / ``decision_ledger_available`` come from ``decision_ledger.header`` (the last one
is ``false`` without a header, never guessed); ``portfolio`` / ``benchmark`` /
``allow_intent_weight`` / suspended-day counts have no canonical source yet, so the pack does not
invent them.

The narrative validator (``validate_narrative``)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``validate_narrative(text, pack, lang="auto")`` is the machine gate for AI narratives: the
verdict is only ``PASS`` or ``REJECT``, never "fix and resend"; it returns
``{"verdict", "lang", "reasons": [{check, detail}]}``. Before scanning, the text is normalized:
full-width digits, ``．``, ``％`` and full-width / Unicode signs (``－`` / ``＋`` / ``−`` /
``–`` / ``—`` / ``﹣``) become their ASCII forms and zero-width joiners are stripped. Thousands separators are not normalized
and get split into two numbers, which rejects the text (strict over loose); Chinese numerals are
not scanned at all and are left to the §6.3 sampling review. Brackets in the body must
balance — an unpaired bracket rejects the whole text, otherwise later sentences get swallowed
into one and the ref / q checks stop working. The ten checks:
(1) every number must be found in the pack at the same value (``2.30`` and ``2.3`` count as the
same; dates, years, digits inside ``[ref]`` and list enumerations (``N.`` / ``N)`` / ``N、`` /
``（N）``, whose dot must not be followed by a digit, so a line-leading ``8.06`` is not an
enumeration) do not count, but a quoted date must fall inside the pack ``period`` or a drill
``window`` and is rejected otherwise (skipped when the pack carries no comparable time range);
a percentage rewrite is always rejected); (2) a number quoted for the
first time needs a ``[ref]`` in the same sentence (repeats are exempt; sentences end at
``。！？!?`` — line breaks are layout, not bounds, and a sentence-ender inside ``（）`` belongs
to the aside); (3) every ref must resolve (``h/e/f`` carry a number and ``q``, ``c`` is a
caveat, ``d`` is a drill); (4) no recomputation (equivalent to 1 — anything outside the pack is
rejected); (5) ``q=E/A/S`` must be phrased as estimate / allocated / assumed (``estimat`` /
``allocat`` / ``assum``), and a causal claim (``causes`` or its Chinese equivalents) must also
say "allocated"; (6) a failed-run narrative quotes no number and carries no
conclusion/recommendation section; (7) at least one caveat must be transcribed (``[cN]``);
(8) every suggestion must lean on a drill batch (only the "cannot give suggestions" heading
line is exempt; real advice listed under it still needs a drill); (9) no field names or enums outside the pack (snake_case / UPPER_SNAKE identifiers must
appear in the pack); (10) the body is within 350 (Chinese counts hanzi, English counts words;
short section header lines and ``[ref]`` tokens do not count, and neither do digits inside a
heading line — the §7 design sample measures
248), at
most 8 distinct numbers, a passing narrative must address the reader (``you`` / its Chinese
honorific variant), must not open with "this report" or close with "in summary", and jargon
(``pp`` / ``MM`` / ``AF`` / factor / specific / exposure / gap / closure /
gate and their Chinese equivalents) is rejected unless the sentence carries a bracketed aside.
Everything after an evidence-appendix / ``appendix`` heading line is the appendix and is exempt
from the body checks; the heading must match the whole line (a trailing colon, ASCII or
full-width, and ``**`` bold markers are allowed), so a
body line that merely starts with the word does not swallow the rest. The language is detected
by the CJK ratio (above 30% means Chinese) and can be forced with ``lang="zh"`` /
``lang="en"``. Any other value raises instead of silently falling back to auto-detection. The §7 design output and the §8 design answer are kept verbatim as positive
tests on both layers.

The standalone C++ engine (in the plugin repo ``hku_plugin``; no Python dependency, not built by
default):

.. code-block:: bash

    cd ../hku_plugin
    xmake -b hikyuu-attribution
    hikyuu-attribution --run-dir <dir> [--market-data-dir <dir>] \
        [--price-source auto|csv|kdata] [--config <hikyuu.ini>] \
        [--factor-input <dir>] [--start-date <yyyymmdd>] [--end-date <yyyymmdd>] --out <dir>

Without an explicit ``--market-data-dir``, the CLI uses ``run_dir/market`` for NAV and account
events. Prices follow ``--price-source auto``: use a ``prices.csv`` snapshot when present, otherwise
read hikyuu KData. KData mode needs an initialized StockManager (the Python API normally has one;
the standalone CLI can take ``--config``). An explicit external directory still takes precedence.
If neither location has ``nav.csv``, the engine reports ``nav_unavailable`` instead of asking the
caller to prepare a market directory.

The ``start_date`` / ``end_date`` window applies per side (the value is a ``yyyymmdd`` integer, the
same form as the dates inside ``run_dir``, and ``0`` leaves that side unbounded). The target is not
linked with the core library, so rebuild it with ``xmake -b hikyuu-attribution`` after rebuilding
``core``. The output lands in the plugin repo's
``build/<mode>/<plat>/<arch>/attribution/``: on macOS the after_build
step copies the needed dynamic libraries there and rewrites the load paths of the **copies**, never
of the libraries the build tree shares; on Linux the rpath is ``$ORIGIN``.

Degenerate products: a missing or truncated ``target_position`` makes the execution segment refuse
to compute (``target_unavailable``); a ledger with no record at all also refuses
(``ledger_unavailable``) instead of treating "not collected" as zero; a ``params.json`` that is
missing or differs from the header marks a caveat instead of blocking the numbers. A trade date
without a ``nav.csv`` entry, or a malformed CSV row, fails loudly with the date or the raw line
instead of being skipped silently; a header shorter than 256 bytes fails with
``truncated decision_ledger.header``.

Narrative publishing and prompt assembly (``publish_narrative``)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The AI layer is an **optional enhancement and stays off by default**: nothing in this repo
calls it automatically, and no LLM client ships here. Two entry points:

- ``compose_narrative_prompt(pack, lang="zh")`` assembles the design-manual prompt template
  (rules first, gates and numbers last) with the serialized pack filled into
  ``{{PACK_JSON}}``;
- ``publish_narrative(pack, narrative=None, narrator=None, lang="auto")`` is the publish gate.
  When ``narrative`` is omitted, a ``narrator`` callable (pack → text, with the caller's own
  LLM client) may be injected; a raised exception or a non-string return is recorded as
  ``ERROR``. The result is ``{published, verdict, lang, reasons, narrative, prompt, fallback}``:

  - ``verdict`` is ``PASS`` / ``REJECT`` / ``ERROR`` / ``NO_NARRATIVE``; only on ``PASS`` is
    ``published`` true and ``narrative`` the text to send;
  - otherwise ``published`` is false and ``fallback`` is ``"human_report"`` — the caller must
    send the human report (``write_report``) instead of the AI narrative. The manual's semantic
    review and sampling audit (the second and third votes) stay human; the machine gate does
    not replace them.

  When both ``narrative`` and ``narrator`` are given, ``narrative`` wins; ``lang`` is the
  prompt language before validation (``auto`` resolves to ``zh``) and the narrative language
  detected by the validator once it has run.
  A non-string ``narrative`` is recorded as ``ERROR`` (``check=0``) instead of raising;
  a pack without ``gates.verdict`` raises ``RuntimeError`` (as ``validate_narrative``
  does) and an invalid ``lang`` raises ``ValueError``.

Loss tiers
^^^^^^^^^^

The ``loss_tiers`` block of ``summary.json`` splits the execution loss by which knob could have
avoided it, not by the part value:

- ``rule_given``: the rule/market tier — the lot alignment and the lot clip (the ``E_LOT_ROUND``
  event or the ``LOT_SIZE`` reason, including the parent's own lot truncation), the minimum trade
  size (``MIN_TRADE``) and the suspension / price-limit / no-quote skips (the ``SUSPENDED`` /
  ``LIMIT_UP`` / ``LIMIT_DOWN`` reasons, written by the parent ordering path against
  ``PART_INVALID``). The split reads the reason, not the part: a row without a reason is not
  counted as rule given. **Only this tier is the irreducible bound.**
- ``node_adjustable``: the node-level tier (the ``PART_SYSTEM`` clips outside the rule reasons,
  such as the cash scaling and the trade-manager refusals); the knobs are the quota and the node
  weights.
- ``part_adjustable``: the part-level tier (the MM / SP / ST / TP / PG parameters).
- ``gate_reject``: the gate refusals (cash shortage, delay budget, EV/CN gates, ...) recorded as
  ``PART_INVALID`` rejects. A parameter or configuration could avoid them, so they **must not
  inflate the bound**, and they are no part knob either.
- ``unallocated`` / ``account_cost``: the gap no record explains and the account financing cost,
  kept apart instead of being folded into the tiers.
- Each tier carries a matching ``*_share`` (its ``|loss|`` over the summed ``|loss|`` of the six
  buckets); the report's loss-tier block prints the same split with the irreducible bound.
  **Never read the ``PART_INVALID`` or the non-part share as the bound**: only the rule/market tier
  counts, because a ``PART_SYSTEM`` loss can shrink with the node quota. The block is absent
  without execution rows but is kept when the six buckets cancel out to zero (every share is 0,
  which says "measured and cancelled", not "no row").
- The denominators differ from ``part_stability``: the ranking uses the part net amount
  (``Σ|row|``, excluding the node / unallocated / account-cost rows) while this table uses the
  bucket net amount (``Σ|bucket|``, positive and negative offsets included); the two must not be
  added up or used to check one another. When all six buckets cancel out the report prints a
  placeholder line instead of dropping the section; only a missing block (no execution rows)
  leaves the section out.

Order stability (trim re-run)
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

The ``part_stability`` block of ``summary.json`` answers whether "which part lost the most" still
holds when the trim chain is re-ordered:

- ``rows`` are sorted by absolute execution loss; ``gap`` is the difference between the first and
  the second part (ratio units, ``0.005`` is 0.5pp); ``sortable=false`` means the gap sits inside
  the error band and no ranking may be claimed.
- The order check keeps the 20 days with the largest absolute loss and replays every request chain
  (the trims and the fill sharing one ``intent``) under each permutation of its parts (full
  permutations up to four parts, the quantity constraints merged into one seat above that). Each
  ``shapley_share`` is the permutation-averaged loss share; a part no chain covered is ``null``
  (not measured, not zero).
- The replay needs ``trade_context.w<n>.bin``: the built-in FixedA cost models reproduce the
  ``MoneyManager`` cash check and the lot size from the persisted parameters. A chain that cannot
  be reproduced (``MAX_POSITION``, a non-identity currency mode, ``FixedAPre2015`` or a custom cost
  model) is excluded as a whole and counted in ``excluded_chains``; the same applies to a chain
  whose loss day falls outside the analysis window and carries no measurable contribution; an older
  run without the file reports ``shapley_available=false`` and counts the unattempted requests in
  ``untried_chains``. A zero-loss day carries no ordering information: it counts into neither
  ``shapley_days`` nor the measured parts.
- ``leader_covered=false`` means the sequential leader took part in no measured day: ``flipped`` is
  then not judged (the report prints "leader not covered by the order check") and must not be read
  as "not flipped".
- ``flipped=true`` means the permutation-averaged leader differs from the sequential one.

Object-graph diff (which trades changed after a parameter edit)
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Besides ``hash`` and the ``params`` text, ``params.json`` keeps a structured ``graph``: a node
list (``node_id`` / ``parent`` / ``sys_sn`` / ``label`` / ``kind`` / ``mode`` / ``init_cash``) and,
per node, the ``sys`` plus the ``parts`` (class name and parameters of ``tm`` (with ``margin``) /
``mm`` / ``sg`` / ``st`` / ``tp`` / ``pg`` / ``cn`` / ``ev`` / ``sp``; the ``sys`` component leaves out
``decision_ledger_*`` bookkeeping parameters, the same split as the hash). The hash only tells two
runs apart; the graph tells what differs. The hash definition is unchanged, so the
``params.json`` and the header self-check of an older run stay valid.

``diff_runs(run_a, run_b)`` reads the ``params.json`` and ``trade_list.csv`` of both runs and
returns a ``RunDiff``:

- ``param_changes``: located by ``node_id`` / part / parameter name with the old and the new value;
  a value only one side carries is ``<absent>`` (a removed part lists its ``name`` together with its
  parameters). An older run without ``graph`` falls back to comparing the snapshot text per item,
  reported as ``graph_available=false``, where no node identity exists.
- ``trade_changes``: keyed by ``(date, sys_sn, market_code, side)``, several rows of one key pair in
  file order and are classified as ``added`` / ``removed`` / ``changed``; a stock is identified by
  its market code (resolved from the header stock table, printed as ``#<id>`` without a header).
  A damaged row is skipped per row and counted in ``trade_list_skipped`` (``a`` / ``b``), never
  silently dropped.
- ``pointer_available``: true only when every parameter difference belongs to the same node and the
  same part; ``pointer_trades`` then carries the changed trades of that ``sys_sn``. Several
  differing nodes or parts set ``pointer_ambiguous=true`` and give no pointer: the difference cannot
  be pinned on one set of parameters and is no causal claim. A run-level field alone
  (``nest_mode``) also gives no pointer and is reported as a run-level difference. Without
  ``trade_list.csv``, ``pointer.trades_available`` is false and ``trades`` is ``null`` instead of an
  empty list that would read as "no trade moved".

Read ``params_hash_equal`` together with ``params_available``: when either side has no readable
``params.json`` (missing or of the wrong field types), ``params_available=false`` and
``params_hash_equal=false``, which means "nothing to compare", not "different". Likewise
``trade_list_available=false`` leaves ``trade_changes`` without the meaning "no difference".
``node_id`` / ``sys_sn`` are positional identities assigned in tree order: adding or removing a
sub-system renumbers the later nodes, whose trades then read as ``removed`` + ``added``; confirm
the tree is unchanged before reading those as strategy changes.

``diff_runs(run_a, run_b, out_dir=None)`` returns a ``RunDiff``: a given ``out_dir`` also writes
``run_diff.json`` (``schema`` is ``attribution.run_diff/v1``) and ``diff.text`` is the
human-readable rendering. Without a pointer the ``pointer`` block only carries ``available=false``
and ``ambiguous``.

Personal one-page report
^^^^^^^^^^^^^^^^^^^^^^^^

``render_personal_report(source)`` / ``write_personal_report(source, path)`` render the personal
report from the same canonical ``summary.json`` (a path, the output directory or the mapping, as
``render_report``). Only the layout changes: the node tree, the risk block and the per-row ``q``
expansion are dropped and no number is recomputed. A failed gate still prints the failure without
any P&L.

Eight blocks:

- **One sentence** (q from ``actual_excess``): the excess split into style / selection / execution;
  only components with ``q=M/A`` enter the sentence, while ``E/S`` is rewritten as "the split
  contains estimates" so an estimate never reads as a fact; a residual outside the error band is
  noted.
- **Where the money came from**: factors aggregated by name (top 6, the rest points to the full
  report), negative ones marked as dragging, ending with the total excluding trading.
- **What trading cost**: the six ``loss_tiers`` buckets restated as "which knob could avoid it"
  (cash, lot, part parameters, gate, unallocated, account cost); the total equals
  ``execution_loss``.
- **Was rebalancing worth it**: trigger counts per trigger, untraded days, cost = gap + slippage
  and fees (same basis as the full report: only the batches a timing period covers are summed);
  (1) every batch carries ``l5_effect`` and the consumption does not round to 0.00pp → the net
  effect is given; (2) every batch carries ``l5_effect`` but the consumption rounds to 0.00pp →
  "no comparable consumption during the period"; (3) any batch misses ``l5_effect`` → not claimed,
  with the number of excluded batches. The block always states that it re-cuts the same loss as
  the execution block, so the two must not be added.
- **One concrete example**: the ``exec_rows`` row with the largest ``|loss|``, naming the
  instrument, the holding side (long / short leg), the part, the event and the reason.
- **The one thing to look at first**: guidance from the largest ``loss_tiers`` bucket — market
  constraints cannot be tuned, the node layer points at cash / quota, the part layer at its
  parameters, the gate at its switches, the unallocated bucket at data first, and the account cost
  is unrelated to strategy parameters.
- **Three things to know**: selection is not execution attribution, factor contribution is the
  return of common characteristics, and the report only covers "target → fill".
- **Verify it yourself**: open the run's ``params.json`` and check ``params_hash`` / the hikyuu
  version; re-running with the same parameters must reproduce
  ``trade_list`` fill by fill; drill down by date and instrument to see every cut; numbers with
  ``E/S`` are estimates or assumptions and stay out of the headline by default.

A block whose data is missing keeps its title and says "not collected" instead of printing 0;
``caveats`` stay under "notes". The personal page does not replace the full report: cross-strategy
comparison, sub-system / factor decomposition and the per-row ``q`` need the full version.
