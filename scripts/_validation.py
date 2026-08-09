"""Input-integrity, structure, schema, and direct-evidence validation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

try:
    from jsonschema import Draft202012Validator
except ImportError as exc:  # pragma: no cover - exercised by CLI environment checks
    raise RuntimeError(
        "jsonschema is required; install dependencies with "
        "`python -m pip install -r requirements.txt`"
    ) from exc

from _common import is_within, normalize_space, read_json, sha256_file, validate_project


def find_project_root(bundle: Path) -> Path:
    bundle = bundle.expanduser().resolve()
    for parent in (bundle, *bundle.parents):
        if (parent / "project.json").is_file() and (parent / "schema.json").is_file():
            return parent
    raise ValueError("unable to locate project root above bundle")


def read_run(bundle: Path) -> dict[str, Any]:
    run = read_json(bundle / "run.json")
    if not isinstance(run, dict) or run.get("arm") not in {"A0", "A1", "A2"}:
        raise ValueError("bundle run.json is missing or invalid")
    expected_output = run.get("output")
    if expected_output != "output/prediction.json":
        raise ValueError("bundle run.json contains an invalid output path")
    output = (bundle / expected_output).resolve()
    if not is_within(output, bundle):
        raise ValueError("bundle output path escapes the bundle")
    return run


def protected_bundle_files(bundle: Path) -> set[str]:
    result: set[str] = set()
    for path in bundle.rglob("*"):
        if not path.is_file() or path.name in {"input_manifest.json", "latest_report.json"}:
            continue
        relative = path.relative_to(bundle).as_posix()
        if relative.startswith(("output/", "attempts/")):
            continue
        result.add(relative)
    return result


def verify_input_manifest(bundle: Path) -> list[str]:
    errors: list[str] = []
    try:
        manifest = read_json(bundle / "input_manifest.json")
    except (OSError, json.JSONDecodeError) as exc:
        return [f"input_manifest.json is missing or invalid: {exc}"]
    items = manifest.get("files") if isinstance(manifest, dict) else None
    if not isinstance(items, list):
        return ["input manifest files must be a list"]
    expected_paths: set[str] = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(f"input manifest item {index} is not an object")
            continue
        relative = str(item.get("path") or "")
        path = (bundle / relative).resolve()
        if not relative or not is_within(path, bundle):
            errors.append(f"unsafe input manifest path: {relative!r}")
            continue
        if relative in expected_paths:
            errors.append(f"duplicate input manifest path: {relative}")
            continue
        expected_paths.add(relative)
        if not path.is_file():
            errors.append(f"missing input: {relative}")
            continue
        if path.stat().st_size != item.get("bytes"):
            errors.append(f"input size changed: {relative}")
        if sha256_file(path) != item.get("sha256"):
            errors.append(f"input hash changed: {relative}")
    actual_paths = protected_bundle_files(bundle)
    for relative in sorted(actual_paths - expected_paths):
        errors.append(f"unexpected protected input: {relative}")
    for relative in sorted(expected_paths - actual_paths):
        if not any(error.endswith(relative) for error in errors):
            errors.append(f"missing protected input: {relative}")
    return errors


def load_json_artifact(path: Path) -> tuple[Any | None, list[str]]:
    if not path.is_file():
        return None, ["output is missing"]
    try:
        return read_json(path), []
    except json.JSONDecodeError as exc:
        return None, [f"output is not valid JSON: {exc}"]


def identity_view(document: Any) -> tuple[bool, list[str], list[str]]:
    errors: list[str] = []
    if not isinstance(document, dict):
        return False, [], ["output must be one JSON object"]
    objects = document.get("objects")
    if not isinstance(objects, list):
        return False, [], ["objects must be an array"]
    identities: list[str] = []
    for index, item in enumerate(objects):
        if not isinstance(item, dict):
            errors.append(f"objects[{index}] must be an object")
            continue
        identifier = item.get("id")
        if not isinstance(identifier, str) or not identifier.strip():
            errors.append(f"objects[{index}].id must be a non-empty string")
            continue
        identities.append(identifier.strip())
    if len(identities) != len(set(identities)):
        errors.append("object ids must be unique")
    return not errors, identities, errors


def schema_errors(document: Any, schema: dict[str, Any]) -> list[str]:
    validator = Draft202012Validator(schema)
    errors: list[str] = []
    for error in sorted(validator.iter_errors(document), key=lambda item: list(item.absolute_path)):
        location = "$"
        for part in error.absolute_path:
            location += f"[{part}]" if isinstance(part, int) else f".{part}"
        errors.append(f"schema {location}: {error.message}")
    return errors


def text_contains(haystack: str, needle: Any) -> bool:
    return normalize_space(needle).casefold() in normalize_space(haystack).casefold()


def validate_evidence(
    bundle: Path,
    document: Any,
    project: dict[str, Any],
    expected_paper_id: str,
) -> tuple[list[str], list[str], dict[str, int]]:
    if not isinstance(document, dict) or not isinstance(document.get("objects"), list):
        return [], ["evidence cannot be checked without an objects array"], {
            "objects": 0,
            "identity_accepted": 0,
            "core_accepted": 0,
        }
    source_path = bundle / "input" / "paper.tex"
    try:
        source_lines = source_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        return [], [f"paper source is unavailable: {exc}"], {
            "objects": len(document["objects"]),
            "identity_accepted": 0,
            "core_accepted": 0,
        }

    accepted_core_ids: list[str] = []
    errors: list[str] = []
    identity_accepted = 0
    core = project["core_field"]
    expected_type = {"string": str, "number": (int, float), "boolean": bool}[core["value_type"]]
    for index, item in enumerate(document["objects"]):
        if not isinstance(item, dict):
            continue
        identifier = item.get("id")
        if not isinstance(identifier, str) or not identifier.strip():
            continue
        identifier = identifier.strip()
        evidence_items = item.get("evidence") if isinstance(item.get("evidence"), list) else []
        valid_support = {"id": False, "core": False}
        item_core = item.get("core") if isinstance(item.get("core"), dict) else {}
        value = item_core.get("value")
        value_type_valid = isinstance(value, expected_type) and not (
            core["value_type"] == "number" and isinstance(value, bool)
        )
        unit = item_core.get("unit")
        unit_valid = not core["unit_required"] or (isinstance(unit, str) and bool(unit.strip()))
        for evidence_index, evidence in enumerate(evidence_items):
            label = f"objects[{index}].evidence[{evidence_index}]"
            if not isinstance(evidence, dict):
                errors.append(f"{label} must be an object")
                continue
            supports = evidence.get("supports")
            if supports not in {"id", "core"}:
                errors.append(f"{label}.supports must be id or core")
                continue
            if evidence.get("paper_id") != expected_paper_id:
                errors.append(f"{label}.paper_id does not match the bundle")
                continue
            if evidence.get("path") != "input/paper.tex":
                errors.append(f"{label}.path must be input/paper.tex")
                continue
            start = evidence.get("start_line")
            end = evidence.get("end_line")
            if not isinstance(start, int) or not isinstance(end, int) or start < 1 or end < start:
                errors.append(f"{label} has an invalid line range")
                continue
            if end > len(source_lines):
                errors.append(f"{label} line range exceeds the paper")
                continue
            quote = evidence.get("quote")
            selected = "\n".join(source_lines[start - 1 : end])
            if not isinstance(quote, str) or not normalize_space(quote):
                errors.append(f"{label}.quote must be non-empty")
                continue
            if not text_contains(selected, quote):
                errors.append(f"{label}.quote is not present in the cited lines")
                continue
            if supports == "id" and not text_contains(quote, identifier):
                errors.append(f"{label} does not directly contain the object id")
                continue
            if supports == "core":
                if not value_type_valid:
                    errors.append(f"objects[{index}].core.value has the wrong type")
                    continue
                if not text_contains(quote, value):
                    errors.append(f"{label} does not directly contain the core value")
                    continue
                if core["unit_required"] and not text_contains(quote, unit):
                    errors.append(f"{label} does not directly contain the core unit")
                    continue
            valid_support[supports] = True
        if not valid_support["id"]:
            errors.append(f"objects[{index}] has no valid identity evidence")
        else:
            identity_accepted += 1
        if not valid_support["core"]:
            errors.append(f"objects[{index}] has no valid core evidence")
        elif value_type_valid and unit_valid:
            accepted_core_ids.append(identifier)

    return accepted_core_ids, errors, {
        "objects": len(document["objects"]),
        "identity_accepted": identity_accepted,
        "core_accepted": len(accepted_core_ids),
    }


def validate_artifact(
    bundle: Path,
    artifact: Path,
    *,
    verify_inputs: bool,
) -> dict[str, Any]:
    bundle = bundle.expanduser().resolve()
    artifact = artifact.expanduser().resolve()
    run = read_run(bundle)
    project_root = find_project_root(bundle)
    project = validate_project(read_json(project_root / "project.json"))
    schema = read_json(project_root / "schema.json")
    input_errors = verify_input_manifest(bundle) if verify_inputs else []
    document, json_errors = load_json_artifact(artifact)
    identity_valid, identities, identity_errors = identity_view(document)
    paper_binding_valid = isinstance(document, dict) and document.get("paper_id") == run["paper_id"]
    binding_errors = [] if paper_binding_valid else ["paper_id does not match the bundle"]
    document_schema_errors = schema_errors(document, schema) if document is not None else []
    accepted_core_ids, evidence_errors, evidence_counts = validate_evidence(
        bundle, document, project, run["paper_id"]
    ) if document is not None else ([], [], {"objects": 0, "identity_accepted": 0, "core_accepted": 0})
    errors = [
        *input_errors,
        *json_errors,
        *identity_errors,
        *binding_errors,
        *document_schema_errors,
        *evidence_errors,
    ]
    return {
        "document": document,
        "errors": errors,
        "identity_ids": identities,
        "accepted_core_ids": accepted_core_ids,
        "evidence_counts": evidence_counts,
        "l0": {
            "output_present": artifact.is_file(),
            "json_valid": document is not None,
            "identity_valid": identity_valid and paper_binding_valid,
            "schema_valid": not document_schema_errors,
            "evidence_valid": not evidence_errors,
            "input_integrity": not input_errors,
            "final_valid": not errors,
        },
    }
