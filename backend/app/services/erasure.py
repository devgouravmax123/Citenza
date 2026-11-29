"""Durable private collection cleanup, consumed by the existing ingestion worker."""
from contextlib import contextmanager
import shutil
from sqlalchemy import text
from app.core.config import get_settings
from app.core.document_formats import check_header, object_name
from app.storage import BaseStorageAdapter, LocalStorageAdapter, S3StorageAdapter


@contextmanager
def publication_lock(factory, collection_id):
    from app.persistence.postgres import PostgresStorageRepositoryFactory
    if not isinstance(factory, PostgresStorageRepositoryFactory):
        yield
        return
    with factory.session_factory.begin() as db:
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                   {"key": "erasure/" + collection_id})
        yield


def upload_digest(stream, byte_limit, kind="pdf"):
    import hashlib
    from fastapi import HTTPException
    stream.seek(0, 2)
    size = stream.tell()
    stream.seek(0)
    if size > byte_limit:
        raise HTTPException(413, "Document exceeds upload limit.")
    try:
        check_header(kind, stream.read(4096))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    stream.seek(0)
    digest = hashlib.file_digest(stream, "sha256").hexdigest()
    stream.seek(0)
    return size, digest


def upload_key(workspace_id, collection_id, digest):
    import hashlib
    return "upload_" + hashlib.sha256(f"{workspace_id}/{collection_id}/{digest}".encode()).hexdigest()


def reserve_upload(db, workspace_id, collection_id, document_id):
    """Commit the recovery reference before creating an object. Hold it through registration."""
    from sqlalchemy.orm import Session
    params = dict(ws=workspace_id, cid=collection_id, did=document_id)
    with Session(db.get_bind()) as independent:
        independent.execute(text("INSERT INTO app.upload_reservation(workspace_id,collection_id,document_id) "
                                 "VALUES (:ws,:cid,:did)"), params)
        independent.commit()
    db.execute(text("SELECT document_id FROM app.upload_reservation WHERE document_id=:did FOR UPDATE"),
               params).scalar_one()


def finish_upload(db, document_id):
    db.execute(text("DELETE FROM app.upload_reservation WHERE document_id=:did"), {"did": document_id})


def upload_reference(row):
    ws = BaseStorageAdapter.sanitize_identifier(row["workspace_id"])
    cid = BaseStorageAdapter.sanitize_identifier(row["collection_id"])
    did = row["document_id"]
    suffix = object_name(BaseStorageAdapter.sanitize_identifier(did)) if did else ""
    return f"upload://{ws}/{cid}/{suffix}"


def erase_source(storage, source, exact):
    if isinstance(storage, S3StorageAdapter):
        storage.erase_versions(source, exact=exact)
    elif isinstance(storage, LocalStorageAdapter):
        target = (storage.root_dir / source.removeprefix("upload://")).resolve()
        if storage.root_dir.resolve() not in target.parents:
            raise ValueError("Invalid cleanup path")
        if not exact and target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink(missing_ok=True)
    else:
        raise ValueError("Unsupported storage for erasure verification")


def clean_abandoned_upload(factory):
    from app.storage import get_storage_adapter
    with factory.session_factory.begin() as db:
        row = db.execute(text("SELECT * FROM app.upload_reservation WHERE next_attempt<=now() "
                              "ORDER BY next_attempt FOR UPDATE SKIP LOCKED LIMIT 1")).mappings().first()
        if row:
            try:
                erase_source(get_storage_adapter(), upload_reference(row), True)
            except Exception:
                db.execute(text("UPDATE app.upload_reservation SET next_attempt=now()+interval '5 minutes' "
                                "WHERE document_id=:did"), {"did": row["document_id"]})
            else:
                finish_upload(db, row["document_id"])
        return row is not None


def clean_one(factory):
    from app.retrieval.publisher import IndexPublisher
    with factory.session_factory.begin() as db:
        row = db.execute(text("""
            SELECT workspace_id, collection_id, document_id, sources, attempts FROM app.private_erasure
            WHERE state <> 'complete' AND next_attempt <= now()
            ORDER BY next_attempt FOR UPDATE SKIP LOCKED LIMIT 1
        """)).mappings().first()
        if row is None:
            return False
        cid, did = row["collection_id"], row["document_id"]
        attempt = row["attempts"] + 1
        params = {"cid": cid, "did": did, "attempt": attempt}
        db.execute(text("""
            UPDATE app.private_erasure SET state='processing', attempts=:attempt,
              next_attempt=now()+interval '10 minutes'
            WHERE collection_id=:cid AND document_id=:did
        """), params)
    with factory.session_factory.begin() as db:
        owned = db.execute(text("""
            SELECT 1 FROM app.private_erasure WHERE collection_id=:cid AND document_id=:did
              AND state='processing' AND attempts=:attempt FOR UPDATE
        """), params).scalar()
        if not owned:
            return False
        try:
            settings = get_settings()
            pub = IndexPublisher(factory, settings.indexes_dir, settings.processed_dir, collection_id=cid)
            storage = pub.storage_adapter
            source = upload_reference(row)
            with publication_lock(factory, cid):
                # Fail closed on a legacy reference outside the canonical namespace.
                expected = f"uploads/{row['workspace_id']}/{cid}/"
                for ref in row["sources"]:
                    key = storage.resolve_key(ref) if isinstance(storage, S3StorageAdapter) else ref.replace("upload://", "uploads/", 1)
                    if not key.startswith(expected) or (did and key != expected + object_name(did)):
                        raise ValueError("Legacy source requires scoped reconciliation")
                erase_source(storage, source, bool(did))
                if isinstance(storage, S3StorageAdapter):
                    storage.erase_versions(f"indexes/{cid}/", exact=False)
                folder = pub.collection_dir.resolve()
                if folder.parent != pub.indexes_dir.resolve():
                    raise ValueError("Invalid collection folder")
                if folder.exists():
                    shutil.rmtree(folder)
                if factory.get_document_repository().list_documents(cid):
                    result = pub.build_under_lock()
                    if not result.success:
                        raise RuntimeError("Publication incomplete")
            failure = None
            state = "complete"
        except Exception as err:
            failure = type(err).__name__
            state = "retry"
        db.execute(text("""
            UPDATE app.private_erasure SET state=:state, last_error=:failure,
              next_attempt=now()+interval '1 minute',
              completed_at=CASE WHEN :state='complete' THEN now() END
            WHERE collection_id=:cid AND document_id=:did
        """), {"state": state, "failure": failure, "cid": cid, "did": did})

    return True
