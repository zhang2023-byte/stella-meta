# Layered scoring

Expert gold is an independent scientific judgment, not an answer copied for convenient scoring. Keep genuine gold outside the extraction bundle and validate it against the evidence schema. Stop scoring if gold is invalid.

## L0: Was a reliable artifact returned?

Record separately:

- whether the output file exists;
- whether it is valid JSON;
- whether object identity is usable;
- whether it conforms to the selected schema;
- when evidence is required, whether direct evidence supports identity and fields;
- whether input files remain unchanged;
- `artifact_valid`: whether JSON, identity, schema, paper binding, and input integrity are valid;
- `evidence_status` / `evidence_complete`: whether evidence is complete, incomplete, or not applicable because the object list is empty;
- `promotion_ready`: whether both structural and evidence promotion gates are satisfied.

Preserve every attempt instead of overwriting earlier attempts. Missing output, invalid JSON, evidence errors, and modified input are distinct failures and must not be collapsed into one status.

## L1: Were the correct objects found?

Compare verbatim `id` values only between a prediction and gold for the same paper:

- in both prediction and gold: true positive;
- in prediction only: false positive;
- in gold only: false negative.

Report precision, recall, and F1. A missing field or incorrect field evidence must not erase a structurally usable correct identity. This keeps object discovery separate from field completion.

Exact-ID matching here scores one-paper extraction; it is not cross-paper entity resolution and cannot determine whether two contributions represent the same scientific object.

## L2: Were fields filled correctly?

The scoring unit is one non-null core field of one gold object. Compare a field value only when the ID matches and both prediction and gold have acceptable direct evidence for that field.

Report overall and per field:

- `coverage`: comparable fields / non-null gold fields;
- `strict_agreement`: exactly equal fields / compared fields;
- `end_to_end_strict`: exactly equal fields / non-null gold fields;
- `ai_only_count`: fields that are `null` in gold but non-null in the prediction.

The minimal implementation compares only exact JSON equality of `value` and `unit`. It performs no unit conversion, numeric tolerance, alias matching, or derived calculation. Adding any of these changes benchmark semantics and requires a separately versioned design.

## Reporting

Always present L0, L1, and L2 side by side. Do not average them, invent an “overall accuracy,” or automatically decide that a dataset is ready for release. One paper describes one run, not general model performance.
