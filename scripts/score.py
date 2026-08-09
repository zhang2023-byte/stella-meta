#!/usr/bin/env python3
"""Score one collected prediction against independent expert gold."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from _common import (
    atomic_write_json,
    canonical_json,
    is_within,
    read_json,
    safe_ratio,
    utc_now,
)
from _validation import read_run, validate_artifact


def exact_object_map(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(item["id"]): item for item in document.get("objects") or []}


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
    gold_validation = validate_artifact(bundle, gold, verify_inputs=False)
    if not gold_validation["l0"]["final_valid"]:
        raise ValueError(
            "gold is invalid: " + "; ".join(gold_validation["errors"])
        )
    gold_document = gold_validation["document"]
    assert isinstance(gold_document, dict)
    gold_map = exact_object_map(gold_document)

    scorecard: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": utc_now(),
        "experiment_id": run["experiment_id"],
        "arm": run["arm"],
        "paper_id": run["paper_id"],
        "project_id": run["project_id"],
        "runtime": run["runtime"],
        "model": run["model"],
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
        ],
    }
    details: dict[str, Any] = {
        "paper_id": run["paper_id"],
        "prediction_errors": prediction_validation["errors"],
    }
    prediction_document = prediction_validation["document"]
    if not prediction_validation["l0"]["identity_valid"] or not isinstance(
        prediction_document, dict
    ):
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
    precision = safe_ratio(tp, tp + fp)
    recall = safe_ratio(tp, tp + fn)
    f1 = safe_ratio(2 * tp, 2 * tp + fp + fn)
    scorecard["l1"] = {
        "status": "available",
        "matching": "exact-id-v1",
        "true_positive": tp,
        "false_positive": fp,
        "false_negative": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }

    accepted_prediction_core = set(prediction_validation["accepted_core_ids"])
    accepted_gold_core = set(gold_validation["accepted_core_ids"])
    comparable_ids = matched_ids & accepted_prediction_core & accepted_gold_core
    strict_matches = {
        identifier
        for identifier in comparable_ids
        if canonical_json(prediction_map[identifier]["core"])
        == canonical_json(gold_map[identifier]["core"])
    }
    gold_core_count = len(gold_ids)
    compared_count = len(comparable_ids)
    scorecard["l2"] = {
        "status": "available",
        "comparison": "strict-json-core-v1",
        "gold_core_count": gold_core_count,
        "compared_count": compared_count,
        "strict_match_count": len(strict_matches),
        "coverage": safe_ratio(compared_count, gold_core_count),
        "strict_agreement": safe_ratio(len(strict_matches), compared_count),
        "end_to_end_strict": safe_ratio(len(strict_matches), gold_core_count),
    }
    details.update(
        {
            "matched_ids": sorted(matched_ids),
            "false_positive_ids": sorted(false_positive_ids),
            "false_negative_ids": sorted(false_negative_ids),
            "compared_core_ids": sorted(comparable_ids),
            "strict_match_ids": sorted(strict_matches),
            "core_mismatch_ids": sorted(comparable_ids - strict_matches),
            "core_missing_or_rejected_ids": sorted(gold_ids - comparable_ids),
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
    parser.add_argument("--details-output", type=Path)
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
