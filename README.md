# Stella Meta

> [!IMPORTANT]
> **Development has ended.** Stella Meta was an early experiment in adapting the Stella HVS catalog workflow to other research domains.
> To build a catalog from the literature in your own domain, use the [build-domain-catalog skill](https://github.com/zhang2023-byte/my-skills/tree/main/skills/build-domain-catalog).
> For the current hypervelocity-star catalog and its source code, see [hvs-catalog](https://github.com/zhang2023-byte/hvs-catalog).

## Historical installation instructions

Send your agent this installation prompt first:

```text
Fetch the skill from https://github.com/zhang2023-byte/stella-meta
and install it as a local skill named stella-meta.
The skill is at the repository root. Do not run it yet.
Tell me when the installation is complete.
```

After the agent confirms installation, send a second prompt:

```text
Use the installed stella-meta skill to help me construct a minimal scientific-data harness
for my own research domain. Start with Stage A only.
```

This repository follows the [Agent Skills format](https://agentskills.io): `SKILL.md` and all supporting scripts, references, and assets live at the repository root. A compatible agent should use its own local skill installation and discovery mechanism, then invoke `stella-meta` by name.

The skill will guide you through the scientific contract before creating anything. You remain responsible for inclusion rules, exclusion rules, quantity meanings, literature selection, and other scientific judgments.

## The three stages

| Stage | Purpose | Required gate |
| --- | --- | --- |
| **A. Construct** | Build the repository, scientific contract, schemas, rules, fixed prompts, validation, and scoring tools offline. | Confirm the complete scientific question and quantity definitions. |
| **B. Acquire** | Search and archive versioned arXiv sources with provenance. | Provide the date range, then confirm the proposed queries and papers. |
| **C. Extract** | Run isolated one-paper extractions, validate direct evidence, and save traceable paper contributions. | Select archived papers and choose the evidence profile. |

Each stage stops at its own boundary. Constructing the harness does not authorize literature search; archiving papers does not authorize extraction.

## What the harness provides

- an expert-confirmed `project.json` scientific contract;
- generated basic and evidence-aware JSON Schemas;
- explicit rules and fixed agent prompts;
- versioned literature provenance and one-paper run isolation;
- deterministic validation and evidence checks;
- paper-level contributions that remain separate until a later, reviewed entity-resolution workflow;
- optional L0 delivery, L1 object-discovery, and L2 quantity-accuracy benchmarking.

The result is intentionally minimal: small enough to inspect, strict enough to reproduce, and structured so that you can expand literature coverage or build a domain benchmark later.

## Development checkout

```bash
git clone https://github.com/zhang2023-byte/stella-meta.git
cd stella-meta
python -m pip install -r requirements.txt
python -m unittest discover tests
```

The full operating contract is in [SKILL.md](SKILL.md). The project is released under the [MIT License](LICENSE).
