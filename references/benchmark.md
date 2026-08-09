# Layered Benchmark

Expert gold is a scientific judgment, not an agent-generated convenience. A
real gold file must be authored independently from the paper and kept outside
the extraction bundle. The bundled synthetic gold exists only to teach the
mechanics.

## Gold contract

Use the same JSON schema as predictions. Gold must contain direct identity and
core evidence. Validate gold before comparing a prediction. If gold is invalid,
fail scoring rather than produce partial numbers.

## L0: delivery and integrity

Report these booleans and their error list:

- output present;
- valid JSON;
- usable exact identities;
- schema valid;
- evidence valid;
- input manifest unchanged;
- final result valid.

Keep `valid_first_pass`, `valid_after_correction`, and `invalid` distinct in
attempt reports.

## L1: object identity

Compare exact `id` sets only:

- true positive: present in prediction and gold;
- false positive: prediction only;
- false negative: gold only;
- precision, recall, and F1 from those counts.

An invalid core field or core evidence does not erase an otherwise usable
identity. Missing output, invalid JSON, invalid identity structure, duplicate
IDs, or wrong paper binding makes L1 unavailable.

## L2: core field

For gold objects, compare `core` only when the exact ID is matched and both
gold and prediction have accepted direct core evidence.

- coverage: compared core rows divided by gold objects;
- strict agreement: exact JSON-equal core rows divided by compared rows;
- end-to-end strict: exact matches divided by gold objects.

The v0.1 comparator performs no unit conversion, tolerance, alias matching, or
derived calculation. Adding any of those changes the benchmark semantics and
requires a newly identified evaluation contract.

## Interpretation

Always display L0, L1, and L2 side by side. Do not average them. Do not create
a single readiness score or automatic pass/fail threshold. A one-paper lesson
demonstrates method behavior; it does not estimate general model quality.

`scripts/score.py` requires explicit prediction, gold, and output paths and
refuses overwrite. Optional row-level details must remain under the supplied
gold directory.
