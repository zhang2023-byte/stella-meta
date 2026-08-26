from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

from _support import ROOT, load_script, write_generic_project


build_contract = load_script("build_contract.py", "stella_meta_build_contract_harness")
prepare = load_script("prepare.py", "stella_meta_prepare")
check = load_script("check.py", "stella_meta_check")
score = load_script("score.py", "stella_meta_score")
scaffold = load_script("scaffold.py", "stella_meta_scaffold_harness")

PAPER_ID = "2401.00001v1"
GENERIC_LINES = [
    "Record-A is listed as an accepted observation.",
    "Record-A has a reported measurement of 12.5 unit-x.",
    "The quality label of Record-A is verified.",
    "No secondary measurement is reported for Record-A.",
    r"HVS-2 has radial velocity $-$53.63.",
    r"\newcommand{\kms}{km $s^{-1}$}",
    "The probability that the star is unbound is above 50%.",
]
MATERIALS_LINES = [
    r"\documentclass{article}",
    r"\begin{document}",
    "Sample M-1 has ionic conductivity 0.002 S/cm at room temperature.",
    r"\end{document}",
]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def make_source_dir(root: Path, *, materials: bool = False, paper_id: str = PAPER_ID) -> Path:
    source_dir = root / "literature" / paper_id
    if (source_dir / "source_manifest.json").is_file():
        return source_dir
    source_root = source_dir / "source"
    source_root.mkdir(parents=True)
    payloads = (
        {"main.tex": "\n".join(MATERIALS_LINES) + "\n"}
        if materials
        else {
            "main.tex": "\\documentclass{article}\n\\input{sections/results}\n",
            "sections/results.tex": "\n".join(GENERIC_LINES) + "\n",
        }
    )
    sources: list[Path] = []
    for relative, payload in payloads.items():
        source = source_root / relative
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(payload, encoding="utf-8")
        sources.append(source)
    write_json(
        source_dir / "source_manifest.json",
        {
            "schema_version": 1,
            "arxiv_id": paper_id,
            "requested_version": 1,
            "version_resolution": "explicit",
            "source_kind": "arxiv",
            "final_url": f"https://arxiv.org/e-print/{paper_id}",
            "package_sha256": "0" * 64,
            "package_bytes": sum(source.stat().st_size for source in sources),
            "main_tex": "source/main.tex",
            "attempts": [
                {"url": f"https://arxiv.org/e-print/{paper_id}", "status": "downloaded"}
            ],
            "files": [
                {
                    "path": f"source/{source.relative_to(source_root).as_posix()}",
                    "bytes": source.stat().st_size,
                    "sha256": digest(source),
                }
                for source in sorted(sources)
            ],
        },
    )
    return source_dir


def generic_document(*, evidence: bool = True, paper_id: str = PAPER_ID) -> dict:
    locator = {
        "paper_id": paper_id,
        "path": "input/source/sections/results.tex",
        "start_line": 1,
        "end_line": 1,
        "quote": GENERIC_LINES[0],
    }
    measurement = {
        "value": 12.5,
        "unit": "unit-x",
        "evidence": [
            {
                "paper_id": paper_id,
                "path": "input/source/sections/results.tex",
                "start_line": 2,
                "end_line": 2,
                "quote": GENERIC_LINES[1],
                "role": "value_and_unit",
                "raw_value": "12.5",
                "raw_unit": "unit-x",
            }
        ],
    }
    quality = {
        "value": "verified",
        "evidence": [
            {
                "paper_id": paper_id,
                "path": "input/source/sections/results.tex",
                "start_line": 3,
                "end_line": 3,
                "quote": GENERIC_LINES[2],
                "role": "value",
                "raw_value": "verified",
            }
        ],
    }
    item = {
        "id": "Record-A",
        "id_evidence": [locator],
        "quantities": {
            "secondary_measurement": None,
            "reported_measurement": measurement,
            "quality_label": quality,
        },
    }
    if not evidence:
        item.pop("id_evidence")
        measurement.pop("evidence")
        quality.pop("evidence")
    return {"paper_id": paper_id, "objects": [item]}


def materials_document() -> dict:
    locator = {
        "paper_id": PAPER_ID,
        "path": "input/source/main.tex",
        "start_line": 3,
        "end_line": 3,
        "quote": MATERIALS_LINES[2],
    }
    return {
        "paper_id": PAPER_ID,
        "objects": [
            {
                "id": "M-1",
                "id_evidence": [locator],
                "quantities": {
                    "ionic_conductivity": {
                        "value": 0.002,
                        "unit": "S/cm",
                        "evidence": [
                            {
                                **locator,
                                "role": "value_and_unit",
                                "raw_value": "0.002",
                                "raw_unit": "S/cm",
                            }
                        ],
                    },
                    "measurement_temperature": {
                        "value": "room temperature",
                        "evidence": [
                            {
                                **locator,
                                "role": "value",
                                "raw_value": "room temperature",
                            }
                        ],
                    },
                },
            }
        ],
    }


class HarnessTest(unittest.TestCase):
    def set_up_project(self, temporary: str, *, demo: str | None = None) -> Path:
        project_root = Path(temporary) / f"{demo or 'generic'}-project"
        project_root.mkdir()
        if demo is None:
            write_generic_project(project_root / "project.json")
        else:
            shutil.copy2(ROOT / f"assets/{demo}/project.json", project_root / "project.json")
        for relative in (
            "data/contributions",
            "data/objects",
            "runs",
            "scores",
            "benchmark/private",
        ):
            (project_root / relative).mkdir(parents=True, exist_ok=True)
        shutil.copytree(ROOT / "assets/prompt-templates", project_root / "prompts")
        build_contract.generate_contract(project_root)
        return project_root

    def bundle(
        self,
        project_root: Path,
        *,
        run_id: str,
        profile: str,
        paper_id: str = PAPER_ID,
        materials: bool = False,
        max_attempts: int | None = None,
    ) -> Path:
        make_source_dir(project_root, materials=materials, paper_id=paper_id)
        result = prepare.prepare_bundle(
            project_root,
            paper_id,
            run_id=run_id,
            profile=profile,
            max_attempts=max_attempts,
        )
        self.assertEqual(result["paper_id"], paper_id)
        self.assertEqual(
            result["metadata"],
            [
                "task.md",
                "launch_prompt.md",
                "repair_prompt.md",
                "run.json",
                "input_manifest.json",
            ],
        )
        bundle = Path(result["bundle"])
        if not materials:
            self.assertTrue((bundle / "input/lines/sections/results.tex.lines.txt").is_file())
        return bundle

    def put_extraction(self, bundle: Path, document: dict) -> Path:
        return write_json(bundle / "output/extraction.json", document)

    def put_gold(self, project: Path, document: dict) -> Path:
        return write_json(project / "benchmark/private/gold.json", document)

    def test_basic_and_evidence_profiles_have_distinct_validation(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.set_up_project(temporary)
            basic = self.bundle(project, run_id="basic", profile="basic")
            evidence = self.bundle(project, run_id="evidence", profile="evidence", max_attempts=2)
            basic_inputs = {
                item["path"]: item["sha256"]
                for item in json.loads((basic / "input_manifest.json").read_text(encoding="utf-8"))["files"]
                if item["path"].startswith("input/source/")
            }
            evidence_inputs = {
                item["path"]: item["sha256"]
                for item in json.loads((evidence / "input_manifest.json").read_text(encoding="utf-8"))["files"]
                if item["path"].startswith("input/source/")
            }
            self.assertEqual(basic_inputs, evidence_inputs)
            document = generic_document(evidence=False)
            self.put_extraction(basic, document)
            bad_evidence = generic_document()
            bad_evidence["objects"][0]["quantities"]["reported_measurement"]["evidence"][0][
                "raw_value"
            ] = "99"
            self.put_extraction(evidence, bad_evidence)
            self.assertEqual(check.check_bundle(basic)["report"]["status"], "valid")
            first = check.check_bundle(evidence)["report"]
            self.assertEqual(first["status"], "evidence_incomplete")
            self.assertTrue(first["l0"]["artifact_valid"])
            self.assertFalse(first["l0"]["evidence_complete"])
            self.assertTrue(first["repair"]["available"])
            self.put_extraction(evidence, generic_document())
            second = check.check_bundle(evidence)["report"]
            self.assertEqual(second["status"], "valid")
            self.assertTrue((evidence / "attempts/attempt-01/report.json").is_file())
            self.assertTrue((evidence / "attempts/attempt-02/report.json").is_file())

    def test_prepare_requires_versioned_fetch_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.set_up_project(temporary)
            make_source_dir(project, paper_id="2401.00001")
            with self.assertRaisesRegex(ValueError, "explicit version"):
                prepare.prepare_bundle(
                    project,
                    "2401.00001",
                    run_id="unversioned",
                    profile="basic",
                )

    def test_input_mutation_output_escape_and_basic_promotion_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.set_up_project(temporary)
            bundle = self.bundle(project, run_id="mutated", profile="evidence")
            self.put_extraction(bundle, generic_document())
            (bundle / "input/source/sections/results.tex").write_text("mutated", encoding="utf-8")
            report = check.check_bundle(bundle)["report"]
            self.assertFalse(report["l0"]["input_integrity"])
            outside = write_json(Path(temporary) / "outside.json", {})
            with self.assertRaisesRegex(ValueError, "extraction path"):
                check.check_bundle(bundle, extraction=outside)
            basic = self.bundle(project, run_id="basic-no-promote", profile="basic")
            self.put_extraction(basic, generic_document(evidence=False))
            with self.assertRaisesRegex(ValueError, "evidence-profile"):
                check.check_bundle(basic, promote=True, project_root=project)

    def test_fixed_prompts_and_automatic_run_names(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.set_up_project(temporary)
            make_source_dir(project)
            with mock.patch.object(
                prepare,
                "utc_path_stamp",
                return_value="20260812T010203000000Z",
            ):
                result = prepare.prepare_bundle(
                    project,
                    PAPER_ID,
                    run_id=None,
                    profile="evidence",
                )
            bundle = Path(result["bundle"])
            self.assertEqual(
                bundle,
                project.resolve() / "runs" / PAPER_ID / "20260812T010203000000Z-evidence",
            )
            self.assertEqual(result["run_id"], "20260812T010203000000Z-evidence")
            task = (bundle / "task.md").read_text(encoding="utf-8")
            launch = (bundle / "launch_prompt.md").read_text(encoding="utf-8")
            repair = (bundle / "repair_prompt.md").read_text(encoding="utf-8")
            self.assertIn("continuous exact substring", task)
            self.assertIn(str(bundle), launch)
            self.assertIn(str(bundle), repair)
            self.assertNotIn("{{", task + launch + repair)
            manifest_paths = {
                item["path"]
                for item in json.loads((bundle / "input_manifest.json").read_text(encoding="utf-8"))["files"]
            }
            self.assertIn("task.md", manifest_paths)
            self.assertIn("launch_prompt.md", manifest_paths)
            self.assertIn("repair_prompt.md", manifest_paths)
            with self.assertRaisesRegex(ValueError, "run already exists"):
                prepare.prepare_bundle(
                    project,
                    PAPER_ID,
                    run_id="20260812T010203000000Z-evidence",
                    profile="evidence",
                )
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                prepare.build_parser().parse_args(
                    ["--project-root", str(project), "--arxiv-id", PAPER_ID]
                )

    def test_macos_metadata_is_ignored_but_other_extra_input_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.set_up_project(temporary)
            source_dir = make_source_dir(project)
            (source_dir / "source/.DS_Store").write_bytes(b"finder")
            (source_dir / "source/figures").mkdir()
            (source_dir / "source/figures/._plot.pdf").write_bytes(b"appledouble")
            bundle = self.bundle(project, run_id="metadata", profile="basic")
            self.assertFalse((bundle / "input/source/.DS_Store").exists())
            (bundle / "input/.DS_Store").write_bytes(b"finder")
            self.put_extraction(bundle, generic_document(evidence=False))
            self.assertEqual(check.check_bundle(bundle)["report"]["status"], "valid")

        with tempfile.TemporaryDirectory() as temporary:
            project = self.set_up_project(temporary)
            source = make_source_dir(project)
            (source / "source/unrecorded.txt").write_text("unexpected", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "contents do not match"):
                prepare.prepare_bundle(
                    project,
                    PAPER_ID,
                    run_id="unexpected",
                    profile="basic",
                )

    def test_evidence_quote_must_preserve_exact_original_text(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.set_up_project(temporary)
            variants = {
                "case": GENERIC_LINES[0].lower(),
                "rewrite": "Record-A is an accepted item.",
                "whitespace": GENERIC_LINES[0].replace(" is ", "  is "),
            }
            for label, quote in variants.items():
                with self.subTest(label=label):
                    bundle = self.bundle(project, run_id=f"strict-{label}", profile="evidence")
                    document = generic_document()
                    document["objects"][0]["id_evidence"][0]["quote"] = quote
                    self.put_extraction(bundle, document)
                    report = check.check_bundle(bundle)["report"]
                    self.assertEqual(report["status"], "evidence_incomplete")
                    self.assertTrue(any("exact substring" in error for error in report["errors"]))

            bundle = self.bundle(project, run_id="strict-unit", profile="evidence")
            document = generic_document()
            field_evidence = document["objects"][0]["quantities"]["reported_measurement"]["evidence"][0]
            field_evidence["quote"] = GENERIC_LINES[1].replace("unit-x", "unit x")
            self.put_extraction(bundle, document)
            report = check.check_bundle(bundle)["report"]
            self.assertEqual(report["status"], "evidence_incomplete")
            self.assertTrue(any("exact substring" in error for error in report["errors"]))

    def test_cross_line_evidence_preserves_original_newline(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.set_up_project(temporary)
            bundle = self.bundle(project, run_id="strict-newline", profile="evidence")
            document = generic_document()
            identity = document["objects"][0]["id_evidence"][0]
            identity["end_line"] = 2
            identity["quote"] = GENERIC_LINES[0] + "\n" + GENERIC_LINES[1]
            self.put_extraction(bundle, document)
            self.assertEqual(check.check_bundle(bundle)["report"]["status"], "valid")

    def test_literal_evidence_separates_normalized_value_from_latex_printing(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.set_up_project(temporary)
            bundle = self.bundle(project, run_id="latex-printing", profile="evidence")
            document = generic_document()
            document["objects"][0]["quantities"]["reported_measurement"] = {
                "value": -53.63,
                "unit": "km/s",
                "evidence": [
                    {
                        "paper_id": PAPER_ID,
                        "path": "input/source/sections/results.tex",
                        "start_line": 5,
                        "end_line": 5,
                        "quote": GENERIC_LINES[4],
                        "role": "value",
                        "raw_value": "$-$53.63",
                    },
                    {
                        "paper_id": PAPER_ID,
                        "path": "input/source/sections/results.tex",
                        "start_line": 6,
                        "end_line": 6,
                        "quote": GENERIC_LINES[5],
                        "role": "unit",
                        "raw_unit": r"\kms",
                    },
                ],
            }
            self.put_extraction(bundle, document)
            report = check.check_bundle(bundle)["report"]
            self.assertEqual(report["status"], "valid")
            self.assertEqual(report["accepted_quantities"]["Record-A"], [
                "reported_measurement",
                "quality_label",
            ])

    def test_semantic_evidence_supports_enum_without_literal_enum_text(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.set_up_project(temporary)
            project_payload = json.loads((project / "project.json").read_text(encoding="utf-8"))
            quality = next(
                quantity for quantity in project_payload["quantities"] if quantity["name"] == "quality_label"
            )
            quality["description"] = "A normalized assessment derived from the paper wording"
            quality["evidence_mode"] = "semantic"
            quality["allowed_values"] = ["likely_unbound", "unbound", "candidate_escape"]
            write_json(project / "project.json", project_payload)
            build_contract.generate_contract(project)
            bundle = self.bundle(project, run_id="semantic-enum", profile="evidence")
            document = generic_document()
            document["objects"][0]["quantities"]["quality_label"] = {
                "value": "likely_unbound",
                "evidence": [
                    {
                        "paper_id": PAPER_ID,
                        "path": "input/source/sections/results.tex",
                        "start_line": 7,
                        "end_line": 7,
                        "quote": GENERIC_LINES[6],
                        "role": "support",
                    }
                ],
            }
            self.put_extraction(bundle, document)
            report = check.check_bundle(bundle)["report"]
            self.assertEqual(report["status"], "valid")
            self.assertNotIn("likely_unbound", GENERIC_LINES[6])

            invalid_bundle = self.bundle(project, run_id="semantic-bad-enum", profile="evidence")
            document["objects"][0]["quantities"]["quality_label"]["value"] = "maybe"
            self.put_extraction(invalid_bundle, document)
            invalid = check.check_bundle(invalid_bundle)["report"]
            self.assertEqual(invalid["status"], "invalid")
            self.assertFalse(invalid["l0"]["artifact_valid"])

    def test_empty_evidence_result_is_explicitly_not_applicable(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.set_up_project(temporary)
            bundle = self.bundle(project, run_id="empty", profile="evidence")
            self.put_extraction(bundle, {"paper_id": PAPER_ID, "objects": []})
            report = check.check_bundle(bundle)["report"]
            self.assertEqual(report["status"], "valid")
            self.assertEqual(report["l0"]["evidence_status"], "not_applicable_empty")
            self.assertEqual(report["evidence_counts"]["quantity_values"], 0)

    def test_check_is_idempotent_and_repair_cannot_change_science(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.set_up_project(temporary)
            bundle = self.bundle(project, run_id="bounded-repair", profile="evidence")
            self.assertEqual(json.loads((bundle / "run.json").read_text())["max_attempts"], 2)
            document = generic_document()
            document["objects"][0]["quantities"]["reported_measurement"]["evidence"][0][
                "raw_value"
            ] = "99"
            self.put_extraction(bundle, document)
            first = check.check_bundle(bundle)["report"]
            repeated = check.check_bundle(bundle)["report"]
            self.assertEqual(first, repeated)
            self.assertEqual(len(list((bundle / "attempts").glob("attempt-*"))), 1)

            drifted = generic_document()
            drifted["objects"][0]["quantities"]["reported_measurement"]["value"] = 13.0
            self.put_extraction(bundle, drifted)
            with self.assertRaisesRegex(ValueError, "changed scientific content"):
                check.check_bundle(bundle)
            self.assertEqual(len(list((bundle / "attempts").glob("attempt-*"))), 1)

            self.put_extraction(bundle, generic_document())
            repaired = check.check_bundle(bundle)["report"]
            self.assertEqual(repaired["status"], "valid")
            self.assertFalse(repaired["repair"]["available"])
            self.assertEqual(len(list((bundle / "attempts").glob("attempt-*"))), 2)

    def test_evidence_promotion_and_multifield_scoring(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.set_up_project(temporary)
            bundle = self.bundle(project, run_id="scored", profile="evidence")
            extraction = self.put_extraction(bundle, generic_document())
            gold = self.put_gold(project, generic_document())
            result = check.check_bundle(bundle, promote=True, project_root=project)
            self.assertEqual(
                result["promoted"],
                [f"data/contributions/{PAPER_ID}/record-a.json"],
            )
            self.assertEqual(result["potential_duplicates"], [])
            contribution = json.loads(
                (project / result["promoted"][0]).read_text(encoding="utf-8")
            )
            self.assertEqual(contribution["contribution_id"], f"{PAPER_ID}#Record-A")
            self.assertEqual(contribution["local_id"], "Record-A")
            self.assertEqual(contribution["record"], generic_document()["objects"][0])
            self.assertEqual(list((project / "data/objects").iterdir()), [])
            card, details = score.score_documents(bundle, extraction, gold)
            self.assertEqual(card["l1"]["f1"], 1.0)
            self.assertEqual(card["l2"]["micro"]["gold_quantity_count"], 2)
            self.assertEqual(card["l2"]["micro"]["coverage"], 1.0)
            self.assertIsNone(card["l2"]["per_quantity"]["secondary_measurement"]["coverage"])
            self.assertEqual(details["ai_only_quantities"], [])
            self.assertNotIn("composite", card)

    def test_cross_paper_exact_id_is_reported_without_merging(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.set_up_project(temporary)
            first = self.bundle(project, run_id="first-paper", profile="evidence")
            self.put_extraction(first, generic_document())
            first_result = check.check_bundle(first, promote=True, project_root=project)
            self.assertEqual(first_result["potential_duplicates"], [])

            second_paper = "2401.00002v1"
            second = self.bundle(
                project,
                run_id="second-paper",
                profile="evidence",
                paper_id=second_paper,
            )
            self.put_extraction(second, generic_document(paper_id=second_paper))
            second_result = check.check_bundle(second, promote=True, project_root=project)

            self.assertEqual(
                second_result["promoted"],
                [f"data/contributions/{second_paper}/record-a.json"],
            )
            self.assertEqual(
                second_result["potential_duplicates"],
                [
                    {
                        "new_contribution_id": f"{second_paper}#Record-A",
                        "existing_contribution_id": f"{PAPER_ID}#Record-A",
                        "existing_path": f"data/contributions/{PAPER_ID}/record-a.json",
                        "reason": "exact_local_id_across_papers",
                    }
                ],
            )
            self.assertTrue((project / first_result["promoted"][0]).is_file())
            self.assertTrue((project / second_result["promoted"][0]).is_file())
            self.assertEqual(list((project / "data/objects").iterdir()), [])

    def test_promotion_refuses_to_overwrite_changed_contribution(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.set_up_project(temporary)
            bundle = self.bundle(project, run_id="immutable", profile="evidence")
            self.put_extraction(bundle, generic_document())
            result = check.check_bundle(bundle, promote=True, project_root=project)
            contribution_path = project / result["promoted"][0]
            contribution = json.loads(contribution_path.read_text(encoding="utf-8"))
            contribution["record"]["quantities"]["quality_label"]["value"] = "changed"
            write_json(contribution_path, contribution)

            with self.assertRaisesRegex(ValueError, "different contribution"):
                check.check_bundle(bundle, promote=True, project_root=project)

    def test_bad_field_evidence_keeps_l1_and_reduces_l2(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.set_up_project(temporary)
            bundle = self.bundle(project, run_id="partial", profile="evidence")
            document = generic_document()
            evidence = document["objects"][0]["quantities"]["reported_measurement"]["evidence"][0]
            evidence["quote"] = GENERIC_LINES[0]
            evidence["start_line"] = 1
            evidence["end_line"] = 1
            extraction = self.put_extraction(bundle, document)
            gold = self.put_gold(project, generic_document())
            card, _ = score.score_documents(bundle, extraction, gold)
            self.assertEqual(card["l1"]["f1"], 1.0)
            self.assertEqual(card["l2"]["micro"]["coverage"], 0.5)
            self.assertEqual(card["l2"]["per_quantity"]["quality_label"]["coverage"], 1.0)
            self.assertEqual(card["l2"]["per_quantity"]["reported_measurement"]["coverage"], 0.0)

    def test_ai_only_field_is_visible(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.set_up_project(temporary)
            bundle = self.bundle(project, run_id="ai-only", profile="evidence")
            document = generic_document()
            document["objects"][0]["quantities"]["secondary_measurement"] = {
                "value": 9.0,
                "unit": "unit-y",
                "evidence": [
                    {
                        "paper_id": PAPER_ID,
                        "path": "input/source/sections/results.tex",
                        "start_line": 4,
                        "end_line": 4,
                        "quote": GENERIC_LINES[3],
                        "role": "value_and_unit",
                        "raw_value": "9.0",
                        "raw_unit": "unit-y",
                    }
                ],
            }
            extraction = self.put_extraction(bundle, document)
            gold = self.put_gold(project, generic_document())
            card, details = score.score_documents(bundle, extraction, gold)
            self.assertEqual(card["l2"]["micro"]["ai_only_count"], 1)
            self.assertEqual(
                details["ai_only_quantities"],
                [{"id": "Record-A", "quantity": "secondary_measurement"}],
            )

    def test_materials_contract_uses_the_same_engine(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.set_up_project(temporary, demo="demo-materials")
            bundle = self.bundle(project, run_id="materials", profile="evidence", materials=True)
            extraction = self.put_extraction(bundle, materials_document())
            gold = self.put_gold(project, materials_document())
            self.assertEqual(check.check_bundle(bundle)["report"]["status"], "valid")
            card, _ = score.score_documents(bundle, extraction, gold)
            self.assertEqual(card["l2"]["micro"]["strict_agreement"], 1.0)

    def test_score_refuses_overwrite_and_keeps_details_private(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.set_up_project(temporary)
            bundle = self.bundle(project, run_id="private", profile="evidence")
            extraction = self.put_extraction(bundle, generic_document())
            gold = self.put_gold(project, generic_document())
            output = Path(temporary) / "score.json"
            score.write_score(bundle, extraction, gold, output)
            with self.assertRaisesRegex(ValueError, "overwrite"):
                score.write_score(bundle, extraction, gold, output)
            with self.assertRaisesRegex(ValueError, "gold directory"):
                score.write_score(
                    bundle,
                    extraction,
                    gold,
                    Path(temporary) / "second-score.json",
                    details_output=Path(temporary) / "leaked.json",
                )

    def test_scaffolded_repository_runs_without_source_python_path(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "standalone"
            scaffold.scaffold_stage(target, "foundation", initialize_git_repository=False)
            write_generic_project(target / "project.json")
            for stage in scaffold.STAGES[1:]:
                scaffold.scaffold_stage(target, stage, initialize_git_repository=False)
            make_source_dir(target)
            gold = write_json(target / "benchmark/private/gold.json", generic_document())
            clean_env = {**os.environ, "PYTHONPATH": ""}
            subprocess.run(
                [sys.executable, "scripts/build_contract.py", "--project-root", str(target)],
                cwd=target,
                env=clean_env,
                check=True,
                capture_output=True,
                text=True,
            )
            subprocess.run(
                [
                    sys.executable,
                    "scripts/prepare.py",
                    "--project-root",
                    str(target),
                    "--arxiv-id",
                    PAPER_ID,
                    "--run-id",
                    "standalone",
                    "--profile",
                    "evidence",
                ],
                cwd=target,
                env=clean_env,
                check=True,
                capture_output=True,
                text=True,
            )
            bundle = target / "runs" / PAPER_ID / "standalone"
            write_json(bundle / "output/extraction.json", generic_document())
            for command in (
                [sys.executable, "scripts/check.py", "--bundle", str(bundle)],
                [
                    sys.executable,
                    "scripts/score.py",
                    "--bundle",
                    str(bundle),
                    "--extraction",
                    str(bundle / "output/extraction.json"),
                    "--gold",
                    str(gold),
                    "--output",
                    str(target / "scores/standalone.json"),
                ],
            ):
                subprocess.run(
                    command,
                    cwd=target,
                    env=clean_env,
                    check=True,
                    capture_output=True,
                    text=True,
                )
            card = json.loads((target / "scores/standalone.json").read_text(encoding="utf-8"))
            self.assertEqual(card["l2"]["micro"]["strict_agreement"], 1.0)


if __name__ == "__main__":
    unittest.main()
