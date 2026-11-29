# Phase 6 engineering checkpoint

Base `f0d9aad35c9719ded253fc8bc49f4eea7a3c4d45`. Local branch `phase6/advanced-retrieval`. Development uses pinned public fixtures, isolated synthetic PDFs, local storage and a disposable database.

1. Audit the authorized query path, immutable snapshots, worker, grounder, provider and evaluation fixtures. Capture the stable baseline before modifying retrieval.
2. Add bounded query planning and generation-local hybrid retrieval with a measurable CPU and memory budget. Retain the original lexical mode and use existing authorization and erasure checks.
3. Improve passage structure, source diversity and coverage while preserving verbatim citation validation and the existing single provider request ceiling.
4. Run pinned-corpus comparisons, ablations, held-out and resource checks, backend and frontend regressions and a local browser upload-to-deletion test.
5. Record the decision on candidate modes, migration and rollback, and document deferred techniques. Production promotion is outside this phase.

The initial pinned runner completed 47 available cases, including 31 answerable and 16 expected abstentions. Primary Recall@5 was 0.9677, MRR was 0.9516 and cross-collection leakage was zero. The Phase 6 benchmark later verified the separately pinned SEBI archive and included all 79 historical cases. [Final evaluation](phase6-evaluation.md)

Implementation, offline benchmarking, browser verification and physical cleanup are complete. Stable lexical remains the production decision. No production data, deployment, configuration or billing was changed. [Architecture and rollback](phase6.md)
