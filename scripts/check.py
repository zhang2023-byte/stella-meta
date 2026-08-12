#!/usr/bin/env python3
"""Validate one prediction, preserve the attempt, and optionally promote it."""

from __future__ import annotations

import argparse
import copy
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

from _common import atomic_write_json, is_within, normalized_record_filename, read_json, sha256_file, utc_now
from _validation import find_project_root, read_run, validate_artifact


REPAIR_PATH_RE = re.compile(
    r"^objects\[(?P<object>\d+)\](?:\.id_evidence|\.fields\.(?P<field>[a-z][a-z0-9_]*)\.evidence)$"
)


def attempt_directories(bundle: Path) -> list[Path]:
    return sorted(path for path in (bundle / "attempts").glob("attempt-*") if path.is_dir())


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


def masked_for_repair(document: Any, allowed_paths: list[str]) -> Any:
    masked = copy.deepcopy(document)
    if not isinstance(masked, dict) or not isinstance(masked.get("objects"), list):
        return masked
    for path in allowed_paths:
        match = REPAIR_PATH_RE.fullmatch(path)
        if match is None:
            raise ValueError(f"invalid repair path in previous report: {path}")
        object_index = int(match.group("object"))
        if object_index >= len(masked["objects"]):
            raise ValueError(f"repair path no longer exists: {path}")
        item = masked["objects"][object_index]
        if not isinstance(item, dict):
            raise ValueError(f"repair path no longer exists: {path}")
        field = match.group("field")
        if field is None:
            if "id_evidence" not in item:
                raise ValueError(f"repair path no longer exists: {path}")
            item["id_evidence"] = "<repairable-evidence>"
            continue
        fields = item.get("fields")
        value = fields.get(field) if isinstance(fields, dict) else None
        if not isinstance(value, dict) or "evidence" not in value:
            raise ValueError(f"repair path no longer exists: {path}")
        value["evidence"] = "<repairable-evidence>"
    return masked


def verify_repair_drift(
    previous_prediction: Any,
    prediction: Any,
    allowed_paths: list[str],
) -> None:
    if masked_for_repair(previous_prediction, allowed_paths) != masked_for_repair(
        prediction, allowed_paths
    ):
        raise ValueError(
            "repair changed scientific content or evidence outside the permitted error paths"
        )


def record_attempt(bundle: Path, prediction: Path) -> dict[str, Any]:
    run = read_run(bundle)
    existing = attempt_directories(bundle)
    if len(existing) >= run["max_attempts"]:
        raise ValueError(
            f"attempt budget exhausted for {run['run_id']}: maximum {run['max_attempts']} attempt(s)"
        )
    validation = validate_artifact(bundle, prediction, verify_inputs=True)
    index = len(existing) + 1
    if existing:
        previous_report = read_json(existing[-1] / "report.json")
        repair = previous_report.get("repair") if isinstance(previous_report, dict) else None
        if not isinstance(repair, dict) or not repair.get("available"):
            raise ValueError("the previous attempt is not eligible for evidence repair")
        allowed_paths = repair.get("allowed_paths")
        if not isinstance(allowed_paths, list) or not all(
            isinstance(path, str) for path in allowed_paths
        ):
            raise ValueError("the previous attempt has no valid repair scope")
        verify_repair_drift(
            read_json(existing[-1] / "prediction.json"),
            validation["document"],
            allowed_paths,
        )
    attempt = bundle / "attempts" / f"attempt-{index:02d}"
    attempt.mkdir(parents=False, exist_ok=False)
    digest: str | None = None
    if prediction.is_file():
        shutil.copy2(prediction, attempt / "prediction.json")
        digest = sha256_file(prediction)
    valid = bool(validation["l0"]["promotion_ready"])
    if valid:
        classification = "valid"
    elif validation["l0"]["artifact_valid"] and validation["l0"]["evidence_required"]:
        classification = "evidence_incomplete"
    else:
        classification = "invalid"
    attempts_remaining = run["max_attempts"] - index
    repair_available = bool(
        classification == "evidence_incomplete"
        and attempts_remaining > 0
        and validation["repairable_paths"]
    )
    report = {
        "schema_version": 2,
        "created_at": utc_now(),
        "run_id": run["run_id"],
        "profile": run["profile"],
        "paper_id": run["paper_id"],
        "attempt": index,
        "prediction_sha256": digest,
        "classification": classification,
        "status": classification,
        "l0": validation["l0"],
        "identity_ids": validation["identity_ids"],
        "accepted_fields": validation["accepted_fields"],
        "evidence_counts": validation["evidence_counts"],
        "errors": validation["errors"],
        "artifact_errors": validation["artifact_errors"],
        "evidence_errors": validation["evidence_errors"],
        "repair": {
            "available": repair_available,
            "attempts_remaining": attempts_remaining,
            "allowed_paths": validation["repairable_paths"] if repair_available else [],
        },
    }
    atomic_write_json(attempt / "report.json", report)
    atomic_write_json(bundle / "latest_report.json", report)
    return report


def contribution_payload(paper_id: str, item: dict[str, Any]) -> dict[str, Any]:
    local_id = str(item["id"])
    return {
        "schema_version": 1,
        "contribution_id": f"{paper_id}#{local_id}",
        "paper_id": paper_id,
        "local_id": local_id,
        "record": item,
    }


def existing_contributions(contribution_root: Path) -> list[tuple[Path, dict[str, Any]]]:
    records: list[tuple[Path, dict[str, Any]]] = []
    if not contribution_root.exists():
        return records
    for path in sorted(contribution_root.glob("*/*.json")):
        payload = read_json(path)
        if not isinstance(payload, dict) or not all(
            isinstance(payload.get(key), str)
            for key in ("contribution_id", "paper_id", "local_id")
        ):
            raise ValueError(f"invalid existing contribution record: {path}")
        records.append((path, payload))
    return records


def potential_duplicate_hints(
    project_root: Path,
    paper_id: str,
    items: list[dict[str, Any]],
) -> list[dict[str, str]]:
    hints: list[dict[str, str]] = []
    contribution_root = project_root / "data" / "contributions"
    for path, existing in existing_contributions(contribution_root):
        if existing["paper_id"] == paper_id:
            continue
        for item in items:
            local_id = str(item["id"])
            if existing["local_id"] != local_id:
                continue
            hints.append(
                {
                    "new_contribution_id": f"{paper_id}#{local_id}",
                    "existing_contribution_id": existing["contribution_id"],
                    "existing_path": path.relative_to(project_root).as_posix(),
                    "reason": "exact_local_id_across_papers",
                }
            )
    return hints


def promote_prediction(
    bundle: Path,
    project_root: Path,
    prediction: Path,
    report: dict[str, Any],
) -> dict[str, Any]:
    run = read_run(bundle)
    if run["profile"] != "evidence":
        raise ValueError("promotion requires an evidence-profile bundle")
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

    paper_id = run["paper_id"]
    contribution_root = project_root / "data" / "contributions"
    paper_directory = normalized_record_filename(paper_id).removesuffix(".json")
    paper_root = contribution_root / paper_directory
    paper_root.mkdir(parents=True, exist_ok=True)
    staged: list[tuple[Path, dict[str, Any]]] = []
    seen: dict[Path, str] = {}
    for item in objects:
        identifier = str(item["id"])
        target = paper_root / normalized_record_filename(identifier)
        if target in seen and seen[target] != identifier:
            raise ValueError(f"normalized filename collision: {seen[target]!r} and {identifier!r}")
        seen[target] = identifier
        contribution = contribution_payload(paper_id, item)
        if target.exists() and read_json(target) != contribution:
            raise ValueError(f"refusing to overwrite a different contribution: {target.name}")
        staged.append((target, contribution))
    duplicate_hints = potential_duplicate_hints(project_root, paper_id, objects)
    promoted: list[str] = []
    for target, contribution in staged:
        if not target.exists():
            atomic_write_json(target, contribution)
        promoted.append(target.relative_to(project_root).as_posix())
    return {
        "promoted": promoted,
        "potential_duplicates": duplicate_hints,
    }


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

    report = latest_matching_report(bundle, prediction)
    if report is None:
        report = record_attempt(bundle, prediction)
    else:
        current = validate_artifact(bundle, prediction, verify_inputs=True)
        if not current["l0"]["input_integrity"]:
            raise ValueError("frozen inputs changed after validation")
        if promote and not current["l0"]["promotion_ready"]:
            raise ValueError("prediction is not promotion-ready")
    result: dict[str, Any] = {"report": report}
    if promote:
        if project_root is None:
            raise ValueError("--project-root is required with --promote")
        promotion = promote_prediction(bundle, project_root, prediction, report)
        result.update(promotion)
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
