#!/usr/bin/env python3
"""Build a standalone scientific-data harness one teaching stage at a time."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from build_contract import generate_contract


SKILL_ROOT = Path(__file__).resolve().parents[1]
STAGES = ("foundation", "acquisition", "contract", "workspace", "validation", "benchmark")
PROJECT_GITIGNORE = """.DS_Store
.venv/
__pycache__/
*.py[cod]
*.tmp
literature/**/source-package.bin
literature/**/source/
runs/
benchmark/private/
"""
PROJECT_DATA_README = """# Data layers

- `contributions/` stores promotion-ready one-paper records, partitioned by paper and retaining extraction evidence.
- `objects/` is reserved for an independent entity-resolution workflow that may later combine contributions from multiple papers.

The minimal harness never writes to `objects/`. Identical IDs in different papers are only potential-duplicate signals and never trigger automatic merging.
"""
STAGE_COPIES = {
    "foundation": (
        ("scripts/_common.py", "scripts/_common.py"),
        ("requirements.txt", "requirements.txt"),
    ),
    "acquisition": (("scripts/fetch.py", "scripts/fetch.py"),),
    "contract": (("scripts/build_contract.py", "scripts/build_contract.py"),),
    "workspace": (
        ("scripts/prepare.py", "scripts/prepare.py"),
        ("assets/prompt-templates/launch.md", "prompts/launch.md"),
        ("assets/prompt-templates/extract.basic.md", "prompts/extract.basic.md"),
        ("assets/prompt-templates/extract.evidence.md", "prompts/extract.evidence.md"),
        ("assets/prompt-templates/repair.evidence.md", "prompts/repair.evidence.md"),
    ),
    "validation": (
        ("scripts/_validation.py", "scripts/_validation.py"),
        ("scripts/check.py", "scripts/check.py"),
    ),
    "benchmark": (("scripts/score.py", "scripts/score.py"),),
}


def copy_exact(source: Path, target: Path) -> str:
    if target.exists():
        if not target.is_file() or target.read_bytes() != source.read_bytes():
            raise ValueError(f"refusing to overwrite different file: {target}")
        return "unchanged"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    return "created"


def write_exact(target: Path, value: str) -> str:
    if target.exists():
        if not target.is_file() or target.read_text(encoding="utf-8") != value:
            raise ValueError(f"refusing to overwrite different file: {target}")
        return "unchanged"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(value, encoding="utf-8")
    return "created"


def initialize_git(target: Path) -> None:
    if (target / ".git").exists():
        return
    completed = subprocess.run(
        ["git", "init", "-b", "main"],
        cwd=target,
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode == 0:
        return
    fallback = subprocess.run(
        ["git", "init"],
        cwd=target,
        check=False,
        capture_output=True,
        text=True,
    )
    if fallback.returncode != 0:
        raise RuntimeError(f"git init failed: {fallback.stderr.strip()}")
    subprocess.run(
        ["git", "branch", "-m", "main"],
        cwd=target,
        check=True,
        capture_output=True,
        text=True,
    )


def require_foundation(target: Path) -> None:
    if not (target / "project.json").is_file() or not (target / "scripts" / "_common.py").is_file():
        raise ValueError("foundation stage must be completed first")


def scaffold_stage(
    target: Path,
    stage: str,
    *,
    initialize_git_repository: bool = True,
) -> dict[str, Any]:
    target = target.expanduser().resolve()
    if stage not in STAGES:
        raise ValueError(f"stage must be one of: {', '.join(STAGES)}")
    target.mkdir(parents=True, exist_ok=True)
    changes: dict[str, str] = {}

    if stage == "foundation":
        for relative in (
            "data/contributions",
            "data/objects",
            "literature",
            "logs/arxiv-search",
            "runs",
            "scores",
            "benchmark/private",
        ):
            (target / relative).mkdir(parents=True, exist_ok=True)
        changes["data/README.md"] = write_exact(target / "data" / "README.md", PROJECT_DATA_README)
        changes[".gitignore"] = write_exact(target / ".gitignore", PROJECT_GITIGNORE)
        project_target = target / "project.json"
        if not project_target.exists():
            shutil.copy2(SKILL_ROOT / "assets" / "blank-project" / "project.json", project_target)
            changes["project.json"] = "created"
        else:
            changes["project.json"] = "preserved"
        if initialize_git_repository:
            initialize_git(target)
    else:
        require_foundation(target)

    for source_relative, target_relative in STAGE_COPIES[stage]:
        changes[target_relative] = copy_exact(
            SKILL_ROOT / source_relative,
            target / target_relative,
        )

    generated: list[str] = []
    if stage == "contract":
        result = generate_contract(target)
        generated = result["generated"]
    return {
        "status": "ready",
        "target": str(target),
        "stage": stage,
        "changes": changes,
        "generated": generated,
        "next_stage": STAGES[STAGES.index(stage) + 1] if stage != STAGES[-1] else None,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--stage", choices=STAGES, required=True)
    parser.add_argument("--no-git", action="store_true", help="Skip local git init during foundation.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = scaffold_stage(
            args.target,
            args.stage,
            initialize_git_repository=not args.no_git,
        )
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
