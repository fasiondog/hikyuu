"""Generate attribution run directories and their analytic golden result."""

import csv
import json
import os
import struct
import zlib

import numpy as np

HEADER_MAGIC = b"HKUDLGR1"
HEADER_FMT = "<8sI32s16s32s32sIIBHQIIQIIQQ"
HEADER_SIZE = 256

CHUNK_MAGIC = b"HKUDLCHK"
CHUNK_HEADER_FMT = "<8sIIQQI"

TARGET_MAGIC = b"HKUQTG01"
TARGET_HEADER_FMT = "<8sIIIQII"
TARGET_HEADER_SIZE = 64

# 64B node entry: id(4) parent(4) kind(1) mode(1) reserved(6) init_cash(8)
# parent_weight_series_offset(8) name(24) sys_sn(8)
NODE_FMT = "<IIBB6xdQ24sQ"
STOCK_FMT = "<I16s44s"

DECISION_DTYPE = np.dtype([
    ("date", "<u4"), ("stock_id", "<u4"), ("sys_sn", "<u8"),
    ("qty_in", "<i4"), ("qty_out", "<i4"),
    ("price_in", "<i8"), ("price_out", "<i8"),
    ("event", "<u2"), ("reason", "<u2"), ("flags", "<u4"),
    ("node_id", "<u4"), ("part", "<u1"), ("layer", "<u1"), ("intent_id", "<u2"),
])
TARGET_DTYPE = np.dtype([
    ("date", "<u4"), ("stock_id", "<u4"), ("sys_sn", "<u8"),
    ("qty_long", "<i4"), ("qty_short", "<i4"), ("node_id", "<u4"),
    ("trigger", "<u2"), ("source", "u1"), ("flags", "u1"),
])


def write_run(path, records, targets, trades, prices, nav, run_id="fixture-run",
              params_hash="fixture-params", events=None, stock_codes=None, nodes=None):
    """Write a single-writer run directory: ledger chunks, targets, trades and market data.

    ``stock_codes`` optionally maps the run-local id to a real market code; the default keeps the
    historical SH600000+id fixture codes. ``nodes`` overrides the single root node table.
    """
    market_dir = os.path.join(path, "market")
    os.makedirs(market_dir, exist_ok=True)
    events = events or []

    stock_ids = sorted({int(row[1]) for row in records} | {int(row[1]) for row in targets} |
                       {int(row["stock_id"]) for row in trades} |
                       {int(row["stock_id"]) for row in prices} |
                       {int(row["stock_id"]) for row in events if int(row["stock_id"]) != 0})
    nodes = nodes or [(1, 0, 1, 0, 100000.0, 0, b"PF:main", 0)]
    node_table = bytearray(b"".join(struct.pack(NODE_FMT, *node) for node in nodes))
    stock_codes = stock_codes or {}
    stock_table = b"".join(
        struct.pack(STOCK_FMT, stock_id,
                    str(stock_codes.get(stock_id, "SH%06d" % (599999 + stock_id))).encode(),
                    b"fixture stock")
        for stock_id in stock_ids)
    node_offset = HEADER_SIZE
    stock_offset = node_offset + len(node_table)

    all_dates = [int(row[0]) for row in records] + [int(item[0]) for item in nav]
    header = bytearray(HEADER_SIZE)
    struct.pack_into(HEADER_FMT, header, 0, HEADER_MAGIC, 2, b"fixture-hikyuu",
                     run_id.encode(), params_hash.encode(), b"fixture-data",
                     min(all_dates), max(all_dates), 0, 1, node_offset, len(node_table), len(nodes),
                     stock_offset, len(stock_table), len(stock_ids), len(records), 1)
    with open(os.path.join(path, "decision_ledger.header"), "wb") as f:
        f.write(header)
        f.write(node_table)
        f.write(stock_table)

    rows = np.array(records, dtype=DECISION_DTYPE)
    with open(os.path.join(path, "decision_ledger.w0.000.chunk"), "wb") as f:
        f.write(struct.pack(CHUNK_HEADER_FMT, CHUNK_MAGIC, 0, 0, 0, len(rows), 0))
        f.write(rows.tobytes())

    target_header = bytearray(TARGET_HEADER_SIZE)
    struct.pack_into(TARGET_HEADER_FMT, target_header, 0, TARGET_MAGIC, 1, 0,
                     int(nav[0][0]), len(targets), 0, 0)
    with open(os.path.join(path, "target_position.w0.bin"), "wb") as f:
        f.write(target_header)
        f.write(np.array(targets, dtype=TARGET_DTYPE).tobytes())

    with open(os.path.join(path, "trade_list.csv"), "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["date", "sys_sn", "node_id", "stock_id",
                                               "side", "qty", "price", "cost"])
        writer.writeheader()
        writer.writerows(trades)
    with open(os.path.join(market_dir, "prices.csv"), "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["date", "stock_id", "price"])
        writer.writeheader()
        writer.writerows(prices)
    with open(os.path.join(market_dir, "nav.csv"), "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["date", "nav"])
        writer.writeheader()
        for date, value in nav:
            writer.writerow({"date": date, "nav": value})
    if events:
        # Legacy fixtures keep five columns; typed events use the optional kind column.
        columns = ["date", "stock_id", "side", "qty_change", "cash"]
        if any("kind" in event for event in events):
            columns.append("kind")
        with open(os.path.join(market_dir, "account_events.csv"), "w", newline="",
                  encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=columns)
            writer.writeheader()
            writer.writerows(events)
    with open(os.path.join(path, "params.json"), "w", encoding="utf-8") as f:
        json.dump({"hash": params_hash, "nest_mode": 0, "fixture": True}, f)
    return path


def write_factor_input(path, dates, stocks, exposures, benchmark, market_cap=None):
    """Write the factor segment input: three required products plus the optional market cap."""
    os.makedirs(path, exist_ok=True)
    with open(os.path.join(path, "factors.csv"), "w", encoding="utf-8", newline="\n") as f:
        f.write("factor_id,name\n1,A\n2,B\n")
    with open(os.path.join(path, "exposures.bin"), "wb") as f:
        for date in dates:
            for stock in stocks:
                for factor_id in (1, 2):
                    # 24B record: date | stock_id | factor_id | reserved(2) | reserved(4) | value
                    f.write(struct.pack("<IIHHId", date, stock, factor_id, 0, 0,
                                        exposures[factor_id][stock]))
    with open(os.path.join(path, "benchmark_weights.bin"), "wb") as f:
        for date in dates:
            for stock in stocks:
                f.write(struct.pack("<IId", date, stock, benchmark[stock]))
    if market_cap:
        with open(os.path.join(path, "market_cap.bin"), "wb") as f:
            for date in dates:
                for stock in stocks:
                    f.write(struct.pack("<IId", date, stock, market_cap[stock]))


def generate_factor_fixture(path: str) -> str:
    """A flat 100% target against a five-name benchmark, plus the analytic factor golden."""
    os.makedirs(path, exist_ok=True)
    dates = [1, 2, 3]
    stocks = [1, 2, 3, 4, 5]
    price = {
        1: [10.0, 10.5, 10.2],
        2: [20.0, 20.4, 20.6],
        3: [40.0, 40.8, 41.2],
        4: [5.0, 5.05, 5.1],
        5: [8.0, 8.16, 8.08],
    }
    # The target is fully filled on the first day, so the execution segment is empty and the
    # factor segment alone has to reproduce the account excess
    records = [(1, 1, 1, 1000, 1000, 100000, 100000, 5, 0, 0, 1, 7, 0, 1)]
    targets = [(1, 1, 1, 1000, 0, 1, 1, 2, 0)]
    trades = [{"date": 1, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
               "qty": 1000, "price": 10.0, "cost": 0.0}]
    prices = [{"date": dates[i], "stock_id": stock, "price": price[stock][i]}
              for i in range(len(dates)) for stock in stocks]
    nav = [(1, 100000.0), (2, 100500.0), (3, 100200.0)]
    write_run(path, records, targets, trades, prices, nav, run_id="fixture-factor")

    exposures = {1: {1: 1.0, 2: 0.0, 3: 1.0, 4: -1.0, 5: 0.0},
                 2: {1: 0.0, 2: 1.0, 3: 1.0, 4: 0.0, 5: -1.0}}
    benchmark = {stock: 0.2 for stock in stocks}
    # √market cap are 10/20/30/40/50, so the WLS weights are chosen by the fixture itself
    market_cap = {1: 100.0, 2: 400.0, 3: 900.0, 4: 1600.0, 5: 2500.0}
    write_factor_input(os.path.join(path, "factor_input"), dates, stocks, exposures, benchmark,
                       market_cap)

    # Independent analytic computation with numpy (not the engine) for the frozen golden
    factor_ids = [0, 1, 2]
    factor_names = {0: "MARKET", 1: "A", 2: "B"}
    period = []
    pooled = []
    for i in range(1, len(dates)):
        returns = np.array([price[s][i] / price[s][i - 1] - 1.0 for s in stocks], dtype=float)
        columns = [np.ones(len(stocks))]
        columns.append(np.array([exposures[1][s] for s in stocks], dtype=float))
        columns.append(np.array([exposures[2][s] for s in stocks], dtype=float))
        matrix = np.stack(columns, axis=1)
        # WLS: the weight is √market cap, so each equation is scaled by √weight
        row_scale = np.sqrt(np.sqrt(np.array([market_cap[s] for s in stocks], dtype=float)))
        coef, _, _, _ = np.linalg.lstsq(matrix * row_scale[:, None], returns * row_scale,
                                        rcond=None)
        residual = returns - matrix @ coef
        pooled.extend(matrix[:, 1:].tolist())
        value = nav[i - 1][1]
        weight_p = {1: 1000.0 * price[1][i - 1] / value}
        weight_b = dict(benchmark)
        rp = sum(weight_p[s] * (price[s][i] / price[s][i - 1] - 1.0) for s in weight_p)
        rb = sum(weight_b[s] * (price[s][i] / price[s][i - 1] - 1.0) for s in weight_b)
        specific = sum((weight_p.get(s, 0.0) - weight_b[s]) * residual[stocks.index(s)]
                       for s in stocks)
        exposure_diff = {
            0: sum(weight_p.values()) - sum(weight_b.values()),
            1: sum(weight_p.get(s, 0.0) * exposures[1][s] for s in stocks) -
            sum(weight_b[s] * exposures[1][s] for s in stocks),
            2: sum(weight_p.get(s, 0.0) * exposures[2][s] for s in stocks) -
            sum(weight_b[s] * exposures[2][s] for s in stocks),
        }
        contribution = {k: exposure_diff[k] * coef[k] for k in factor_ids}
        period.append((rp, rb, contribution, specific, exposure_diff))

    def carino(rp, rb):
        diff = rp - rb
        return (np.log1p(rp) - np.log1p(rb)) / diff if abs(diff) >= 1e-12 else 1.0 / (1.0 + rp)

    gp = float(np.prod([1.0 + item[0] for item in period]))
    gb = float(np.prod([1.0 + item[1] for item in period]))
    interval_k = carino(gp - 1.0, gb - 1.0)
    linked = {k: 0.0 for k in factor_ids}
    specific_sum = 0.0
    for rp, rb, contribution, specific, _ in period:
        scale = carino(rp, rb) / interval_k
        for k in factor_ids:
            linked[k] += scale * contribution[k]
        specific_sum += scale * specific
    actual = nav[-1][1] / nav[0][1] - 1.0 - (gb - 1.0)
    factor_sum = sum(linked.values())
    residual = actual - (factor_sum + specific_sum)

    # Collinearity diagnostics on the pooled cross-sections: the gate follows the weighted
    # exposure matrix the regression solves (VIF = diag of its inverse), the raw matrix is kept
    # as the descriptive view, threshold 5 as in the design
    pooled_array = np.array(pooled)
    weights = np.tile(np.sqrt(np.array([market_cap[s] for s in stocks], dtype=float)),
                      len(dates) - 1)

    def weighted_corr(values, row_weights):
        mean = (row_weights[:, None] * values).sum(axis=0) / row_weights.sum()
        centered = values - mean
        cov = (row_weights[:, None] * centered).T @ centered / row_weights.sum()
        sd = np.sqrt(np.diag(cov))
        return cov / np.outer(sd, sd)

    correlation = weighted_corr(pooled_array, weights)
    correlation_raw = np.corrcoef(pooled_array, rowvar=False)
    vif = np.diag(np.linalg.inv(correlation))
    vif_max = float(vif.max())
    collinear = bool(vif_max > 5.0)

    golden = {
        "caveats": ["gap_attribution=cause_chain"],
        "exec_rows": [],
        "execution_loss": 0.0,
        "actual_excess": actual,
        "factor_contribution": factor_sum,
        "specific_return": specific_sum,
        "residual": residual,
        "factor_rows": [
            {"contribution": linked[k], "exposure": period[0][4][k],
             "factor_id": k, "factor_name": factor_names[k], "node_id": 0}
            for k in factor_ids
        ],
        "factor_diagnostics": {
            "collinear": collinear,
            "vif_max": vif_max,
            "weighting": "wls",
            "factor_names": [factor_names[1], factor_names[2]],
            "vif": [float(value) for value in vif],
            "correlation": correlation.tolist(),
            "correlation_raw": correlation_raw.tolist(),
        },
        "gates": {"G1": True, "G2a": True, "G2b": True, "G3": True},
        "run_id": "fixture-factor",
    }
    golden_dir = os.path.join(path, "golden")
    os.makedirs(golden_dir, exist_ok=True)
    with open(os.path.join(golden_dir, "summary.json"), "w", encoding="utf-8",
              newline="\n") as f:
        json.dump(golden, f, indent=2)
        f.write("\n")
    return path


def generate_fixture(path: str) -> str:
    """The shared fixture: one 800-share buy whose fee is 10 and whose slippage is 40."""
    os.makedirs(path, exist_ok=True)
    # records: (date, stock, sys, qty_in, qty_out, price_in, price_out, event, reason,
    #           flags, node, part, layer, intent)
    records = [
        (1, 1, 1, 1000, 800, 100000, 100000, 2, 2, 0, 1, 5, 0, 1),
        (2, 1, 1, 800, 800, 100000, 100500, 5, 0, 0, 1, 7, 0, 1),
    ]
    # targets: (date, stock, sys, qty_long, qty_short, node, trigger, source, flags)
    targets = [(1, 1, 1, 1000, 0, 1, 1, 2, 0)]
    # trade_list carries the real fill price and the fee: a live run writes realPrice
    # into both trade_list and the FILL record, so 10.05 fills at a 10.0 close slippage
    # 40.0 = 800 * (10.05 - 10.0) and the fee joins the same row
    trades = [{"date": 2, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
               "qty": 800, "price": 10.05, "cost": 10.0}]
    prices = [{"date": 1, "stock_id": 1, "price": 10.0},
              {"date": 2, "stock_id": 1, "price": 10.0},
              {"date": 3, "stock_id": 1, "price": 10.5}]
    nav = [(1, 100000.0), (2, 99950.0), (3, 100350.0)]
    write_run(path, records, targets, trades, prices, nav, run_id="fixture-run")

    # Analytic golden, derived by hand from the numbers above.
    # nav: nav(1)=100000 anchor; the date-2 buy pays 800*10.05 cash plus a 10 fee, so
    # nav(2)=100000-8040-10+8000=99950; nav(3)=99950 + 800*(10.5-10.0)=100350
    # The period denominators follow the NAV recursion Vpre[t-1] = Σ q_act·p + cash = nav[t-1]
    # (the post-close net assets); the trade costs are a term of L, never added back to Vpre
    first_denom = 100000.0
    second_denom = 99950.0
    # The cut of the date-2 fill and its friction both belong to the (1, 2] period: the
    # post-close NAV already carries them, so the (2, 3] period sees the pure price move.
    # The date-1 gap of 1000 shares loses nothing (dp = 0) and the gap shrinks to the
    # 200 withheld shares on date 2, which keeps the cut as its cause
    friction_contribution = -50.0 / first_denom
    second_contribution = -100.0 / second_denom
    # Every row carries the run-local stock id and the market code resolved from the header
    stock_id, market_code = 1, "SH600000"
    # The 200 shares the max-position cut withheld stay missing on date 2 as well: a gap which
    # did not grow keeps the cause of the day it appeared, so both periods land on the cut row
    golden = {
        # The day-1 gap of 1000 splits into the cut 200 and 800 shares whose fill only
        # arrives on date 2 without a delay record: the unexplained part stays visible
        "caveats": ["unallocated_gap", "gap_attribution=cause_chain",
                    "factor_segment=unavailable"],
        "exec_rows": [
            {"event": 2, "loss": second_contribution,
             "market_code": market_code, "node_id": 1, "part": 5, "side": 0,
             "stock_id": stock_id, "sys_sn": 1},
            {"event": 5, "loss": -40.0 / first_denom, "market_code": market_code,
             "node_id": 1, "part": 7, "side": 0, "stock_id": stock_id, "sys_sn": 1},
            {"event": 5, "loss": -10.0 / first_denom, "market_code": market_code,
             "node_id": 1, "part": 11, "side": 0, "stock_id": stock_id, "sys_sn": 1},
        ],
        "execution_loss": friction_contribution + second_contribution,
        "gates": {"G1": True, "G2a": True, "G2b": False, "G3": False},
        "run_id": "fixture-run",
    }
    lines = ["{", '  "caveats": [']
    for index, caveat in enumerate(golden["caveats"]):
        comma = "," if index + 1 < len(golden["caveats"]) else ""
        lines.append(f'    "{caveat}"{comma}')
    lines.extend(["  ],", '  "exec_rows": ['])
    for index, row in enumerate(golden["exec_rows"]):
        lines.extend(["    {", f'      "event": {row["event"]},',
                      f'      "loss": {row["loss"]:.12f},',
                      f'      "market_code": "{row["market_code"]}",',
                      f'      "node_id": {row["node_id"]},',
                      f'      "part": {row["part"]},',
                      f'      "side": {row["side"]},',
                      f'      "stock_id": {row["stock_id"]},',
                      f'      "sys_sn": {row["sys_sn"]}', "    }"])
        if index + 1 < len(golden["exec_rows"]):
            lines[-1] += ","
    lines.extend(["  ],", f'  "execution_loss": {golden["execution_loss"]:.12f},',
                  '  "gates": {'])
    gates = golden["gates"]
    for index, (name, passed) in enumerate(gates.items()):
        comma = "," if index + 1 < len(gates) else ""
        lines.append(f'    "{name}": {str(passed).lower()}{comma}')
    lines.extend(["  },", f'  "run_id": "{golden["run_id"]}"', "}", ""])
    golden_dir = os.path.join(path, "golden")
    os.makedirs(golden_dir, exist_ok=True)
    with open(os.path.join(golden_dir, "summary.json"), "w", encoding="utf-8",
              newline="\n") as f:
        f.write("\n".join(lines))
    return path


CONTEXT_MAGIC = b"HKUTXG01"
CONTEXT_VERSION = 1
CONTEXT_HEADER_SIZE = 64


def write_trade_context(path, stock_rules, cost_name="TC_FixedA", commission=0.0003,
                        lowest_commission=5.0, stamptax=0.0005, transferfee=0.00001,
                        precision=2, af_contexts=(), writer_id=0):
    """Write trade_context.w{n}.bin: the trim re-run rules of one writer.

    ``stock_rules`` maps the run-local stock id to ``(lot, unit, precision, type)``; the payload
    layout mirrors DecisionLedgerWriter::writeContext (24B per stock, 64B per AF context row).
    """
    payload = bytearray()
    payload += cost_name.encode()
    payload += struct.pack("<dddd", commission, lowest_commission, stamptax, transferfee)
    for stock_id in sorted(stock_rules):
        lot, unit, stock_precision, stock_type = stock_rules[stock_id]
        payload += struct.pack("<II", stock_id, lot)
        payload += struct.pack("<d", unit)
        payload += struct.pack("<iI", stock_precision, stock_type)
    for row in af_contexts:
        # date | node_id | sys_sn | six doubles: quota/weight/score/total_return/cash/assets
        payload += struct.pack("<IIQ6d", *row)

    header = bytearray(CONTEXT_HEADER_SIZE)
    crc = zlib.crc32(bytes(payload)) & 0xFFFFFFFF
    struct.pack_into("<8sIIIIIiI", header, 0, CONTEXT_MAGIC, CONTEXT_VERSION, writer_id,
                     len(stock_rules), len(af_contexts), len(cost_name), precision, crc)
    with open(os.path.join(path, "trade_context.w%d.bin" % writer_id), "wb") as f:
        f.write(header)
        f.write(payload)


def generate_chain_fixture(path: str) -> str:
    """A five-name benchmark like the factor fixture, but the stock-1 target only fills partly:
    a lot round (350 -> 300) and a cash cut (300 -> 200) on the request day, then two fills, so
    the PASS pack carries non-null ``part_stability`` and ``loss_tiers``."""
    os.makedirs(path, exist_ok=True)
    dates = [1, 2, 3]
    stocks = [1, 2, 3, 4, 5]
    price = {
        1: [10.0, 10.5, 10.2],
        2: [20.0, 20.4, 20.6],
        3: [40.0, 40.8, 41.2],
        4: [5.0, 5.05, 5.1],
        5: [8.0, 8.16, 8.08],
    }
    # init_cash 2200: 300 shares @10 overshoot the books (needCash > 2200) while 200 fits, so the
    # cash cut lands between the lot round and the fills
    records = [
        (1, 1, 1, 350, 300, 100000, 100000, 3, 3, 0, 1, 11, 0, 1),
        (1, 1, 1, 300, 200, 100000, 100000, 2, 1, 0, 1, 5, 0, 1),
        (2, 1, 1, 200, 100, 100000, 100000, 5, 0, 0, 1, 7, 0, 1),
        (3, 1, 1, 100, 100, 100000, 100000, 5, 0, 0, 1, 7, 0, 1),
    ]
    targets = [(1, 1, 1, 300, 0, 1, 0, 2, 0)]
    trades = [
        {"date": 2, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
         "qty": 100, "price": 10.0, "cost": 0.0},
        {"date": 3, "sys_sn": 1, "node_id": 1, "stock_id": 1, "side": 0,
         "qty": 100, "price": 10.0, "cost": 0.0},
    ]
    prices = [{"date": dates[i], "stock_id": stock, "price": price[stock][i]}
              for i in range(len(dates)) for stock in stocks]
    # NAV follows the engine's G2a recursion: prev holdings marked day over day, plus the
    # fill deviation from the marking close (d2: 100x(10.5-10), d3: 100x(10.2-10.5)+100x(10.2-10))
    nav = [(1, 2200.0), (2, 2250.0), (3, 2240.0)]
    stock_codes = {1: "SH600000", 2: "SZ000001", 3: "SH600059", 4: "SH600616", 5: "SH000001"}
    write_run(path, records, targets, trades, prices, nav, run_id="fixture-chain",
              params_hash="chain-params", stock_codes=stock_codes,
              nodes=[(1, 0, 1, 0, 2200.0, 0, b"PF:chain", 0)])
    write_trade_context(
        path, {1: (100, 100.0, 2, 1)},
        cost_name="TC_FixedA", commission=0.0003, lowest_commission=5.0, stamptax=0.0005,
        transferfee=0.00001, precision=2)

    exposures = {1: {1: 1.0, 2: 0.0, 3: 1.0, 4: -1.0, 5: 0.0},
                 2: {1: 0.0, 2: 1.0, 3: 1.0, 4: 0.0, 5: -1.0}}
    benchmark = {stock: 0.2 for stock in stocks}
    market_cap = {1: 100.0, 2: 400.0, 3: 900.0, 4: 1600.0, 5: 2500.0}
    write_factor_input(os.path.join(path, "factor_input"), dates, stocks, exposures, benchmark,
                       market_cap)
    return path
