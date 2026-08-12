# Stella Meta

**Give this repository to an agent and build a minimal scientific-data harness for your own research domain, step by step.**

Stella Meta is a small, independent meta-teaching skill distilled from the methods developed in [Stella HVS](https://github.com/zhang2023-byte/stella-hvs). It turns a domain expert's scientific question into a traceable, multi-field, AI-ready literature data workflow without depending on the parent repository.

## Start with an agent

Send this repository URL to any coding or research agent that can read GitHub and run Python:

<https://github.com/zhang2023-byte/stella-meta>

Then give the agent this prompt:

```text
Open https://github.com/zhang2023-byte/stella-meta and read SKILL.md in full.
Help me build a minimal scientific-data harness for my own research domain.
Follow the stage gates exactly, ask one scientific question at a time, and start with Stage A only.
```

The agent will guide you through the scientific contract before creating anything. You remain responsible for inclusion rules, exclusion rules, field meanings, literature selection, and other scientific judgments.

## The three stages

| Stage | Purpose | Required gate |
| --- | --- | --- |
| **A. Construct** | Build the repository, scientific contract, schemas, rules, fixed prompts, validation, and scoring tools offline. | Confirm the complete scientific question and field definitions. |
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
- optional L0 delivery, L1 object-discovery, and L2 field-accuracy benchmarking.

The result is intentionally minimal: small enough to inspect, strict enough to reproduce, and structured so that you can expand literature coverage or build a domain benchmark later.

## Local setup

```bash
git clone https://github.com/zhang2023-byte/stella-meta.git
cd stella-meta
python -m pip install -r requirements.txt
python -m unittest discover tests
```

The full operating contract is in [SKILL.md](SKILL.md). The project is released under the [MIT License](LICENSE).
