"""Validate bundle integrity, JSON shape, and direct LaTeX evidence."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

try:
    from jsonschema import Draft202012Validator
except ImportError as exc:  # pragma: no cover
    raise RuntimeError(
        "jsonschema is required; install it with `python -m pip install -r requirements.txt`"
    ) from exc

from _common import (
    build_schema,
    quantity_evidence_mode,
    quantity_map,
    is_macos_metadata_path,
    is_within,
    read_json,
    sha256_file,
    validate_project,
)


def find_project_root(bundle: Path) -> Path:
    bundle = bundle.expanduser().resolve()
    for parent in (bundle, *bundle.parents):
        if all(
            (parent / name).is_file()
            for name in ("project.json", "schema.basic.json", "schema.evidence.json")
        ):
            return parent
    raise ValueError("unable to locate the generated project above this bundle")


def read_run(bundle: Path) -> dict[str, Any]:
    run = read_json(bundle / "run.json")
    if not isinstance(run, dict) or run.get("profile") not in {"basic", "evidence"}:
        raise ValueError("bundle run.json is missing or invalid")
    if not isinstance(run.get("run_id"), str) or not run["run_id"]:
        raise ValueError("bundle run.json has no run_id")
    if run.get("output") != "output/extraction.json":
        raise ValueError("bundle run.json contains an invalid output path")
    if not isinstance(run.get("max_attempts"), int) or run["max_attempts"] < 1:
        raise ValueError("bundle run.json contains an invalid max_attempts")
    output = (bundle / run["output"]).resolve()
    if not is_within(output, bundle):
        raise ValueError("bundle output path escapes the bundle")
    return run


def protected_bundle_files(bundle: Path) -> set[str]:
    files: set[str] = set()
    for path in bundle.rglob("*"):
        if (
            not path.is_file()
            or path.name in {"input_manifest.json", "latest_report.json"}
            or is_macos_metadata_path(path.relative_to(bundle))
        ):
            continue
        relative = path.relative_to(bundle).as_posix()
        if relative.startswith(("output/", "attempts/")):
            continue
        files.add(relative)
    return files


def verify_input_manifest(bundle: Path) -> list[str]:
    errors: list[str] = []
    try:
        manifest = read_json(bundle / "input_manifest.json")
    except (OSError, json.JSONDecodeError) as exc:
        return [f"input_manifest.json is missing or invalid: {exc}"]
    items = manifest.get("files") if isinstance(manifest, dict) else None
    if not isinstance(items, list):
        return ["input manifest files must be a list"]
    expected: set[str] = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(f"input manifest item {index} is not an object")
            continue
        relative = str(item.get("path") or "")
        path = (bundle / relative).resolve()
        if not relative or not is_within(path, bundle):
            errors.append(f"unsafe input manifest path: {relative!r}")
            continue
        if relative in expected:
            errors.append(f"duplicate input manifest path: {relative}")
            continue
        expected.add(relative)
        if not path.is_file():
            errors.append(f"missing input: {relative}")
            continue
        if path.stat().st_size != item.get("bytes"):
            errors.append(f"input size changed: {relative}")
        if sha256_file(path) != item.get("sha256"):
            errors.append(f"input hash changed: {relative}")
    actual = protected_bundle_files(bundle)
    for relative in sorted(actual - expected):
        errors.append(f"unexpected protected input: {relative}")
    for relative in sorted(expected - actual):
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
    if not isinstance(document, dict):
        return False, [], ["output must be one JSON object"]
    objects = document.get("objects")
    if not isinstance(objects, list):
        return False, [], ["objects must be an array"]
    identities: list[str] = []
    errors: list[str] = []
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
    errors: list[str] = []
    validator = Draft202012Validator(schema)
    for error in sorted(
        validator.iter_errors(document),
        key=lambda item: [str(part) for part in item.absolute_path],
    ):
        location = "$"
        for part in error.absolute_path:
            location += f"[{part}]" if isinstance(part, int) else f".{part}"
        errors.append(f"schema {location}: {error.message}")
    return errors


def value_has_type(value: Any, value_type: str) -> bool:
    if value_type == "string":
        return isinstance(value, str)
    if value_type == "boolean":
        return isinstance(value, bool)
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_locator(
    evidence: Any,
    *,
    label: str,
    bundle: Path,
    source_cache: dict[str, list[str]],
    paper_id: str,
) -> tuple[bool, list[str]]:
    errors: list[str] = []
    if not isinstance(evidence, dict):
        return False, [f"{label} must be an object"]
    if evidence.get("paper_id") != paper_id:
        errors.append(f"{label}.paper_id does not match the bundle")
    relative = evidence.get("path")
    if not isinstance(relative, str):
        errors.append(f"{label}.path must name a TeX file under input/source/")
        return False, errors
    source = (bundle / relative).resolve()
    source_root = (bundle / "input" / "source").resolve()
    if not relative.startswith("input/source/") or source.suffix.lower() != ".tex":
        errors.append(f"{label}.path must name a TeX file under input/source/")
        return False, errors
    if not is_within(source, source_root) or not source.is_file():
        errors.append(f"{label}.path is missing or escapes input/source/")
        return False, errors
    if relative not in source_cache:
        try:
            with source.open(
                "r",
                encoding="utf-8",
                errors="replace",
                newline="",
            ) as handle:
                source_cache[relative] = handle.read().splitlines(keepends=True)
        except OSError as exc:
            errors.append(f"{label}.path is unavailable: {exc}")
            return False, errors
    source_lines = source_cache[relative]
    start = evidence.get("start_line")
    end = evidence.get("end_line")
    if not isinstance(start, int) or not isinstance(end, int) or start < 1 or end < start:
        errors.append(f"{label} has an invalid line range")
        return False, errors
    if end > len(source_lines):
        errors.append(f"{label} line range exceeds the cited source file")
        return False, errors
    quote = evidence.get("quote")
    selected = "".join(source_lines[start - 1 : end])
    if not isinstance(quote, str) or not quote.strip():
        errors.append(f"{label}.quote must be non-empty")
        return False, errors
    if quote not in selected:
        errors.append(f"{label}.quote is not an exact substring of the cited lines")
    return not errors, errors


def validate_raw_token(evidence: Any, key: str, *, label: str) -> tuple[bool, list[str]]:
    if not isinstance(evidence, dict):
        return False, [f"{label} must be an object"]
    token = evidence.get(key)
    quote = evidence.get("quote")
    if not isinstance(token, str) or not token:
        return False, [f"{label}.{key} must be a non-empty exact source substring"]
    if not isinstance(quote, str) or token not in quote:
        return False, [f"{label}.{key} is not an exact substring of quote"]
    return True, []


def validate_evidence(
    bundle: Path,
    document: Any,
    project: dict[str, Any],
    paper_id: str,
) -> tuple[dict[str, list[str]], list[str], dict[str, int], list[str]]:
    counts = {
        "objects": 0,
        "identity_accepted": 0,
        "quantity_values": 0,
        "quantity_evidence_accepted": 0,
    }
    if not isinstance(document, dict) or not isinstance(document.get("objects"), list):
        return {}, [], counts, []
    specs = quantity_map(project)
    errors: list[str] = []
    accepted: dict[str, list[str]] = {}
    source_cache: dict[str, list[str]] = {}
    repairable_paths: set[str] = set()
    counts["objects"] = len(document["objects"])
    for object_index, item in enumerate(document["objects"]):
        if not isinstance(item, dict):
            continue
        identifier = item.get("id")
        if not isinstance(identifier, str) or not identifier.strip():
            continue
        identifier = identifier.strip()
        id_items = item.get("id_evidence") if isinstance(item.get("id_evidence"), list) else []
        valid_identity = False
        identity_path = f"objects[{object_index}].id_evidence"
        for evidence_index, evidence in enumerate(id_items):
            label = f"{identity_path}[{evidence_index}]"
            valid, locator_errors = validate_locator(
                evidence,
                label=label,
                bundle=bundle,
                source_cache=source_cache,
                paper_id=paper_id,
            )
            errors.extend(locator_errors)
            if valid and identifier not in evidence.get("quote", ""):
                errors.append(f"{label}.quote does not directly contain the object id")
                valid = False
            if not valid:
                repairable_paths.add(identity_path)
            valid_identity = valid_identity or valid
        if not valid_identity:
            errors.append(f"objects[{object_index}] has no valid identity evidence")
            repairable_paths.add(identity_path)
        else:
            counts["identity_accepted"] += 1

        accepted_quantities: list[str] = []
        quantities = item.get("quantities") if isinstance(item.get("quantities"), dict) else {}
        for name, spec in specs.items():
            quantity_value = quantities.get(name)
            if quantity_value is None:
                continue
            counts["quantity_values"] += 1
            if not isinstance(quantity_value, dict):
                continue
            value = quantity_value.get("value")
            unit = quantity_value.get("unit")
            if not value_has_type(value, spec["type"]):
                errors.append(f"objects[{object_index}].quantities.{name}.value has the wrong type")
                continue
            if spec["unit_required"] and (not isinstance(unit, str) or not unit.strip()):
                errors.append(f"objects[{object_index}].quantities.{name}.unit is required")
                continue
            evidence_items = quantity_value.get("evidence") if isinstance(quantity_value.get("evidence"), list) else []
            evidence_path = f"objects[{object_index}].quantities.{name}.evidence"
            valid_support = False
            valid_value = False
            valid_unit = not spec["unit_required"]
            for evidence_index, evidence in enumerate(evidence_items):
                label = f"{evidence_path}[{evidence_index}]"
                valid, locator_errors = validate_locator(
                    evidence,
                    label=label,
                    bundle=bundle,
                    source_cache=source_cache,
                    paper_id=paper_id,
                )
                errors.extend(locator_errors)
                if not valid:
                    repairable_paths.add(evidence_path)
                    continue
                if quantity_evidence_mode(spec) == "semantic":
                    valid_support = evidence.get("role") == "support" or valid_support
                    continue
                role = evidence.get("role")
                if role in {"value", "value_and_unit"}:
                    raw_valid, raw_errors = validate_raw_token(evidence, "raw_value", label=label)
                    errors.extend(raw_errors)
                    valid_value = valid_value or raw_valid
                    if not raw_valid:
                        repairable_paths.add(evidence_path)
                if role in {"unit", "value_and_unit"}:
                    raw_valid, raw_errors = validate_raw_token(evidence, "raw_unit", label=label)
                    errors.extend(raw_errors)
                    valid_unit = valid_unit or raw_valid
                    if not raw_valid:
                        repairable_paths.add(evidence_path)
            valid_quantity = (
                valid_support
                if quantity_evidence_mode(spec) == "semantic"
                else valid_value and valid_unit
            )
            if not valid_quantity:
                if quantity_evidence_mode(spec) == "semantic":
                    errors.append(f"objects[{object_index}].quantities.{name} has no valid semantic support")
                else:
                    missing = []
                    if not valid_value:
                        missing.append("value")
                    if not valid_unit:
                        missing.append("unit")
                    errors.append(
                        f"objects[{object_index}].quantities.{name} lacks valid raw "
                        + " and ".join(missing)
                        + " evidence"
                    )
                repairable_paths.add(evidence_path)
            else:
                accepted_quantities.append(name)
                counts["quantity_evidence_accepted"] += 1
        accepted[identifier] = accepted_quantities
    return accepted, errors, counts, sorted(repairable_paths)


def count_quantity_values(document: Any, project: dict[str, Any]) -> int:
    if not isinstance(document, dict) or not isinstance(document.get("objects"), list):
        return 0
    names = set(quantity_map(project))
    return sum(
        1
        for item in document["objects"]
        if isinstance(item, dict) and isinstance(item.get("quantities"), dict)
        for name, value in item["quantities"].items()
        if name in names and value is not None
    )


def validate_artifact(
    bundle: Path,
    artifact: Path,
    *,
    verify_inputs: bool,
    require_evidence: bool | None = None,
) -> dict[str, Any]:
    bundle = bundle.expanduser().resolve()
    artifact = artifact.expanduser().resolve()
    run = read_run(bundle)
    project = validate_project(read_json(bundle / "contract" / "project.json"))
    evidence_required = run["profile"] == "evidence" if require_evidence is None else require_evidence
    schema = (
        read_json(bundle / "contract" / "schema.json")
        if evidence_required == (run["profile"] == "evidence")
        else build_schema(project, "evidence" if evidence_required else "basic")
    )
    input_errors = verify_input_manifest(bundle) if verify_inputs else []
    document, json_errors = load_json_artifact(artifact)
    identity_valid, identities, identity_errors = identity_view(document)
    binding_valid = isinstance(document, dict) and document.get("paper_id") == run["paper_id"]
    binding_errors = [] if binding_valid else ["paper_id does not match the bundle"]
    document_schema_errors = schema_errors(document, schema) if document is not None else []
    if evidence_required and document is not None:
        accepted_quantities, evidence_errors, evidence_counts, repairable_paths = validate_evidence(
            bundle, document, project, run["paper_id"]
        )
    else:
        accepted_quantities, evidence_errors = {}, []
        repairable_paths = []
        evidence_counts = {
            "objects": len(document.get("objects", [])) if isinstance(document, dict) and isinstance(document.get("objects"), list) else 0,
            "identity_accepted": 0,
            "quantity_values": count_quantity_values(document, project),
            "quantity_evidence_accepted": 0,
        }
    artifact_errors = [
        *input_errors,
        *json_errors,
        *identity_errors,
        *binding_errors,
        *document_schema_errors,
    ]
    errors = [*artifact_errors, *evidence_errors]
    artifact_valid = not artifact_errors
    evidence_complete = not evidence_errors
    object_count = evidence_counts["objects"]
    if not evidence_required:
        evidence_status = "not_required"
    elif object_count == 0:
        evidence_status = "not_applicable_empty"
    elif evidence_complete:
        evidence_status = "complete"
    else:
        evidence_status = "incomplete"
    promotion_ready = artifact_valid and evidence_complete
    return {
        "document": document,
        "errors": errors,
        "identity_ids": identities,
        "accepted_quantities": accepted_quantities,
        "evidence_counts": evidence_counts,
        "repairable_paths": repairable_paths,
        "artifact_errors": artifact_errors,
        "evidence_errors": evidence_errors,
        "l0": {
            "output_present": artifact.is_file(),
            "json_valid": document is not None,
            "identity_valid": identity_valid and binding_valid,
            "schema_valid": not document_schema_errors,
            "evidence_required": evidence_required,
            "evidence_valid": evidence_complete,
            "evidence_status": evidence_status,
            "input_integrity": not input_errors,
            "artifact_valid": artifact_valid,
            "evidence_complete": evidence_complete,
            "promotion_ready": promotion_ready,
            "final_valid": promotion_ready,
        },
    }
