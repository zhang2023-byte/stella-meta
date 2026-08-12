from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


GENERIC_PROJECT = {
    "project_id": "test-observation-catalog",
    "entity": "An individually labeled observation that the paper marks as accepted",
    "question": (
        "Which labeled observations does the paper accept, and which reported measurement, "
        "quality label, and secondary measurement does it provide?"
    ),
    "inclusion_rules": [
        "Include an observation only when the paper explicitly marks it as accepted."
    ],
    "exclusion_rules": [
        "Exclude discussed observations that the paper does not mark as accepted."
    ],
    "identity": {"field": "id", "policy": "exact"},
    "core_fields": [
        {
            "name": "secondary_measurement",
            "description": "A secondary measurement printed by the paper",
            "value_type": "number",
            "unit_required": True,
        },
        {
            "name": "reported_measurement",
            "description": "The primary measurement printed by the paper",
            "value_type": "number",
            "unit_required": True,
        },
        {
            "name": "quality_label",
            "description": "The quality label printed by the paper",
            "value_type": "string",
            "unit_required": False,
        },
    ],
    "evidence": {"source_kind": "latex_line"},
    "storage": {
        "mode": "one-paper-contribution-per-json",
        "root": "data/contributions",
        "object_catalog_root": "data/objects",
    },
    "benchmark": {"identity_match": "exact", "field_comparison": "strict"},
}


def generic_project() -> dict:
    return json.loads(json.dumps(GENERIC_PROJECT))


def write_generic_project(path: Path) -> Path:
    path.write_text(
        json.dumps(GENERIC_PROJECT, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


def load_script(filename: str, module_name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(module_name, SCRIPTS / filename)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module
