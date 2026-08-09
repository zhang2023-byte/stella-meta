from __future__ import annotations

import unittest

from _support import ROOT


class SkillStructureTest(unittest.TestCase):
    def test_skill_has_portable_minimal_frontmatter(self) -> None:
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        parts = text.split("---", 2)
        self.assertEqual(parts[0], "")
        fields = [line.split(":", 1)[0] for line in parts[1].strip().splitlines()]
        self.assertEqual(fields, ["name", "description"])
        self.assertIn("name: stella-meta", parts[1])
        self.assertLess(len(text.splitlines()), 500)
        self.assertFalse((ROOT / "agents" / "openai.yaml").exists())

    def test_references_and_scripts_exist(self) -> None:
        for relative in (
            "scripts/init.py",
            "scripts/fetch.py",
            "scripts/prepare.py",
            "scripts/check.py",
            "scripts/score.py",
            "references/problem-contract.md",
            "references/experiment-protocol.md",
            "references/benchmark.md",
            "references/instructor-runbook.zh-CN.md",
        ):
            self.assertTrue((ROOT / relative).is_file(), relative)

    def test_blank_template_has_no_domain_seed(self) -> None:
        text = (ROOT / "assets/blank-project/project.json").read_text(encoding="utf-8").lower()
        for forbidden in ("hvs", "star", "velocity", "astronomy", "material"):
            self.assertNotIn(forbidden, text)

    def test_scripts_do_not_import_production_stella(self) -> None:
        for path in (ROOT / "scripts").glob("*.py"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("from stella", text)
            self.assertNotIn("import stella", text)


if __name__ == "__main__":
    unittest.main()
