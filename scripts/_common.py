"""Shared deterministic helpers for the Stella Meta scripts."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


PROJECT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$")
ARXIV_ID_RE = re.compile(r"^(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?$")
PLACEHOLDER_RE = re.compile(
    r"\breplace[-_ ]?me\b|^\s*describe(?:\s+(?:the|a|an|your)\b|\s*$)",
    re.IGNORECASE,
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def canonical_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def pretty_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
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
    result: list[str] = []
    for index, item in enumerate(value):
        result.append(require_text(item, f"{label}[{index}]"))
    return result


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

    identity = project.get("identity")
    if identity != {"field": "id", "policy": "exact"}:
        raise ValueError('identity must equal {"field": "id", "policy": "exact"}')

    core = project.get("core_field")
    if not isinstance(core, dict):
        raise ValueError("core_field must be an object")
    require_text(core.get("name"), "core_field.name")
    require_text(core.get("description"), "core_field.description")
    if core.get("value_type") not in {"string", "number", "boolean"}:
        raise ValueError("core_field.value_type must be string, number, or boolean")
    if not isinstance(core.get("unit_required"), bool):
        raise ValueError("core_field.unit_required must be boolean")

    evidence = project.get("evidence")
    if evidence != {"required": True, "source_kind": "latex_line"}:
        raise ValueError(
            'evidence must equal {"required": true, "source_kind": "latex_line"}'
        )
    storage = project.get("storage")
    if storage != {"mode": "one-object-per-json", "root": "data/objects"}:
        raise ValueError(
            'storage must equal {"mode": "one-object-per-json", "root": "data/objects"}'
        )
    benchmark = project.get("benchmark")
    if benchmark != {"identity_match": "exact", "core_comparison": "strict"}:
        raise ValueError(
            'benchmark must equal {"identity_match": "exact", "core_comparison": "strict"}'
        )
    return project


def build_schema(project: dict[str, Any]) -> dict[str, Any]:
    validate_project(project)
    core = project["core_field"]
    core_required = ["value", "unit"] if core["unit_required"] else ["value"]
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"https://example.invalid/{project['project_id']}/prediction.schema.json",
        "title": f"{project['project_id']} single-paper prediction",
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
                "required": ["id", "core", "evidence"],
                "properties": {
                    "id": {"type": "string", "minLength": 1},
                    "core": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": core_required,
                        "properties": {
                            "value": {"type": core["value_type"]},
                            "unit": {"type": "string", "minLength": 1},
                        },
                    },
                    "evidence": {
                        "type": "array",
                        "minItems": 2,
                        "items": {"$ref": "#/$defs/evidence"},
                    },
                },
            },
            "evidence": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "supports",
                    "paper_id",
                    "path",
                    "start_line",
                    "end_line",
                    "quote",
                ],
                "properties": {
                    "supports": {"enum": ["id", "core"]},
                    "paper_id": {"type": "string", "minLength": 1},
                    "path": {"const": "input/paper.tex"},
                    "start_line": {"type": "integer", "minimum": 1},
                    "end_line": {"type": "integer", "minimum": 1},
                    "quote": {"type": "string", "minLength": 1},
                },
            },
        },
        "x-stella-meta": {
            "project_id": project["project_id"],
            "entity": project["entity"],
            "core_field": core,
        },
    }


def build_rules(project: dict[str, Any]) -> str:
    validate_project(project)
    core = project["core_field"]
    lines = [
        f"# Rules for {project['project_id']}",
        "",
        "This file is generated from `project.json`. Do not edit it by hand.",
        "",
        "## Question",
        "",
        project["question"],
        "",
        "## Entity",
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
        "## Identity",
        "",
        "Use the exact paper-visible `id`. Do not merge aliases or infer an identifier.",
        "",
        "## Core field",
        "",
        f"- Name: `{core['name']}`",
        f"- Meaning: {core['description']}",
        f"- JSON value type: `{core['value_type']}`",
        f"- Unit required: `{str(core['unit_required']).lower()}`",
        "",
        "## Evidence",
        "",
        "Provide direct `input/paper.tex` line evidence for both `id` and `core`.",
        "The core quote must contain the printed core value and its unit when a unit is required.",
        "Record what the paper reports; do not calculate, reinterpret, or complete missing values.",
        "",
    ]
    return "\n".join(lines)


def generated_contract_matches(project_root: Path) -> bool:
    project = validate_project(read_json(project_root / "project.json"))
    schema_path = project_root / "schema.json"
    rules_path = project_root / "rules.md"
    if not schema_path.is_file() or not rules_path.is_file():
        return False
    return (
        schema_path.read_text(encoding="utf-8") == pretty_json(build_schema(project))
        and rules_path.read_text(encoding="utf-8") == build_rules(project)
    )


def line_numbered(text: str) -> str:
    return "\n".join(f"{index}|{line}" for index, line in enumerate(text.splitlines(), 1)) + "\n"


def normalize_space(text: Any) -> str:
    return " ".join(str(text or "").split())


def normalized_object_filename(identifier: str) -> str:
    normalized = unicodedata.normalize("NFKD", identifier).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", normalized).strip("-._").lower()
    if not slug:
        slug = "object-" + sha256_bytes(identifier.encode("utf-8"))[:12]
    if len(slug) > 80:
        slug = slug[:60].rstrip("-._") + "-" + sha256_bytes(identifier.encode("utf-8"))[:12]
    return slug + ".json"


def validate_arxiv_id(value: str) -> str:
    value = value.strip()
    if not ARXIV_ID_RE.fullmatch(value):
        raise ValueError(f"invalid arXiv identifier: {value}")
    return value


def safe_ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None
