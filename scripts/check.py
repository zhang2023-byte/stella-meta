#!/usr/bin/env python3
"""Validate one bundle prediction, preserve the attempt, and optionally promote it."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from _common import (
    atomic_write_json,
    is_within,
    normalized_object_filename,
    read_json,
    sha256_file,
    utc_now,
)
from _validation import find_project_root, read_run, validate_artifact


def attempt_directories(bundle: Path) -> list[Path]:
    return sorted(
        path
        for path in (bundle / "attempts").glob("attempt-*")
        if path.is_dir()
    )


def latest_matching_report(bundle: Path, prediction: Path) -> dict[str, Any] | None:
    if not prediction.is_file():
        return None
    digest = sha256_file(prediction)
    for directory in reversed(attempt_directories(bundle)):
        report_path = directory / "report.json"
        if not report_path.is_file():
            continue
        report = read_json(report_path)
        if report.get("prediction_sha256") == digest:
            return report
    return None


def record_attempt(bundle: Path, prediction: Path) -> dict[str, Any]:
    run = read_run(bundle)
    existing = attempt_directories(bundle)
    maximum = 1 + int(run.get("repair_budget") or 0)
    if len(existing) >= maximum:
        raise ValueError(
            f"attempt budget exhausted for {run['arm']}: maximum {maximum} attempt(s)"
        )
    validation = validate_artifact(bundle, prediction, verify_inputs=True)
    index = len(existing) + 1
    attempt = bundle / "attempts" / f"attempt-{index:02d}"
    attempt.mkdir(parents=False, exist_ok=False)
    if prediction.is_file():
        shutil.copy2(prediction, attempt / "prediction.json")
        digest = sha256_file(prediction)
    else:
        digest = None
    valid = bool(validation["l0"]["final_valid"])
    if valid and index == 1:
        classification = "valid_first_pass"
    elif valid:
        classification = "valid_after_correction"
    else:
        classification = "invalid"
    report = {
        "schema_version": 1,
        "created_at": utc_now(),
        "experiment_id": run["experiment_id"],
        "arm": run["arm"],
        "paper_id": run["paper_id"],
        "attempt": index,
        "prediction_sha256": digest,
        "classification": classification,
        "status": "valid" if valid else "invalid",
        "l0": validation["l0"],
        "identity_ids": validation["identity_ids"],
        "accepted_core_ids": validation["accepted_core_ids"],
        "evidence_counts": validation["evidence_counts"],
        "errors": validation["errors"],
    }
    atomic_write_json(attempt / "report.json", report)
    atomic_write_json(bundle / "latest_report.json", report)
    return report


def promote_prediction(bundle: Path, project_root: Path, prediction: Path, report: dict[str, Any]) -> list[str]:
    run = read_run(bundle)
    if run["arm"] != "A2":
        raise ValueError("only a valid A2 result may be promoted")
    if report.get("status") != "valid":
        raise ValueError("promotion requires a fully valid prediction")
    expected_root = find_project_root(bundle)
    project_root = project_root.expanduser().resolve()
    if project_root != expected_root:
        raise ValueError("project-root does not match the bundle project")
    document = read_json(prediction)
    objects = document.get("objects") if isinstance(document, dict) else None
    if not isinstance(objects, list):
        raise ValueError("prediction objects are unavailable")
    object_root = project_root / "data" / "objects"
    object_root.mkdir(parents=True, exist_ok=True)
    staged: list[tuple[Path, dict[str, Any]]] = []
    seen_targets: dict[Path, str] = {}
    for item in objects:
        identifier = str(item["id"])
        target = object_root / normalized_object_filename(identifier)
        if target in seen_targets and seen_targets[target] != identifier:
            raise ValueError(
                f"normalized filename collision: {seen_targets[target]!r} and {identifier!r}"
            )
        seen_targets[target] = identifier
        if target.exists() and read_json(target) != item:
            raise ValueError(f"refusing to overwrite a different object: {target.name}")
        staged.append((target, item))
    promoted: list[str] = []
    for target, item in staged:
        if not target.exists():
            atomic_write_json(target, item)
        promoted.append(target.relative_to(project_root).as_posix())
    return promoted


def check_bundle(
    bundle: Path,
    *,
    prediction: Path | None = None,
    promote: bool = False,
    project_root: Path | None = None,
) -> dict[str, Any]:
    bundle = bundle.expanduser().resolve()
    run = read_run(bundle)
    expected_prediction = (bundle / run["output"]).resolve()
    prediction = expected_prediction if prediction is None else prediction.expanduser().resolve()
    if prediction != expected_prediction or not is_within(prediction, bundle):
        raise ValueError("prediction path must be the bundle output/prediction.json")

    report = latest_matching_report(bundle, prediction) if promote else None
    if report is None:
        report = record_attempt(bundle, prediction)
    elif not validate_artifact(bundle, prediction, verify_inputs=True)["l0"][
        "final_valid"
    ]:
        raise ValueError("prediction or frozen inputs changed after validation")
    result: dict[str, Any] = {"report": report}
    if promote:
        if project_root is None:
            raise ValueError("--project-root is required with --promote")
        result["promoted"] = promote_prediction(
            bundle, project_root, prediction, report
        )
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--prediction", type=Path)
    parser.add_argument("--promote", action="store_true")
    parser.add_argument("--project-root", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = check_bundle(
            args.bundle,
            prediction=args.prediction,
            promote=args.promote,
            project_root=args.project_root,
        )
    except (OSError, ValueError, json.JSONDecodeError, RuntimeError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["report"]["status"] == "valid" else 1


if __name__ == "__main__":
    raise SystemExit(main())
