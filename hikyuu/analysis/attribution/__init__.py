"""Offline deterministic attribution.

The implementation ships with the attribution plugin: this module keeps the historical import
path and forwards to ``hikyuu_plugin.attribution``, which is the only import surface. ``hikyuu``
imports this module, so an absent plugin degrades to raising on first use instead of failing the
package import.
"""

_ERROR = ("hikyuu.analysis.attribution requires the hikyuu-plugin package "
          "(pip install hikyuu-plugin)")

try:
    # Re-exported by design: the module body never uses these names itself
    from hikyuu_plugin.attribution import (  # noqa: F401
        PART_UNALLOCATED, AttributionOptions, AttributionResult, DrillFilter, DrillResult, RunDiff,
        build_evidence_pack, build_evidence_pack_from_canonical, build_factor_input,
        compose_narrative_prompt, compute_attribution, diff_runs, drill, publish_narrative,
        render_personal_report, render_report, run_attribution, validate_narrative,
        write_evidence_pack, write_personal_report, write_report)
except ModuleNotFoundError as exc:
    # Only the missing plugin package degrades; a missing name or dependency is a real error
    if exc.name not in ("hikyuu_plugin", "hikyuu_plugin.attribution"):
        raise
    __all__ = []

    def __getattr__(name):
        # Probing raises on purpose: an absent plugin is a configuration error, not a soft
        # capability, and the message must name the package to install
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)
        raise ImportError(_ERROR)
else:
    __all__ = [
        "PART_UNALLOCATED",
        "AttributionOptions",
        "AttributionResult",
        "RunDiff",
        "DrillFilter",
        "DrillResult",
        "compute_attribution",
        "run_attribution",
        "drill",
        "diff_runs",
        "render_report",
        "write_report",
        "render_personal_report",
        "write_personal_report",
        "build_evidence_pack",
        "build_evidence_pack_from_canonical",
        "write_evidence_pack",
        "compose_narrative_prompt",
        "publish_narrative",
        "validate_narrative",
        "build_factor_input",
        "factor_input_main",
    ]


def factor_input_main(argv=None):
    """Console entry of ``hikyuu-factor-input``; keeps the module's own install hint."""
    try:
        from hikyuu_plugin.attribution import factor_input_main as _main
    except ModuleNotFoundError as exc:
        if exc.name not in ("hikyuu_plugin", "hikyuu_plugin.attribution"):
            raise
        raise ImportError(_ERROR) from exc
    return _main(argv)
