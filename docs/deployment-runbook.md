# Citenza deployment runbook

Use the [Citenza 2.0 final release checkpoint](final-release.md) for the exact candidate, current rollback anchors and consolidated authorization. The ordered procedure below also covers historical releases that changed the schema. Citenza 2.0 requires no new migration or reindex.

## Supported free-tier profile

Vercel serves the SPA. One Render Free web service runs the FastAPI lexical API with one process. Neon holds tenant data, the durable ingestion queue and deletion receipts. Backblaze B2 holds PDFs, immutable snapshots and active pointers. Groq synthesizes answers from selected excerpts. A scheduled GitHub Actions job runs the existing CPU ingestion worker and guest sweeper.

The API uses lexical retrieval to stay within the web service memory budget. Workers still build dense vectors and publish tenant-scoped bundles. The existing Render Free service builds `Dockerfile.demo` from the repository root. The image excludes source corpora, snapshots and embeddings. Production discovery returns an empty public catalog and research requires a private collection and its workspace authorization. Registered users and guests start with no collections, documents or history. The separate Python Blueprint and Compose/Caddy stack describe other deployment options.

For upload-triggered ingestion, set `INGESTION_DISPATCH_REPOSITORY` to the deployment repository and store `INGESTION_DISPATCH_TOKEN` in Render. Use a fine-grained token restricted to that repository with Actions read/write and Metadata read. The API requests the serial workflow after committing an upload. Authorized progress requests wake the worker for due jobs when no run is active or waiting. A new upload or explicit retry can still queue one follow-up behind the active run. The API sends only the branch and worker input to GitHub and allows up to eight manual runs per hour and 48 per day. Upload-triggered runs restore the worker caches and process the queue before sweeping expired guests. The scheduled run uses the lean dependencies to check for due work before restoring the worker caches. GitHub runner allocation and cache misses can add latency. Keep `ENABLE_SCHEDULED_WORKER=true` so the four-hour schedule recovers missed wake-ups, retries and pending deletions.

Public Actions logs show step outcomes and exit codes. Use the restricted queue and erasure records for tenant-specific diagnostics.

Phase 6 candidate modes, the evidence gates and rollback controls are documented in [the retrieval architecture](phase6.md). The existing deployment configuration remains the release default.

## Configuration

| Location | Required settings | Optional settings |
|---|---|---|
| Render | Keep the existing Free Docker service, repository-root context, `Dockerfile.demo`, `/health` and manual deployment. Set DATABASE_URL with the pooled Neon sebi_api login and TLS. Set FRONTEND_ORIGIN to the exact HTTPS Vercel origin, ADMIN_API_KEY, AUTH_SECRET_KEY, GROQ_API_KEY, and S3_ENDPOINT_URL, S3_BUCKET_NAME, S3_REGION_NAME, S3_ACCESS_KEY_ID, S3_SECRET_ACCESS_KEY. | GROQ_MODEL defaults to `openai/gpt-oss-120b`. Check the selected model's availability and quota in the target account. For Firebase, configure FIREBASE_PROJECT_ID and FIREBASE_SERVICE_ACCOUNT_JSON with the matching frontend variables. RELEASE_MAINTENANCE_TOKEN temporarily admits only operator traffic and the two probes. Store it as a Render secret for the approved maintenance deploy. |
| Vercel | Set `VITE_API_BASE_URL` and the build-only `EXPECTED_API_ORIGIN` independently to the approved HTTPS Render origin for each build environment. Use a disposable staging API for previews. Set Root Directory to `frontend`, install with `npm ci`, build with `npm run build`, and serve `dist`. For prebuilt artifacts, pass the exact approved Git SHA as build-only `CITENZA_SOURCE_REVISION`. For Git builds, expose `VERCEL_GIT_COMMIT_SHA`. Verify the [public source offer](source-code.md#release-verification) before promotion. | Set `VITE_FIREBASE_API_KEY`, `VITE_FIREBASE_AUTH_DOMAIN`, `VITE_FIREBASE_PROJECT_ID` and `VITE_FIREBASE_APP_ID` together to enable Firebase. Use the same project on Render and authorize the relevant hosts in Firebase. |
| GitHub Actions | Repository secrets WORKER_DATABASE_URL (sebi_worker), SWEEPER_DATABASE_URL (restricted sebi_api), S3_ENDPOINT_URL, S3_BUCKET_NAME, S3_REGION_NAME, S3_ACCESS_KEY_ID, S3_SECRET_ACCESS_KEY. The worker and preflight steps receive only the worker database credential. Use the [secret configuration procedure](release-qualification.md#actions-budget-and-local-accessibility) after separate approval. | Set repository variable ENABLE_SCHEDULED_WORKER=true only after approved hosted smoke, dispatch and budget checks. Manual dispatch on the default branch is available while it is unset. |
| Local migration only | DIRECT_DATABASE_URL uses the direct Neon endpoint and migration owner. | No migration or worker credentials belong in Render. Never place service keys in VITE variables. |

The Docker build uses Python 3.12.14 and the API lock. Its start command binds the Render port, with one Uvicorn worker and a concurrency limit of 16. Local reproduction from the repository root:

```sh
docker build -f Dockerfile.demo -t citenza-api:release-local .
docker run --rm --network none --entrypoint python citenza-api:release-local -m pip check
```

Set APP_ENV=production, DEPLOYMENT_PROFILE=render-free, STORAGE_PROVIDER=b2, SYNTHESIS_PROVIDER=groq, RETRIEVAL_MODE=lexical_only, DB_POOL_SIZE=4, DB_MAX_OVERFLOW=0, DB_POOL_TIMEOUT=5, MAX_CACHED_COLLECTIONS=2, MAX_UPLOAD_BYTES=10485760, OPENBLAS_NUM_THREADS=1, MAX_SYNTHESIS_EVIDENCE_CHUNKS=3 and SYNTHESIS_TIMEOUT_SECONDS=5 on the Docker service. Values in `render.yaml` apply when deploying that separate Blueprint. Use distinct generated secrets of at least 32 characters for AUTH_SECRET_KEY and at least 16 for ADMIN_API_KEY. Unsupported hosted configuration fails startup. Keep local and provider variables separate. Readiness checks the restricted database connection, required schema and B2 access without a corpus dependency. Snapshot integrity is verified when a private collection is hydrated and queried.

## Ordered release procedure

1. Obtain explicit approval for staging, committing and pushing the reviewed candidate. Separately obtain approval for the disposable provider checks, live Groq calls, the production migration and the rollout. Confirm the candidate SHA, operator access, maintenance window and billing limits. Pause automatic production deployments and scheduled worker dispatch before any release push. Confirm the Vercel Git build policy separately from the Render Blueprint. Keep paid usage disabled and account for other workflows sharing the Actions allowance.
2. Review [the exact release manifest](release-manifest.tsv) and compare it with `git status --short --untracked-files=all`. An exclude path ending in `/` covers every descendant. Verify every proposed file, including the two migrations and hash-locked dependencies. After Git approval, use the following from the repository root. Review the staged diff and excluded paths before committing. Push a release branch for verification, then promote the approved commit to the protected default branch when authorized.

   ```powershell
   $paths = Import-Csv -Delimiter "`t" docs/release-manifest.tsv |
     Where-Object action -eq 'stage' | Select-Object -ExpandProperty path
   git add -- $paths
   git diff --cached --check
   git diff --cached --stat
   git status --short
   git commit -m "Prepare Citenza release"
   git push origin HEAD:refs/heads/release/citenza
   ```

3. Rehearse against an explicitly approved disposable Neon database or branch and private B2 bucket. Verify `uuid-ossp`, `pgcrypto` and `vector`. Run `scripts/bootstrap_neon_roles.sql` as the direct owner and assign separate passwords using interactive `\password sebi_api` and `\password sebi_worker` in psql. Keep the direct owner URL in the operator environment. Use separate pooled runtime URLs and bucket-scoped keys. Complete the versioned B2 checks below. Rehearse upgrades from the live system's recorded revision on isolated data.
4. Perform the [opt-in Groq evaluation and independent evidence review](evaluation.md#opt-in-groq-evaluation) with a non-production project key, approved public or synthetic excerpts and a fixed request budget within quota. Record the actual model, review correctness, citation entailment, completeness and unsupported claims, and agree on acceptance before rollout. In an approved hosted rehearsal, verify Firebase sign-up, verification mail, verified sign-in, password reset and logout with disposable accounts. Verify project IDs, authorized domains and redirect URLs on that environment.
5. Obtain approval for the maintenance deployment and environment change. Follow [the production write pause and database check](#production-write-pause-and-runtime-database-check). Pause worker dispatch and confirm no jobs remain in progress. With user writes gated, record the deployed API/frontend SHAs, schema head, queue and erasure counts, and recovery points. Take a coordinated Neon backup and record the matching B2 versions and snapshot pointers. Preserve revocation and upload-reservation records. After separate migration approval, use a direct TLS owner session from `backend` and run `python -m alembic current`, `python -m alembic upgrade head` and `python -m alembic current`. Verify `0015_account_deletion` and confirm API and worker grants using separate restricted connections. Apply this revision before deploying account deletion. The Firebase service account used by the API must be able to look up and delete Firebase users.
6. Keep the candidate gated on the single Render Free API while checking the environment, including lexical retrieval, exact Vercel CORS origin, storage endpoint and Firebase project. Confirm `GET /health` and `GET /ready` return 200 and privately verify the live database target before promoting the approved Vercel candidate. In Vercel, verify both build origins against the approved Render URL, inspect the candidate output and confirm browser requests reach the intended API.
7. Configure Actions secrets as listed above. Dispatch one `prepare_model=true` run and one bounded ordinary run from the approved default branch before enabling the schedule. Confirm the worker uses only its restricted job credential, the sweeper uses the restricted API credential, and the operations endpoint records the successful consumer batch. Review provider-metered minutes, requests, storage and transfers before enabling the four-hour schedule.
8. Run the approved hosted smoke with disposable accounts in two workspaces using the separate maintenance header. Check sign-in, upload, publish, cited query, PDF preview, download, history, cross-workspace denial, deletion and physical cleanup. Restart the API with an empty cache and verify surviving content hydrates and revoked content stays inaccessible. Remove smoke data through the normal cleanup path and confirm the queue and erasure backlog. After sign-off and deployment approval, remove the maintenance secret, redeploy the same SHA, repeat the health, readiness, CORS and runtime database checks, and enable the four-hour schedule. Confirm API/frontend SHAs, worker status and public access.

### Production write pause and runtime database check

Render's built-in maintenance mode and shell require a paid service. The release image supports an operator-only maintenance mode. In the approved window, deploy the reviewed candidate with a fresh `RELEASE_MAINTENANCE_TOKEN` of at least 32 URL-safe characters, using the secret editor. Treat this as a maintenance deployment. Render must route health checks to `/health`. Confirm the candidate SHA is live, `/health` returns 200, and an unauthenticated ordinary route returns 503 before taking the recovery point or running migrations. Allow the prior instance and in-flight writes to drain. During the maintenance deployment, `/ready` can return 503 until migration finishes. Only the two probes are public. Provide `X-Citenza-Maintenance` through the operator process and scope any browser injection to the exact API origin using an isolated context. Existing route authentication and workspace authorization still apply. If the gate fails, stop before migration. [Render maintenance mode](https://render.com/docs/maintenance-mode) · [Render Free limitations](https://render.com/docs/free)

Before deploying, privately confirm the saved Render `DATABASE_URL` matches the intended production branch, database and restricted login. In the authorized secret change, preserve the DSN and its TLS options and add a unique opaque startup parameter `application_name=citenza-render-<nonce>`. Keep the same tag for the approved reopen deploy. This lets an operator correlate the app's actual connections inside Neon without a public diagnostics endpoint. From a direct, read-only monitoring connection to the intended branch and database, run the aggregate below around the gated deployment and after an approved `/ready` request. Use a fresh transaction per sample and an operator role allowed to see the API sessions. Replace the illustrative nonce with the privately set one. Record the approved deploy ID, SHA, time and count. If no uniquely tagged connection is observed, hold the release and verify the identity in a private operator session. [Neon transaction pooling](https://neon.com/docs/connect/connection-pooling)

```sql
SELECT count(*) AS matched_api_connections
FROM pg_stat_activity
WHERE datname = current_database()
  AND usename = 'sebi_api'
  AND application_name = 'citenza-render-REPLACE_WITH_NONCE';
```

```powershell
$api = 'https://sebi-circular-rag-assistant.onrender.com'
$front = 'https://sebi-circular-rag-assistant.vercel.app'
curl.exe --fail --silent --show-error "$api/health"
curl.exe --fail --silent --show-error "$api/ready"
curl.exe --silent --show-error -D - -o NUL -X OPTIONS "$api/api/v1/query" -H "Origin: $front" -H 'Access-Control-Request-Method: POST'
curl.exe --silent --show-error -D - -o NUL -X OPTIONS "$api/api/v1/query" -H 'Origin: https://unapproved.example' -H 'Access-Control-Request-Method: POST'
```

Check that the approved preflight returns the exact allowed origin and the unapproved preflight omits the allow-origin header. Verify the matching deployment and migration revision in the provider dashboards and the direct PostgreSQL session.

## Durable worker and operations

### Keep a worker running for faster uploads

GitHub Actions allocates a runner for each batch. That wait and runner setup can exceed 40 seconds before indexing starts. For a tighter latency target, deploy the existing CPU worker on a host that stays running. The [hosted worker Compose file](../compose.hosted-worker.yaml) connects only to the existing durable queue and private bucket. It bundles parser dependencies and warms the model before claiming the first upload.

Create an ignored `.env.hosted-worker` on that host with the restricted `WORKER_DATABASE_URL` and all five `S3_*` values from the ingestion worker configuration. Match `DOCUMENT_PROCESSING` and `INGESTION_CHUNKING` to the hosted profile. Use the worker’s credentials and keep the file private.

```sh
docker compose -f compose.hosted-worker.yaml --env-file .env.hosted-worker up --build -d
docker compose -f compose.hosted-worker.yaml --env-file .env.hosted-worker logs -f worker
```

Verify publication latency with representative uploads against the intended environment. Once the continuous worker is healthy, clear `INGESTION_DISPATCH_TOKEN` on the API to avoid starting a GitHub runner for each upload. Keep scheduled guest cleanup and recovery enabled. Database leases and snapshot publication checks coordinate overlapping consumers during the cutover. Include the host and continuous database polling in the operating budget.

### Scheduled recovery

The schedule fires at minute 17 every four hours. GitHub can delay or skip a run. Use manual dispatch for urgent work. Workflow concurrency permits one active job. Empty scheduled runs install only the lean dependencies. A due run restores the installed CPU packages keyed by the runner, Python version and hashed worker lockfile. Structured runs also cache the native OCR packages for the runner image and install them locally on a cache hit. A run installs hash-locked Python packages on a cache miss, uses the pinned BGE model and processes up to five ingestion jobs. Cache uploads run after processing so they stay off the publication path. A model-only dispatch primes the applicable caches without database credentials, with a 16-minute job cap and an 11-minute model-fetch cap. Each claim has an expiring token and heartbeat. SQL leases, tombstones and publication coordination protect retries and concurrent writers.

The loop stops claiming by 250 seconds. The workflow gives the process 300 seconds, sends TERM, then kills after ten seconds if it remains active. An interrupted job remains durable and becomes eligible for stale-lease recovery and backoff. The next run also resumes erasure receipts and abandoned uploads. If individual large jobs repeatedly hit the hard stop, split the document or adjust the explicit workload limits and reassess minutes. Worker parsing bounds each PDF at 500 pages and two million extracted characters. No frontend token dispatch or artificial keep-alive is required.

Work normally waits up to four hours for the next scheduled run, plus any GitHub delay, queue backlog or retries. Operator dispatch can reduce the wait for a specific batch. Dispatch on every upload would require a server-side GitHub credential and durable deduplication and rate limits to keep bursts within the minute budget. If the shared allowance is too small, leave the schedule disabled and run bounded manual batches. Queued ingestion and cleanup then wait for an operator.

Citenza's collection screen shows job states and lets users refresh them. The publishing schedule is guidance for the standard hosted profile. Per-upload dispatch would also need workspace authorization and a verified shared Actions budget before the API could expose it safely.

Authenticated operators can call GET /api/v1/admin/operations with X-Admin-Key to see queue counts and age, stale leases, erasure backlog and the last successful consumer batch. A successful idle sweep updates the timestamp. Review Actions run failures alongside that timestamp. The frontend gives its first liveness probe 70 seconds, retries once, then lets the user retry. Collection discovery follows the liveness check.

## Usage envelope

| Service | Budget and assumptions |
|---|---|
| GitHub Actions | Public repositories on standard runners have free minutes subject to usage limits. Private GitHub Free generally includes 2,000 Linux minutes per month. Runs round up per job. The old 15-minute cadence meant 2,880 runs over 30 days and at least 2,880 billable minutes at one minute each. The proposed cadence is 180 or 186 runs over 30 or 31 days. At 1 minute idle and 5 minutes busy, 90 idle + 90 busy runs consume about 540 minutes per 30 days. At the 9-minute cap, 31 days use at most 1,674 scheduled minutes before manual runs, reruns, other workflows or platform overhead. A dedicated manual prewarm run adds up to 16 minutes. Measure actual cold installs and model fetches in Actions. |
| Render | The published Free profile is 0.1 CPU and 512 MB RAM, with a workspace allowance of 750 instance hours per calendar month. Idle services can sleep after 15 minutes and take about a minute to wake. Review memory, restarts and outbound transfers in the workspace. |
| Neon | Budget up to four API connections and four worker connections. Sweeper and preflight steps run sequentially on separate pools. Neon publishes 100 CU-hours and 1 GB of database storage per Free project. At 0.25 CU and an assumed one active hour per day, 30 days would consume 7.5 CU-hours. Verify actual auto-suspend, compute and storage use in the project dashboard. [Neon Free limits](https://neon.com/blog/neon-free-plan-1-gb-per-project) |
| B2 | Check the published 10 GB free storage allowance, current operation classes and egress allowance of up to three times average monthly storage. A workload of 100 PDFs averaging 2 MiB starts around 200 MiB for originals. Snapshot bundles and historical versions add storage. Monitor version retention, transfers, and operations. |
| Groq | Limit requests and tokens to the actual model and organization allowance. At 100 questions per day and 2,000 input plus 400 generated tokens per synthesized answer, budget up to 100 requests and 240,000 tokens per day before retries. Abstentions and caching can change usage. |
| Vercel | Hobby is limited to personal, non-commercial use. Check eligibility before choosing it and monitor the project's current usage. |

Sources for quotas and plan restrictions: [GitHub billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions), [Render Free](https://render.com/docs/free), [Render compute](https://render.com/docs/compute-plans), [Neon pricing](https://neon.com/pricing), [B2 pricing](https://www.backblaze.com/cloud-storage/pricing), [Groq limits](https://console.groq.com/docs/rate-limits), [Vercel Hobby](https://vercel.com/docs/plans/hobby).

## Build and recovery

The API and worker locks target x86-64 Linux Python 3.12. The worker pins a CPU PyTorch wheel and an immutable Hugging Face BGE-small-en-v1.5 revision. Regenerate lock files with the uv command recorded in each file when changing dependencies. Check hashes, advisories and licenses before rolling out changes. The frontend uses `npm ci` and its existing lockfile. `Dockerfile.demo` copies the application and lean lock. Its final image excludes the repository's data, evaluation and local uploads. Worker-published private B2 bundles include dense assets. Keep evaluation snapshots in test environments.

Render's filesystem is disposable. Restart from the same revision with an empty mutable cache. After liveness and readiness pass, verify an authorized download and a cited query from a previously published collection. Snapshot hydration validates the active pointer, manifest and bundle hashes. Check that corrupt bundles fail recovery and revoked assets remain inaccessible. For worker recovery, inspect stale leases and erasure counts and manually dispatch the approved workflow if needed.

Use `pg_dump --format=custom` over the direct TLS connection configured by the operator's private PostgreSQL client settings. Write the dump to encrypted operator-controlled storage. Check the exit status, inspect its catalog with `pg_restore --list`, and record its SHA-256, schema revision and timestamp. Record the B2 version IDs, active pointers and lifecycle state at the same write pause. Keep access to the recovery evidence restricted and use the shortest approved retention.

For this cutover, PostgreSQL 18.7 `pg_dump` and `pg_restore` are available locally in `postgres:18-alpine` at digest `sha256:0115267ab5a509022df9319c77be365cef335adb71556c75f60f5360ee247e71`. In the authorized write pause, verify the dump catalog includes the application schema and migration ledger. Record the database identity, queue state and access revocations, plus the B2 version IDs and deletion markers for uploads, retained snapshots and active pointers. Verify that required object versions can be retrieved and that lifecycle policies leave them available for the approved recovery window. Keep the dump and inventories in encrypted private storage. Stop before migration if the coordinated recovery point or encrypted destination is unavailable.

To roll back, disable scheduled and manual dispatch, restore the API maintenance gate and record the current schema, queue and deletion receipts. Preserve DB and B2 state. Restore a previous API/frontend pair only after verifying it supports the migrated schema and lifecycle state. If that revision lacks the maintenance gate, keep it out of public service until the operator approves reopening. If no compatible pair is available, keep writes paused and use an approved forward fix. A coordinated destructive restore or schema downgrade requires separate approval. Reconcile post-backup revocations, reserved uploads, pending erasure and B2 object versions before reopening access. Verify deleted documents and history remain inaccessible.

## Disposable live B2 verification

Use a separately authorized private bucket with a short-lived bucket-scoped key. Provide S3_ENDPOINT_URL, S3_REGION_NAME, S3_BUCKET_NAME, S3_ACCESS_KEY_ID and S3_SECRET_ACCESS_KEY through environment variables. Use listFiles and deleteFiles for listing and deleting specific versions, and readFiles and writeFiles for uploading and inspecting the fixtures. Verify the actual retention and Object Lock rules.

Upload two versions of a fixture, create a delete marker, then upload a current version. Publish a snapshot with the restricted worker. Start an API with an empty local cache and check hydration, download and citations. Revoke the collection, interrupt cleanup, retry and verify that both ListObjectsV2 and ListObjectVersions return no matching assets or markers. Test a key without version-delete permission and verify the operation stays retryable. Never run this procedure against an existing production bucket. [B2 application key permissions](https://www.backblaze.com/docs/cloud-storage-s3-compatible-app-keys)
