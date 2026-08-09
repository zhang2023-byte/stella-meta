#!/usr/bin/env python3
"""Initialize or deterministically refresh a Stella Meta project."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from _common import (
    atomic_write_json,
    atomic_write_text,
    build_rules,
    build_schema,
    read_json,
    validate_project,
)


SKILL_ROOT = Path(__file__).resolve().parents[1]
BLANK_PROJECT = SKILL_ROOT / "assets" / "blank-project" / "project.json"
PROJECT_GITIGNORE = """.DS_Store
.venv/
__pycache__/
*.py[cod]
*.tmp
sources/cache/**/source-package.bin
sources/cache/**/source/
benchmark/private/
"""


def initialize_git_repository(target: Path) -> None:
    if (target / ".git").exists():
        return
    completed = subprocess.run(
        ["git", "init", "-b", "main"],
        cwd=target,
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        completed = subprocess.run(
            ["git", "init"],
            cwd=target,
            check=False,
            capture_output=True,
            text=True,
        )
        if completed.returncode != 0:
            raise RuntimeError(f"git init failed: {completed.stderr.strip()}")
        subprocess.run(
            ["git", "branch", "-m", "main"],
            cwd=target,
            check=True,
            capture_output=True,
            text=True,
        )


def initialize_project(
    target: Path,
    *,
    project_source: Path | None = None,
    initialize_git: bool = True,
) -> dict[str, Any]:
    target = target.expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    for relative in ("data/objects", "sources", "experiments", "scores"):
        (target / relative).mkdir(parents=True, exist_ok=True)
    atomic_write_text(target / ".gitignore", PROJECT_GITIGNORE)
    if initialize_git:
        initialize_git_repository(target)

    project_path = target / "project.json"
    if project_source is not None:
        source = project_source.expanduser().resolve()
        if project_path.exists() and project_path.read_bytes() != source.read_bytes():
            raise ValueError("project.json already exists with different content")
        if not project_path.exists():
            shutil.copy2(source, project_path)
    if not project_path.exists():
        shutil.copy2(BLANK_PROJECT, project_path)
        return {
            "status": "needs_contract",
            "target": str(target),
            "next": "Fill project.json with the expert-confirmed contract, then rerun init.py.",
        }

    try:
        project = validate_project(read_json(project_path))
    except (ValueError, json.JSONDecodeError) as exc:
        return {
            "status": "needs_contract",
            "target": str(target),
            "error": str(exc),
            "next": "Complete project.json with the expert-confirmed contract, then rerun init.py.",
        }

    atomic_write_json(target / "schema.json", build_schema(project))
    atomic_write_text(target / "rules.md", build_rules(project))
    return {
        "status": "ready",
        "target": str(target),
        "generated": ["schema.json", "rules.md"],
        "project_id": project["project_id"],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument(
        "--project",
        type=Path,
        help="Optional confirmed project.json to copy into a new target.",
    )
    parser.add_argument("--no-git", action="store_true", help="Skip local git init.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = initialize_project(
            args.target,
            project_source=args.project,
            initialize_git=not args.no_git,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "ready" else 3


if __name__ == "__main__":
    raise SystemExit(main())
