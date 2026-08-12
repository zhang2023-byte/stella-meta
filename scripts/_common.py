"""Shared deterministic helpers for a minimal scientific-data harness."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


PROJECT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$")
FIELD_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
ARXIV_ID_RE = re.compile(r"^(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?$")
PLACEHOLDER_RE = re.compile(
    r"\breplace[-_ ]?me\b|^\s*describe(?:\s+(?:the|a|an|your)\b|\s*$)",
    re.IGNORECASE,
)
PROFILES = ("basic", "evidence")
MACOS_METADATA_NAMES = {".DS_Store", "__MACOSX"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def utc_path_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def is_macos_metadata_path(path: str | Path) -> bool:
    parts = Path(path).parts
    return any(part in MACOS_METADATA_NAMES or part.startswith("._") for part in parts)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def canonical_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def pretty_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def atomic_write_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(value, encoding="utf-8")
    temporary.replace(path)


def atomic_write_json(path: Path, payload: Any) -> None:
    atomic_write_text(path, pretty_json(payload))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def require_text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    text = value.strip()
    if PLACEHOLDER_RE.search(text):
        raise ValueError(f"{label} still contains a placeholder")
    return text


def require_string_list(value: Any, label: str, *, allow_empty: bool = False) -> list[str]:
    if not isinstance(value, list) or (not value and not allow_empty):
        qualifier = "a list" if allow_empty else "a non-empty list"
        raise ValueError(f"{label} must be {qualifier} of strings")
    return [require_text(item, f"{label}[{index}]") for index, item in enumerate(value)]


def core_field_map(project: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {field["name"]: field for field in project["core_fields"]}


def field_evidence_mode(field: dict[str, Any]) -> str:
    return str(field.get("evidence_mode") or "literal")


def validate_project(project: Any) -> dict[str, Any]:
    if not isinstance(project, dict):
        raise ValueError("project.json must contain one JSON object")
    project_id = require_text(project.get("project_id"), "project_id")
    if not PROJECT_ID_RE.fullmatch(project_id):
        raise ValueError("project_id must be 3-64 lowercase letters, digits, or hyphens")
    require_text(project.get("entity"), "entity")
    require_text(project.get("question"), "question")
    require_string_list(project.get("inclusion_rules"), "inclusion_rules")
    require_string_list(project.get("exclusion_rules"), "exclusion_rules", allow_empty=True)

    if project.get("identity") != {"field": "id", "policy": "exact"}:
        raise ValueError('identity must equal {"field": "id", "policy": "exact"}')
    fields = project.get("core_fields")
    if not isinstance(fields, list) or not fields:
        raise ValueError("core_fields must be a non-empty list")
    names: list[str] = []
    for index, field in enumerate(fields):
        label = f"core_fields[{index}]"
        if not isinstance(field, dict):
            raise ValueError(f"{label} must be an object")
        name = require_text(field.get("name"), f"{label}.name")
        if not FIELD_NAME_RE.fullmatch(name):
            raise ValueError(f"{label}.name must be lowercase snake_case")
        names.append(name)
        require_text(field.get("description"), f"{label}.description")
        if field.get("value_type") not in {"string", "number", "boolean"}:
            raise ValueError(f"{label}.value_type must be string, number, or boolean")
        if not isinstance(field.get("unit_required"), bool):
            raise ValueError(f"{label}.unit_required must be boolean")
        evidence_mode = field_evidence_mode(field)
        if evidence_mode not in {"literal", "semantic"}:
            raise ValueError(f"{label}.evidence_mode must be literal or semantic")
        allowed_values = field.get("allowed_values")
        if allowed_values is not None:
            allowed_values = require_string_list(allowed_values, f"{label}.allowed_values")
            if len(allowed_values) != len(set(allowed_values)):
                raise ValueError(f"{label}.allowed_values must be unique")
            if field["value_type"] != "string":
                raise ValueError(f"{label}.allowed_values requires value_type string")
        if evidence_mode == "semantic":
            if field["value_type"] != "string":
                raise ValueError(f"{label}.semantic evidence requires value_type string")
            if field["unit_required"]:
                raise ValueError(f"{label}.semantic evidence cannot require a unit")
            if not allowed_values:
                raise ValueError(f"{label}.semantic evidence requires allowed_values")
    if len(names) != len(set(names)):
        raise ValueError("core field names must be unique")

    if project.get("evidence") != {"source_kind": "latex_line"}:
        raise ValueError('evidence must equal {"source_kind": "latex_line"}')
    expected_storage = {
        "mode": "one-paper-contribution-per-json",
        "root": "data/contributions",
        "object_catalog_root": "data/objects",
    }
    if project.get("storage") != expected_storage:
        raise ValueError(
            "storage must define paper-level contributions under data/contributions "
            "and reserve data/objects for a separate object-catalog workflow"
        )
    if project.get("benchmark") != {
        "identity_match": "exact",
        "field_comparison": "strict",
    }:
        raise ValueError(
            'benchmark must equal {"identity_match": "exact", '
            '"field_comparison": "strict"}'
        )
    if "core_field" in project:
        raise ValueError("core_field is no longer supported; use core_fields")
    return project


def locator_properties() -> dict[str, Any]:
    return {
        "paper_id": {"type": "string", "minLength": 1},
        "path": {
            "type": "string",
            "pattern": "^input/source/.+\\.tex$",
        },
        "start_line": {"type": "integer", "minimum": 1},
        "end_line": {"type": "integer", "minimum": 1},
        "quote": {"type": "string", "minLength": 1},
    }


def evidence_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["paper_id", "path", "start_line", "end_line", "quote"],
        "properties": locator_properties(),
    }


def literal_evidence_schema(*, unit_required: bool) -> dict[str, Any]:
    value = {
        "type": "object",
        "additionalProperties": False,
        "required": ["paper_id", "path", "start_line", "end_line", "quote", "role", "raw_value"],
        "properties": {
            **locator_properties(),
            "role": {"const": "value"},
            "raw_value": {"type": "string", "minLength": 1},
        },
    }
    if not unit_required:
        return value
    unit = {
        "type": "object",
        "additionalProperties": False,
        "required": ["paper_id", "path", "start_line", "end_line", "quote", "role", "raw_unit"],
        "properties": {
            **locator_properties(),
            "role": {"const": "unit"},
            "raw_unit": {"type": "string", "minLength": 1},
        },
    }
    combined = {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "paper_id",
            "path",
            "start_line",
            "end_line",
            "quote",
            "role",
            "raw_value",
            "raw_unit",
        ],
        "properties": {
            **locator_properties(),
            "role": {"const": "value_and_unit"},
            "raw_value": {"type": "string", "minLength": 1},
            "raw_unit": {"type": "string", "minLength": 1},
        },
    }
    return {"oneOf": [value, unit, combined]}


def semantic_evidence_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["paper_id", "path", "start_line", "end_line", "quote", "role"],
        "properties": {
            **locator_properties(),
            "role": {"const": "support"},
        },
    }


def field_value_schema(field: dict[str, Any], *, profile: str) -> dict[str, Any]:
    required = ["value"]
    if field["unit_required"]:
        required.append("unit")
    if profile == "evidence":
        required.append("evidence")
    value_schema: dict[str, Any] = {"type": field["value_type"]}
    if field["value_type"] == "string":
        value_schema["minLength"] = 1
    if field.get("allowed_values") is not None:
        value_schema["enum"] = list(field["allowed_values"])
    evidence_item_schema = (
        semantic_evidence_schema()
        if field_evidence_mode(field) == "semantic"
        else literal_evidence_schema(unit_required=field["unit_required"])
    )
    properties: dict[str, Any] = {
        "value": value_schema,
        "unit": {"type": "string", "minLength": 1},
        "evidence": {
            "type": "array",
            "minItems": 1,
            "items": evidence_item_schema,
        },
    }
    return {
        "oneOf": [
            {"type": "null"},
            {
                "type": "object",
                "additionalProperties": False,
                "required": required,
                "properties": properties,
            },
        ]
    }


def build_schema(project: dict[str, Any], profile: str) -> dict[str, Any]:
    validate_project(project)
    if profile not in PROFILES:
        raise ValueError(f"profile must be one of: {', '.join(PROFILES)}")
    field_names = [field["name"] for field in project["core_fields"]]
    object_required = ["id", "fields"]
    if profile == "evidence":
        object_required.append("id_evidence")
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"https://example.invalid/{project['project_id']}/{profile}.schema.json",
        "title": f"{project['project_id']} {profile} single-paper output",
        "type": "object",
        "additionalProperties": False,
        "required": ["paper_id", "objects"],
        "properties": {
            "paper_id": {"type": "string", "minLength": 1},
            "objects": {
                "type": "array",
                "items": {"$ref": "#/$defs/object"},
            },
        },
        "$defs": {
            "object": {
                "type": "object",
                "additionalProperties": False,
                "required": object_required,
                "properties": {
                    "id": {"type": "string", "minLength": 1},
                    "id_evidence": {
                        "type": "array",
                        "minItems": 1,
                        "items": {"$ref": "#/$defs/identity_evidence"},
                    },
                    "fields": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": field_names,
                        "properties": {
                            field["name"]: field_value_schema(field, profile=profile)
                            for field in project["core_fields"]
                        },
                    },
                },
            },
            "identity_evidence": evidence_schema(),
        },
        "x-stella-meta": {
            "project_id": project["project_id"],
            "entity": project["entity"],
            "profile": profile,
            "core_fields": project["core_fields"],
            "storage": project["storage"],
        },
    }


def build_rules(project: dict[str, Any]) -> str:
    validate_project(project)
    field_lines: list[str] = []
    for field in project["core_fields"]:
        unit = "unit required" if field["unit_required"] else "no unit required"
        if field_evidence_mode(field) == "semantic":
            values = " / ".join(field["allowed_values"])
            evidence = f"semantic classification; allowed values: {values}"
        else:
            evidence = "literal-value evidence"
        field_lines.append(
            f"- `{field['name']}`: {field['description']}"
            f" ({field['value_type']}; {unit}; {evidence})"
        )
    lines = [
        f"# {project['project_id']} extraction rules",
        "",
        "This file is generated from `project.json`. Do not edit it by hand.",
        "",
        "## Question to answer",
        "",
        project["question"],
        "",
        "## What one record represents",
        "",
        project["entity"],
        "",
        "## Inclusion rules",
        "",
        *[f"- {item}" for item in project["inclusion_rules"]],
        "",
        "## Exclusion rules",
        "",
        *([f"- {item}" for item in project["exclusion_rules"]] or ["- No additional exclusions."]),
        "",
        "## Identity field",
        "",
        "Copy a visible `id` directly from this paper. It is a paper-local ID, not a cross-paper canonical ID.",
        "Do not query external catalogs, merge aliases, or decide whether a record in another paper is the same scientific object.",
        "",
        "## Core fields",
        "",
        *field_lines,
        "",
        "Every record must preserve all field keys above. Use `null` when the paper does not report a field.",
        "Do not calculate, convert, complete, or guess missing values.",
        "",
        "## Source evidence",
        "",
        "Evidence-profile output must provide LaTeX line numbers and source excerpts separately for identity and every non-null field.",
        "Each `quote` is an exact substring of its cited lines. Literal fields preserve printed notation in `raw_value`;",
        "when a unit is required, preserve its source notation in `raw_unit` in the same or a separate evidence item.",
        "Structured `value` and `unit` may use normalized forms required by the contract and need not appear verbatim in LaTeX.",
        "Semantic fields use `support` evidence. The source must support the classification but need not contain the normalized enum label.",
        "",
        "## Data-layer boundary",
        "",
        "After successful evidence validation, promote this result only as a paper-level contribution.",
        "Cross-paper deduplication, conflict merging, and canonical-ID selection belong to an independent object-catalog workflow.",
        "",
    ]
    return "\n".join(lines)


def generated_contract_matches(project_root: Path) -> bool:
    project = validate_project(read_json(project_root / "project.json"))
    expected = {
        project_root / "schema.basic.json": pretty_json(build_schema(project, "basic")),
        project_root / "schema.evidence.json": pretty_json(build_schema(project, "evidence")),
        project_root / "rules.md": build_rules(project),
    }
    return all(
        path.is_file() and path.read_text(encoding="utf-8") == value
        for path, value in expected.items()
    )


def line_numbered(value: str) -> str:
    return "\n".join(f"{index}|{line}" for index, line in enumerate(value.splitlines(), 1)) + "\n"


def normalize_space(value: Any) -> str:
    return " ".join(str(value or "").split())


def normalized_record_filename(identifier: str) -> str:
    normalized = unicodedata.normalize("NFKD", identifier).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", normalized).strip("-._").lower()
    if not slug:
        slug = "object-" + sha256_bytes(identifier.encode("utf-8"))[:12]
    if len(slug) > 80:
        slug = slug[:60].rstrip("-._") + "-" + sha256_bytes(identifier.encode("utf-8"))[:12]
    return slug + ".json"


def validate_arxiv_id(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("arXiv identifier must be a string")
    value = value.strip()
    if not ARXIV_ID_RE.fullmatch(value):
        raise ValueError(f"invalid arXiv identifier: {value}")
    return value


def safe_ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None
