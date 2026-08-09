# Experiment Protocol

## Fixed factors

Freeze these before opening any extraction session:

- one project contract and generated schema/rules;
- one paper ID, source file, and SHA256;
- one runtime name and exact runtime version;
- one exact model ID and inference configuration available to the runtime;
- one output path and one expert gold document.

Do not use a nickname such as `HY3` as provenance. Resolve it to the exact
runtime-reported model identifier. A model change creates a new experiment.

## Arms

| Arm | Paper | Schema/rules visible | Validator feedback | Attempts |
|---|---|---:|---:|---:|
| A0 naive | Same frozen paper | No | No | 1 |
| A1 rules | Same frozen paper | Yes | No | 1 |
| A2 harness | Same frozen paper | Yes | One deterministic report | 2 maximum |

Use the same model for all three arms. Run a second model only on A2 and label
it as a separate model-factor experiment.

## Soft-isolation procedure

1. Generate all bundles once with `scripts/prepare.py`.
2. Inspect each `input_manifest.json` before model use.
3. Open a new agent session for each arm.
4. Set the bundle as the working directory when the runtime supports it.
5. Give the agent only the bundle path and `task.md`.
6. Do not provide gold, old predictions, score details, other papers, memory, or
   the contract-authoring conversation.
7. Collect with `scripts/check.py`; never repair inputs.
8. For A2 only, provide the first deterministic error list and permit one
   repaired `output/prediction.json`.

This procedure reduces accidental contamination. It is not a security
sandbox: a broadly permissioned agent may still access paths outside its
working directory. Use a container, explicit mounts, and a tool allowlist for
adversarial or formal blind evaluation.

## Failure recording

Preserve missing output, invalid JSON, invalid structure, evidence failure,
input mutation, runtime failure, and timeout as distinct outcomes. Never turn a
failed negative-paper run into a correct empty result. Never overwrite an
attempt directory.

## Model demonstration policy

The skill does not call an LLM API. The instructor launches the chosen coding
agent. Generate a secondary-model artifact only after network/model authority
and an availability preflight. If the requested model is unavailable, report
`not_run`; do not silently substitute another model or relabel a synthetic
fallback as a provider result.
