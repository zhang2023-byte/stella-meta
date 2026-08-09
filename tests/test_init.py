from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from _support import ROOT, load_script


init_script = load_script("init.py", "stella_meta_init")


class InitTest(unittest.TestCase):
    def test_init_generates_contract_deterministically(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "harness"
            result = init_script.initialize_project(
                target,
                project_source=ROOT / "assets/demo-hvs/project.json",
                initialize_git=False,
            )
            self.assertEqual(result["status"], "ready")
            first_schema = (target / "schema.json").read_bytes()
            first_rules = (target / "rules.md").read_bytes()
            second = init_script.initialize_project(target, initialize_git=False)
            self.assertEqual(second["status"], "ready")
            self.assertEqual((target / "schema.json").read_bytes(), first_schema)
            self.assertEqual((target / "rules.md").read_bytes(), first_rules)
            schema = json.loads(first_schema)
            self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
            self.assertTrue((target / "data/objects").is_dir())
            gitignore = (target / ".gitignore").read_text(encoding="utf-8")
            self.assertIn("sources/cache/**/source/", gitignore)
            self.assertNotIn("sources/cache/\n", gitignore)

    def test_empty_init_creates_blank_contract_and_stops(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "harness"
            result = init_script.initialize_project(target, initialize_git=False)
            self.assertEqual(result["status"], "needs_contract")
            self.assertTrue((target / "project.json").is_file())
            self.assertFalse((target / "schema.json").exists())

    def test_existing_different_contract_is_not_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "harness"
            target.mkdir()
            (target / "project.json").write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "different content"):
                init_script.initialize_project(
                    target,
                    project_source=ROOT / "assets/demo-hvs/project.json",
                    initialize_git=False,
                )


if __name__ == "__main__":
    unittest.main()
