#!/usr/bin/env python3
"""Generate two schemas and plain-language rules from project.json."""

from __future__ import annotations

import argparse
import json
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


def generate_contract(project_root: Path) -> dict[str, Any]:
    project_root = project_root.expanduser().resolve()
    project_path = project_root / "project.json"
    if not project_path.is_file():
        raise ValueError(f"project.json does not exist: {project_path}")
    project = validate_project(read_json(project_path))
    atomic_write_json(project_root / "schema.basic.json", build_schema(project, "basic"))
    atomic_write_json(project_root / "schema.evidence.json", build_schema(project, "evidence"))
    atomic_write_text(project_root / "rules.md", build_rules(project))
    return {
        "status": "ready",
        "project_root": str(project_root),
        "project_id": project["project_id"],
        "quantities": [quantity["name"] for quantity in project["quantities"]],
        "generated": ["schema.basic.json", "schema.evidence.json", "rules.md"],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = generate_contract(args.project_root)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
