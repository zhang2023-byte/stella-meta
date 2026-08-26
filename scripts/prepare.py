#!/usr/bin/env python3
"""Prepare one neutral bundle from a source package downloaded by fetch.py."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path, PurePosixPath
from typing import Any

from _common import (
    PROFILES,
    atomic_write_json,
    atomic_write_text,
    generated_contract_matches,
    is_macos_metadata_path,
    is_within,
    line_numbered,
    read_json,
    sha256_file,
    utc_now,
    utc_path_stamp,
    validate_arxiv_id,
    validate_project,
)


SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
VERSIONED_ARXIV_ID_RE = re.compile(r"v\d+$")
TEMPLATE_TOKEN_RE = re.compile(r"\{\{[A-Z_]+\}\}")


def require_segment(value: str, label: str) -> str:
    value = value.strip()
    if not SEGMENT_RE.fullmatch(value):
        raise ValueError(f"{label} must be a safe 1-128 character path segment")
    return value


def render_template(path: Path, replacements: dict[str, str]) -> str:
    text = path.read_text(encoding="utf-8")
    for token, value in replacements.items():
        text = text.replace(f"{{{{{token}}}}}", value)
    unresolved = sorted(set(TEMPLATE_TOKEN_RE.findall(text)))
    if unresolved:
        raise ValueError(f"unresolved prompt template tokens in {path.name}: {unresolved}")
    return text


def rendered_prompts(
    project_root: Path,
    project: dict[str, Any],
    paper_id: str,
    profile: str,
    bundle: Path,
) -> tuple[str, str, str]:
    prompt_root = project_root / "prompts"
    quantity_names = "、".join(f"`{quantity['name']}`" for quantity in project["quantities"])
    task = render_template(
        prompt_root / f"extract.{profile}.md",
        {
            "PAPER_ID": paper_id,
            "QUESTION": project["question"],
            "QUANTITY_NAMES": quantity_names,
        },
    )
    launch = render_template(
        prompt_root / "launch.md",
        {"BUNDLE_PATH": str(bundle)},
    )
    repair = render_template(
        prompt_root / "repair.evidence.md",
        {"BUNDLE_PATH": str(bundle)},
    )
    return task, launch, repair


def bundle_manifest(bundle: Path) -> dict[str, Any]:
    files: list[dict[str, Any]] = []
    for path in sorted(bundle.rglob("*")):
        if (
            not path.is_file()
            or path.name == "input_manifest.json"
            or is_macos_metadata_path(path.relative_to(bundle))
        ):
            continue
        relative = path.relative_to(bundle).as_posix()
        if relative.startswith(("output/", "attempts/")):
            continue
        if any(token in relative.lower() for token in ("gold", "score", "prediction", "extraction")):
            raise ValueError(f"forbidden bundle input path: {relative}")
        files.append(
            {
                "path": relative,
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
        )
    return {
        "schema_version": 4,
        "isolation": "soft-one-paper-bundle",
        "files": files,
        "excluded": [
            "expert gold",
            "prior extractions",
            "score details",
            "other papers",
            "earlier conversations",
        ],
    }


def normalize_runtime(
    runtime: str | None,
    runtime_version: str | None,
    model: str | None,
) -> dict[str, str] | None:
    values = (runtime, runtime_version, model)
    if not any(value is not None for value in values):
        return None
    if not all(isinstance(value, str) and value.strip() for value in values):
        raise ValueError("runtime, runtime-version, and model must be supplied together")
    assert runtime is not None and runtime_version is not None and model is not None
    return {
        "name": runtime.strip(),
        "version": runtime_version.strip(),
        "model": model.strip(),
    }


def source_record_path(source_dir: Path, value: Any, label: str) -> tuple[Path, Path]:
    if not isinstance(value, str) or not value or "\\" in value:
        raise ValueError(f"{label} must be a safe source path")
    pure = PurePosixPath(value)
    if pure.is_absolute() or ".." in pure.parts or len(pure.parts) < 2 or pure.parts[0] != "source":
        raise ValueError(f"{label} must stay under source/")
    relative = Path(*pure.parts[1:])
    path = (source_dir / "source" / relative).resolve()
    if not is_within(path, source_dir / "source"):
        raise ValueError(f"{label} escapes source/")
    return path, relative


def validate_fetched_source(source_dir: Path) -> tuple[dict[str, Any], list[tuple[Path, Path]]]:
    source_dir = source_dir.expanduser().resolve()
    manifest_path = source_dir / "source_manifest.json"
    manifest = read_json(manifest_path)
    if not isinstance(manifest, dict) or manifest.get("source_kind") != "arxiv":
        raise ValueError("source-dir must come from fetch.py source")
    paper_id = validate_arxiv_id(manifest.get("arxiv_id"))
    if not VERSIONED_ARXIV_ID_RE.search(paper_id):
        raise ValueError("source manifest must use an explicit arXiv version such as v1")
    records = manifest.get("files")
    if not isinstance(records, list) or not records:
        raise ValueError("source manifest has no files")
    source_root = source_dir / "source"
    if not source_root.is_dir():
        raise ValueError("source directory is missing")
    if any(path.is_symlink() for path in source_root.rglob("*")):
        raise ValueError("source directory may not contain symbolic links")

    files: list[tuple[Path, Path]] = []
    recorded: set[str] = set()
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise ValueError(f"source manifest files[{index}] must be an object")
        path, relative = source_record_path(source_dir, record.get("path"), f"files[{index}].path")
        key = relative.as_posix()
        if is_macos_metadata_path(relative):
            raise ValueError(f"source manifest records macOS metadata: {key}")
        if key in recorded:
            raise ValueError(f"duplicate source manifest path: {key}")
        recorded.add(key)
        if not path.is_file():
            raise ValueError(f"source file is missing: {key}")
        if path.stat().st_size != record.get("bytes"):
            raise ValueError(f"source file size changed: {key}")
        if sha256_file(path) != record.get("sha256"):
            raise ValueError(f"source file hash changed: {key}")
        files.append((path, relative))

    actual = {
        path.relative_to(source_root).as_posix()
        for path in source_root.rglob("*")
        if path.is_file() and not is_macos_metadata_path(path.relative_to(source_root))
    }
    if actual != recorded:
        raise ValueError("source directory contents do not match source_manifest.json")
    main_path, main_relative = source_record_path(source_dir, manifest.get("main_tex"), "main_tex")
    if main_relative.as_posix() not in recorded or main_path.suffix.lower() != ".tex":
        raise ValueError("source manifest main_tex must name a recorded TeX file")
    return manifest, files


def prepare_bundle(
    project_root: Path,
    arxiv_id: str,
    *,
    run_id: str | None,
    profile: str,
    runtime: str | None = None,
    runtime_version: str | None = None,
    model: str | None = None,
    max_attempts: int | None = None,
) -> dict[str, Any]:
    project_root = project_root.expanduser().resolve()
    arxiv_id = validate_arxiv_id(arxiv_id)
    if not VERSIONED_ARXIV_ID_RE.search(arxiv_id):
        raise ValueError("arxiv-id must include an explicit version such as v1")
    source_dir = project_root / "literature" / arxiv_id
    selected_run_id = require_segment(
        run_id if run_id is not None else f"{utc_path_stamp()}-{profile}",
        "run-id",
    )
    if profile not in PROFILES:
        raise ValueError(f"profile must be one of: {', '.join(PROFILES)}")
    if max_attempts is None:
        max_attempts = 2 if profile == "evidence" else 1
    if max_attempts < 1:
        raise ValueError("max-attempts must be at least 1")
    runtime_record = normalize_runtime(runtime, runtime_version, model)
    project = validate_project(read_json(project_root / "project.json"))
    if not generated_contract_matches(project_root):
        raise ValueError("generated contract is missing or stale; rerun build_contract.py")
    source_manifest, source_files = validate_fetched_source(source_dir)
    paper_id = source_manifest["arxiv_id"]
    if paper_id != arxiv_id:
        raise ValueError("literature source manifest does not match arxiv-id")

    bundle = project_root / "runs" / paper_id / selected_run_id
    if bundle.exists():
        raise ValueError(f"run already exists: {bundle}")
    (bundle / "input" / "source").mkdir(parents=True)
    (bundle / "input" / "lines").mkdir()
    (bundle / "contract").mkdir()
    (bundle / "output").mkdir()
    (bundle / "attempts").mkdir()

    for source, relative in source_files:
        destination = bundle / "input" / "source" / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        if relative.suffix.lower() == ".tex":
            text = source.read_text(encoding="utf-8", errors="replace")
            numbered = bundle / "input" / "lines" / Path(relative.as_posix() + ".lines.txt")
            atomic_write_text(numbered, line_numbered(text))

    shutil.copy2(source_dir / "source_manifest.json", bundle / "input" / "arxiv_source_manifest.json")
    main_relative = Path(*PurePosixPath(source_manifest["main_tex"]).parts[1:])
    atomic_write_json(
        bundle / "input" / "source.json",
        {
            "paper_id": paper_id,
            "source_kind": "arxiv",
            "source_manifest_sha256": sha256_file(source_dir / "source_manifest.json"),
            "main_tex": f"input/source/{main_relative.as_posix()}",
            "file_count": len(source_files),
        },
    )
    shutil.copy2(project_root / "project.json", bundle / "contract" / "project.json")
    shutil.copy2(project_root / f"schema.{profile}.json", bundle / "contract" / "schema.json")
    shutil.copy2(project_root / "rules.md", bundle / "contract" / "rules.md")
    task, launch, repair = rendered_prompts(project_root, project, paper_id, profile, bundle)
    atomic_write_text(bundle / "task.md", task)
    atomic_write_text(bundle / "launch_prompt.md", launch)
    atomic_write_text(bundle / "repair_prompt.md", repair)
    atomic_write_json(
        bundle / "run.json",
        {
            "schema_version": 4,
            "run_id": selected_run_id,
            "project_id": project["project_id"],
            "paper_id": paper_id,
            "profile": profile,
            "output": "output/extraction.json",
            "max_attempts": max_attempts,
            "runtime": runtime_record,
            "created_at": utc_now(),
        },
    )
    atomic_write_json(bundle / "input_manifest.json", bundle_manifest(bundle))
    return {
        "status": "ready",
        "bundle": str(bundle),
        "run_id": selected_run_id,
        "paper_id": paper_id,
        "profile": profile,
        "max_attempts": max_attempts,
        "metadata": [
            "task.md",
            "launch_prompt.md",
            "repair_prompt.md",
            "run.json",
            "input_manifest.json",
        ],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--arxiv-id", required=True, help="A versioned ID already in literature/.")
    parser.add_argument("--run-id", help="Optional readable run name; defaults to UTC-profile.")
    parser.add_argument("--profile", choices=PROFILES, required=True)
    parser.add_argument("--runtime")
    parser.add_argument("--runtime-version")
    parser.add_argument("--model")
    parser.add_argument(
        "--max-attempts",
        type=int,
        help="Override the default attempt budget (basic: 1, evidence: 2).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = prepare_bundle(
            args.project_root,
            args.arxiv_id,
            run_id=args.run_id,
            profile=args.profile,
            runtime=args.runtime,
            runtime_version=args.runtime_version,
            model=args.model,
            max_attempts=args.max_attempts,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
