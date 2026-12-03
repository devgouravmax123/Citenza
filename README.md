# Citenza

**A full-stack, multi-tenant Retrieval-Augmented Generation (RAG) platform for private document research with source-verified citations.**

Upload documents into a collection, ask questions in plain language, and open the passages that support the answer. Citenza brings document indexing, research history, and team access into one workspace.

[Live demo](https://citenza-doc.vercel.app/) · [Run locally](#run-locally-with-docker) · [Architecture](#architecture) · [Evaluation](#evaluation-and-tests)

![Citenza’s PDF reader highlights a cited equation on its original page in a synthetic research document](docs/phase9-screenshots/candidate-pdf-highlight.png)

## What you can do

| Feature | Workflow |
| --- | --- |
| **Quick Ask** | Question a collection or summarize a single document. If a question could refer to several documents, pick the source and rerun the same question. |
| **Source review** | Inspect cited excerpts, open the original PDF, and highlight the passage when page coordinates are available. Reopen or replay past questions from Research History. |
| **Collections and documents** | Keep related sources together, upload files in batches, and track each upload from the queue to a searchable index. |
| **Advanced Research** | Summarize or compare selected document versions, check claims, extract fields, and export cited findings. Available when `RESEARCH_ENABLED` is set. |
| **Team and guest access** | Share a workspace with owner, admin, member, and viewer roles, or start an isolated guest session that expires automatically. |

Start a guest session in the demo, create a collection, and upload a sample PDF you can share. When it reaches **Ready**, ask “What is this document about?” and open a citation. Guest and registered workspaces start empty.

## Engineering highlights

- **RAG pipeline.** Quick Ask uses BM25 to retrieve relevant passages from the selected collection. With Groq enabled, it generates an answer using those passages as context. The server checks citations against the retrieved source text and can return a partial answer or abstain when evidence is insufficient.
- **Asynchronous indexing.** Built a PostgreSQL-backed ingestion queue with atomic job claims, worker leases, and retries. The worker extracts text, generates CPU embeddings, and publishes a versioned search index. Upload and query requests run independently of indexing.
- **Tenant isolation and data lifecycle.** Enforced workspace roles across collection, document, and research endpoints. Document, guest session, and account deletion revoke access and use a durable cleanup queue to remove stored artifacts.
- **Reproducible runtime.** Packaged the web app, API, database migrations, worker, and guest cleanup in Docker Compose. The API and worker use separate database roles and share persistent storage for uploads and indexes.

## Architecture

```mermaid
flowchart LR
    Browser["React workspace"] --> API["FastAPI"]
    API --> DB["PostgreSQL · access, history, job queue"]
    API -->|Writes uploads and reads snapshots| Storage["Original documents and index snapshots"]
    DB -->|Job claims| Worker["CPU ingestion worker"]
    Worker -->|Reads uploads and publishes indexes| Storage
    API -->|Bounded retrieved evidence| Synthesis["Optional Groq synthesis"]
```

| Layer | Stack |
| --- | --- |
| Web app | React, TypeScript, Vite, Tailwind CSS, PDF.js |
| API and persistence | Python, FastAPI, SQLAlchemy, PostgreSQL, pgvector, Alembic |
| Ingestion and retrieval | PyMuPDF, Tesseract OCR, CPU sentence embeddings, BM25 |
| Hosted deployment | Vercel, Render, Neon PostgreSQL, Backblaze B2, GitHub Actions, Firebase Authentication |
| Local deployment | Docker Compose, Caddy, Nginx, PostgreSQL, and persistent volumes |

The hosted profile uses a lean lexical API, private object storage, and a worker triggered by uploads with scheduled recovery. Docker runs the worker continuously and stores files locally. [Architecture notes](docs/architecture.md) · [Hosted deployment runbook](docs/deployment-runbook.md)

## Run locally with Docker

Install Docker Desktop or Docker Engine with a current Compose v2 release. From the repository root, copy `.env.docker.example` to `.env.docker`. Fill in the four required values with distinct random hexadecimal strings and keep that file private. PostgreSQL initializes its role passwords on the first start of a database volume. [Environment template](.env.docker.example)

Use Python’s `secrets` module to generate each value.

```sh
docker run --rm python:3.12.14-slim python -c "import secrets; print(secrets.token_hex(32))"
```

```sh
docker compose --env-file .env.docker up --build -d --wait
docker compose --env-file .env.docker ps
```

Open [Citenza on localhost:8088](http://localhost:8088). Compose applies migrations before starting the API and ingestion worker. The first build downloads CPU-only PyTorch and the pinned embedding model for the Linux amd64 worker. The bundled model can generate embeddings offline afterward.

| Setting | Local default |
| --- | --- |
| Document formats | `DOCUMENT_PROCESSING=structured_v1` accepts PDF, TXT, Markdown, CSV, DOCX, PPTX, and XLSX. The hosted profile may advertise fewer formats. |
| Research | `RESEARCH_ENABLED=true` enables Advanced Research. |
| Synthesis | `SYNTHESIS_PROVIDER=mock` supports offline testing. Set `SYNTHESIS_PROVIDER=groq` and `GROQ_API_KEY` to use Groq. |
| Authentication | Guest sessions and local email/password sign-in work out of the box. Firebase is optional for email verification and password resets. Set the Firebase values in `.env.docker` and rebuild the frontend to enable it. |

```sh
docker compose --env-file .env.docker logs -f api worker
docker compose --env-file .env.docker down
```

`down` preserves the database, uploads, and indexes. Adding `--volumes` deletes the local stack’s data.

### Run without Docker

For a lean API and frontend setup, use Python 3.12 and Node.js 24. The example uses PowerShell and mock synthesis. Use Docker for database-backed uploads and worker development. [Database regression setup](docs/backend-regression-closure.md)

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

Start the frontend in a second terminal.

```powershell
cd frontend
npm ci
$env:VITE_API_BASE_URL = 'http://127.0.0.1:8000'
npm run dev -- --host 127.0.0.1
```

## Evaluation and tests

| Measure | Stable BM25 release baseline |
| --- | --- |
| Retrieval Recall@5 | 96.8% |
| Citations passing mechanical verification | 53 of 53 |
| Correct abstentions on negative controls | 16 of 16 |

These results come from a 47-question offline fixture replay with mock synthesis. Mechanical checks verify source binding and quotation accuracy. Semantic answer quality requires separate review against the source. [Release benchmark](docs/final-release.md#qualification-gates) · [Evaluation methodology](docs/evaluation.md)

From `frontend/`, run `npm test` and `npm run build`. With the Python environment installed, open the repository root to run the configuration and migration checks.

```powershell
.venv/Scripts/python.exe -m pytest -q backend/tests/test_deployment_hardening.py backend/tests/test_migration_identity_guard.py
```

## Repository map

| Path | Contents |
| --- | --- |
| [`frontend/`](frontend/) | Workspace UI, browser API client, citation reader, and frontend tests |
| [`backend/app/`](backend/app/) | API, authentication, ingestion, retrieval, grounding, and storage |
| [`backend/alembic/`](backend/alembic/) | Database schema and migrations |
| [`backend/tests/`](backend/tests/) and [`evaluation/`](evaluation/) | Backend regressions, evaluation fixtures, and benchmark runners |
| [`compose.yaml`](compose.yaml) and [`.github/workflows/`](.github/workflows/) | Local Compose stack and hosted ingestion workflow |

More detail is available in the [API specification](docs/api-spec.md), [data pipeline notes](docs/data-pipeline.md), and [operations guide](docs/phase10-operations.md). Report security issues privately to the repository maintainer.

## License

Citenza’s original source is licensed under [AGPL-3.0-only](LICENSE). See the [third-party notices](NOTICE.md) and [corresponding source guide](docs/source-code.md) for dependency licenses and build sources.
