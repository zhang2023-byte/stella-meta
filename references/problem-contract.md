# Define the scientific question precisely

Use this page before generating schemas or rules. The expert decides scientific boundaries. The agent identifies ambiguity, organizes the wording, and checks consistency; it must not decide for the expert.

## Ask one question at a time

1. **Paper record object**: What does one contribution from a paper represent, such as a named object, a sample, or an observation?
2. **Target question**: What question should these records ultimately answer?
3. **Inclusion**: What explicit paper statement is required before an object may be included?
4. **Exclusion**: Which similar objects are most likely to be included by mistake, and why must they be excluded?
5. **Paper-local identity `id`**: Which verbatim, visible string in the paper distinguishes a record in that paper? It need not be a cross-paper canonical ID.
6. **Quantities**: Which information is most valuable for each object? Confirm for every quantity:
   - a short English `snake_case` name;
   - a one-sentence meaning;
   - `string`, `number`, or `boolean` type;
   - whether a unit is required;
   - evidence mode: use the default `literal` when the paper should state the value verbatim; use `semantic` when the quantity is a normalized category mapped from paper language, and have the expert list all `allowed_values`.
7. **Source evidence**: Which paper lines must directly show object identity and each non-null quantity?

Require at least one quantity and impose no fixed maximum. Two to five quantities usually work well in a classroom: enough to answer the question while keeping the purpose of every quantity understandable. Never add a quantity merely because it is easy to extract.

## Minimal record

- The smallest record that expresses the question is `id + quantities`.
- The smallest reviewable record is `id + quantities + direct evidence for each`.
- Every record uses the same quantity keys; use `null` for values the paper does not report.

## Do not confuse extraction with entity resolution

One-paper extraction asks, “What did this paper report?” Cross-paper entity resolution asks, “Do records from different papers refer to the same scientific object?” These are separate tasks.

Write human-approved records to `data/contributions/<paper-id>/` and identify them as `<paper-id>#<local-id>`. Reserve `data/objects/` for an independent object-catalog workflow. The minimal harness does not normalize aliases, match coordinates, crossmatch external catalogs, merge quantity conflicts, or choose canonical IDs. Even identical local IDs in two papers indicate only a potential duplicate and must not trigger automatic merging.

## Resolve ambiguous concepts

For words such as “high,” “stable,” “significant,” or “candidate,” do not put their everyday meanings directly into the rules. Ask the expert whether the project means a label printed by the paper, an explicit threshold, a computed result, or a combination of conditions. These definitions are not interchangeable, and the agent must not invent a plausible threshold.

For normalized classifications such as “likely,” “candidate,” or “stable,” also confirm the mapping from paper language to enum values. Represent these quantities with `evidence_mode: semantic` and fixed `allowed_values`. Their evidence quotes support the classification; the paper need not print the internal enum label verbatim. Use the default `literal` mode for values, labels, and units printed directly by the paper. Store normalized structure separately from raw LaTeX notation so `km/s`, `\\kms`, and `$-$53.63` are not treated as different facts.

Rewrite every final decision as a checkable statement:

- what the paper must explicitly say before including an object;
- which similar object must be excluded;
- which verbatim string provides paper-local identity;
- which quantities directly answer the target question;
- which key remains present with `null` when a quantity is not reported.

These statements define what the contract requires the paper to report; they are not a new scientific judgment by the agent. Keep domain examples separate from the generic contract and read one only when the user explicitly selects it.

## Confirmation gate

Show the complete `project.json` to the expert, including every inclusion rule, exclusion rule, and quantity. Run `build_contract.py` only after explicit confirmation. A second domain expert should be able to infer the same record scope from this contract alone.
