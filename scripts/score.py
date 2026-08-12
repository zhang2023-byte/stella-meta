#!/usr/bin/env python3
"""Score one prediction against independent expert gold with separate L0/L1/L2."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from _common import atomic_write_json, canonical_json, is_within, read_json, safe_ratio, utc_now, validate_project
from _validation import read_run, validate_artifact


def exact_object_map(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(item["id"]): item for item in document.get("objects") or []}


def field_payload(field: dict[str, Any]) -> dict[str, Any]:
    payload = {"value": field["value"]}
    if "unit" in field:
        payload["unit"] = field["unit"]
    return payload


def metric_bucket(gold: int, compared: int, matched: int, ai_only: int) -> dict[str, Any]:
    return {
        "gold_field_count": gold,
        "compared_count": compared,
        "strict_match_count": matched,
        "ai_only_count": ai_only,
        "coverage": safe_ratio(compared, gold),
        "strict_agreement": safe_ratio(matched, compared),
        "end_to_end_strict": safe_ratio(matched, gold),
    }


def score_documents(
    bundle: Path,
    prediction: Path,
    gold: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    bundle = bundle.expanduser().resolve()
    prediction = prediction.expanduser().resolve()
    gold = gold.expanduser().resolve()
    run = read_run(bundle)
    expected_prediction = (bundle / run["output"]).resolve()
    if prediction != expected_prediction or not is_within(prediction, bundle):
        raise ValueError("prediction must be the bundle output/prediction.json")
    if is_within(gold, bundle):
        raise ValueError("gold must remain outside the extraction bundle")

    prediction_validation = validate_artifact(bundle, prediction, verify_inputs=True)
    gold_validation = validate_artifact(
        bundle,
        gold,
        verify_inputs=False,
        require_evidence=True,
    )
    if not gold_validation["l0"]["final_valid"]:
        raise ValueError("gold is invalid: " + "; ".join(gold_validation["errors"]))
    gold_document = gold_validation["document"]
    assert isinstance(gold_document, dict)
    gold_map = exact_object_map(gold_document)
    project = validate_project(read_json(bundle / "contract" / "project.json"))
    field_names = [field["name"] for field in project["core_fields"]]

    scorecard: dict[str, Any] = {
        "schema_version": 2,
        "generated_at": utc_now(),
        "run_id": run["run_id"],
        "profile": run["profile"],
        "paper_id": run["paper_id"],
        "project_id": run["project_id"],
        "runtime": run.get("runtime"),
        "l0": {
            **prediction_validation["l0"],
            "errors": prediction_validation["errors"],
            "evidence_counts": prediction_validation["evidence_counts"],
        },
        "l1": {"status": "unavailable"},
        "l2": {"status": "unavailable"},
        "interpretation": [
            "L0, L1, and L2 answer different questions and must remain separate.",
            "No composite score or automatic readiness verdict is defined.",
            "Only fields with accepted direct evidence enter L2 comparison.",
        ],
    }
    details: dict[str, Any] = {
        "paper_id": run["paper_id"],
        "prediction_errors": prediction_validation["errors"],
    }
    prediction_document = prediction_validation["document"]
    if not prediction_validation["l0"]["identity_valid"] or not isinstance(prediction_document, dict):
        return scorecard, details

    prediction_map = exact_object_map(prediction_document)
    predicted_ids = set(prediction_map)
    gold_ids = set(gold_map)
    matched_ids = predicted_ids & gold_ids
    false_positive_ids = predicted_ids - gold_ids
    false_negative_ids = gold_ids - predicted_ids
    tp = len(matched_ids)
    fp = len(false_positive_ids)
    fn = len(false_negative_ids)
    scorecard["l1"] = {
        "status": "available",
        "matching": "exact-id-v1",
        "true_positive": tp,
        "false_positive": fp,
        "false_negative": fn,
        "precision": safe_ratio(tp, tp + fp),
        "recall": safe_ratio(tp, tp + fn),
        "f1": safe_ratio(2 * tp, 2 * tp + fp + fn),
    }

    accepted_prediction = {
        identifier: set(names)
        for identifier, names in prediction_validation["accepted_fields"].items()
    }
    accepted_gold = {
        identifier: set(names)
        for identifier, names in gold_validation["accepted_fields"].items()
    }
    counters = {
        name: {"gold": 0, "compared": 0, "matched": 0, "ai_only": 0}
        for name in field_names
    }
    compared_rows: list[dict[str, str]] = []
    mismatch_rows: list[dict[str, str]] = []
    missing_rows: list[dict[str, str]] = []
    ai_only_rows: list[dict[str, str]] = []
    for identifier in sorted(gold_ids):
        gold_fields = gold_map[identifier]["fields"]
        prediction_fields = prediction_map[identifier]["fields"] if identifier in matched_ids else {}
        for name in field_names:
            gold_value = gold_fields[name]
            prediction_value = prediction_fields.get(name)
            if gold_value is None:
                if prediction_value is not None:
                    counters[name]["ai_only"] += 1
                    ai_only_rows.append({"id": identifier, "field": name})
                continue
            counters[name]["gold"] += 1
            comparable = (
                identifier in matched_ids
                and prediction_value is not None
                and name in accepted_prediction.get(identifier, set())
                and name in accepted_gold.get(identifier, set())
            )
            if not comparable:
                missing_rows.append({"id": identifier, "field": name})
                continue
            counters[name]["compared"] += 1
            row = {"id": identifier, "field": name}
            compared_rows.append(row)
            if canonical_json(field_payload(prediction_value)) == canonical_json(field_payload(gold_value)):
                counters[name]["matched"] += 1
            else:
                mismatch_rows.append(row)

    per_field = {
        name: metric_bucket(
            values["gold"],
            values["compared"],
            values["matched"],
            values["ai_only"],
        )
        for name, values in counters.items()
    }
    total_gold = sum(values["gold"] for values in counters.values())
    total_compared = sum(values["compared"] for values in counters.values())
    total_matched = sum(values["matched"] for values in counters.values())
    total_ai_only = sum(values["ai_only"] for values in counters.values())
    scorecard["l2"] = {
        "status": "available",
        "comparison": "strict-json-field-v1",
        "micro": metric_bucket(total_gold, total_compared, total_matched, total_ai_only),
        "per_field": per_field,
    }
    details.update(
        {
            "matched_ids": sorted(matched_ids),
            "false_positive_ids": sorted(false_positive_ids),
            "false_negative_ids": sorted(false_negative_ids),
            "compared_fields": compared_rows,
            "field_mismatches": mismatch_rows,
            "missing_or_rejected_fields": missing_rows,
            "ai_only_fields": ai_only_rows,
        }
    )
    return scorecard, details


def write_score(
    bundle: Path,
    prediction: Path,
    gold: Path,
    output: Path,
    *,
    details_output: Path | None = None,
) -> dict[str, Any]:
    output = output.expanduser().resolve()
    if output.exists():
        raise ValueError(f"refusing to overwrite score output: {output}")
    scorecard, details = score_documents(bundle, prediction, gold)
    if details_output is not None:
        details_output = details_output.expanduser().resolve()
        gold_parent = gold.expanduser().resolve().parent
        if not is_within(details_output, gold_parent):
            raise ValueError("details-output must remain under the gold directory")
        if details_output.exists():
            raise ValueError(f"refusing to overwrite score details: {details_output}")
        atomic_write_json(details_output, details)
    atomic_write_json(output, scorecard)
    return scorecard


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--prediction", type=Path, required=True)
    parser.add_argument("--gold", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--details-output",
        type=Path,
        help="Optional private row details; path must stay under the gold directory.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = write_score(
            args.bundle,
            args.prediction,
            args.gold,
            args.output,
            details_output=args.details_output,
        )
    except (OSError, ValueError, json.JSONDecodeError, RuntimeError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
