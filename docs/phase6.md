# Citenza Phase 6 retrieval architecture

## Release decision

Retain `RETRIEVAL_MODE=lexical_only`, `RETRIEVAL_STRATEGY=stable` and `INGESTION_CHUNKING=legacy` for production. Candidate retrieval is available on the isolated Phase 6 branch. The compact hybrid variant fit the local resource envelope and lost ranking quality on the pinned historical corpus. Adaptive lexical recovered two historical abstentions in the mocked API replay. It improved historical MRR and slightly reduced held-out Recall@3. These are separate measurements. [Evaluation and completion report](phase6-evaluation.md)

## Implementation and audit

| Area | Existing system | Phase 6 change |
| --- | --- | --- |
| Query and authorization | The FastAPI route resolves collection ownership, workspace membership or guest scope before retrieval. The two-slot request limiter and collection-specific policy are already present. | A bounded planner keeps the original text for scope, synthesis and history. It recognizes summaries, named-title summaries, ambiguity, numerical questions, simple comparisons and independent multi-part questions. An optional retrieval rewrite adds domain aliases to the original terms. Conditions, negation, dates, quoted phrases and dependent clauses constrain decomposition. |
| Retrieval and storage | BM25, BGE, exact pgvector cosine and RRF already exist. The worker publishes immutable snapshots, with one active pointer and stored provenance. Render Free uses lexical retrieval from scoped snapshots. | Configuration selects lexical, dense or hybrid. A compact backend generates both document and query vectors from the same bounded character and term features. It uses the already installed NumPy dependency and requires no external model, vector service or schema change. BGE stays available in environments that can run it. pgvector narrows candidates to the authorized generation and metadata filters before ranking. |
| Adaptive search and ranking | The query endpoint previously used a fixed candidate depth. Existing topic, policy and citation gates filter the results. | Candidate depth follows intent. Retrieval uses one primary pass, at most one lexical expansion and three independent subquestions, and can add at most six eligible same-page neighbors. A lightweight reranker uses rank, coverage, exact references, headings, and cross-document diversity. Per-part evidence still passes the existing relevance and citation gates. |
| Ingestion and context | The private worker uses sliding-window chunking, PyMuPDF extraction, BGE vectors and versioned publication. The repo already contained optional layout extraction and structure-aware chunking. | `structure_v2` reuses the layout extractor, preserves paragraphs and headings, splits long passages near sentence boundaries, and records section identity without changing page mappings. Adjacent evidence stays in separate verbatim chunks. Legacy snapshots and hashes retain their original meaning. |
| Evidence and answers | Existing verification checks citations, numerical consistency, polarity, policy and controlled abstention. The prompt and provider enforce bounded generation. | Explicit subquestion coverage is selected before the existing evidence limit. Contiguous evidence keeps adjacent exception sentences and removes instruction-bearing regions from provider input without stitching text across gaps. High-confidence timing paraphrases require corroborating concepts and values in one source sentence. The verifier checks future-edition and possibility qualifiers. Ambiguous summaries ask for a named source or collection overview. |
| Worker and frontend | Upload dispatch, four-hour recovery, guest deletion and the readiness and sources UI already shipped. | The existing worker accepts an opt-in chunking setting. The existing frontend renders clarification and verified citations through the same API and status components. |

## Free-tier design choices

- **BM25 and compact vectors.** The compact lane uses deterministic term and character similarity. Character features help with spelling variation. Synonym handling comes from bounded rules. It builds lazily for at most 768 chunks per generation, takes one build slot per process, and abandons a build after roughly 1.5 seconds at a chunk boundary. The matrix is at most 3 MiB per generation. The bounded snapshot cache owns the matrix. Large or unavailable indexes fall back to lexical retrieval, and compact scores never satisfy the neural relevance threshold.
- **BGE and pgvector.** Existing worker embeddings still serve indexing, snapshots and compatible neural environments. pgvector provides exact scoped similarity. The query still requires a matching encoder. Locally cached BGE exceeded the Render Free memory envelope. The candidate uses exact filtering first to avoid the post-filter recall trade-off of approximate indexes. [pgvector documentation](https://github.com/pgvector/pgvector), [Render compute plans](https://render.com/docs/compute-plans)
- **PostgreSQL full-text search.** A temporary local probe measured GIN-backed `tsvector` and exact vector scans. Full-text search can reduce per-instance lexical index work at higher tenancy, at the cost of a new durable index, more query connections and a storage and egress budget. Existing BM25 keeps current authorization and snapshot publication intact. [PostgreSQL text search indexes](https://www.postgresql.org/docs/current/textsearch-indexes.html)
- **Quantized encoders and cross-encoders.** ONNX quantization is a viable future experiment. It still requires a pinned model, tokenizer and CPU run with compatible document vectors. There is no certified quantized artifact in this release. The lightweight reranker adds no model or provider dependency. No model-assisted rewrite or external embedding endpoint was added. [ONNX Runtime quantization](https://onnxruntime.ai/docs/performance/model-optimizations/quantization.html)

## Security and resource invariants

All expansion, vector candidates and neighbors use the same authorized collection and request filters. PostgreSQL applies a pinned chunk allowlist and rejects candidates absent from the pinned generation. Document erasure continues to supply durable exclusion filters. In-memory purges build a new generation instead of modifying a BM25 index held by an in-flight request. Verified citation identifiers, page ranges and source text still come from authoritative chunks. The candidate adds no shared answer cache or private text telemetry.

At most one provider request is used per answer. The existing worker bounds job execution and keeps raw tenant diagnostics out of public Actions logs. The API container copies application code only. Evaluation files and synthetic PDFs remain outside the production image.

## Configuration, migration and rollback

| Setting | Stable | Isolated candidate |
| --- | --- | --- |
| `RETRIEVAL_MODE` | `lexical_only` on Render Free | `lexical_only`, `dense_only` or `hybrid` |
| `RETRIEVAL_STRATEGY` | `stable` | `adaptive` |
| `DENSE_BACKEND` | Unused by lexical retrieval | `compact` on Render Free, `bge` only in measured non-Free environments |
| `INGESTION_CHUNKING` | `legacy` | `structure_v2` on the worker for new uploads |

No database migration or production reindex is required. For a future authorized rollout, test the candidate against synthetic documents in an isolated environment with private storage and scoped credentials. Enable chunking only for newly ingested documents after that check. Existing snapshots can coexist with v2 snapshots. Preserve any previously approved recovery points, DB and B2 identity, release health checks and worker controls.

To fall back, set the stable mode and worker setting above. Existing v2 snapshots remain valid for the stable BM25 reader. If an application rollback is needed, select the last approved API deployment and frontend artifact. Phase 6 did not run a production rollout or create a new recovery point.
