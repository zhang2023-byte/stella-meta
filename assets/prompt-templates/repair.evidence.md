# One-paper evidence repair

Repair the evidence output that has already been validated once in this one-paper bundle:

`{{BUNDLE_PATH}}`

First read `latest_report.json` and `output/extraction.json`. Continue only if `repair.available` is `true` in `latest_report.json`.

- Modify only the evidence arrays listed in `repair.allowed_paths`.
- Address every `evidence_errors` entry using exact source text and line numbers from the original `.tex` files in the bundle.
- Do not change the number or order of objects, any `id`, any quantity `value` or `unit`, or evidence outside the allowed paths.
- Do not change scientific judgments or normalized quantity values merely to pass a string check.
- Do not modify inputs, contracts, manifests, run metadata, attempt records, or validation reports.

Overwrite `output/extraction.json` with the complete repaired result. Do not create another extraction file.
