"""Isolated PostgreSQL and versioned object-store restart verification."""
import uuid
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from multiprocessing import get_context
from time import sleep

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import text

from app.api.deps import get_db_session, get_db_session_optional
from app.api.v1 import collections, query
from app.api.v1.query import get_retrieval_service
from app.core.config import get_settings
from app.ingestion.orchestrator import IngestionOrchestrator
from app.main import app
from app.persistence.postgres import PostgresStorageRepositoryFactory
from app.persistence.worker_procedure_repo import PostgresWorkerProcedureRepository
from app.retrieval.service import RetrievalService
from app.schemas.ingestion_job import JobStatus
from app.storage import S3StorageAdapter
from app.services.operations import queue_status, record_consumer_success
from tests.db_test_guard import get_approved_test_db_url
from tests.test_private_document_ingestion import MockEmbedder, create_minimal_pdf_bytes, create_user_and_token


def _hold_claim(worker_url, notify_parent):
    factory = PostgresStorageRepositoryFactory(worker_url)
    repository = PostgresWorkerProcedureRepository(factory.session_factory)
    claim = repository.claim_job(instance_id="interrupted-worker", lease_duration_seconds=1)
    notify_parent.send((str(claim.job_id), sha256(claim.raw_claim_token.encode()).hexdigest()))
    sleep(60)


def test_private_download_and_citation_after_empty_index_restart(tmp_path, monkeypatch):
    api_url = get_approved_test_db_url(("TEST_API_DATABASE_URL",))
    worker_url = get_approved_test_db_url(("TEST_WORKER_DATABASE_URL",))
    if not api_url or not worker_url:
        pytest.skip("Requires disposable PostgreSQL with API and worker logins")
    moto = pytest.importorskip("moto")
    import boto3
    api = PostgresStorageRepositoryFactory(api_url)
    worker = PostgresStorageRepositoryFactory(worker_url)

    def db_session():
        with api.session_factory() as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_db_session, db_session)
    monkeypatch.setitem(app.dependency_overrides, get_db_session_optional, db_session)
    settings = get_settings().model_copy(update={"deployment_profile": "render-free"})
    monkeypatch.setattr(query, "get_settings", lambda: settings)
    try:
        with moto.mock_aws(), TestClient(app) as client:
            s3 = boto3.client("s3", region_name="us-east-1",
                              aws_access_key_id="fixture", aws_secret_access_key="fixture")
            bucket = "isolated-citenza-restart"
            s3.create_bucket(Bucket=bucket)
            s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
            storage = S3StorageAdapter(bucket_name=bucket, s3_client=s3, provider_type="s3")
            monkeypatch.setattr(collections, "get_storage_adapter", lambda _: storage)
            cid = "restart_" + uuid.uuid4().hex[:12]
            auth = create_user_and_token(client, f"{cid}@example.test")["headers"]
            created = client.post("/api/v1/workspaces", headers=auth,
                                  json={"name": "Restart Fixture", "slug": cid.replace("_", "-")})
            assert created.status_code == 201
            workspace = created.json()["id"]
            url = f"/api/v1/workspaces/{workspace}/collections"
            assert client.get("/api/v1/collections").json() == []
            assert client.get(url, headers=auth).json() == []
            history = client.get("/api/v1/query-history", headers=auth, params={"workspace_id": workspace})
            assert history.status_code == 200 and history.json()["items"] == []
            assert client.post(url, headers=auth, json={"id": cid, "name": "Restart Fixture"}).status_code == 201
            collection_url = f"{url}/{cid}"
            pdf = create_minimal_pdf_bytes(["The fixture audit retention period is ninety days."])
            upload = client.post(f"{collection_url}/upload", headers=auth, files={"file": ("fixture.pdf", pdf)})
            assert upload.status_code == 202
            queued = upload.json()
            overview_payload = {"collection_id": cid, "query": "What is this report about?"}
            indexing = client.post("/api/v1/query", json=overview_payload, headers=auth)
            assert indexing.status_code == 409
            assert "Restart Fixture" in indexing.json()["detail"]
            assert "queued for indexing" in indexing.json()["detail"]
            assert cid not in indexing.json()["detail"]

            orchestrator = IngestionOrchestrator(worker, embedder=MockEmbedder(), storage_adapter=storage,
                                                 indexes_dir=tmp_path / "worker", processed_dir=tmp_path / "processed")
            procedures = orchestrator.worker_procedure_repo
            with worker.session_factory() as session:
                assert queue_status(session)["due_jobs"] == 1
            process_context = get_context("spawn")
            receive, send = process_context.Pipe(duplex=False)
            with receive, send:
                interrupted = process_context.Process(target=_hold_claim, args=(worker_url, send))
                interrupted.start()
                send.close()
                try:
                    assert receive.poll(20), "The worker never reported a durable claim"
                    interrupted_job_id, interrupted_token_hash = receive.recv()
                    assert interrupted_job_id == queued["job_id"]
                finally:
                    interrupted.kill()
                    interrupted.join(timeout=10)
                    interrupted.close()
            sleep(1.1)
            with worker.session_factory() as session:
                assert queue_status(session)["stale_jobs"] >= 1
            assert procedures.recover_stale_jobs(batch_limit=10) >= 1
            with api.session_factory.begin() as session:
                delay = session.scalar(text("SELECT next_retry_at > now() FROM ingestion_jobs WHERE id=:job"),
                                       {"job": queued["job_id"]})
                assert delay
                # Advance this fixture's retry deadline without waiting for the backoff.
                session.execute(text("UPDATE ingestion_jobs SET next_retry_at=now() WHERE id=:job"),
                                {"job": queued["job_id"]})
            claim = procedures.claim_job(instance_id="restart-worker", lease_duration_seconds=60)
            assert sha256(claim.raw_claim_token.encode()).hexdigest() != interrupted_token_hash
            assert str(claim.job_id) == queued["job_id"]
            job = orchestrator.job_repo.get_job(claim.job_id)
            result = orchestrator.process_job(job, claim.raw_claim_token)
            assert result.status == JobStatus.COMPLETED, result.message
            with worker.session_factory.begin() as session:
                record_consumer_success(session, 1)
            with api.session_factory() as session:
                assert queue_status(session)["worker_health"] == "recent"

            def fresh_cache(name):
                return RetrievalService(indexes_dir=tmp_path / name, storage_adapter=storage,
                                        repository_factory=api, retrieval_mode="lexical_only")

            restarted = fresh_cache("empty-api-cache")
            with ThreadPoolExecutor(2) as pool:
                cache = list(pool.map(lambda _: restarted.get_active_snapshot_dir(cid), range(2)))
            assert cache[0] == cache[1] and cache[0] is not None
            assert restarted.durable_store.is_cache_valid(cache[0])
            monkeypatch.setitem(app.dependency_overrides, get_retrieval_service, lambda: restarted)
            doc_url = f"{collection_url}/documents/{queued['document_id']}"
            assert client.get(f"{doc_url}/download", headers=auth).content == pdf
            payload = {"collection_id": cid, "query": "What is the audit retention period?"}
            answer = client.post("/api/v1/query", json=payload, headers=auth)
            assert answer.status_code == 200
            assert any(item["document_id"] == queued["document_id"] for item in answer.json()["verified_excerpts"])
            overview = client.post("/api/v1/query", json=overview_payload, headers=auth)
            assert overview.status_code == 200
            details = overview.json()
            assert any(item["document_id"] == queued["document_id"] for item in details["verified_excerpts"])
            assert "ninety days" in details["answer_text"]
            assert details["claim_citations"][0]["supporting_chunk_ids"]

            snapshot = restarted.durable_store.get_remote_active_pointer(cid)
            prefix = f"indexes/{cid}/snapshots/{snapshot.snapshot_id}"
            storage.put_bytes(f"{prefix}/chunks.json", b"[]")
            corrupt = fresh_cache("corrupt")
            monkeypatch.setitem(app.dependency_overrides, get_retrieval_service, lambda: corrupt)
            rejected = client.post("/api/v1/query", json=payload, headers=auth)
            assert rejected.status_code == 503
            assert rejected.json() == {"detail": "The search index is temporarily unavailable."}
            assert storage.delete_file(f"{prefix}/chunks.json")
            missing = fresh_cache("missing")
            monkeypatch.setitem(app.dependency_overrides, get_retrieval_service, lambda: missing)
            assert client.post("/api/v1/query", json=payload, headers=auth).status_code == 503
            storage.put_bytes(f"{prefix}/chunks.json", (cache[0] / "chunks.json").read_bytes())
            monkeypatch.setitem(app.dependency_overrides, get_retrieval_service, lambda: restarted)
            (cache[0] / "chunks.json").write_bytes(b"[]")
            assert restarted.get_active_snapshot_dir(cid) is not None
            assert restarted.durable_store.is_cache_valid(cache[0])

            assert client.delete(doc_url, headers=auth).json()["status"] == "cleanup_pending"
            assert client.get(f"{doc_url}/download", headers=auth).status_code == 404
            after_delete = fresh_cache("after-delete")
            assert not after_delete.search_hybrid(payload["query"], collection_id=cid).results
            with api.session_factory() as session:
                assert session.scalar(text("SELECT count(*) FROM app.private_erasure WHERE collection_id=:cid"), {"cid": cid}) == 1
    finally:
        api.engine.dispose()
        worker.engine.dispose()
