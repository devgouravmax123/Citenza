# Phase 7 engineering checkpoint

The isolated branch `phase7/structured-documents` starts at the verified Phase 6 commit `f066c07`. Use public and synthetic fixtures plus disposable local services for development.

1. Compare the existing PDF parser against the structured pipeline on fixed fixtures.
2. Define versioned source locators and elements. Integrate bounded PDF, OCR and document parsers in the worker.
3. Carry authoritative locators through lexical retrieval, citations, preview and deletion. Keep the existing upload queue and publication boundary.
4. Run parser and security tests, the repository regression suites, constrained resource probes and browser workflows. Record measured capabilities and rollout conditions.

The implementation, local benchmarks, parser isolation probes, browser workflows and regressions are recorded in the [architecture and rollback plan](phase7.md) and [verification report](phase7-evaluation.md).
