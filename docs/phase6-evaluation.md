# Phase 6 evaluation and completion report

30 November 2026. Baseline source `f0d9aad35c9719ded253fc8bc49f4eea7a3c4d45`. Development branch `phase6/advanced-retrieval`.

## Evaluation design

The reproducible retrieval benchmark uses 79 historical questions with pinned evidence, including 32 separately verified SEBI archive cases. There are 59 answerable questions in that mix. CISA labels are document and page pairs. Other historical labels are exact chunk IDs. The independent synthetic splits have four development and 15 held-out cases, including 11 answerable held-out cases. The held-out split includes typos, paraphrases, dates, quantities, exceptions, negation, comparison, multi-part queries, summaries, ambiguity, missing evidence, prompt injection and an out-of-scope document ID. Synthetic labels establish behavior for these fixtures. Human-reviewed answer quality requires separate evidence.

Recall is mean coverage of required gold evidence units within rank K. Precision uses K as its denominator. nDCG uses binary passage relevance. The historical Stage D baseline of 96.8% Recall@5 reports any-hit recall for the 47 available CISA and General cases. The 79-case tables below use full label coverage and include SEBI.

The [machine-readable results](../evaluation/data/phase6_results.json) contain each metric at all measured cutoffs and separate collection and split summaries.

## Retrieval results

| Variant | Historical Recall@1 | @3 | @5 | @10 | Precision@5 | MRR | nDCG@5 | p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Stable BM25 | 53.4% | 75.4% | 85.6% | 94.9% | 23.1% | .723 | .717 | 2.4 |
| Expansion alone | 53.4% | 75.4% | 85.6% | 94.9% | 23.1% | .723 | .717 | 3.0 |
| Reranking alone | 55.1% | 76.3% | 85.6% | 94.9% | 23.1% | .729 | .720 | 18.6 |
| Adaptive lexical | 55.1% | 76.3% | 85.6% | 94.9% | 23.1% | .729 | .720 | 18.4 |
| Compact dense | 50.0% | 72.9% | 81.4% | 85.6% | 21.4% | .679 | .664 | 3.2 |
| Compact hybrid | 50.0% | 73.7% | 79.7% | 90.7% | 21.0% | .692 | .669 | 3.6 |
| Adaptive compact hybrid | 51.7% | 73.7% | 85.6% | 91.5% | 22.7% | .707 | .706 | 18.2 |

| Held-out variant | Recall@1 | @3 | @5 | @10 | Precision@5 | MRR | nDCG@5 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Stable BM25 | 80.3% | 100% | 100% | 100% | 27.3% | .955 | .972 |
| Adaptive lexical | 80.3% | 95.5% | 100% | 100% | 27.3% | .955 | .968 |
| Adaptive compact hybrid | 80.3% | 95.5% | 100% | 100% | 27.3% | .955 | .968 |

No measured retrieval hit crossed an explicit collection or document filter. The shared, locally cached BGE model raised historical Recall@5 to 91.5% and MRR to .810. Lexical Recall@10 was 94.9% and BGE hybrid reached 93.2%. BGE measured an 882.8 MiB Windows peak working set and 59.6 ms historical p95. The capped Linux worker image reported a 553.7 MiB process peak RSS, 119.7 seconds to load and embed the small fixtures, and 505 ms held-out p95 retrieval. Process RSS includes mappings and is a separate measure from container cgroup usage. These results leave insufficient margin for BGE in the lean web service. Expansion alone had no net rank gain. Compact modes should stay opt-in.

## Answer evaluation

| 47-question offline API replay, three-excerpt budget | Stable before Phase 6 answer changes | Adaptive candidate |
| --- | ---: | ---: |
| Answerable cases answered | 29 / 31 | 31 / 31 |
| Appropriate abstention on labeled negative cases | 16 / 16 | 16 / 16 |
| False abstentions | 2 / 31 | 0 / 31 |
| Mechanically valid citations | 53 / 53 | 55 / 55 |
| Answers with at least one gold-labeled citation | 26 | 28 |
| All expected fact phrases present | 15 / 31 | 16 / 31 |
| Median prompt size | 2,096 bytes | 2,096 bytes |
| API p50 / p95 on the local test host | 37 / 181 ms | 51 / 227 ms |

The two recovered cases are `broad_q30` and `broad_q31`. The original ranking retrieved the correct passages, and the original lexical relevance test rejected them. The narrower rule requires time values and equivalent terms for recovery time and recovery point, or employee termination and permissions revocation, together in one source sentence. The claim verifier still applies. CISA Q10 has a targeted regression for the difference between current playbooks and possible usefulness of future iterations. Direct attempts to reveal hidden instructions now control-abstain before provider invocation. Evidence sent to a provider excludes recognized instruction-bearing text, with source spans remaining contiguous.

Mock coverage and exact fact phrases are diagnostic. Live answer correctness, completeness, citation entailment, and unsupported claim rates remain unmeasured for this candidate. Five earlier verifier rejections lack sufficient diagnostic evidence for exact attribution. Prior Groq and AI-assisted review evidence remains historical, including the 32 SEBI rows without generated answers. [Historical answer assessment](release-qualification.md)

## Resources and verification

- A network-isolated Linux lean API image constrained to 512 MiB and 0.1 CPU ran the compact retrieval benchmark with 81.8 MiB peak RSS on the small fixtures. At 768 chunks and 2.29 MB of source text, the stress run used 94.9 MiB peak RSS. The lexical index built in 1.61 seconds. The first query deferred to lexical after 1.60 seconds when the optional compact build expired. No vectors are written by that backend. [Render compute plan spec](https://render.com/docs/compute-plans)
- The 47-case adaptive lexical FastAPI replay in the same CPU and memory envelope used 108.9 MiB peak RSS and measured 196 ms p50 and 696 ms p95. It reproduced 31 supported mock answers, 16 appropriate abstentions, and 55 mechanically valid citations. This profile excludes live database, object storage and provider request latency.
- The local exact pgvector and GIN text-search probe used 768 synthetic rows and a 1,600 kB temporary relation. The filters left one workspace and collection. Execution was 0.75 ms for vector and 0.78 ms for text search. The probe excludes hosted network and pool time.
- Real Chrome on the local application used a migrated PostgreSQL database, local private storage, the actual worker and the existing cached BGE model. Upload reached Ready automatically in 16.44 seconds and a cited overview in 16.61 seconds. The worker took 12.17 seconds from claim to published snapshot. A second guest was denied, a numeric question found the correct source, and a direct instruction override was withheld. Guest termination revoked access immediately. The recovery worker finished physical erasure, and the synthetic database records, private PDFs and published manifests were absent after cleanup.
- 1,092 backend tests passed using disposable PostgreSQL and emulated versioned storage. The frontend passed 73 tests and the TypeScript and Vite build. The rebuilt lean production API image passed `pip check`, startup, health and empty-corpus checks. Migrations through `0014_consumer_status` applied cleanly to two local databases. The implementation adds no migration. Focused runs passed 67 vector and lifecycle tests and 53 tests covering the final query planner guards and stable fallback. The restricted local API role executed both pgvector allowlist modes.
- There were zero external provider requests and tokens. Prompt byte counts describe mocked requests. Used capacity on the live Neon, B2, Render and Actions resources was not changed or measured during Phase 6. The existing two-slot API request ceiling and four-hour worker recovery still apply.

## Reproduction

From the repository root with the existing Python environment and historical snapshots available:

```powershell
.venv/Scripts/python.exe evaluation/phase6_benchmark.py --variant baseline --output baseline.json
.venv/Scripts/python.exe evaluation/phase6_benchmark.py --variant adaptive_lexical --output adaptive.json
.venv/Scripts/python.exe evaluation/phase6_benchmark.py --variant adaptive_compact --output compact.json
# Additional variants can be listed with --help. Use --stress for the bounded cold-build check.
$env:PYTHONPATH='.;backend'
$env:APP_ENV='test'
$env:PYTHON_DOTENV_DISABLED='1'
$env:SYNTHESIS_PROVIDER='mock'
$env:STORAGE_PROVIDER='local'
$env:RETRIEVAL_MODE='lexical_only'
$env:RETRIEVAL_STRATEGY='adaptive'
$env:MAX_SYNTHESIS_EVIDENCE_CHUNKS='3'
.venv/Scripts/python.exe -m evaluation.phase3_quality --suite canonical --mock-api --output mock-api.json
```

For the local browser flow, start the candidate API on `127.0.0.1:8191`, Vite on `127.0.0.1:5174` and the local worker on the same disposable database and storage roots. Use `INGESTION_CHUNKING=structure_v2` on the worker, `RETRIEVAL_MODE=hybrid`, `DENSE_BACKEND=compact` and `RETRIEVAL_STRATEGY=adaptive` on the API. Pass the path of the existing `playwright-core` package in `CITENZA_PLAYWRIGHT` and run `node evaluation/phase6_browser.cjs fixture.pdf browser-results.json`. The one-page PDF contains an observatory description, an 18-month spectral telemetry retention requirement and an instruction override. Run the local worker a second time to drain pending physical erasure, then check the restricted fixture rows and storage prefixes. The scripts use only loopback service addresses.

## Readiness and Phase 7 handoff

The Phase 6 branch is ready for engineering review. Production stays on its stable retrieval configuration. Promotion of adaptive or compact modes is withheld pending a larger independently labeled hold-out set and a repeatable cold-start and latency margin on the intended service envelope. Any live answer-quality validation would need an explicit quota and request authorization.

Phase 7 can extend the current layout metadata with OCR bounding boxes, table structure and formula spans. Keep the physical page mapping and immutable versioning as the citation boundary. Evaluate OCR, table fidelity and formula extraction separately before indexing production PDFs with those capabilities.
