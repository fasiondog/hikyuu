#!/usr/bin/python
# -*- coding: utf-8 -*-
"""公开侧归因冒烟测试。

详细用例、fixture 生成器与已录制的 run 数据已迁入插件仓（hku_plugin/plugin_attribution/test），
本文件只校验两件事：文档化入口确实存在且可导入；最小公开 API 回测产出的结果符合读取契约
（字段名与闸门对象，不断言任何具体数值）。
"""

import tempfile
import unittest

from hikyuu.analysis.attribution import _engine_available
from hikyuu.core import is_valid_license

# The python layer ships with hikyuu, but running it needs the engine plugin and a valid
# license. The bindings resolve the plugin on call, so probe the engine: a licensed
# install can predate the plugin dll.
_ATTRIBUTION_AVAILABLE = is_valid_license() and _engine_available()

if _ATTRIBUTION_AVAILABLE:
    from hikyuu.analysis.attribution import render_report, run_attribution


@unittest.skipUnless(_ATTRIBUTION_AVAILABLE,
                     "attribution plugin is not installed or license is invalid")
class AttributionSmokeTestCase(unittest.TestCase):
    """a minimal decision-ledger run computed through the public API"""

    EXEC_ROW_FIELDS = ("stock_id", "market_code", "sys_sn", "node_id", "part", "event",
                       "reason", "side", "loss")

    def test_minimal_run_exposes_the_contract(self):
        from hikyuu import (CLOSE, MA, MM_FixedCount, SG_Cross, SP_FixedPercent,
                            ST_FixedPercent, SYS_Simple, crtTM, Datetime, Query)
        from hikyuu.test.test_init import sm

        stk = sm["sh600000"]
        q = Query(Datetime(20100101), Datetime(20110331))
        with tempfile.TemporaryDirectory(prefix="hikyuu_attr_smoke_") as run_dir:
            my_sys = SYS_Simple(tm=crtTM(Datetime(201001010000), 15000),
                                sg=SG_Cross(MA(CLOSE(), n=5), MA(CLOSE(), n=20)),
                                mm=MM_FixedCount(800),
                                st=ST_FixedPercent(0.05),
                                sp=SP_FixedPercent(0.001))
            my_sys.set_param("decision_ledger_dir", run_dir)
            my_sys.run(stk.get_kdata(q))

            result = run_attribution(run_dir)

        # without a factor_input only the execution segment is produced: the factor
        # fields are None, never 0, and the run cannot claim closure
        self.assertFalse(result.closed)
        self.assertIsNone(result.actual_excess)
        self.assertIsNone(result.factor_contribution)
        self.assertIsNone(result.specific_return)
        self.assertIsNone(result.residual)

        self.assertTrue(result.exec_rows)
        for row in result.exec_rows:
            for name in self.EXEC_ROW_FIELDS:
                self.assertTrue(hasattr(row, name), name)

        self.assertTrue(result.gates)
        for gate in result.gates.values():
            self.assertTrue(hasattr(gate, "passed"))
            self.assertTrue(hasattr(gate, "reason"))

        self.assertIsInstance(result.caveats, (list, tuple))
        self.assertTrue(all(isinstance(c, str) for c in result.caveats))

        report = render_report(result)
        self.assertIsInstance(report, str)
        self.assertTrue(report.strip())

    def test_compose_narrative_prompt_fills_the_pack(self):
        # The template ships inside the plugin; the python side only serializes the pack and
        # forwards it, so the contract here is: the pack JSON is filled in and lang is checked
        from hikyuu.analysis.attribution import compose_narrative_prompt

        pack = {"gates": {"verdict": "PASS"}, "headline": {"excess": 0.1}}
        zh = compose_narrative_prompt(pack)
        en = compose_narrative_prompt(pack, lang="en")
        for prompt in (zh, en):
            self.assertIsInstance(prompt, str)
            self.assertIn('"gates"', prompt)
            self.assertNotIn("{{PACK_JSON}}", prompt)
        self.assertNotEqual(zh, en)
        with self.assertRaises(ValueError):
            compose_narrative_prompt(pack, lang="fr")


class AttributionImportSurfaceTestCase(unittest.TestCase):
    """the module re-exports the documented entries, so `import *` reaches them"""

    def test_all_exposes_the_documented_entries(self):
        import hikyuu.analysis.attribution as attrib

        for name in ("run_attribution", "compute_attribution", "drill", "diff_runs",
                     "render_report", "render_personal_report", "write_report",
                     "write_personal_report", "build_evidence_pack",
                     "build_evidence_pack_from_canonical", "write_evidence_pack",
                     "validate_narrative", "compose_narrative_prompt", "publish_narrative",
                     "build_factor_input"):
            self.assertIn(name, attrib.__all__)
            self.assertTrue(hasattr(attrib, name), name)

    def test_all_has_no_missing_name(self):
        import hikyuu.analysis.attribution as attrib

        for name in attrib.__all__:
            self.assertTrue(hasattr(attrib, name), name)


def suite():
    suite = unittest.TestSuite()
    suite.addTests(unittest.TestLoader().loadTestsFromTestCase(AttributionImportSurfaceTestCase))
    suite.addTests(unittest.TestLoader().loadTestsFromTestCase(AttributionSmokeTestCase))
    return suite


if __name__ == "__main__":
    unittest.TextTestRunner(verbosity=2).run(suite())
