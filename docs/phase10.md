# Phase 10 evaluation and reliability report

Phase 10 starts at the verified Phase 9 commit `ecd4c56`. The candidate keeps stable lexical retrieval, the single lean API, the external ingestion worker, and feature-flagged Advanced Research. This phase uses local PostgreSQL, synthetic or pinned public documents, emulated storage and mock synthesis. It introduces no database migration. Production deploy and hosted validation require separate authorization.

## Engineering audit and changes

| Priority | Finding | Candidate behavior |
|---|---|---|
| High | An ordinary query held its authorization transaction and opened another connection to check durable erasure. The small deployed pool can be fully occupied by concurrent authorizations. | Performs the erasure check and registered history write on the existing transaction when the repository and request use the same engine. Standalone retrieval and injected repositories retain their own connection path. Preserves the collection lock, tenant check and durable deny list. |
| High | Provider responses could echo private claims or source content in malformed-output logs and errors. Guest research authorization could expire between entry and return. | Uses fixed HTTP and JSON failure categories and exception types in affected diagnostics. Preserves token and latency counters. Rechecks guest expiry when revalidating sources before return. |
| Medium | Advanced source validation resolved one version per SQL statement. | Batches exact document/version pairs and requested current versions in a single bounded query. Preserves ordering, duplicate rejection, latest-version checks, historical scope and final version revalidation. |
| Medium | A registered contributor could not recover an exhausted transient upload through the library. | Adds one further attempt, with a 30-second cooldown, scoped contributor checks, upload identity, no indexed replacement, and atomic collection/job locks. The retry reuses the existing row and checksum and wakes the existing worker after commit. Permanent failures, foreign jobs, viewers, already indexed jobs and deleted documents cannot use this path. |
| Deferred | General-purpose result caching, persistent conversations, office reports and academic bibliographies would increase private state or require metadata that the catalog does not carry. | Retains snapshot/version caching, authorized query history and ephemeral named conversations. Markdown, plain text, CSV and browser PDF remain available. Browsers can cancel their wait while accepted work stays bounded. |

The frontend audit covered authentication and guest state, workspace switching, upload transfer and status polling, Quick Ask, evidence layouts, requests and cancellation, history, PDF.js and export revalidation. The backend audit covered parser isolation, current and historical versions, chunk metadata, worker claims, the queue dispatch limiter, lexical and experimental ranking, the claim verifier and provenance. The storage audit covered private namespaces, immutable snapshots, authorization before cache reuse and deletion via the durable ledger. The worker does not cache private document artifacts in the package/model Actions caches. [Phase 9 baseline](phase9-evaluation.md) · [Deployment runbook](deployment-runbook.md)

## Unified evaluation and ranking

`evaluation/phase10.py` validates gold passages against their versioned fixture, checks split similarity, scores labeled retrieval, runs deterministic research workflows and imports actual extraction, resource and browser receipts. The mock-answer mode writes a per-claim worksheet. The native tool preserves existing metrics and needs no judge model or additional datastore. Ragas and DeepEval offer framework metrics, Promptfoo supports assertion-driven tests, and Phoenix and Langfuse offer tracing and evaluation. The existing native tools fit the offline pinned snapshots and avoid new framework and observability dependencies. [Ragas](https://docs.ragas.io/) · [DeepEval](https://deepeval.com/docs/getting-started) · [Promptfoo](https://www.promptfoo.dev/docs/configuration/expected-outputs/) · [Phoenix](https://arize.com/docs/phoenix/) · [Langfuse](https://langfuse.com/docs/evaluation/overview)

The reproduced historical suite has 79 questions and 59 answerable labels. The earlier synthetic hold-out has 11 answerable cases. The Phase 10 extension has 4 development cases and 12 held-out cases, with 9 answerable held-out cases. Its corpus covers a paper, manual, report, policy revisions and instruction-bearing text, supported by the separate Phase 7 physical format suite. The expected answers, qualifiers, excerpts and page labels were authored for these fixtures. They carry no independent reviewer scores.

| Reproduced lane | Historical Recall@1 | Historical Recall@5 | Historical MRR | Phase 6 held-out Recall@3 | Phase 10 held-out Recall@1 / @3 |
|---|---:|---:|---:|---:|---:|
| Stable lexical | 53.4% | 85.6% | .723 | 100.0% | 77.8% / 100% |
| Adaptive lexical | 55.1% | 85.6% | .729 | 95.5% | 88.9% / 100% |
| Compact hybrid RRF | 50.0% | 79.7% | .692 | 100.0% | 77.8% / 100% |

For the Phase 6 comparison case `h08`, the stable and expansion-only lanes returned both gold passages at ranks 2 and 3. Reranking moved the unrelated Juniper page into rank 3 and displaced the Indigo passage to rank 4. The compact fusion result reproduced the historical Recall@5 loss even without the adaptive reranker. The compact and dense variants showed sample-dependent ranking. The offline dense BGE probe reached 902.4 MiB peak working set on this Windows host, so it remains unsuitable for the lean API. Structure, reranking, neighbors, fusion and expansion were compared without tuning on either hold-out. Retain the stable default. The receipts include precision, nDCG, document-level recall and latency. [Versioned benchmark](../evaluation/data/phase10_benchmark_v1.json) · [Evaluation receipt](../evaluation/data/phase10_evaluation.json)

## Extraction, answers and research

| Reproduced measurement | Result |
|---|---:|
| Held-out extraction targets, legacy PDF to structured | 8/18 → 18/18 |
| Held-out retrieval Recall@3, legacy to structured | 4/13 → 12/13 |
| Format-aware locators | 13/13 |
| Native heading/row association and figure caption association | Both fixture checks passed |
| Held-out scanned fixture character / word error | 0% / 0% |
| Deterministic Advanced Research fixtures and exact source occurrences | 48/48 and 80/80 |
| Pinned mock API answer coverage | 29/31 answerable cases |
| Pinned mock API appropriate abstention and mechanical citations | 16/16 and 53/53 |
| Mock answers with all labeled fact phrases | 15/31 |

The two ordinary mock misses are the earlier time-equivalence and termination/revocation wording cases `broad_q30` and `broad_q31`. The stable lexical lane retrieves candidate evidence but the lexical relevance test filters it out. The alternative Phase 6 relevance path recovered those examples with a held-out ranking trade-off. Historical live outputs and the reported AI-assisted review remain historical. Five earlier verifier rejections lack the traces needed for exact attribution. Do not infer an entailment, unsupported claim or hallucination rate from exact matching or the mock fixture. CISA Q10 preserves the qualifier that future iterations may help other organizations. The source does not endorse their use of the current playbooks. [Historical qualification](release-qualification.md) · [Source worksheet](../evaluation/data/phase10_source_review.csv)

The extraction run used native Linux temporary paths, matching actual worker staging. A first run against Windows-mounted input paths reported parser errors. A controlled repeat confirmed the same bytes parsed on the native filesystem. Complex merged and multipage tables, symbolic reasoning and general visual interpretation remain unverified. A two-column fixture retained all four labeled passages and missed top-three retrieval. The English OCR target and its source locator are local fixture outcomes.

## Performance, cache and failure behavior

The API comparison uses the frozen Phase 9 and Phase 10 images at 0.1 CPU and 512 MiB, with the deployed four-connection, no-overflow pool. The harness records warm p50/p95 and the four-client contention workload. Twelve samples per advanced mode and twenty warm ordinary calls support a coarse p95, with p99 left unreported. Local latency includes database and Python work and excludes hosted internet and provider calls.

| Paired local measurement | Phase 9 | Phase 10 |
|---|---:|---:|
| Startup and client initialization | 19.9 s | 16.5 s |
| Ordinary question p50 / p95 | 232 / 300 ms | 271 / 320 ms |
| Deep research p50 / p95 | 202 / 406 ms | 199 / 399 ms |
| Comparison p50 / p95 | 294 / 402 ms | 198 / 201 ms |
| Two-source validation p50 / p95 | 108 / 200 ms | 100 / 191 ms |
| Peak API RSS / checked-out database connections | 129.40 MiB / 4 | 129.13 MiB / 4 |
| Four-client mixed workload | 11 HTTP 200, 21 HTTP 500 | 32 HTTP 200, zero HTTP 500 |
| Accepted responses per second under contention | 0.10 | 3.30 |
| Accepted response p95 under contention | 16,605 ms | 2,269 ms |

The largest change is eliminating the query's second connection checkout while several requests hold the same guest authorization lock. A separate candidate sample of 12 mixed requests also returned 12 successful responses. In both revisions, the occupied research-slot probe returned 503 with retry guidance while ordinary lookup returned 200. Single-request latency varies across small runs. The data supports the pool contention fix and fewer version queries. It leaves hosted performance unverified.

The existing immutable snapshot cache reused checked artifacts for 24/24 warm samples. Emulated object storage required five artifact downloads for a cold snapshot and zero for a warm snapshot. Each warm lookup checked the pointer. Cold and warm p50 were 15.85 ms and 1.29 ms for an 11,001-byte fixture. Existing tests exercised invalidation, isolated generations, concurrent cache hydration and verified outage fallback. No new cache stores generated answers or query text.

The synthetic 768-row database probe used 1,600 kB and executed in 0.962 ms for text and 0.700 ms for exact scoped vector search. Current research validation reduces selected-version round trips from two to one on the paired fixture. No schema index change was justified. Uploaded document bytes stay in private storage and are never duplicated into the result cache. [Resource evidence](../evaluation/data/phase10_resources.json)

The local candidate worker ran with two CPUs and a 768 MiB limit. PyMuPDF 1.28.2 and Tesseract 5.5.0 with English data were checked in the Linux runtime. Peak parser RSS was 137.59 MiB. Structured held-out parser calls took 0.76–1.11 seconds and emitted 12,667 bytes of serialized chunks. The measured worker container peaked near 600 MiB including the cached public embedding model. The browser retried the original job and observed Ready in 9.68 seconds. Duplicate submissions did not create another row. A 10,261,220-byte PDF indexed in 3.14 seconds and yielded a verified excerpt. A file one byte over the 10 MiB limit returned 413 and did not register a document. Broader isolation and recovery tests cover stale leases, mocked provider 429/503 and timeouts, corrupt indexes, storage failures, clean restart and deletion. [Linux extraction receipt](../evaluation/data/phase10_extraction.json)

## Security, accessibility and qualification

- The final backend suite passed **1,117 tests** and the frontend passed **77 tests**. TypeScript, the production Vite build and lean API/worker `pip check` passed. **29 Chrome check groups** exercised the Phase 9 workflows, registered researcher permissions, one-time retry and eleven format cases with the real worker. Ten format fixtures returned matching evidence and one corrupt PDF failed without publication.
- Seven actual views fit at eight responsive widths, with zero axe violations across six scanned states. The keyboard skip link, modal focus return, mobile navigation, PDF citation focus and failure recovery passed. Spoken confirmation and additional browser engines remain unverified. Initial compressed JavaScript was 125.77 kB on the rebuilt baseline and 125.83 kB on the candidate. PDF chunks remain lazy. The localhost 8.59-second multi-upload and about 22.4 MiB page heap at the PDF preview are individual observations.
- Public advisory scans found zero listed vulnerabilities across the frontend production dependency set, 73 pinned API packages and the worker inventory. PyTorch's direct lock URL required a separate lookup of installed base version 2.13.0. Both OCI application layers were built locally from cached locked runtime dependencies. `pip check` and public advisory databases do not cover every native or supply-chain vulnerability. Review the image OS and any future dependency delta before promotion.
- The role audit confirmed the API can update job status and cannot write embedding chunks directly. The worker cannot directly update jobs or read user rows. A corpus and credential marker scan of the local API and production frontend artifacts passed. The cleanup audit found zero active guests, pending erasures, documents, versions, chunks, embeddings, jobs, private history rows, upload reservations, and stored fixture files.
- PyMuPDF in the worker publishes AGPL and commercial licensing options. Confirm that the intended distribution satisfies the chosen license before hosted promotion. Local checking included the package license metadata, model cache and OCR. [PyMuPDF license](https://pymupdf.readthedocs.io/en/latest/about.html)
- New operational records report durations, counts and finite outcomes. Provider error bodies and failed generations are excluded from the affected diagnostics. Hosted worker stdout is still suppressed by the existing workflow. For rollout, use restricted operational logs and sanitized aggregates with the provider retention settings. This work does not certify all third-party logger paths.

| Gate | Phase 10 status |
|---|---|
| Gold label source integrity, held-out stable Recall@3, no scope leakage | Passed on fixtures |
| Expected mock abstention, false abstentions no worse than two, exact citation and deterministic research outcomes | Passed on fixtures |
| Corpus-free build, authorization, retry and physical cleanup | Passed locally. Hosted gates await approval |
| API/worker resource bounds and responsive Chrome behavior | Passed in the local test envelope |
| Live semantic correctness, completeness, citation entailment and unsupported factual claims | Pending authorized evaluation and independent review |
| Spoken accessibility, hosted Linux dependencies, cloud identity, quota and policy compliance | Unverified for this candidate |
| Durable named sessions, DOCX, formal bibliographies and accepted-server-work cancellation | Deferred with existing local alternatives |

Local candidate architecture and behavior can be reviewed before authorizing a production rollout. The code introduces no migration. A rollback uses separate Phase 9 API and frontend builds. The worker already accepts the existing retry counter schema. Use the established queue and recovery schedule. When authorized, qualify the actual runner with the locked dependencies, the `--check-work` path, Tesseract English data and one isolated ingestion/cleanup smoke before enabling the structured lane. [Capacity, provider authorization, accessibility checklist and Phase 11 handoff](phase10-operations.md)

Phase 10 used zero provider requests and tokens, zero production modifications and no paid resources. The worksheet covers 63 questions and leaves all independent reviewer fields blank. [Worksheet](../evaluation/data/phase10_source_review.csv)

## Reproduction

1. Run `python evaluation/phase10.py --output <fresh-directory>` for the local release checks that need no database. Add `--mock-answer-review` for the pinned answer replay. `evaluation/phase6_benchmark.py --variant <lane> --output <fresh-json>` reproduces the historical retrieval curves against pinned snapshots and can run dense BGE with the existing offline model cache.
2. Run `evaluation/phase7_documents.py` on a native Linux temporary filesystem and copy its result after extraction. Use the pinned worker runtime with Tesseract English data and the structured parser isolation intact. Pass the result to `evaluation/phase10.py --extraction`.
3. For constrained API tests, run a disposable PostgreSQL 17 with the existing migrations and role grants through `0014_consumer_status`, the mock API on port 8195, and the worker with local storage and offline embeddings. Set `CITENZA_BENCHMARK_PROFILE=phase10` and alternate `CITENZA_BENCHMARK_IMAGE=phase9` and `phase10` with `node evaluation/phase9_resource.cjs <private-local-test-directory>`. The default contention run uses 32 requests. Set `CITENZA_CONTENTION_SAMPLES=12` to reproduce the smaller run. The harness uses the named disposable database container and passes guest credentials through standard input. `evaluation/phase6_postgres.sql` reproduces the rolled-back PostgreSQL ranking probe.
4. Set `CITENZA_BROWSER_PROFILE=phase10` and use Chrome with the rebuilt baseline on port 5177 and the candidate on 5179. Run `evaluation/phase9_browser.cjs`, `evaluation/phase7_browser.cjs` and `evaluation/phase10_retry.cjs` against the loopback API. Use the latter only with the named disposable Phase 10 worker and database. It creates a test-only exhausted job state before the real worker processes the retry. `evaluation/phase8_browser.cjs --member` covers registered source revocation using `CITENZA_WEB` and `CITENZA_API` pointed at the same local services.
5. Feed the resulting receipts to `evaluation/phase10.py` with `--api-resources`, `--browser` and `--retry`. Run `evaluation/phase10_cache.py` for the emulated object-store comparison and `evaluation/phase10_upload_boundary.py` for the local boundary transfer. Cleanup uses the existing sweeper and worker before the disposable database is stopped.
