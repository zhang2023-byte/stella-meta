from __future__ import annotations

import json
import re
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
        self.assertFalse((ROOT / "agents/openai.yaml").exists())

    def test_conversation_follows_user_language_without_translating_sources(self) -> None:
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("natural language of the user's latest message", text)
        self.assertIn("generated artifacts", text)
        self.assertIn("Preserve source-paper quotations exactly", text)

    def test_only_builder_resources_remain(self) -> None:
        for relative in (
            "scripts/scaffold.py",
            "scripts/build_contract.py",
            "scripts/fetch.py",
            "scripts/prepare.py",
            "scripts/check.py",
            "scripts/score.py",
            "references/problem-contract.md",
            "references/hvs-example.md",
            "references/benchmark.md",
            "assets/prompt-templates/launch.md",
            "assets/prompt-templates/extract.basic.md",
            "assets/prompt-templates/extract.evidence.md",
            "assets/prompt-templates/repair.evidence.md",
        ):
            self.assertTrue((ROOT / relative).is_file(), relative)
        for relative in (
            "scripts/init.py",
            "references/experiment-protocol.md",
            "references/instructor-runbook.zh-CN.md",
            "assets/demo-hvs/precomputed",
        ):
            self.assertFalse((ROOT / relative).exists(), relative)

    def test_teaching_surface_has_no_experiment_arm_language(self) -> None:
        paths = [ROOT / "SKILL.md", *sorted((ROOT / "references").glob("*.md"))]
        paths.extend(
            path
            for path in (ROOT / "assets").rglob("*")
            if path.is_file() and path.name != ".DS_Store"
        )
        combined = "\n".join(path.read_text(encoding="utf-8") for path in paths)
        self.assertIsNone(re.search(r"\bA[012]\b", combined))
        self.assertNotIn("ablation", combined.casefold())
        self.assertNotIn("single core field", combined.casefold())

    def test_skill_uses_fixed_literature_and_run_interfaces(self) -> None:
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("--project-root", text)
        self.assertIn("--arxiv-id", text)
        self.assertIn("source_manifest.json", text)
        self.assertIn("--date-from", text)
        self.assertIn("--date-to", text)
        self.assertIn("--category", text)
        self.assertIn("input_manifest.json", text)
        self.assertIn("launch_prompt.md", text)
        old_source_dir = "--source" + "-dir"
        old_output_dir = "--output" + "-dir"
        self.assertNotIn(old_source_dir, text)
        self.assertNotIn(old_output_dir, text)
        fetch = (ROOT / "scripts/fetch.py").read_text(encoding="utf-8")
        prepare = (ROOT / "scripts/prepare.py").read_text(encoding="utf-8")
        self.assertNotIn('add_argument("--output"', fetch)
        self.assertNotIn(f'add_argument("{old_output_dir}"', fetch)
        self.assertNotIn(f'add_argument("{old_source_dir}"', prepare)

    def test_construction_acquisition_and_extraction_are_separate(self) -> None:
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        body = text.split("---", 2)[2]
        acquisition_start = body.index("## Stage B: Acquire literature")
        extraction_start = body.index("## Stage C: Run extraction")
        construction = body[:acquisition_start]
        acquisition = body[acquisition_start:extraction_start]
        extraction = body[extraction_start:]

        self.assertLess(
            construction.index("wait for explicit confirmation"),
            construction.index("--stage foundation"),
        )
        self.assertIn("harness construction is complete", construction)
        self.assertNotIn("scripts/fetch.py search", construction)
        self.assertNotIn("scripts/fetch.py source", construction)

        self.assertIn("Ask the user for `date_from` and `date_to`", acquisition)
        self.assertIn("wait for explicit confirmation", acquisition)
        self.assertIn("scripts/fetch.py search", acquisition)
        self.assertIn("scripts/fetch.py source", acquisition)
        self.assertIn("never run several `fetch.py source` commands in parallel", acquisition)
        self.assertIn("at most five papers", acquisition)
        self.assertIn("literature acquisition is complete", acquisition)
        self.assertNotIn("scripts/prepare.py", acquisition)
        self.assertNotIn("fresh subagent", acquisition)

        self.assertIn("whether to require evidence for the batch", extraction)
        self.assertIn("Do not choose a default", extraction)
        self.assertIn("scripts/prepare.py", extraction)
        self.assertIn("launch_prompt.md", extraction)
        self.assertIn("verbatim as its prompt", extraction)
        self.assertIn("fresh subagent", extraction)

    def test_extraction_batches_are_parallel_and_save_valid_evidence_automatically(self) -> None:
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        extraction = text.split("## Stage C: Run extraction", 1)[1]
        self.assertIn("one or more versioned papers", extraction)
        self.assertIn("ask once whether to require evidence for the batch", extraction)
        self.assertIn("one fresh subagent per prepared run", extraction)
        self.assertIn("at most three subagents in flight", extraction)
        self.assertIn("same three-subagent budget", extraction)
        self.assertIn("keep the remaining runs in a queue", extraction)
        self.assertIn("same subagent", extraction)
        self.assertIn("save it automatically", extraction)
        self.assertIn("batch confirmation is the save authorization", extraction)
        self.assertIn("Do not promote `basic` runs or failed evidence runs", extraction)
        self.assertIn("do not ask for a second save confirmation", extraction)
        self.assertNotIn("explicit save authorization", extraction)

    def test_stage_c_ends_with_dataset_display_and_teaching_extensions(self) -> None:
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        extraction = text.split("## Stage C: Run extraction", 1)[1]
        display = extraction.index("### Extraction step 5: Show the dataset and close the lesson")
        congratulations = extraction.index("congratulate the user", display)
        extensions = extraction.index("practical extension paths", congratulations)
        stop = extraction.index("End Stage C after this teaching closeout", extensions)
        self.assertLess(display, congratulations)
        self.assertLess(congratulations, extensions)
        self.assertLess(extensions, stop)
        self.assertIn("data/contributions/*/*.json", extraction)
        self.assertIn("non-null quantity values with units", extraction)
        self.assertIn("per-quantity non-null coverage", extraction)
        self.assertIn("Expand literature coverage", extraction)
        self.assertIn("Design cross-paper entity resolution with AI", extraction)
        self.assertIn("Build a domain benchmark", extraction)
        self.assertIn("Never merge on an identical local ID alone", extraction)
        self.assertIn("independent expert gold outside extraction bundles", extraction)
        self.assertIn("These are invitations, not actions", extraction)
        self.assertIn("If no contribution was saved", extraction)

    def test_no_paper_extraction_or_gold_assets_remain(self) -> None:
        files = [
            path.relative_to(ROOT).as_posix()
            for path in (ROOT / "assets").rglob("*")
            if path.is_file() and path.name != ".DS_Store"
        ]
        self.assertEqual(
            sorted(files),
            [
                "assets/blank-project/project.json",
                "assets/demo-hvs/project.json",
                "assets/demo-materials/project.json",
                "assets/prompt-templates/extract.basic.md",
                "assets/prompt-templates/extract.evidence.md",
                "assets/prompt-templates/launch.md",
                "assets/prompt-templates/repair.evidence.md",
            ],
        )
        prepare_script = (ROOT / "scripts/prepare.py").read_text(encoding="utf-8")
        self.assertNotIn('"--paper"', prepare_script)

    def test_prompt_templates_are_fixed_and_evidence_is_literal(self) -> None:
        launch = (ROOT / "assets/prompt-templates/launch.md").read_text(encoding="utf-8")
        basic = (ROOT / "assets/prompt-templates/extract.basic.md").read_text(encoding="utf-8")
        evidence = (ROOT / "assets/prompt-templates/extract.evidence.md").read_text(encoding="utf-8")
        repair = (ROOT / "assets/prompt-templates/repair.evidence.md").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"\{\{[A-Z_]+\}\}", launch)), {"{{BUNDLE_PATH}}"})
        self.assertEqual(
            set(re.findall(r"\{\{[A-Z_]+\}\}", basic)),
            {"{{PAPER_ID}}", "{{QUESTION}}", "{{QUANTITY_NAMES}}"},
        )
        self.assertEqual(
            set(re.findall(r"\{\{[A-Z_]+\}\}", evidence)),
            {"{{PAPER_ID}}", "{{QUESTION}}", "{{QUANTITY_NAMES}}"},
        )
        self.assertEqual(set(re.findall(r"\{\{[A-Z_]+\}\}", repair)), {"{{BUNDLE_PATH}}"})
        self.assertIn("continuous exact substring", evidence)
        self.assertIn("Do not translate, paraphrase, or normalize", evidence)
        self.assertIn("repair.allowed_paths", repair)

    def test_projects_use_quantities_and_no_legacy_field_shape(self) -> None:
        for path in (ROOT / "assets").glob("*/project.json"):
            project = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("quantities", project)
            self.assertNotIn("core_fields", project)
            self.assertNotIn("core_field", project)
            self.assertEqual(project["identity"], {"policy": "exact"})
            self.assertEqual(project["storage"]["root"], "data/contributions")
            self.assertEqual(project["storage"]["object_catalog_root"], "data/objects")
        for path in (ROOT / "assets").rglob("*.json"):
            if path.name == "project.json":
                continue
            document = json.loads(path.read_text(encoding="utf-8"))
            for item in document.get("objects", []):
                self.assertIn("quantities", item)
                self.assertNotIn("fields", item)

    def test_blank_template_has_no_domain_seed(self) -> None:
        text = (ROOT / "assets/blank-project/project.json").read_text(encoding="utf-8").lower()
        for forbidden in ("hvs", "star", "velocity", "astronomy", "material"):
            self.assertNotIn(forbidden, text)

    def test_generic_surface_has_no_hvs_seed(self) -> None:
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        default_skill = skill.split("## Optional classroom case", 1)[0]
        paths = [
            ROOT / "references/problem-contract.md",
            ROOT / "references/benchmark.md",
            ROOT / "assets/blank-project/project.json",
            *sorted((ROOT / "assets/prompt-templates").glob("*.md")),
            *sorted((ROOT / "scripts").glob("*.py")),
        ]
        combined = default_skill + "\n" + "\n".join(
            path.read_text(encoding="utf-8") for path in paths
        )
        for forbidden in (
            "high velocity star",
            "astro-ph.ga",
            "astro-ph.sr",
            "galactic_rest_frame_velocity",
            "unbound_probability",
            "2401.02017v1",
            "assets/demo-hvs",
        ):
            self.assertNotIn(forbidden, combined.casefold())

    def test_optional_hvs_case_is_explicit_and_not_scaffolded(self) -> None:
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        optional = skill.split("## Optional classroom case", 1)[1]
        reference = (ROOT / "references/hvs-example.md").read_text(encoding="utf-8")
        project = json.loads(
            (ROOT / "assets/demo-hvs/project.json").read_text(encoding="utf-8")
        )
        scaffold = (ROOT / "scripts/scaffold.py").read_text(encoding="utf-8")
        self.assertIn("explicitly selects", optional)
        self.assertIn("references/hvs-example.md", optional)
        self.assertIn("Do not hard-code query terms", reference)
        self.assertEqual(project["project_id"], "demo-hvs-catalog")
        self.assertNotIn("assets/demo-hvs", scaffold)

    def test_scripts_do_not_import_production_stella(self) -> None:
        for path in (ROOT / "scripts").glob("*.py"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("from stella", text)
            self.assertNotIn("import stella", text)

    def test_distributed_skill_surface_is_english_only(self) -> None:
        paths = [ROOT / "SKILL.md"]
        paths.extend(sorted((ROOT / "references").glob("*.md")))
        paths.extend(
            path
            for path in sorted((ROOT / "assets").rglob("*"))
            if path.is_file() and path.name != ".DS_Store"
        )
        paths.extend(sorted((ROOT / "scripts").glob("*.py")))
        han = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
        for path in paths:
            self.assertIsNone(
                han.search(path.read_text(encoding="utf-8")),
                path.relative_to(ROOT).as_posix(),
            )


if __name__ == "__main__":
    unittest.main()
