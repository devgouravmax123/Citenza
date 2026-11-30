# Citenza

Citenza is a private document research workspace. Create a collection, upload documents and follow citations back to the indexed source. Registered and temporary guest workspaces start empty. The [current website](https://sebi-circular-rag-assistant.vercel.app) accepts PDFs. Production and candidate status are recorded in the [release checkpoint](docs/final-release.md).

## Research workflow

1. Sign in through Firebase Authentication or start an isolated guest session.
2. Create a collection, upload a document and wait for it to reach Ready.
3. Ask a question in Quick Ask and open the cited passage or original PDF page. If the available documents have insufficient support, Citenza can abstain or return the supported part.
4. Delete a document or terminate a guest session to revoke access. The durable cleanup queue tracks erasure of the corresponding storage and index artifacts.

The citation checks validate source scope, versions and excerpt text. Material statements and qualifications still warrant source review. The history view can reopen or replay earlier research. Durable named conversations, DOCX output and formal bibliography exports are outside the current feature set.

### Candidate modes

| Capability | Availability |
| --- | --- |
| Stable lexical Quick Ask, PDF upload and guest workspaces | Current hosted profile and candidate default. |
| Multi-file upload, per-file progress, authorized PDF highlighting and Markdown, text, CSV or browser-generated PDF exports | Included in the Citenza 2.0 candidate. Qualified locally. |
| Selected-document summaries, comparisons, claim checks, extraction and cited research reports | Deterministic Advanced Research, controlled by `RESEARCH_ENABLED`. |
| PDF, TXT, Markdown, CSV, DOCX, PPTX and XLSX ingestion | Structured worker lane controlled by `DOCUMENT_PROCESSING=structured_v1`. Requires coordinated hosted API and worker qualification. English OCR is selective. Complex table structure can be incomplete. |
| Graph discovery, figure-caption and OCR lookup, hierarchical retrieval and bounded calculations | Experimental modes controlled by `EXPERIMENTAL_RESEARCH_ENABLED`, disabled by default. Figure evidence uses indexed captions and OCR. General pixel interpretation and symbolic mathematics are unsupported. |

## Architecture

The React and TypeScript frontend runs on Vercel. FastAPI runs as a single lean service on Render and uses BM25 lexical retrieval with bounded evidence selection. Quick Ask can use Groq for synthesis, followed by the server's citation and grounding checks. Advanced Research returns deterministic source findings. The API scopes requests to authorized workspaces and source versions.

Neon PostgreSQL stores metadata, access controls, queue state and cleanup receipts. Private Backblaze B2 stores original files and immutable index snapshots. GitHub Actions claims durable ingestion jobs with a restricted database role. Uploads request immediate dispatch and the four-hour schedule recovers missed work. PDF parsing, OCR and pinned CPU embeddings stay on the worker. The Vercel build and Render image exclude development corpora and local uploads.

## Local setup

Use Python 3.12 and Node 24. Keep real credentials in local ignored files or provider secret stores. The following lean setup uses mock synthesis. It is suitable for inspecting the UI and API. For database-backed upload and worker tests, use the separate disposable database setup in the [regression guide](docs/backend-regression-closure.md).

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install --require-hashes -r backend/requirements-api.lock
$env:PYTHONPATH = 'backend'
$env:APP_ENV = 'test'
$env:PYTHON_DOTENV_DISABLED = '1'
$env:STORAGE_PROVIDER = 'local'
$env:SYNTHESIS_PROVIDER = 'mock'
$env:RETRIEVAL_MODE = 'lexical_only'
.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In a separate terminal:

```powershell
cd frontend
npm ci
$env:VITE_API_BASE_URL = 'http://127.0.0.1:8000'
npm run dev -- --host 127.0.0.1
```

## Verification and operations

- The [deployment runbook](docs/deployment-runbook.md) covers environment variables, service health, worker configuration, recovery, rollback and troubleshooting. Keep owner, API, worker and sweeper database identities separate.
- The [evaluation guide](docs/evaluation.md) explains fixtures, citation measurement and the difference between mechanical and semantic review. See the [final release checkpoint](docs/final-release.md) for candidate measurements and unresolved qualification.
- The [free-tier operating envelope](docs/phase10-operations.md) describes cold starts, provider quotas, queue delays and usage assumptions. Check actual plan headroom before external qualification or promotion.
- Report security issues privately to the repository maintainer or through GitHub private vulnerability reporting if enabled. Omit credentials, private documents, user identifiers and storage URLs from reports.

## License and source

Citenza’s original source is licensed under [AGPL-3.0-only](LICENSE). The hosted **Source code** link offers the matching release source, build instructions and bundled dependency licenses. See the [third-party notices](NOTICE.md) and [corresponding source guide](docs/source-code.md) for PyMuPDF, model and dependency sources.
