# Phase 5A.1 backend regression closure

The matrix covers the 44 failures outstanding after the three successful Phase 5A follow-up runs. The names in the table are pytest node suffixes in the listed modules under `backend/tests/`.

| Test module | Cases | Primary cause | Correction |
| --- | --- | --- | --- |
| `test_collection_ingestion_api.py` | `test_idempotency_key_cross_tenant_conflict_rejected` | Obsolete expectation | Keep the 409 and assert the generic registration conflict used across workspaces. Same-workspace replay still returns the original job. |
| `test_dense_retrieval.py` | `test_retrieval_service_decoupled_bm25_and_dense`, `test_lazy_dense_indexing_after_lexical_loading_synchronizes_generation`, `test_repeated_dense_searches_do_not_rebuild_index`, `test_lexical_only_mode_does_not_invoke_dense_loading`, `test_concurrent_lazy_loading_thread_safety` | Missing fixture | Read the tracked CISA snapshot from an isolated directory. Each test selects its retrieval mode explicitly and retains its indexing or concurrency assertions. |
| `test_durable_snapshot_publication.py` | `test_20_api_upload_document_endpoint_integration[asyncio]` | Outdated fixture | Exercise the actual upload route and storage adapter. Assert that the row lock, journal reservation, object write, registration and commit occur in order. PostgreSQL erasure tests exercise the real journal. |
| `test_lexical_demo_mode.py` | `test_10_app_startup_without_heavy_ml` | Environment | Start the lexical-only subprocess with the demo profile. Production profile tests separately require durable storage. |
| `test_migration_0006_schema.py` | `test_document_and_job_backfill_integrity` | Test isolation | Validate registered workspace and collection pairs, linked job and document scope, and the legacy system-job quarantine. Private URL jobs in the disposable schema can await document assignment. |
| `test_migration_0006_schema.py` | `test_system_entities_immutability` | Obsolete expectation | Assert rejection with the active erasure protection message and PostgreSQL error code. The older workspace and collection guards still run where applicable. |
| `test_persistence_models.py` | `TestFileRepositoryIntegration::test_file_document_repository_reads_pilot_corpus`, `TestFileRepositoryIntegration::test_file_chunk_repository_reads_pilot_chunks` | Missing fixture | Reconstruct the file-repository layout from the published CISA corpus and checksum manifest instead of ignored processed data. |
| `test_persistence_parity.py` | `TestDualEngineParity::test_authoritative_corpus_fixture_counts_and_dense_integrity` | Missing fixture | Check the pinned CISA vectors for the expected model, shape, chunk identity and successful index loading. |
| `test_postgres_e2e_query.py` | `test_query_private_collection_unauthenticated`, `test_query_private_collection_cross_tenant_rejection`, `test_query_e2e_answerable_persisted_postgres`, `test_query_e2e_unanswerable_controlled_abstention` | Outdated fixture | Model the current locked collection lookup independently of membership and retain authorization, excerpt and history assertions. The adjacent unpublished-collection test uses the same lookup. |
| `test_postgres_live_integration.py` | `TestLivePostgresPgvectorIntegration::test_live_document_and_version_uniqueness`, `TestLivePostgresPgvectorIntegration::test_live_vector_cosine_distance_query`, `TestLivePostgresPgvectorIntegration::test_live_crash_recovery_after_persistence_and_lease_loss` | Outdated fixture | Assign explicit collection scope to seeded records. Use temporary worker storage for crash recovery and keep stale-lease rejection and persistence assertions. |
| `test_postgres_live_integration.py` | `TestLivePostgresPgvectorIntegration::test_live_corpus_import_and_idempotency` | Application regression | Reuse the synthetic importer corpus on live PostgreSQL. Use the migrated system workspace for unscoped imports and reject document IDs assigned to a different scope. Verify exact insert and replay counts for all persisted record types. |
| `test_private_document_qa_repair.py` | `test_e2e_unsupported_question_synthesis_flow` | Obsolete expectation | Assert the safe abstention fallback for an empty provider answer and verify that it contains no claims. The provider response is simulated with local HTTP transport. |
| `test_query_api.py` | `test_1_valid_query_deterministic_excerpt_mode` | Missing fixture | Wire the published lexical corpus and mock synthesis through shared local fixtures. |
| `test_query_history_api.py` | `test_1_authenticated_query_persists_history_record`, `test_2_anonymous_query_does_not_persist_history`, `test_4_user_can_list_only_their_own_history`, `test_5_user_cannot_fetch_another_users_record_by_id` | Missing fixture | Query the current public synthetic collection while checking actual PostgreSQL history and access rules. |
| `test_response_contract.py` | `test_contract_genuine_supported_question`, `test_contract_legitimate_paraphrase`, `test_contract_multipart_supported_and_unsupported`, `test_contract_provider_timeout_fallback`, `test_contract_unsupported_claim_rejected` | Missing fixture | Supply the published corpus so the requests reach the intended synthesis paths and keep their claim and citation assertions. |
| `test_retrieval.py` | `test_graph_safety_separation_from_retrieval` | Missing fixture | Use the pinned CISA corpus to check that retrieval does not add legal authority metadata. |
| `test_safe_evaluation_output.py` | `test_5_metric_calculations_and_schema_preserved` | Missing fixture | Use the published synthetic corpus for the evaluator and keep exact counts and schema assertions. |
| `test_synthesis_adversarial.py` | `test_api_provider_timeout_returns_structured_200_without_exposing_internals`, `test_api_provider_unavailable_returns_safe_structured_error` | Missing fixture | Supply adequate evidence so the simulated provider failures reach the safe error response path. |
| `test_tenant_isolation_matrix.py` | `test_query_cross_tenant_content_marker_isolation` | Outdated fixture | Model the locked collection lookup separately from membership. Keep the cross-workspace content exclusion assertions. |
| `test_unsupported_query_safety_e2e.py` | `test_unsupported_downstream_verifier_rejections_stage` (now `test_unsupported_queries_rejected_before_synthesis`) | Obsolete expectation | Assert early abstention and zero provider calls for unsupported benchmark questions. Send a supported request with a false provider claim to keep downstream rejection coverage. |
| `test_unsupported_query_safety_e2e.py` | `test_cross_collection_isolation_enforcement`, `test_negative_control_supported_query_succeeds`, `test_negative_control_unsupported_number_rejected`, `test_negative_control_fabricated_chunk_id_rejected`, `test_negative_control_valid_chunk_id_with_unsupported_claim_fails`, `test_negative_control_provider_timeout_fails_safely` | Missing fixture | Supply the published synthetic corpus and keep the authorized-evidence, fabricated-citation, unsupported-claim and provider-error assertions. |

The previous skip, `test_stage_d_dataset_adapter.py::test_sebi_domain_specific_assertions_preserved`, depended on a pilot gold fixture removed from the runtime corpus in Phase 2. It now uses the verified archive in Git commit `8840ae31df9b139a89f49e0cc468e0ca4328f781` and asserts all 32 cases. The commit and its blobs must be available locally for this check.

The first full rerun exposed an additional test-order problem. `test_live_worker_and_orchestrator_e2e_lifecycle` replaced the synthetic collection's active index on disk, causing 17 later checks to use a one-document worker fixture. The live PostgreSQL test now publishes into temporary directories and verifies its own snapshot pointer there. The claim, graceful shutdown and restricted-role worker tests also use temporary publication directories. The worker configuration tests restore their cached settings so a later API test does not inherit the dummy database URLs.

The canonical benchmark now verifies the original CISA and synthetic Acme vector and metadata hashes before loading them. Without those release fixtures, a clean copy rebuilt the vectors and measured hybrid MRR@10 of 0.935. The original, checksum-verified vectors reproduce 0.952 under the unchanged evaluation rules. Runtime Docker images exclude the benchmark vectors.

| Offline quality metric | Phase 3B | Phase 5A.1 |
| --- | ---: | ---: |
| BM25 Recall@5 | 96.8% | 96.8% |
| BM25 Recall@10 | 100% | 100% |
| Hybrid MRR@10 | 0.952 | 0.952 |
| Mock abstention recall | 100% | 100% |
| Mock abstention precision | 88.9% | 88.9% |
| Mock answerable coverage | 29/31 | 29/31 |
| Mechanical citation checks | 52/52 | 52/52 |
| Historical SEBI lexical Recall@5 | 73.2% | 73.2% |

The historical archive verified 37 marked quotes across the 32 pinned SEBI questions. The mock evaluation and mechanical citation checks establish offline regression performance. Independent semantic review and live provider quality remain separate release gates where applicable.

## Local verification

| Check | Result |
| --- | --- |
| Original failure nodes and follow-ups | 49 passed, including all 44 outstanding cases and the previous SEBI skip |
| PostgreSQL worker followed by query regressions | 75 passed, with the published pointer unchanged |
| Worker lifecycle and restricted-role tests followed by API tests | 55 passed, with the published pointer unchanged |
| Final offline backend suite | 1,058 collected and passed, zero failures, skips or errors, 237.76 seconds |
| Database and storage | Fresh PostgreSQL 17.12 at `0014_consumer_status`. Actual restricted API and worker logins, pgvector, and Moto 5.2.6 versioned storage were exercised. |
| Clean builds and repo checks | Hash-pinned Python API and worker images, offline lean API health and cited policy query, TypeScript app and Node checks, and `git diff --check` passed. The backend bundle check used the Phase 5A build after verifying matching frontend source hashes. |

The final backend suite left all three published fixture pointers byte-for-byte unchanged. Git remained on `main` at `9773acd`. The working tree moved from 84 modified and 55 untracked files to 104 modified and 61 untracked files, with zero staged at both checks. The release manifest lists 144 candidate paths and 26 explicit exclusions.

Use a clean copy assembled from tracked files and the release manifest, a PostgreSQL 17 pgvector container bound to loopback, and a Python 3.12.14 environment with Moto 5.2.6. Run `scripts/bootstrap_neon_roles.sql` through `psql` as the disposable database owner. Run the migration image with `--network container:<postgres-container>` and its `DIRECT_DATABASE_URL` set to the disposable owner URL below. This lets the migration guard verify the server's loopback address. Apply `python -m alembic upgrade head` and verify `0014_consumer_status`, `uuid-ossp`, `pgcrypto`, and `vector`. Include the production frontend build from the same source so the backend can scan its bundle for backend configuration tokens. Keep the local Git history available for the SEBI archive test.

Run from the clean copy. The following URLs identify the disposable test container with local trust authentication. Configure the local BGE cache via `HF_HOME` and set `PYTHONPATH` to include `backend` and the location of Moto if installed separately.

```powershell
$env:APP_ENV = 'test'
$env:PYTHON_DOTENV_DISABLED = '1'
$env:STORAGE_PROVIDER = 'local'
$env:SYNTHESIS_PROVIDER = 'mock'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:TEST_DATABASE_URL = 'postgresql+psycopg://neondb_owner@127.0.0.1:5432/sebi_rag_test'
$env:TEST_API_DATABASE_URL = 'postgresql+psycopg://sebi_api@127.0.0.1:5432/sebi_rag_test'
$env:TEST_WORKER_DATABASE_URL = 'postgresql+psycopg://sebi_worker@127.0.0.1:5432/sebi_rag_test'
$reportDir = Join-Path ([IO.Path]::GetTempPath()) ('citenza-regression-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $reportDir | Out-Null
python -m pytest backend/tests -q -rfs --tb=short -p no:cacheprovider --basetemp (Join-Path $reportDir 'pytest') --junitxml (Join-Path $reportDir 'backend.xml')
```

For the offline benchmark, use an environment without database or provider credentials and keep the same mock and offline model settings.

```powershell
$env:RETRIEVAL_MODE = 'lexical_only'
python -m evaluation.phase3_quality --suite canonical --split all --mock-api --output (Join-Path $reportDir 'phase3b.json')
python -m evaluation.legacy_regulatory_pin --lexical
```
