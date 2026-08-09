from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from _support import ROOT, load_script


init_script = load_script("init.py", "stella_meta_init_harness")
prepare_script = load_script("prepare.py", "stella_meta_prepare")
check_script = load_script("check.py", "stella_meta_check")
score_script = load_script("score.py", "stella_meta_score")


class HarnessTest(unittest.TestCase):
    def set_up_project(
        self,
        temporary: str,
        *,
        demo: str = "demo-hvs",
        experiment_id: str = "experiment-v1",
    ) -> tuple[Path, dict[str, Path]]:
        project_root = Path(temporary) / f"{demo}-project"
        asset_root = ROOT / "assets" / demo
        initialized = init_script.initialize_project(
            project_root,
            project_source=asset_root / "project.json",
            initialize_git=False,
        )
        self.assertEqual(initialized["status"], "ready")
        prepared = prepare_script.prepare_experiment(
            project_root,
            asset_root / "paper.tex",
            paper_id=demo,
            experiment_id=experiment_id,
            runtime="test-agent",
            runtime_version="1.2.3",
            model="test-model-exact",
        )
        bundles = {arm: Path(path) for arm, path in prepared["bundles"].items()}
        return project_root, bundles

    def put_prediction(self, bundle: Path, source: Path) -> Path:
        output = bundle / "output" / "prediction.json"
        shutil.copy2(source, output)
        return output

    def test_hvs_ablation_reports_layered_differences_and_promotes_a2(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project_root, bundles = self.set_up_project(temporary)
            demo = ROOT / "assets/demo-hvs"
            scores = {}
            for arm, fallback in (("A0", "a0.json"), ("A1", "a1.json"), ("A2", "a2.json")):
                prediction = self.put_prediction(bundles[arm], demo / "fallback" / fallback)
                checked = check_script.check_bundle(bundles[arm])
                scores[arm], _ = score_script.score_documents(
                    bundles[arm], prediction, demo / "gold.json"
                )
                if arm == "A2":
                    self.assertEqual(checked["report"]["status"], "valid")
                    promoted = check_script.check_bundle(
                        bundles[arm], promote=True, project_root=project_root
                    )
                    self.assertEqual(promoted["promoted"], ["data/objects/hvs-a.json"])
                else:
                    self.assertEqual(checked["report"]["status"], "invalid")

            self.assertAlmostEqual(scores["A0"]["l1"]["f1"], 0.5)
            self.assertEqual(scores["A0"]["l2"]["coverage"], 0.0)
            self.assertEqual(scores["A1"]["l1"]["f1"], 1.0)
            self.assertEqual(scores["A1"]["l2"]["coverage"], 0.0)
            self.assertEqual(scores["A2"]["l1"]["f1"], 1.0)
            self.assertEqual(scores["A2"]["l2"]["coverage"], 1.0)
            self.assertEqual(scores["A2"]["l2"]["strict_agreement"], 1.0)
            self.assertNotIn("composite", scores["A2"])

    def test_bundles_exclude_gold_and_previous_results(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            _, bundles = self.set_up_project(temporary)
            for bundle in bundles.values():
                paths = [path.relative_to(bundle).as_posix().lower() for path in bundle.rglob("*")]
                self.assertFalse(any("gold" in path for path in paths))
                self.assertFalse((bundle / "output/prediction.json").exists())
                manifest = json.loads((bundle / "input_manifest.json").read_text(encoding="utf-8"))
                self.assertIn("expert gold", manifest["excluded"])
            self.assertFalse((bundles["A0"] / "contract").exists())
            self.assertTrue((bundles["A1"] / "contract/schema.json").is_file())
            self.assertTrue((bundles["A2"] / "contract/rules.md").is_file())

    def test_input_mutation_and_output_escape_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            _, bundles = self.set_up_project(temporary)
            bundle = bundles["A2"]
            self.put_prediction(bundle, ROOT / "assets/demo-hvs/fallback/a2.json")
            (bundle / "input/paper.tex").write_text("mutated", encoding="utf-8")
            checked = check_script.check_bundle(bundle)
            self.assertFalse(checked["report"]["l0"]["input_integrity"])
            self.assertTrue(any("input" in item for item in checked["report"]["errors"]))
            outside = Path(temporary) / "outside.json"
            outside.write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "bundle output"):
                check_script.check_bundle(bundle, prediction=outside)

    def test_promotion_rechecks_frozen_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project_root, bundles = self.set_up_project(temporary)
            bundle = bundles["A2"]
            self.put_prediction(bundle, ROOT / "assets/demo-hvs/fallback/a2.json")
            checked = check_script.check_bundle(bundle)
            self.assertEqual(checked["report"]["status"], "valid")
            (bundle / "input/paper.tex").write_text("mutated", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "changed after validation"):
                check_script.check_bundle(
                    bundle, promote=True, project_root=project_root
                )

    def test_a2_allows_one_repair_and_preserves_both_attempts(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project_root, bundles = self.set_up_project(temporary)
            bundle = bundles["A2"]
            output = self.put_prediction(bundle, ROOT / "assets/demo-hvs/fallback/a1.json")
            first = check_script.check_bundle(bundle)
            self.assertEqual(first["report"]["classification"], "invalid")
            shutil.copy2(ROOT / "assets/demo-hvs/fallback/a2.json", output)
            second = check_script.check_bundle(bundle)
            self.assertEqual(second["report"]["classification"], "valid_after_correction")
            self.assertTrue((bundle / "attempts/attempt-01/report.json").is_file())
            self.assertTrue((bundle / "attempts/attempt-02/report.json").is_file())
            with self.assertRaisesRegex(ValueError, "budget exhausted"):
                check_script.check_bundle(bundle)
            promoted = check_script.check_bundle(
                bundle, promote=True, project_root=project_root
            )
            self.assertEqual(promoted["report"]["attempt"], 2)

    def test_materials_forward_run_has_no_astronomy_dependency(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            _, bundles = self.set_up_project(
                temporary,
                demo="demo-materials",
                experiment_id="materials-v1",
            )
            demo = ROOT / "assets/demo-materials"
            prediction = self.put_prediction(bundles["A2"], demo / "prediction.json")
            checked = check_script.check_bundle(bundles["A2"])
            self.assertEqual(checked["report"]["status"], "valid")
            score, _ = score_script.score_documents(
                bundles["A2"], prediction, demo / "gold.json"
            )
            self.assertEqual(score["l1"]["f1"], 1.0)
            self.assertEqual(score["l2"]["coverage"], 1.0)
            self.assertEqual(score["l2"]["strict_agreement"], 1.0)

    def test_score_requires_new_explicit_output_and_private_details_location(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            _, bundles = self.set_up_project(temporary)
            demo = ROOT / "assets/demo-hvs"
            prediction = self.put_prediction(bundles["A2"], demo / "fallback/a2.json")
            output = Path(temporary) / "score.json"
            score_script.write_score(
                bundles["A2"], prediction, demo / "gold.json", output
            )
            with self.assertRaisesRegex(ValueError, "overwrite"):
                score_script.write_score(
                    bundles["A2"], prediction, demo / "gold.json", output
                )
            with self.assertRaisesRegex(ValueError, "gold directory"):
                score_script.write_score(
                    bundles["A2"],
                    prediction,
                    demo / "gold.json",
                    Path(temporary) / "second-score.json",
                    details_output=Path(temporary) / "leaked-details.json",
                )
            bundled_gold = bundles["A2"] / "gold.json"
            shutil.copy2(demo / "gold.json", bundled_gold)
            with self.assertRaisesRegex(ValueError, "outside the extraction bundle"):
                score_script.score_documents(
                    bundles["A2"], prediction, bundled_gold
                )

    def test_prepare_rejects_unresolved_model_nickname(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project_root = Path(temporary) / "project"
            init_script.initialize_project(
                project_root,
                project_source=ROOT / "assets/demo-hvs/project.json",
                initialize_git=False,
            )
            with self.assertRaisesRegex(ValueError, "exact resolved provenance"):
                prepare_script.prepare_experiment(
                    project_root,
                    ROOT / "assets/demo-hvs/paper.tex",
                    paper_id="demo-hvs",
                    experiment_id="bad-provenance",
                    runtime="test-agent",
                    runtime_version="1.0",
                    model="HY3",
                )


if __name__ == "__main__":
    unittest.main()
