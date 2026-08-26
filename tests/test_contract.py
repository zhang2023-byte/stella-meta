from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

from _support import ROOT, generic_project, load_script, write_generic_project


common = load_script("_common.py", "stella_meta_common_contract")
build_contract = load_script("build_contract.py", "stella_meta_build_contract")
scaffold = load_script("scaffold.py", "stella_meta_scaffold")


class ContractTest(unittest.TestCase):
    def project(self) -> dict:
        return generic_project()

    def test_multiple_quantities_generate_two_deterministic_schemas(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_generic_project(root / "project.json")
            first = build_contract.generate_contract(root)
            snapshots = {name: (root / name).read_bytes() for name in first["generated"]}
            second = build_contract.generate_contract(root)
            self.assertEqual(first["quantities"], [
                "secondary_measurement",
                "reported_measurement",
                "quality_label",
            ])
            self.assertEqual(snapshots, {name: (root / name).read_bytes() for name in second["generated"]})
            basic = json.loads((root / "schema.basic.json").read_text(encoding="utf-8"))
            evidence = json.loads((root / "schema.evidence.json").read_text(encoding="utf-8"))
            self.assertNotIn("id_evidence", basic["$defs"]["object"]["required"])
            self.assertIn("id_evidence", evidence["$defs"]["object"]["required"])
            quantities = evidence["$defs"]["object"]["properties"]["quantities"]
            self.assertEqual(set(quantities["required"]), set(first["quantities"]))

    def test_contract_rejects_zero_duplicate_and_legacy_quantities(self) -> None:
        project = self.project()
        project["quantities"] = []
        with self.assertRaisesRegex(ValueError, "non-empty"):
            common.validate_project(project)
        project = self.project()
        project["quantities"].append(copy.deepcopy(project["quantities"][0]))
        with self.assertRaisesRegex(ValueError, "unique"):
            common.validate_project(project)
        project = self.project()
        project["core_field"] = project["quantities"][0]
        with self.assertRaisesRegex(ValueError, "no longer supported"):
            common.validate_project(project)

    def test_semantic_evidence_requires_a_string_enum(self) -> None:
        project = self.project()
        quantity = project["quantities"][2]
        quantity["evidence_mode"] = "semantic"
        with self.assertRaisesRegex(ValueError, "requires allowed_values"):
            common.validate_project(project)
        quantity["allowed_values"] = ["accepted", "rejected"]
        validated = common.validate_project(project)
        schema = common.build_schema(validated, "evidence")
        quality = schema["$defs"]["object"]["properties"]["quantities"]["properties"][
            "quality_label"
        ]
        value_schema = quality["oneOf"][1]["properties"]["value"]
        self.assertEqual(value_schema["enum"], ["accepted", "rejected"])
        evidence_item = quality["oneOf"][1]["properties"]["evidence"]["items"]
        self.assertEqual(evidence_item["properties"]["role"], {"const": "support"})

        quantity["unit_required"] = True
        with self.assertRaisesRegex(ValueError, "cannot require a unit"):
            common.validate_project(project)

    def test_basic_allows_missing_evidence_but_keeps_fixed_nullable_quantities(self) -> None:
        project = self.project()
        basic = common.build_schema(project, "basic")
        evidence = common.build_schema(project, "evidence")
        document = {
            "paper_id": "2401.00001v1",
            "objects": [
                {
                    "id": "Record-A",
                    "quantities": {
                        "secondary_measurement": None,
                        "reported_measurement": {"value": 12.5, "unit": "unit-x"},
                        "quality_label": {"value": "verified"},
                    },
                }
            ],
        }
        self.assertEqual(list(Draft202012Validator(basic).iter_errors(document)), [])
        self.assertTrue(list(Draft202012Validator(evidence).iter_errors(document)))
        missing = copy.deepcopy(document)
        del missing["objects"][0]["quantities"]["secondary_measurement"]
        self.assertTrue(list(Draft202012Validator(basic).iter_errors(missing)))
        unknown = copy.deepcopy(document)
        unknown["objects"][0]["quantities"]["invented"] = None
        self.assertTrue(list(Draft202012Validator(basic).iter_errors(unknown)))
        wrong = copy.deepcopy(document)
        wrong["objects"][0]["quantities"]["reported_measurement"]["value"] = "12.5"
        self.assertTrue(list(Draft202012Validator(basic).iter_errors(wrong)))

    def test_optional_hvs_contract_remains_valid(self) -> None:
        project = json.loads(
            (ROOT / "assets/demo-hvs/project.json").read_text(encoding="utf-8")
        )
        self.assertEqual(common.validate_project(project)["project_id"], "demo-hvs-catalog")

    def test_scaffold_is_incremental_idempotent_and_refuses_script_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "harness"
            foundation = scaffold.scaffold_stage(target, "foundation", initialize_git_repository=False)
            self.assertEqual(foundation["next_stage"], "acquisition")
            self.assertTrue((target / "project.json").is_file())
            self.assertTrue((target / "benchmark/private").is_dir())
            self.assertTrue((target / "data/contributions").is_dir())
            self.assertTrue((target / "data/objects").is_dir())
            data_readme = (target / "data/README.md").read_text(encoding="utf-8")
            self.assertIn("contributions/", data_readme)
            self.assertIn("never writes to `objects/`", data_readme)
            gitignore = (target / ".gitignore").read_text(encoding="utf-8")
            self.assertIn("benchmark/private/", gitignore)
            self.assertIn("literature/**/source/", gitignore)
            self.assertIn("runs/", gitignore)
            self.assertTrue((target / "literature").is_dir())
            self.assertTrue((target / "logs/arxiv-search").is_dir())
            self.assertFalse((target / "sources").exists())
            write_generic_project(target / "project.json")
            for stage in scaffold.STAGES[1:]:
                scaffold.scaffold_stage(target, stage, initialize_git_repository=False)
            for relative in (
                "prompts/launch.md",
                "prompts/extract.basic.md",
                "prompts/extract.evidence.md",
                "prompts/repair.evidence.md",
            ):
                self.assertTrue((target / relative).is_file())
            repeated = scaffold.scaffold_stage(target, "benchmark", initialize_git_repository=False)
            self.assertEqual(repeated["changes"]["scripts/score.py"], "unchanged")
            (target / "scripts/score.py").write_text("changed", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "refusing to overwrite"):
                scaffold.scaffold_stage(target, "benchmark", initialize_git_repository=False)

    def test_legacy_direct_object_storage_contract_is_rejected(self) -> None:
        project = self.project()
        project["storage"] = {"mode": "one-object-per-json", "root": "data/objects"}
        with self.assertRaisesRegex(ValueError, "paper-level contributions"):
            common.validate_project(project)


if __name__ == "__main__":
    unittest.main()
