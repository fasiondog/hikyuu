"""Offline deterministic attribution import surface.

The engine is the C++ ``attribution`` plugin, resolved by ``hikyuu.core`` through ``StockManager``
on call; the pybind bindings under ``hikyuu_pywrap/plugin`` expose the whole API. This module
re-exports that contract and keeps only what must stay python-side: the MultiFactor duck adapter,
the ``hikyuu-factor-input`` CLI, and the narrative prompt with its publish gate. An absent plugin
fails on first use, not on import.
"""


import json
from typing import Any, Callable, Dict, Optional

from hikyuu.core import (  # noqa: F401
    PART_UNALLOCATED,
    AttributionOptions,
    AttributionResult,
    DrillFilter,
    DrillResult,
    ExecAttributionRow,
    FactorAttributionRow,
    FactorDiagnostics,
    GateResult,
    LossTiers,
    NodePartRow,
    ParamChange,
    PartStability,
    PartStabilityRow,
    PathAttributionRow,
    RebalanceBatchRow,
    RiskAttributionRow,
    RunDiff,
    SpecificAttributionRow,
    TradeChange,
    build_evidence_pack,
    build_evidence_pack_from_canonical,
    compute_attribution,
    diff_runs,
    drill,
    render_personal_report,
    render_report,
    run_attribution,
    validate_narrative,
    write_evidence_pack,
    write_personal_report,
    write_report,
)


__all__ = [
    "PART_UNALLOCATED",
    "AttributionOptions",
    "AttributionResult",
    "DrillFilter",
    "run_attribution",
    "drill",
    "diff_runs",
    "build_factor_input",
]


def _engine_available():
    """True when the attribution plugin is installed (the license is checked apart)."""
    # A licensed install can predate the plugin dll: probe with an empty run. The engine
    # rejects it with RuntimeError, a missing plugin raises HKUException from hikyuu.core,
    # and an invalid license returns an empty result instead of raising.
    try:
        compute_attribution(AttributionOptions())
    except RuntimeError:
        return True
    except Exception:
        return False
    return False


# Narrative publishing: prompt assembly and the publish gate
_PROMPT_ZH = """你是归因报告的讲解员，不是分析师。下面 <pack> 是唯一事实来源；读者是
会看收益、知道买卖和仓位、但没学过归因的普通人。

目标：读完正文，他能答出三件事——比基准多赚还是少赚、主要靠什么、
交易拖了多少后腿且最该先查哪一件。

规则：
1. 只写六节，顺序固定：一句话结论 / 钱从哪来 / 交易拖后腿了吗 /
   最值得先查 / 现在不能给的建议 / 证据附录。
2. 正文说人话：不写 pp、因子、特质、暴露、缺口、闭合、闸门、MM、AF；
   必须用时，第一次出现加一句括号解释。q 只写“估算 / 分摊 / 假设”，
   不写 q=E/A/S。
3. 正文最多 8 个不同数值，其余进证据附录；数字**首次引用**时所在句内加 [ref]
   （同一数字重复引用不必再带；设计样例\"先看这 12 笔\"即按此口径），
   一句多个数字按出现顺序写 [e1][e4]。附录每行必须带 q 和 ref。
4. 只能引用 pack 原值；不得重算、外推、四舍五入。8.06 不能写成 8.1。
5. q=E 必须写“估算”，q=A 写“分摊”，q=S 写“假设”，q=M 可不写。
6. 建议必须引用 drill；没有 drill，不得从聚合数推出“去调资金/仓位/分配”。
7. 如果 gates.verdict 不是 PASS，只写“为什么不能用”和“还能查什么”，
   不写结论、排名、建议，不引用任何损益数字。
8. 正文不超过 350 字（不含附录）；用“你”，不写“本报告 / 综上所述 /
   建议关注”。

<pack>
{{PACK_JSON}}
</pack>"""

_PROMPT_EN = """You are the narrator of the attribution report, not an analyst. The <pack> below is
the only source of truth; the reader understands returns, orders and positions, but has never
studied attribution.

Goal: after reading the body, the reader can answer three things — did we beat the benchmark,
what carried it, how much trading dragged and what to check first.

Rules:
1. Write exactly six sections in a fixed order: one-sentence conclusion / where the money came
   from / did trading drag / what to check first / suggestions we cannot give yet / evidence
   appendix.
2. Plain language in the body: no pp, factor, specific, exposure, gap, closure, gate, MM, AF;
   when unavoidable, explain in a bracketed aside on first use. Write estimates / allocated /
   assumed instead of q=E/A/S.
3. At most 8 distinct numbers in the body, the rest go to the appendix; a number carries [ref]
   in the sentence quoting it for the first time (repeats are exempt); several numbers in one
   sentence are written in order, e.g. [e1][e4]. Every appendix row carries q and ref.
4. Quote pack values only; no recomputing, extrapolating or rounding. 8.06 must not become 8.1.
5. q=E must be phrased as an estimate, q=A as allocated, q=S as assumed, q=M may stay unwritten.
6. Every suggestion must cite a drill; without one, do not derive fund/position/allocation
   changes from aggregate numbers.
7. If gates.verdict is not PASS, write only "why it is unusable" and "what can still be
   checked"; no conclusions, rankings, suggestions, or any P&L number.
8. The body is within 350 words (appendix excluded); address the reader as "you"; never write
   "this report" or "in summary".

<pack>
{{PACK_JSON}}
</pack>"""


def compose_narrative_prompt(pack: Dict[str, Any], lang: str = "zh") -> str:
    """Build the narrative prompt: rules first, gates and numbers last."""
    if lang not in ("zh", "en"):
        raise ValueError("compose_narrative_prompt: lang must be zh or en")
    template = _PROMPT_ZH if lang == "zh" else _PROMPT_EN
    return template.replace("{{PACK_JSON}}", json.dumps(pack, ensure_ascii=False, indent=2))


def publish_narrative(pack: Dict[str, Any],
                      narrative: Optional[str] = None,
                      narrator: Optional[Callable[[Dict[str, Any]], str]] = None,
                      lang: str = "auto") -> Dict[str, Any]:
    """Validate an AI narrative against its pack; only a PASS verdict gets published.

    Returns ``{published, verdict, lang, reasons, narrative, prompt, fallback}``; when
    ``published`` is false the caller must fall back to the human report instead. A
    non-string ``narrative`` is recorded as ``ERROR``. When both ``narrative`` and
    ``narrator`` are given, ``narrative`` wins. ``lang`` is the prompt language before
    validation (auto resolves to zh) and the detected narrative language once the
    validator has run. A pack without ``gates.verdict`` raises ``RuntimeError`` (as
    ``validate_narrative`` does); an invalid ``lang`` raises ``ValueError``.
    """
    if lang not in ("auto", "zh", "en"):
        raise ValueError("publish_narrative: lang must be auto, zh or en")
    gates = pack.get("gates") if isinstance(pack, dict) else None
    if not isinstance(gates, dict) or "verdict" not in gates:
        raise RuntimeError("publish_narrative: pack has no gates.verdict")
    prompt_lang = "zh" if lang == "auto" else lang

    result: Dict[str, Any] = {
        "published": False,
        "verdict": "NO_NARRATIVE",
        "lang": prompt_lang,
        "reasons": [],
        "narrative": None,
        "prompt": compose_narrative_prompt(pack, prompt_lang),
        "fallback": "human_report",
    }
    if narrative is not None and not isinstance(narrative, str):
        result["verdict"] = "ERROR"
        result["reasons"] = [{"check": 0, "detail": "narrative is not a string"}]
        return result
    if narrative is None:
        if narrator is None:
            return result
        try:
            narrative = narrator(pack)
        except Exception as exc:
            result["verdict"] = "ERROR"
            result["reasons"] = [{"check": 0, "detail": f"narrator failed: {exc}"}]
            return result
        if not isinstance(narrative, str):
            result["verdict"] = "ERROR"
            result["reasons"] = [{"check": 0, "detail": "narrator returned a non-string"}]
            return result

    verdict = validate_narrative(narrative, pack, lang)
    result["verdict"] = verdict["verdict"]
    result["lang"] = verdict["lang"]
    result["reasons"] = verdict["reasons"]
    result["narrative"] = narrative
    result["published"] = verdict["verdict"] == "PASS"
    return result


# Factor input: the MultiFactor adapter and the CLI entry
def _core(call):
    """Keep the public API's ValueError contract around C++ runtime_error."""
    try:
        return call()
    except RuntimeError as exc:
        raise ValueError(str(exc)) from None


def write_factor_input(path, dates, stock_codes, factor_names, exposures, benchmark_weights,
                       market_cap=None):
    """Write the three required products plus the optional market cap through the C++ core."""
    import hikyuu.core as core

    _core(lambda: core.write_factor_input(str(path), dates, stock_codes, factor_names,
                                          exposures, benchmark_weights, market_cap))


def _duck_factor_names(mf):
    factorset = mf.get_ref_factorset()
    factors = factorset.get_factors()
    names = []
    for factor in factors:
        name = getattr(factor, "name", None)
        if callable(name):
            name = name()
        name = str(name).strip()
        if not name:
            raise ValueError("factor has an empty name")
        if "," in name or "\n" in name or "\r" in name:
            raise ValueError("factor name must not contain comma or newline: {!r}".format(name))
        names.append(name)
    if not names or len(set(names)) != len(names):
        raise ValueError("the MultiFactor has duplicated or no factor")
    return names


def _build_duck_factor_input(mf, run_dir, out_dir, benchmark_weights, dates, market_cap,
                             factor_names):
    """Adapter for a Python-defined MultiFactor-like object.

    The object owns its calculation; the C++ core still performs the run-id mapping, validation
    and binary writing.
    """
    import hikyuu.core as core

    mf.get_all_scores()
    mf_dates = list(mf.get_datetime_list())
    if not mf_dates:
        raise ValueError("MultiFactor has no reference date")
    requested = list(dates) if dates is not None else mf_dates
    if any(day not in mf_dates for day in requested):
        raise ValueError("dates not in MultiFactor")

    stocks = mf.get_stock_list()
    codes = [str(stock.market_code).upper() for stock in stocks]
    if len(set(codes)) != len(codes):
        raise ValueError("duplicated market code in MultiFactor stock list")
    names = list(factor_names) if factor_names is not None else _duck_factor_names(mf)
    src = mf.get_all_src_factors()
    if len(src) != len(stocks):
        raise ValueError("get_all_src_factors returned {} stocks, expected {}"
                         .format(len(src), len(stocks)))

    date_index = {day: i for i, day in enumerate(mf_dates)}
    exposures = {}
    for si, code in enumerate(codes):
        if len(src[si]) != len(names):
            raise ValueError("stock {} has {} factors, expected {}"
                             .format(code, len(src[si]), len(names)))
        exposures[code] = [
            [float(src[si][fi][date_index[day]]) for day in requested]
            for fi in range(len(names))
        ]
    return _core(lambda: core.build_factor_input_from_raw(
        str(run_dir), str(out_dir), requested, codes, names, exposures, benchmark_weights,
        market_cap))


def build_factor_input(mf, run_dir, out_dir, benchmark_weights=None, dates=None, market_cap=None,
                       factor_names=None, benchmark_block=None):
    """Build ``out_dir`` from a configured MultiFactor and a run directory.

    ``benchmark_block`` is a current static Block (e.g. ``sm.get_block("指数板块", "沪深300")``):
    its constituents are registered in the run stock table and, without explicit weights, equally
    weighted. The C++ ``MultiFactorBase`` path is canonical; a Python-defined MultiFactor-like
    object goes through the thin raw adapter.
    """
    import hikyuu.core as core

    weighting = None
    if benchmark_block is not None:
        codes = [str(stock.market_code) for stock in benchmark_block.get_stock_list()]
        if not codes:
            raise ValueError("benchmark block is empty")
        _core(lambda: core.run_stock_codes(str(run_dir), codes))
        if benchmark_weights is None:
            benchmark_weights = {code: 1.0 / len(codes) for code in codes}
            weighting = "equal"
        else:
            weighting = "provided"

    if benchmark_weights is None:
        raise ValueError("benchmark_weights or benchmark_block is required")
    if isinstance(mf, core.MultiFactorBase):
        result = _core(lambda: core.build_factor_input(
            mf, str(run_dir), str(out_dir), benchmark_weights, dates, market_cap, factor_names))
    else:
        result = _build_duck_factor_input(mf, run_dir, out_dir, benchmark_weights, dates,
                                          market_cap, factor_names)
    if weighting is not None:
        _core(lambda: core.write_benchmark_meta(str(out_dir), True, weighting))
    return result


def _load_factory(spec):
    """Resolve ``module:attr`` to a callable which builds a configured MultiFactor."""
    import importlib

    module_name, sep, attr_path = spec.partition(":")
    if not sep or not module_name or not attr_path:
        raise ValueError("--mf-factory must be module:attr")
    factory = importlib.import_module(module_name)
    for part in attr_path.split("."):
        factory = getattr(factory, part)
    if not callable(factory):
        raise ValueError("--mf-factory resolved to a non-callable: {}".format(spec))
    return factory


def factor_input_main(argv=None):
    """CLI entry: export factor_input from a real, preconfigured MultiFactor."""
    import argparse

    parser = argparse.ArgumentParser(prog="hikyuu-factor-input")
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--mf-factory", required=True, help="module:attr returning a MultiFactor")
    parser.add_argument("--dates", help="comma-separated yyyymmdd dates; default from the MF")
    parser.add_argument("--factor-names", help="comma-separated factor names; default from the MF")
    parser.add_argument("--benchmark-weights", help="JSON mapping of market code to weight")
    parser.add_argument("--benchmark-block", help="current static Block, e.g. 指数板块:沪深300")
    parser.add_argument("--market-cap", help="JSON mapping of market code to free-float cap")
    parser.add_argument("--config", help="hikyuu.ini; required for --benchmark-block in a fresh CLI")
    args = parser.parse_args(argv)

    def load_mapping(path):
        if not path:
            return None
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    dates = [int(item) for item in args.dates.split(",")] if args.dates else None
    factor_names = args.factor_names.split(",") if args.factor_names else None
    block = None
    if args.benchmark_block:
        import hikyuu as hk

        if args.config:
            hk.hikyuu_init(args.config)
        category, sep, name = args.benchmark_block.partition(":")
        if not sep or not category or not name:
            raise ValueError("--benchmark-block must be category:name")
        try:
            block = hk.sm.get_block(category, name)
        except Exception as err:
            if not args.config:
                raise ValueError("--benchmark-block needs --config to initialize the "
                                 "StockManager") from err
            raise ValueError("benchmark block not found: " + args.benchmark_block) from err
        if block.is_null() or block.empty():
            raise ValueError("benchmark block not found: " + args.benchmark_block)
    mf = _load_factory(args.mf_factory)()
    build_factor_input(mf, args.run_dir, args.out,
                       benchmark_weights=load_mapping(args.benchmark_weights),
                       dates=dates, market_cap=load_mapping(args.market_cap),
                       factor_names=factor_names, benchmark_block=block)
    return 0
