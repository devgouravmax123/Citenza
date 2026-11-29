# Phase 8 local evaluation and handoff

## Research benchmark

The development and held-out suites have 24 synthetic cases each. Both use fixed pipelines and ground truth. The held-out source text, values, scope and notation differ from development. The suites measure bounded deterministic behavior on these fixtures. They include qualified numbers and dates, incomplete compound claims, unrelated units and conditions, a valid source that gives no answer to a claim, historical versions, a missing extraction field, instruction-bearing text and mathematical context.

| Metric | Development | Held-out |
|---|---:|---:|
| Complete fixture assertions | 24/24 | 24/24 |
| Expected source phrases present | 37/37 | 37/37 |
| Exact spans and source locators verified | 40/40 | 40/40 |
| Claim outcome assertions | 8/8 | 8/8 |
| Expected direct conflicts detected in the conflict workflow | 1/1 | 1/1 |
| False direct conflicts in labeled negative contrast cases | 0/6 | 0/6 |
| Comparison cells with expected status | 8/8 | 8/8 |
| Version change records with expected status tally | 6/6 | 6/6 |
| Structured extraction rows with expected value or absence | 3/3 | 3/3 |
| Provider requests and tokens | 0 | 0 |

The 37 expected phrase matches include evidence from all tested workflows. They measure source coverage in these fixtures, with lexical retrieval evaluated alongside direct typed source reads. They do not establish retrieval recall on an external corpus. Exact citation checks establish location and text fidelity. Expected claim and conflict classes establish behavior on the labeled rules. Live semantic entailment, unsupported claim rates on open-ended questions and independent human judgments remain unmeasured. [Raw labeled results](../evaluation/data/phase8_research.json)

## Resource comparison

The Phase 7 and final Phase 8 lean API images used identical local Docker limits of 512 MiB and 0.1 CPU. Both accessed the same disposable PostgreSQL and private local snapshots of equivalent synthetic uploads. Ordinary requests used mock synthesis. The research modes used zero provider requests or tokens. There were 20 measured warm ordinary calls per image and 12 calls per measured advanced mode after an ordinary warm-up. The round does not represent hosted cold starts, network egress, cloud quotas or live answer latency. [Render compute plans](https://render.com/docs/compute-plans)

| Local measurement | Phase 7 | Phase 8 |
|---|---:|---:|
| Application startup and test client initialization | 19.0 s | 17.9 s |
| Ordinary question p50 / p95 | 226 / 367 ms | 222 / 288 ms |
| Deep research p50 / p95 | — | 205 / 502 ms |
| Comparison p50 / p95 | — | 204 / 300 ms |
| Extraction p50 / p95 | — | 201 / 290 ms |
| Peak API RSS | 123.4 MiB | 129.0 MiB |
| Peak checked-out PostgreSQL connections | 2 | 2 |

The occupied research-slot probe returned HTTP 503 for advanced work and HTTP 200 for a simultaneous ordinary question. A representative deep research response was under 5 KiB in that run. Advanced requests wrote zero durable evidence or report artifacts. The API lock and worker implementation are unchanged. The baseline is a small paired sample with run-to-run variation. It does not establish a latency improvement. [Raw resource measurements](../evaluation/data/phase8_resources.json)

## Reproduction

1. Start a disposable PostgreSQL 17 and apply the existing migrations through `0014_consumer_status`. Use the existing restricted API and worker logins. Start the candidate API at `127.0.0.1:8193` and the frontend at `127.0.0.1:5176`, with `RESEARCH_ENABLED=true`, structured document processing, local storage, stable lexical retrieval, mock synthesis and the existing offline embedding cache on the worker.
2. Run `python evaluation/phase8_research.py --output phase8-metrics.json` against a fresh output path. Use the Phase 7 extraction harness to generate the held-out synthetic equations PDF.
3. Set `CITENZA_PLAYWRIGHT` to the installed Playwright Core directory and run `node evaluation/phase8_browser.cjs phase8-browser.json path/to/equations.pdf`. Keep the local worker running until the cleanup ledger has drained.
4. The resource harness accepts a JSON fixture on standard input with `profile` set to `phase7` or `phase8`, a disposable guest token, the collection ID and the selected document references. Run `evaluation/phase8_resource.py` in the corresponding API image with the same local database and snapshot storage. Its output contains only measurements.

## Regression and integrity verification

- The final backend suite passed **1,116 tests**. An earlier run hit a Windows file-replace error in the existing local-storage concurrency test. The complete rerun passed with the storage implementation unchanged. The frontend passed **74 tests**, TypeScript and the Vite build. The lean API image passed `pip check`.
- The real Chrome guest and member trials verified **14 checks** using the actual application, upload worker and restricted local roles. They covered ordinary Q&A, multi-document research and comparison, citation navigation, claim support and abstention, direct conflicts, explicit version selection, extraction, corpus gaps, Markdown, and exact mathematical notation with nearby explanatory text. The client recovered from a simulated HTTP 503.
- Cross-session and cross-workspace requests were denied. Ending a guest session invalidated its citations. Deleting a member document invalidated its references and removed the displayed research result when it was opened again. A separate PostgreSQL fixture verified that an indexed replacement invalidates the old current-version reference, while an explicitly selected historical comparison can cite both retained versions.
- The existing sweeper and durable worker cleanup left zero test documents, versions, chunks, embeddings, ingestion jobs, guest history records, active guest sessions, pending erasures or upload reservations. The fixture upload, index and processed folders contained zero files.
- The local worker reused the Phase 7 parsing and embedding pipeline. Its container peaked at approximately 555 MiB while processing the synthetic uploads. Advanced research executed entirely in the API. Local experiments used existing tools, zero provider requests for research and zero hosted changes. [Browser check results](../evaluation/data/phase8_browser.json)

The [architecture and rollout plan](phase8.md) records research bounds, security controls, limits and Phase 9 handoff. The candidate remains isolated from hosted services.
