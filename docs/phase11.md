# Phase 11 experimental research results

The integrated candidate adds an opt-in discovery mode to Advanced Research. It runs on selected, authorized document versions and returns original excerpts with existing citation locators. The release configuration leaves the experiment disabled and uses stable lexical retrieval for Quick Ask. No hosted service, production data, provider quota or billing was used during Phase 11. [Feasibility and architecture](phase11-feasibility.md) · [Release manifest and qualification checklist](phase11-release.md)

## Held-out discovery results

The synthetic fixture has six development cases and 18 held-out cases. The latter include 12 retrieval cases, three negative controls and three calculation cases. Each retrieval case contributes an equal share of the mean recall, and all gold passages count in its denominator. MRR uses the first relevant passage. Latencies are in-process ranking times on this small corpus.

| Retrieval strategy | Recall@1 | Recall@3 | Recall@4 | MRR | nDCG@4 | Ranking p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Stable BM25 | 50.0% | 70.8% | 70.8% | 0.667 | 0.668 | 0.101 ms |
| Per-document lexical | 41.7% | 62.5% | 62.5% | 0.583 | 0.585 | 0.465 ms |
| Graph only | 8.3% | 16.7% | 16.7% | 0.167 | 0.167 | 0.327 ms |
| Hierarchy only | 54.2% | 62.5% | 62.5% | 0.667 | 0.628 | 0.503 ms |
| Structured metadata only | 45.8% | 45.8% | 45.8% | 0.500 | 0.468 | 0.593 ms |
| Exhaustive rank fusion | 79.2% | 100% | 100% | 0.944 | 0.952 | 1.058 ms |
| Bounded routing and fusion | 70.8% | 87.5% | 91.7% | 0.861 | 0.865 | 0.869 ms |

- **Graph.** The explicit grammar recovered 3 of 4 labeled edges and 4 of 5 entities, with precision of 3/3 and 4/4 respectively. Development recovered 2/2 edges and 3/3 entities. The held-out definition after a conditional passage was conservatively suppressed. The two-hop case returned both original relationships. On the graph subset, graph-only Recall@3 was 66.7%, versus 83.3% for stable and routed. The graph adds a traceable discovery route, with no support for implicit relationships, entity aliases or inferred transitive claims.
- **Hierarchy.** Title and section signals recovered all gold passages in the hierarchy subset at rank three. Stable recovered zero, and routing recovered two thirds. A document-objective query missed the heading path because the routing vocabulary did not trigger it. The hierarchy returns the original passage and inherits the source parser's heading and reading-order limits.
- **Visual, tables and mathematics.** Structured and stable retrieval both reached 100% Recall@3 on the visual, mathematics and table subsets. Structured retrieval adds exact figure/equation selection and can show a separately labeled image region in the original, checksum-verified PDF. A caption citation remains a text citation. OCR and caption text can support limited descriptions. Pixel-level interpretation, chart interpolation, general mathematical notation recognition and arbitrary symbolic proofs remain unsupported. Exact arithmetic, substitution and polynomial equivalence passed four fixture checks, including rejection of the variable-denominator case. Input-derived calculations carry no document citations.
- **Planning and fusion.** The request-local workflow plans bounded subquestions, matches the route to the objective, and can try existing lexical aliases if initial retrieval is empty. It deduplicates candidates by exact source version and span. Held-out requests used a median of 3.5 and a maximum of six retrieval passes. The API enforces a four-document selection cap, a 384-passage experimental scan cap, bounded graph traversal and a maximum five-second research budget. Partial findings can survive a later budget limit. External tools and provider calls are outside this workflow.
- **Evidence and abstention.** All 31 emitted held-out spans matched the expected source text and had scoped version and locator information. The routed pipeline withheld evidence on all three negative controls and yielded no evidence in one of 12 answerable retrieval cases. Stable ranking returned no candidates on two of three controls. A ranked candidate is distinct from a verified answer. These fixtures support mechanical provenance and deterministic behavior. Claim-level entailment and live unsupported-claim rates remain unmeasured.

Per-case labels, ranks, case failures and timings are available in the [benchmark receipt](../evaluation/data/phase11_results.json) and [pinned fixture](../evaluation/data/phase11_benchmark_v1.json).

## Why the Phase 10 mock replay reported 29 of 31

The matched replay used the canonical 47-question fixture, three evidence candidates and the same mock synthesis and verification. Stable retrieved support for 29/31 answerable cases, reproduced 16/16 negative abstentions and produced 53/53 mechanically valid citations. Adaptive found support for 31/31, reproduced 16/16 negative abstentions and produced 55/55 mechanically valid citations. Adaptive recovered the two previously missed interpretations of equivalent recovery-time wording and termination/revocation wording. Stable contained all expected phrases on 15/31, compared with 16/31 for adaptive. This isolates evidence selection as the cause of the reported difference in this replay. Adaptive remains opt-in pending live quality review. [Replay configuration and historical baseline](phase6.md)

## Runtime qualification

These are local single-run measurements from the constrained Linux candidate, with a mocked provider, four PostgreSQL connections and the same synthetic workload. Phase 10's originally recorded reference was 129.13 MiB API RSS, 320 ms Quick Ask p95, 399 ms Deep Research p95 and 32/32 successes. The paired replays show run-to-run timing variance. They do not establish a hosted latency target.

| Measure | Phase 10 paired baseline | Phase 11 disabled | Phase 11 enabled |
| --- | ---: | ---: | ---: |
| API startup | 19.31 s | 17.41 s | 16.51 s |
| Peak API RSS | 129.23 MiB | 129.86 MiB | 129.46 MiB |
| Quick Ask p95, 20 requests | 349 ms | 391 ms | 323 ms |
| Deep Research p95, 12 requests | 579 ms | 363 ms | 429 ms |
| Experimental graph p95, 12 requests | — | — | 298 ms |
| Successful requests under four-client contention | 32/32 | 32/32 | 32/32 |
| Peak checked-out PostgreSQL connections | 4 | 4 | 4 |

When the research slot was occupied, another Advanced Research request received a controlled 503 and Quick Ask still returned 200. Building the graph and metadata indexes took 0.658 ms under tracing and allocated 10,695 peak Python bytes. Traversal after seed selection took 0.002–0.007 ms in the three graph cases. No durable graph or visual copies were produced. The standalone ranker peaked at 89.03 MiB total process RSS. Structured extraction recovered 18/18 targets and 13/13 document locators in each split. The held-out 63,914-byte figure PDF took 1.058 s to extract and emitted 631 bytes of serialized chunks. The parser child peaked at 138.07 MiB. The two-CPU ingestion worker peaked at 542.27 MiB under its local 768 MiB limit, with individual completed jobs between 0.91 and 10.29 s across cold and warm runs. Chrome observed 8.60 s from the synthetic upload sequence to Ready. The worker remains separate from the Render API.

Local API and worker images rebuilt application layers on the lock-qualified Phase 10 bases, validated Python packages with `pip check`, and checked worker English OCR data. Dependency installation and model downloads were reused from cache, so this run supplies no new cold-install duration or hosted runner evidence. The experiment adds zero dependencies, model downloads, provider tokens or durable bytes. The current worker uses the pre-existing pinned CPU embedding model. [Runtime and browser receipt](../evaluation/data/phase11_verification.json) · [Free-tier capacity assumptions](phase10-operations.md)

## Security, browser and regression verification

- PostgreSQL test and browser fixtures were isolated and migrated through `0014_consumer_status`. The full backend suite passed **1,133** tests with three warnings. All **77** frontend tests passed, along with TypeScript and the production Vite build.
- The Chrome run used the actual app, an enabled and a disabled API, an isolated Linux worker, and synthetic TXT and PDF uploads. It checked the empty guest workspace, cross-guest denial, two-hop source evidence, version-linked PDF image geometry, keyboard focus return, exact arithmetic, stable Quick Ask with the experiment off, and revocation. Automated accessibility reported 25 passed rules and zero violations on the tested view. Spoken output remains a manual release gate.
- The route reuses workspace and guest authorization before reading versions and checks access and exact version identity again before returning. A separate local HTTP check inserted a newer indexed version marker for a synthetic document. The stale request and export revalidation both returned 404, and a request for the latest version returned no excerpts from the superseded graph. The preview reuses authorized original-byte and checksum checks. The graph and figure region exist for the current request only. The erasure check found zero active guests, zero pending erasures, zero synthetic collections, zero document or version rows, zero ingestion jobs and zero files under the browser upload and index directories. Existing lease, tombstone, restricted role, provider failure and restart tests cover the underlying publication and deletion lifecycle.
- Tests rejected malformed expressions, resource-intensive exponents, ambiguous domains, invalid figure boxes, out-of-scope chunks and instruction-shaped graph content. The graph builder and traversal enforce size, visit, neighbor and elapsed-time bounds. Local benchmark and browser artifacts use synthetic content only. The production-mode frontend build contained no Phase 11 fixture markers.

## Release classification

| Class | Capability and configuration | Evidence and release position |
| --- | --- | --- |
| A | Stable lexical retrieval with `RETRIEVAL_MODE=lexical_only`, `RETRIEVAL_STRATEGY=stable` | Production-compatible candidate. Existing verifier, four-connection regression, matched offline replay and disabled browser path passed. Keep this as the fallback. |
| A | Deterministic Advanced Research with `RESEARCH_ENABLED`, professional workspace and existing citation controls | Local browser and regressions passed. Preserve the approved flag state until hosted and spoken qualification. |
| B | Phase 6 adaptive retrieval with `RETRIEVAL_STRATEGY=adaptive`; Phase 7 structured ingestion with `DOCUMENT_PROCESSING=structured_v1` | Mock replay and isolated Linux extraction support further qualification. Keep the stable retrieval and coordinated legacy parser settings for initial promotion unless separately qualified. |
| B | Graph discovery, hierarchy, caption/OCR figure lookup, math, planning and routed fusion with both research flags | Implemented and locally verified. Coverage gains and failures come from a small synthetic benchmark. Keep `EXPERIMENTAL_RESEARCH_ENABLED=false` for initial promotion. |
| C | Exhaustive fusion and graph-only or hierarchy-only ablations | Local comparator via `evaluation/phase11.py`. Exhaustive retrieval achieved higher recall on this fixture. Graph-only and hierarchy-only each trailed stable overall. |
| D | Durable graph indexes, neural graph extraction, recursive generated summaries, image embeddings, pixel or chart reasoning, general symbolic algebra and external research tools | Deferred. These approaches need additional indexing, models, storage, licensing or safety verification. |

## Reproduction

1. Use the backend evaluation environment to run `python evaluation/phase11.py --output <local-results.json>` from the repository root. The harness uses the pinned fixture and performs zero live calls.
2. Run `python -m evaluation.phase3_quality --suite canonical --split all --mock-api --output <local-report.json>` with `PYTHONPATH=backend`, `APP_ENV=test`, `RETRIEVAL_MODE=lexical_only`, `SYNTHESIS_PROVIDER=mock` and `MAX_SYNTHESIS_EVIDENCE_CHUNKS=3`, varying only `RETRIEVAL_STRATEGY=stable` and `adaptive`. Run `evaluation/phase7_documents.py --directory <native-Linux-temp> --output <local-results.json>` with the pinned worker and English OCR.
3. Use the disposable `citenza_phase11_browser` database, native Linux worker staging and local mock APIs on ports 8196 and 8197. Serve the same frontend on port 5180. Run `node evaluation/phase11_browser.cjs <new-local-results.json> <synthetic-figures.pdf>`. The benchmark accepts the held-out figure generated by the Phase 7 extraction harness.
4. For the constrained replay, use `CITENZA_BENCHMARK_PROFILE=phase11` and alternate `CITENZA_BENCHMARK_IMAGE=phase10` and `phase11` with `node evaluation/phase9_resource.cjs <private-local-test-directory>`. Keep the four-connection pool. Set `CITENZA_ENABLE_EXPERIMENTAL=1` for the enabled Phase 11 run. The harness uses the named disposable database and supplies synthetic guest credentials through standard input.
