# Optional HVS classroom case

Read this page only when the user explicitly selects the HVS/dev10 classroom case. It is not a generic default and cannot replace expert confirmation.

## First ask whether “fast” means “unbound”

“High velocity” may mean a large heliocentric radial velocity, a large Galactic-rest-frame velocity, a chosen threshold, or a paper's conclusion that the object is unbound under a specified Galactic potential. These meanings are not equivalent, and the agent must not choose a threshold.

The distributed `assets/demo-hvs/project.json` expresses these decisions awaiting confirmation:

- include only named stars that the paper ultimately and explicitly treats as gravitationally unbound candidates;
- exclude high-velocity stars that the paper ultimately considers bound;
- exclude objects with only a high radial velocity and no Galactic-boundness judgment;
- record `distance`, `galactic_rest_frame_velocity`, and `unbound_probability`;
- preserve `distance: null` when the paper does not report distance.

Show the complete `project.json` to the expert and wait for confirmation. Even after selecting this case, require the user to provide the date range. Recommend keywords and arXiv categories again, show the full queries, wait for confirmation, and then wait for confirmation of the specific papers. Do not hard-code query terms, categories, dates, or paper IDs here.

Keep genuine dev10 literature, gold, predictions, and scoring artifacts in a git-ignored classroom workspace, not in the distributed skill.
