# Problem Contract

Use this reference before creating a schema or writing extraction rules. The
expert owns every scientific inclusion decision. The agent may expose ambiguity
and draft wording, but it must not silently resolve the ambiguity.

## Human gate

Ask one question at a time and record the answer only after the expert confirms
it.

1. **Entity** — What becomes one object-level JSON record?
2. **Question** — What claim should the dataset make possible to answer?
3. **Inclusion** — What exact statement or treatment in the paper is sufficient?
4. **Exclusion** — What tempting near-match must remain outside the dataset?
5. **Identity** — What exact paper-visible string identifies one object?
6. **Core field** — If only one value survives, which one is scientifically useful?
7. **Evidence** — Which direct LaTeX lines must support identity and value?

Summarize the result as `project.json`. Show every inclusion and exclusion rule
verbatim. Wait for explicit confirmation before running `scripts/init.py`.

## Minimum versus trustworthy record

- Semantic minimum: `id + core`.
- Trustworthy minimum: `id + core + direct evidence for both`.

Do not add fields because they are easy to extract. Start with the smallest
field that changes a scientific decision or enables a useful analysis.

## HVS example: what does “fast” mean?

“High velocity” can denote several non-equivalent populations: a thresholded
sample, a large radial velocity, a Galactic-rest-frame speed, or a star found
to be gravitationally unbound under an adopted potential. A threshold must not
be selected by the agent.

For the bundled lesson, the expert chooses this boundary:

- Include an individually named star only if the paper's final treatment calls
  it gravitationally unbound.
- Require a directly reported Galactic-rest-frame speed.
- Exclude a fast but bound star.
- Exclude a high radial-velocity object without a boundness reassessment.

The rule records the paper's claim, not an agent's independent claim about
physical truth.

## Contract review checklist

- The entity is singular and object-level.
- Inclusion and exclusion are mutually intelligible.
- Identity is present in the paper; it is not invented or externally merged.
- The core field has one meaning, type, and unit policy.
- Evidence is direct and line-addressable.
- A second domain expert could apply the same words without asking the agent
  for hidden conventions.
