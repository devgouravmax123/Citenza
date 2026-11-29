# Citenza — System Architecture

> **Your documents. Verified answers.**

## 1. Architectural Overview

Citenza is a production-grade, multi-user, self-service AI document intelligence platform designed to operate on a strict **$0/month hosting budget**.

```mermaid
flowchart TD
    subgraph "Client Layer"
        VercelSPA["Vercel Frontend SPA (React + TypeScript + Vite)"]
    end

    subgraph "Application Gateway (Render Free Tier)"
        RenderAPI["FastAPI Web Service (512 MB RAM / Uvicorn)"]
        AuthModule["Firebase Auth & Guest Sessions"]
        QueryOrch["Query Orchestrator & Safety Gate"]
        IngestRouter["Ingestion Router & Streamer"]
    end

    subgraph "Persistence & Cloud Services ($0/Month)"
        NeonDB["Neon Serverless PostgreSQL (Workspaces, Docs, History)"]
        B2Storage["Backblaze B2 (Raw PDFs & Search Snapshots)"]
        GroqLLM["Groq Llama 3.3 70B (Evidence-Grounded Synthesis)"]
        GAWorker["GitHub Actions / Scheduled Worker (Ingestion Runner)"]
    end

    VercelSPA -->|"HTTPS / Bearer JWT"| RenderAPI
    RenderAPI --> AuthModule
    RenderAPI --> QueryOrch
    RenderAPI --> IngestRouter
    RenderAPI -->|"CRUD / Pooled SQL"| NeonDB
    RenderAPI -->|"Stream Uploads / Read Snapshots"| B2Storage
    QueryOrch -->|"Context-Bounded Synthesis"| GroqLLM
    GAWorker -->|"Atomic Procedures"| NeonDB
    GAWorker -->|"Read Raw / Write Index Bundles"| B2Storage
```

---

## 2. Component Layers & Responsibilities

### 2.1. Client Layer (Vercel)
- **Framework:** React 18, TypeScript, Tailwind CSS, Vite.
- **Authentication:** Firebase Authentication Client SDK with verification links, plus instant Guest Mode session initiation.
- **Workspace Navigation:** Dynamic workspace selector, collection switcher, and persistent research history drawer.
- **Q&A Interface:** Natural-language query submission, answer card display, verified evidence drawer, and 1-indexed PDF page citation inspector.

### 2.2. Application Gateway (Render)
- **Framework:** FastAPI running on Python 3.12 with Uvicorn.
- **Authentication & Authorization:**
  - Firebase token validation via Firebase Admin SDK / JWKS.
  - Automatic workspace provisioning on first authenticated request.
  - Fail-closed workspace authorization: unauthorized access returns HTTP 404 to prevent enumeration.
- **Ingestion Streaming:** Receives multipart PDF streams, validates `%PDF-` magic bytes, computes SHA-256 digests, and streams to Backblaze B2.
- **Query Pipeline:**
  - Collection-scoped BM25 on Render Free. Optional hybrid profiles combine BM25 and BGE-small-en-v1.5 cosine search with reciprocal rank fusion.
  - Substantive relevance filtering ensuring candidate passages directly address query terms.
  - Mechanical `AnswerSafetyGate` validating claim citations against retrieved candidate chunks verbatim.
  - Grounded synthesis dispatch to Groq (`openai/gpt-oss-120b` by default). Offline testing uses `MockSynthesisProvider`.

### 2.3. Data & Storage Tier
- **Database (Neon PostgreSQL):**
  - Multi-tenant relational schema: `users`, `workspaces`, `workspace_memberships`, `collections`, `documents`, `chunks`, `ingestion_jobs`, `query_history`, `guest_sessions`.
  - Stored procedures: atomic job claiming (`app.claim_ingestion_job`) and guest expiration cleanup.
  - Direct connection (Port 5432) for schema migrations and pooled connection (Port 6543) for runtime API traffic.
- **Object Storage (Backblaze B2):**
  - S3-compatible object storage for immutable raw PDF binaries and published index snapshot bundles (`chunks.json`, `documents.json`, `dense_index.npy`, `manifest.json`).
- **Synthesis Provider (Groq):**
  - Hosted inference with structured JSON and bounded evidence context.

---

## 3. End-to-End Query & Grounding Flow

```mermaid
sequenceDiagram
    autonumber
    actor User as User / Client
    participant API as FastAPI Router
    participant Auth as Workspace Auth
    participant Ret as Retrieval Service
    participant Gate as Answer Safety Gate
    participant Groq as Groq LLM Provider

    User->>API: POST /api/v1/query {query, collection_id}
    API->>Auth: Validate Token & Workspace Membership
    Auth-->>API: Authorized
    API->>Ret: Search the authorized collection
    Ret-->>API: Top Candidates
    API->>Ret: Filter Relevant Candidates (Substantive Match)
    alt No Relevant Candidates
        API-->>User: Controlled Abstention (Insufficient Evidence)
    else Relevant Candidates Exist
        API->>Gate: Evaluate Draft (Verbatim Verification & Binding)
        alt Citations Valid
            Gate-->>API: Verified Excerpts
            API->>Groq: Synthesize claims from bounded verified excerpts
            Groq-->>API: Candidate claims and chunk identifiers
            API->>API: Resolve citations and check claim support
            API-->>User: Grounded Answer + Citations
        else Citation Verification Failed
            Gate-->>API: CONTROLLED_ABSTENTION / Fallback Excerpts
            API-->>User: Extractive Evidence Only / Abstention
        end
    end
```

---

## 4. Multi-Tenant Isolation Model

1. **Workspace Boundary:** Every collection, document, chunk, and query history record is strictly associated with a `workspace_id` UUID.
2. **Collection Isolation:** Ingestion indices and search queries operate strictly within a single `collection_id`. Cross-collection fusion is prohibited.
3. **Guest Session Isolation:** Guest users receive a dedicated temporary workspace with strict TTL expiration and automatic resource cleanup.
4. **Zero-Leakage Enforcement:** All queries and lookups require workspace authorization checks; unauthorized requests return HTTP 404.

## Private document retention and cleanup

Migration 0013 makes removing a database document or collection and recording its cleanup request one transaction. Archived collection IDs and deleted document IDs remain reserved. Workspace members can inspect a deletion at the workspace collection cleanup endpoint, including after the collection disappears from the catalog. The existing ingestion consumer retries physical cleanup. A running cleanup that loses its process becomes eligible for recovery after ten minutes.

Deleting a private document discards the entire scoped history row when any claim cites the source, or the row lacks enough provenance to exclude a dependency. This removes the stored question, replay details, answer, and nested evidence together. Collection deletion clears that workspace collection's history. Guest termination revokes the token before cleanup. The protected PostgreSQL guest workspace shell and minimal lifecycle receipts remain for identity and recovery.

Completion covers the managed source namespace and the indexed artifacts processed by the cleanup consumer. B2 credentials need version listing, object listing and version-specific deletion on those prefixes. Retained versions or unavailable permissions leave the operation retryable. Local filesystem mode requires a shared filesystem between the consumer and API for physical cleanup. Exported copies, external inference-provider records, backups and independent cache volumes have separate retention policies.

## Retrieval and quality verification

Use lexical retrieval on Render Free. Query tokenization preserves compound identifiers and normalizes Unicode. BM25 promotes exact document references, uses bounded title and heading weights, and considers quoted phrases. Collection, document and deletion filters apply before ranking. Optional hybrid uses the same lexical path and the existing BGE and RRF settings.

Fixed-window chunks remain the default for scheduled uploads and existing collections. `ingest-manifest --structured-text` opts new manifest ingestion into layout-aware PDF extraction and page-local chunks with versioned identifiers. It can preserve visible table rows and clear two-column layouts. Compare isolated processed and index directories before promoting a rebuilt collection. This keeps published citations available during verification and permits recovery with the previous snapshot. Image-only pages carry a scan flag in layout-aware extraction and contribute no invented text. Tesseract language data and an independently measured per-page budget are prerequisites for a future worker-only OCR pilot. [PyMuPDF OCR](https://pymupdf.readthedocs.io/en/latest/ocr/index.html)

Synthesis prefers distinct authorized sources for explicit comparisons, within the configured chunk cap and `MAX_SYNTHESIS_EVIDENCE_BYTES`. The byte budget bounds serialized evidence without loading a model tokenizer. Returned answers use the validated claim ledger. Deterministic checks cover citation identity, scope, page ordering, numeric units, concrete dates and identifiers. These checks provide mechanical validation and can reject demonstrated inconsistencies. Semantic support still requires a reviewed evaluation of the actual answer and its evidence.

Run `python -m evaluation.phase3_quality` from the repository root with `PYTHONPATH=backend`, `APP_ENV=test`, `STORAGE_PROVIDER=local`, `SYNTHESIS_PROVIDER=mock`, `HF_HUB_OFFLINE=1` and the pinned BGE model in the local Hugging Face cache. Clear all database URLs. Use a fresh output path on each run. Add `RETRIEVAL_MODE=lexical_only` for the mock API run.

```sh
python -m evaluation.phase3_quality --mock-api --output /tmp/canonical.json
python -m evaluation.phase3_quality --suite generalization --split development --output /tmp/development.json
python -m evaluation.phase3_quality --suite generalization --split heldout --output /tmp/held-out.json
python -m evaluation.phase3_quality --suite generalization --split heldout --structured --output /tmp/held-out-layout.json
```

Use `--no-metadata-ranking` to compare normalized lexical matching with exact-reference, title, heading and fallback-inflection scoring disabled. The pinned CISA and general collections use repository evidence labels. The development and held-out generalization cases use synthetic document labels. Recall counts covered labeled evidence units, precision uses the full requested result budget, and repeated evidence earns credit only once. Mock API results cover abstention behavior, citation metadata and overlap with evidence labels. Live Groq accuracy and semantic citation evaluation require a separately authorized account, an approved fixture corpus and reviewed expected answers.
