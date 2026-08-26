# Layered scoring

Expert gold is an independent scientific judgment, not an answer copied for convenient scoring. Keep genuine gold outside the extraction bundle and validate it against the evidence schema. Stop scoring if gold is invalid. During scoring, the bundle's `output/extraction.json` plays the role of the prediction that gold is compared against.

## L0: Was a reliable artifact returned?

Record separately:

- whether the output file exists;
- whether it is valid JSON;
- whether object identity is usable;
- whether it conforms to the selected schema;
- when evidence is required, whether direct evidence supports identity and quantities;
- whether input files remain unchanged;
- `artifact_valid`: whether JSON, identity, schema, paper binding, and input integrity are valid;
- `evidence_status` / `evidence_complete`: whether evidence is complete, incomplete, or not applicable because the object list is empty;
- `promotion_ready`: whether both structural and evidence promotion gates are satisfied.

Preserve every attempt instead of overwriting earlier attempts. Missing output, invalid JSON, evidence errors, and modified input are distinct failures and must not be collapsed into one status.

## L1: Were the correct objects found?

Compare verbatim `id` values only between the extraction and gold for the same paper:

- in both extraction and gold: true positive;
- in extraction only: false positive;
- in gold only: false negative.

Report precision, recall, and F1. A missing quantity or incorrect quantity evidence must not erase a structurally usable correct identity. This keeps object discovery separate from quantity completion.

Exact-ID matching here scores one-paper extraction; it is not cross-paper entity resolution and cannot determine whether two contributions represent the same scientific object.

## L2: Were quantities filled correctly?

The scoring unit is one non-null quantity of one gold object. Compare a quantity value only when the ID matches and both extraction and gold have acceptable direct evidence for that quantity.

Report overall and per quantity:

- `coverage`: comparable quantities / non-null gold quantities;
- `strict_agreement`: exactly equal quantities / compared quantities;
- `end_to_end_strict`: exactly equal quantities / non-null gold quantities;
- `ai_only_count`: quantities that are `null` in gold but non-null in the extraction.

The minimal implementation compares only exact JSON equality of `value` and `unit`. It performs no unit conversion, numeric tolerance, alias matching, or derived calculation. Adding any of these changes benchmark semantics and requires a separately versioned design.

## Reporting

Always present L0, L1, and L2 side by side. Do not average them, invent an “overall accuracy,” or automatically decide that a dataset is ready for release. One paper describes one run, not general model performance.
