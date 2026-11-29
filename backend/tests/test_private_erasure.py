"""Isolated regression tests for private uploads and versioned object cleanup."""
import asyncio
from datetime import datetime, timedelta, timezone
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock
import uuid

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import create_engine, text

from app.api.v1 import guest
from app.storage import S3StorageAdapter, StorageError
from tests.db_test_guard import get_approved_test_db_url


@pytest.mark.parametrize("failure", ["foreign", "expired", "quota", "rollback"])
def test_guest_registration_failures(monkeypatch, failure):
    sid = str(uuid.uuid4())
    cid = guest.get_guest_canonical_collection_id(sid)
    db = MagicMock()
    session = SimpleNamespace(is_active=failure != "expired", expires_at=datetime.now(timezone.utc)+timedelta(hours=1),
                              documents_count=0, bytes_uploaded=10*1024*1024 if failure == "quota" else 0)
    db.query.return_value.filter_by.return_value.with_for_update.return_value.populate_existing.return_value.one.return_value = session
    def filter_by(**kwargs):
        query = MagicMock()
        query.first.return_value = object() if "sha256" not in kwargs else None
        query.with_for_update.return_value.populate_existing.return_value.one.return_value = session
        return query
    db.query.return_value.filter_by.side_effect = filter_by
    db.commit.side_effect = RuntimeError()
    storage = MagicMock()
    storage.save_upload_stream.return_value = SimpleNamespace(source_uri="upload://fixture", byte_count=5, sha256="a"*64)
    monkeypatch.setattr(guest, "get_storage_adapter", lambda _: storage)
    reservation = MagicMock()
    monkeypatch.setattr(guest, "reserve_upload", reservation)
    with pytest.raises(HTTPException) as err:
        asyncio.run(guest.upload_guest_document(
            collection_id="foreign" if failure == "foreign" else cid,
            file=UploadFile(BytesIO(b"%PDF-"), filename="sample.pdf"), title=None,
            auth_ctx=(sid, {}), settings=MagicMock(), db=db))
    assert err.value.status_code == {"foreign":404, "expired":401, "quota":413, "rollback":503}[failure]
    assert sid not in guest._memory_guest_jobs
    assert storage.save_upload_stream.call_count == int(failure == "rollback")
    assert reservation.call_count == int(failure == "rollback")


@pytest.mark.parametrize("denied", [False, True])
def test_version_and_marker_cleanup(denied):
    adapter = object.__new__(S3StorageAdapter)
    adapter.bucket_name = "fixture"
    adapter.client = MagicMock()
    page = {"Versions":[{"Key":"uploads/doc.pdf","VersionId":"1"},
                        {"Key":"uploads/doc.pdf.extra","VersionId":"2"}],
            "DeleteMarkers":[{"Key":"uploads/doc.pdf","VersionId":"3"}]}
    adapter.client.get_paginator.return_value.paginate.side_effect = [[page], [{}], [{}]]
    adapter.client.delete_objects.return_value = {"Errors":[{"Code":"AccessDenied"}]} if denied else {}
    if denied:
        with pytest.raises(StorageError):
            adapter.erase_versions("uploads/doc.pdf", exact=True)
    else:
        adapter.erase_versions("uploads/doc.pdf", exact=True)
    refs = adapter.client.delete_objects.call_args.kwargs["Delete"]["Objects"]
    assert {ref["VersionId"] for ref in refs} == {"1","3"}


@pytest.mark.parametrize("variable,role", [("TEST_API_DATABASE_URL","app_user"),
                                          ("TEST_WORKER_DATABASE_URL","ingestion_worker_role")])
def test_migrated_runtime_privileges(variable, role):
    url = get_approved_test_db_url((variable,))
    if not url:
        pytest.skip("Requires explicitly configured disposable local runtime-role database")
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            assert conn.scalar(text("SELECT pg_has_role(current_user,:role,'usage')"), {"role":role})
            assert not conn.scalar(text("SELECT has_table_privilege(current_user,'public.ingestion_jobs','DELETE')"))
            assert conn.scalar(text("SELECT has_table_privilege(current_user,'app.private_erasure','SELECT')"))
            assert not conn.scalar(text("SELECT has_table_privilege(current_user,'app.private_erasure','DELETE')"))
    finally:
        engine.dispose()


def test_nested_history_claim_privacy():
    from app.api.v1.collections import retained_claim
    assert not retained_claim({"citations":[{"document_id":"a"},{"document_id":"b"}]}, "b")
    assert not retained_claim({"claim_text":"legacy answer"}, "b")
    assert retained_claim({"citations":[{"document_id":"a"}]}, "b")


def test_runtime_delete_records_parent_scope_and_rolls_back():
    from sqlalchemy.orm import Session
    from app.models.auth import WorkspaceModel
    from app.models.collection import CollectionModel
    from app.persistence.models import RegulatoryDocumentModel, IngestionJobModel
    url = get_approved_test_db_url(("TEST_API_DATABASE_URL",))
    if not url:
        pytest.skip("Requires migrated disposable PostgreSQL and restricted API login")
    engine = create_engine(url)
    try:
        with Session(engine) as db:
            assert not db.scalar(text("SELECT has_table_privilege(current_user,'public.ingestion_jobs','DELETE')"))
            ws = WorkspaceModel(id=uuid.uuid4(), name="Fixture",slug=uuid.uuid4().hex,is_system=True)
            db.add(ws)
            db.flush()
            cid, did = uuid.uuid4().hex, uuid.uuid4().hex
            db.add(CollectionModel(id=cid,workspace_id=ws.id,name="Fixture",policy_name="general_static"))
            db.flush()
            db.add(RegulatoryDocumentModel(id=did,workspace_id=ws.id,collection_id=cid,title="Fixture"))
            db.flush()
            db.add(IngestionJobModel(id=uuid.uuid4(),workspace_id=ws.id,collection_id=cid,document_id=did,
                                     idempotency_key=uuid.uuid4().hex, source_url="upload://fixture"))
            db.flush()
            db.query(RegulatoryDocumentModel).filter_by(id=did,workspace_id=ws.id).delete(synchronize_session=False)
            assert not db.query(IngestionJobModel).filter_by(document_id=did).count()
            assert db.scalar(text("SELECT state FROM app.private_erasure WHERE document_id=:did AND workspace_id=:ws"),
                             {"did":did,"ws":ws.id}) == "pending"
            db.rollback()
            assert not db.scalar(text("SELECT count(*) FROM app.private_erasure WHERE document_id=:did"), {"did":did})
    finally:
        engine.dispose()


def test_restricted_worker_resumes_private_collection_erasure(tmp_path, monkeypatch):
    from sqlalchemy.orm import Session
    from app.models.auth import WorkspaceModel
    from app.models.collection import CollectionModel
    from app.persistence.models import RegulatoryDocumentModel
    from app.persistence.postgres import PostgresStorageRepositoryFactory
    from app.services import erasure
    from app.storage import LocalStorageAdapter

    api_url = get_approved_test_db_url(("TEST_API_DATABASE_URL",))
    worker_url = get_approved_test_db_url(("TEST_WORKER_DATABASE_URL",))
    if not api_url or not worker_url:
        pytest.skip("Requires migrated disposable PostgreSQL and both runtime logins")
    api = create_engine(api_url)
    worker = PostgresStorageRepositoryFactory(worker_url)
    ws, cid, did = uuid.uuid4(), uuid.uuid4().hex, uuid.uuid4().hex
    storage = LocalStorageAdapter(tmp_path / "upload")
    stored = storage.save_upload_stream(ws, cid, did, BytesIO(b"%PDF-fixture"))
    monkeypatch.setattr(erasure, "get_settings", lambda: SimpleNamespace(
        indexes_dir=tmp_path / "indexes", processed_dir=tmp_path / "processed"))
    monkeypatch.setattr("app.retrieval.publisher.get_storage_adapter", lambda _: storage)
    try:
        with Session(api) as db:
            db.add(WorkspaceModel(id=ws, name="Fixture", slug=uuid.uuid4().hex, is_system=True))
            db.flush()
            db.add(CollectionModel(id=cid, workspace_id=ws, name="Fixture", policy_name="general_static"))
            db.flush()
            db.add(RegulatoryDocumentModel(id=did, workspace_id=ws, collection_id=cid, title="Fixture"))
            db.flush()
            db.query(RegulatoryDocumentModel).filter_by(id=did, workspace_id=ws).delete(synchronize_session=False)
            db.query(CollectionModel).filter_by(id=cid, workspace_id=ws).delete(synchronize_session=False)
            db.commit()

        # Prioritize this test's receipts in the disposable queue, including on reruns.
        with worker.session_factory.begin() as db:
            db.execute(text("UPDATE app.private_erasure SET next_attempt='-infinity' WHERE collection_id=:cid"),
                       {"cid": cid})
        with monkeypatch.context() as outage:
            def unavailable(*_args):
                raise OSError("Simulated storage interruption")
            outage.setattr(erasure, "erase_source", unavailable)
            erasure.clean_one(worker)
        with worker.session_factory.begin() as db:
            states = db.execute(text(
                "SELECT state FROM app.private_erasure WHERE collection_id=:cid"
            ), {"cid": cid}).scalars().all()
            assert sorted(states) == ["pending", "retry"]
            db.execute(text("UPDATE app.private_erasure SET next_attempt='-infinity' WHERE collection_id=:cid"),
                       {"cid": cid})

        # A new factory models the next scheduled process opening its own connections.
        resumed = PostgresStorageRepositoryFactory(worker_url)
        try:
            erasure.clean_one(resumed)
            erasure.clean_one(resumed)
        finally:
            resumed.engine.dispose()
        with Session(api) as db:
            assert db.scalar(text("SELECT count(*) FROM app.private_erasure "
                                  "WHERE collection_id=:cid AND state='complete'"), {"cid": cid}) == 2
        assert not storage.exists(stored.source_uri)
    finally:
        worker.engine.dispose()
        api.dispose()


def test_versioned_s3_emulator_erasure_after_partial_failure(monkeypatch):
    moto = pytest.importorskip("moto", reason="Optional versioned S3 emulator")
    import boto3
    from botocore.exceptions import ClientError

    with moto.mock_aws():
        client = boto3.client("s3", region_name="us-east-1",
                              aws_access_key_id="fixture", aws_secret_access_key="fixture")
        bucket = "isolated-erasure-fixture"
        client.create_bucket(Bucket=bucket)
        client.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
        target = "indexes/fixture/active.json"
        for body in (b"first", b"second"):
            client.put_object(Bucket=bucket, Key=target, Body=body)
        client.delete_object(Bucket=bucket, Key=target)
        client.put_object(Bucket=bucket, Key=target, Body=b"latest")
        adjacent = "indexes/fixture-other/active.json"
        client.put_object(Bucket=bucket, Key=adjacent, Body=b"unaffected")
        adapter = object.__new__(S3StorageAdapter)
        adapter.bucket_name = bucket
        adapter.client = client

        def deny_versions(**_event):
            raise ClientError({"Error": {"Code": "AccessDenied"}}, "ListObjectVersions")
        event = "before-parameter-build.s3.ListObjectVersions"
        client.meta.events.register_first(event, deny_versions)
        with pytest.raises(ClientError, match="AccessDenied"):
            adapter.erase_versions("indexes/fixture/", exact=False)
        client.meta.events.unregister(event, deny_versions)

        delete_objects = client.delete_objects

        def partial_delete(**kwargs):
            entries = kwargs["Delete"]["Objects"]
            result = delete_objects(Bucket=bucket, Delete={"Objects": entries[:1]})
            result["Errors"] = [{**entry, "Code": "AccessDenied"} for entry in entries[1:]]
            return result

        with monkeypatch.context() as interrupted:
            interrupted.setattr(client, "delete_objects", partial_delete)
            with pytest.raises(StorageError, match="incomplete"):
                adapter.erase_versions("indexes/fixture/", exact=False)
        remaining = client.list_object_versions(Bucket=bucket, Prefix=target)
        assert remaining["Versions"] and remaining["DeleteMarkers"]
        with monkeypatch.context() as misleading:
            misleading.setattr(client, "delete_objects", lambda **kwargs: {"Deleted": kwargs["Delete"]["Objects"]})
            with pytest.raises(StorageError, match="could not be verified"):
                adapter.erase_versions("indexes/fixture/", exact=False)

        adapter.erase_versions("indexes/fixture/", exact=False)
        adapter.erase_versions("indexes/fixture/", exact=False)
        remaining = client.list_object_versions(Bucket=bucket, Prefix=target)
        assert not remaining.get("Versions")
        assert not remaining.get("DeleteMarkers")
        assert not client.list_objects_v2(Bucket=bucket, Prefix=target).get("Contents")
        assert client.get_object(Bucket=bucket, Key=adjacent)["Body"].read() == b"unaffected"


def test_guest_multipart_concurrency_and_revocation_postgres(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, Event

    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    from app.api.deps import get_db_session_optional
    from app.api.v1.query import get_retrieval_service
    from app.ingestion.orchestrator import IngestionOrchestrator
    from app.main import app
    from app.models.guest import GuestSessionModel
    from app.persistence.models import IngestionJobModel
    from app.persistence.postgres import PostgresStorageRepositoryFactory
    from app.retrieval.publisher import IndexPublisher
    from app.retrieval.service import RetrievalService
    from app.schemas.ingestion_job import JobStatus
    from app.storage import LocalStorageAdapter
    from tests.test_private_document_ingestion import MockEmbedder, create_minimal_pdf_bytes

    url = get_approved_test_db_url(("TEST_API_DATABASE_URL",))
    worker_url = get_approved_test_db_url(("TEST_WORKER_DATABASE_URL",))
    if not url or not worker_url:
        pytest.skip("Requires migrated disposable PostgreSQL with both restricted logins")
    engine = create_engine(url)
    worker = PostgresStorageRepositoryFactory(worker_url)
    reader = PostgresStorageRepositoryFactory(url)
    sessions = sessionmaker(engine, expire_on_commit=False)
    storage = LocalStorageAdapter(tmp_path / "uploads")
    monkeypatch.setattr(guest, "get_storage_adapter", lambda _: storage)
    indexes = tmp_path / "indexes"
    orchestrator = IngestionOrchestrator(
        worker, embedder=MockEmbedder(), storage_adapter=storage,
        indexes_dir=indexes, processed_dir=tmp_path / "processed",
    )
    retrieval = RetrievalService(
        indexes_dir=indexes, storage_adapter=storage, repository_factory=reader, retrieval_mode="lexical_only",
    )
    monkeypatch.setitem(app.dependency_overrides, get_retrieval_service, lambda: retrieval)

    def runtime_session():
        with sessions() as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_db_session_optional, runtime_session)
    try:
        with TestClient(app) as client:
            started = client.post("/api/v1/guest/session")
            assert started.status_code == 201
            session_id = uuid.UUID(started.json()["session_id"])
            headers = {"Authorization": f"Bearer {started.json()['token']}"}
            collection = client.post("/api/v1/guest/collections", headers=headers, json={"name": "Fixture Documents"})
            assert collection.status_code == 201
            cid = collection.json()["id"]

            def simultaneous(first, second):
                barrier = Barrier(2)

                def upload(pdf):
                    barrier.wait(timeout=5)
                    return client.post("/api/v1/guest/upload", headers=headers, data={"collection_id": cid},
                                       files={"file": ("fixture.pdf", pdf, "application/pdf")})

                with ThreadPoolExecutor(2) as pool:
                    futures = [pool.submit(upload, pdf) for pdf in (first, second)]
                    return [future.result(timeout=20) for future in futures]

            sealed = create_minimal_pdf_bytes(["Fixture one contains enough words to extract a useful passage."])
            first, second = simultaneous(sealed, sealed)
            assert first.status_code == second.status_code == 202
            assert first.json()["job_id"] == second.json()["job_id"]
            accepted = simultaneous(create_minimal_pdf_bytes(["Distinct fixture two."]),
                                    create_minimal_pdf_bytes(["Distinct fixture three."]))
            assert sorted(response.status_code for response in accepted) == [202, 403]

            with sessions() as db:
                assert db.get(GuestSessionModel, session_id).documents_count == 2
                assert db.query(IngestionJobModel).filter_by(collection_id=cid).count() == 2

            procedure = orchestrator.worker_procedure_repo
            claimed = procedure.claim_job(instance_id="fixture-worker", lease_duration_seconds=60)
            assert claimed is not None
            job = orchestrator.job_repo.get_job(claimed.job_id)
            result = orchestrator.process_job(job, claimed.raw_claim_token)
            assert result.status == JobStatus.COMPLETED, result.message
            query = {"collection_id": cid, "query": "What does fixture one contain?"}
            response = client.post("/api/v1/query", headers=headers, json=query)
            assert response.status_code == 200
            assert any(excerpt["document_id"] == claimed.document_id for excerpt in response.json()["verified_excerpts"])

            other = client.post("/api/v1/guest/session").json()
            other_headers = {"Authorization": f"Bearer {other['token']}"}
            assert client.post("/api/v1/query", headers=other_headers, json=query).status_code == 404

            claimed_again = procedure.claim_job(instance_id="fixture-worker", lease_duration_seconds=60)
            assert claimed_again is not None
            stale = orchestrator.job_repo.get_job(claimed_again.job_id)

            independent = client.post("/api/v1/guest/collections", headers=other_headers,
                                      json={"name": "Independent Fixture"}).json()["id"]
            accepted = client.post("/api/v1/guest/upload", headers=other_headers,
                                   data={"collection_id": independent},
                                   files={"file": ("fixture.pdf", sealed, "application/pdf")})
            assert accepted.status_code == 202
            surviving = procedure.claim_job(instance_id="fixture-worker", lease_duration_seconds=60)
            assert str(surviving.job_id) == accepted.json()["job_id"]
            job = orchestrator.job_repo.get_job(surviving.job_id)
            assert orchestrator.process_job(job, surviving.raw_claim_token).status == JobStatus.COMPLETED
            before = client.post("/api/v1/query", headers=other_headers,
                                 json={**query, "collection_id": independent})
            assert before.status_code == 200
            assert any(item["document_id"] == surviving.document_id for item in before.json()["verified_excerpts"])

            publisher = IndexPublisher(
                worker, indexes, tmp_path / "processed", embedder=MockEmbedder(),
                collection_id=cid, storage_adapter=storage,
            )
            candidate_built, resume_publication = Event(), Event()
            validate = publisher._validate_candidate_artifacts

            def pause_candidate(*args, **kwargs):
                validate(*args, **kwargs)
                candidate_built.set()
                if not resume_publication.wait(timeout=15):
                    raise TimeoutError("Expected revocation before publication resumed")

            extraction_started, resume_ingestion = Event(), Event()
            extract = orchestrator.extractor.extract_pages

            def pause_ingestion(path):
                extraction_started.set()
                if not resume_ingestion.wait(timeout=15):
                    raise TimeoutError("Expected revocation before ingestion resumed")
                return extract(path)

            monkeypatch.setattr(orchestrator.extractor, "extract_pages", pause_ingestion)
            monkeypatch.setattr(publisher, "_validate_candidate_artifacts", pause_candidate)
            with ThreadPoolExecutor(2) as executor:
                pending = executor.submit(publisher.build_and_publish_snapshot)
                processing = executor.submit(orchestrator.process_job, stale, claimed_again.raw_claim_token)
                try:
                    assert candidate_built.wait(timeout=10)
                    assert extraction_started.wait(timeout=10)
                    ended = client.post("/api/v1/guest/session/terminate", headers=headers)
                    assert ended.status_code == 200
                finally:
                    resume_publication.set()
                    resume_ingestion.set()
                publication = pending.result(timeout=10)
                assert not publication.success
                assert publication.error_details == "StaleSnapshotWriterError"
                assert processing.result(timeout=10).status != JobStatus.COMPLETED

            assert ended.json()["is_active"] is False
            assert ended.json()["cleaned_up"] is False
            assert client.get("/api/v1/guest/history", headers=headers).status_code == 401
            assert client.get("/api/v1/guest/documents", headers=headers).status_code == 401
            assert client.post("/api/v1/guest/upload", headers=headers, data={"collection_id": cid},
                               files={"file": ("fixture.pdf", sealed, "application/pdf")}).status_code == 401
            assert client.post("/api/v1/query", headers=headers,
                               json={"collection_id": cid, "query": "Fixture passage?"}).status_code == 401
            with pytest.raises(PermissionError, match="revoked"):
                retrieval.search_hybrid(query["query"], collection_id=cid)
            with sessions() as db:
                assert db.get(GuestSessionModel, session_id).is_active is False
                assert db.query(IngestionJobModel).filter_by(collection_id=cid).count() == 0

            response = client.post("/api/v1/query", headers=other_headers,
                                   json={**query, "collection_id": independent})
            assert response.status_code == 200
            assert any(item["document_id"] == surviving.document_id for item in response.json()["verified_excerpts"])
            assert client.post("/api/v1/guest/session/terminate", headers=other_headers).status_code == 200
    finally:
        worker.engine.dispose()
        reader.engine.dispose()
        engine.dispose()
