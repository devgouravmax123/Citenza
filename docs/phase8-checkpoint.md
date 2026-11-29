# Phase 8 engineering checkpoint

The development branch starts at Phase 7 commit `48ba97d`. Ordinary questions keep the existing endpoint, retrieval strategy, safety gate and history. Advanced research is opt-in and runs on bounded, authorized slices of completed document versions. It uses the existing lexical index implementation and Phase 6 planner.

1. Implement the versioned research request, authorization boundary, immutable source selection and per-request budgets.
2. Build the transient evidence ledger and deterministic research, comparison, verification, version, extraction and reporting workflows.
3. Add a minimal research panel to the existing app and verify citation navigation, access revocation and partial results.
4. Run held-out evaluation, full regressions, browser and resource checks. Record scope boundaries, rollout and rollback steps, and the Phase 9 handoff.

Implementation and local verification are recorded in the [architecture](phase8.md) and [evaluation report](phase8-evaluation.md).
