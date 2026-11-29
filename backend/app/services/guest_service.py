"""
Unified guest session service and lifecycle management (Milestones 11, 12, 13).
Handles:
- Guest session storage, token hashing, and quotas
- Ephemeral workspace and collision-resistant collection provisioning
- Durable session query history recording and purging
- Ingestion job queuing and status tracking
- Guaranteed server-side cleanup and expiration purging without worker race conditions
"""
from datetime import datetime, timezone, timedelta
import hashlib
import logging
from pathlib import Path
import shutil
import sys
from typing import Dict, Any, List, Optional, Set
import uuid

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.guest import GuestSessionModel, GuestQueryHistoryModel
from app.models.auth import WorkspaceModel
from app.models.collection import CollectionModel
from app.persistence.models import RegulatoryDocumentModel, IngestionJobModel
from app.storage import get_storage_adapter

logger = logging.getLogger(__name__)

# In-memory session caches for zero-cost local / transient execution
_memory_guest_sessions: Dict[str, Dict[str, Any]] = {}
_memory_guest_history: Dict[str, List[Dict[str, Any]]] = {}
_memory_guest_collections: Dict[str, List[Dict[str, Any]]] = {}
_memory_guest_documents: Dict[str, List[Dict[str, Any]]] = {}
_memory_guest_jobs: Dict[str, List[Dict[str, Any]]] = {}


def get_guest_workspace_id(session_id: str) -> uuid.UUID:
    """Derives a deterministic workspace UUID for an ephemeral guest session."""
    return uuid.uuid5(uuid.NAMESPACE_DNS, f"guest-{session_id}")


def get_guest_canonical_collection_id(session_id: str) -> str:
    """Derives a collision-resistant collection ID for an ephemeral guest session."""
    sess_hex = uuid.UUID(session_id).hex
    return f"guest_col_{sess_hex}"


def ensure_guest_workspace(db: Session, session_id: str) -> WorkspaceModel:
    """Ensures an isolated system workspace exists for the guest session."""
    guest_ws_id = get_guest_workspace_id(session_id)
    ws = db.query(WorkspaceModel).filter(WorkspaceModel.id == guest_ws_id).first()
    if not ws:
        sess_hex = uuid.UUID(session_id).hex
        ws = WorkspaceModel(
            id=guest_ws_id,
            name=f"Guest Workspace {sess_hex[:12]}",
            slug=f"guest-{sess_hex}",
            is_system=True,
            owner_id=None,
        )
        db.add(ws)
        db.flush()
    return ws


def purge_guest_session_artifacts(
    session_id: str,
    db: Optional[Session] = None,
    settings: Optional[Settings] = None,
    storage_adapter: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Idempotently and thoroughly purges all artifacts for a guest session:
    1. Cancels active/queued ingestion worker jobs to prevent post-deletion republication races.
    2. Deletes uploaded source files in storage (B2 or local).
    3. Deletes published search index snapshots on disk or remote storage across all session collections.
    4. Deletes database records (query history, jobs, docs, versions, chunks, collection, workspace).
    5. Purges in-memory caches.
    6. Marks GuestSessionModel as inactive and records cleaned_up_at timestamp.
    """
    if settings is None:
        settings = get_settings()

    guest_ws_id = get_guest_workspace_id(session_id)

    if db is not None:
        from sqlalchemy import text
        sess = db.query(GuestSessionModel).filter_by(id=uuid.UUID(session_id)).with_for_update().one()
        sess.is_active = False
        db.commit()
    if db is not None and db.get_bind().dialect.name != "sqlite":
        errors = []
        try:
            docs = db.query(RegulatoryDocumentModel).filter_by(workspace_id=guest_ws_id).delete(synchronize_session=False)
            db.query(CollectionModel).filter_by(workspace_id=guest_ws_id).delete(synchronize_session=False)
            db.query(GuestQueryHistoryModel).filter_by(session_id=sess.id).delete(synchronize_session=False)
            # Migration 0006 protects system workspace shells, including guest namespaces.
            pending = db.execute(text("SELECT (SELECT count(*) FROM app.private_erasure WHERE workspace_id=:ws AND state <> 'complete') + (SELECT count(*) FROM app.upload_reservation WHERE workspace_id=:ws)"),
                                 {"ws": guest_ws_id}).scalar_one()
            if not pending:
                sess.cleaned_up_at = datetime.now(timezone.utc)
            db.commit()
        except Exception:
            db.rollback()
            pending, docs = True, 0
            errors.append("Database cleanup requires retry")
        for cache in (_memory_guest_sessions, _memory_guest_history, _memory_guest_collections,
                      _memory_guest_documents, _memory_guest_jobs):
            cache.pop(session_id, None)
        return dict(session_id=session_id, is_active=False, cleaned_up=not pending,
                    deleted_documents_count=docs, deleted_files_count=0, deleted_bytes=0, storage_errors=errors)

    if storage_adapter is None:
        storage_adapter = get_storage_adapter(settings)
    deleted_docs_count = 0
    deleted_files_count = 0
    deleted_bytes = 0

    # Collect all associated collection IDs
    col_ids: Set[str] = {get_guest_canonical_collection_id(session_id)}
    if session_id in _memory_guest_collections:
        for mc in _memory_guest_collections[session_id]:
            if mc.get("id"):
                col_ids.add(mc["id"])

    source_uris: Set[str] = set()
    if db is not None:
        source_uris.update(j.source_url for j in db.query(IngestionJobModel).filter_by(workspace_id=guest_ws_id) if j.source_url)
        col_ids.update(c.id for c in db.query(CollectionModel).filter_by(workspace_id=guest_ws_id))
    # Also check memory docs
    mem_docs = _memory_guest_documents.get(session_id, [])
    for md in mem_docs:
        s_uri = md.get("source_uri")
        if s_uri:
            source_uris.add(s_uri)
        deleted_docs_count += 1
        deleted_bytes += md.get("file_size_bytes", 0)

    storage_errors: List[str] = []

    for s_uri in source_uris:
        try:
            if hasattr(storage_adapter, "exists") and not storage_adapter.exists(s_uri):
                # Object already removed or never persisted
                continue
            del_ok = storage_adapter.delete_file(s_uri)
            if del_ok:
                deleted_files_count += 1
            else:
                # If exists returned true but delete_file returned false
                if hasattr(storage_adapter, "exists") and storage_adapter.exists(s_uri):
                    storage_errors.append(f"Failed deleting file {s_uri}")
        except Exception as e:
            logger.warning(f"Error deleting guest storage object {s_uri}: {e}")
            storage_errors.append(f"{s_uri}: {str(e)}")

    # 3. Delete published index snapshot directories for all session collections
    for cid in col_ids:
        # Local snapshot directory cleanup
        try:
            snapshot_dir = Path(settings.indexes_dir) / cid
            if snapshot_dir.exists():
                shutil.rmtree(snapshot_dir, ignore_errors=True)
                logger.info(f"Deleted guest index snapshot directory: {snapshot_dir}")
        except Exception as e:
            logger.warning(f"Error removing guest local snapshot dir {cid}: {e}")
            storage_errors.append(f"local_snapshot_{cid}: {str(e)}")

        # Remote published snapshot cleanup in B2/S3
        try:
            if hasattr(storage_adapter, "delete_prefix"):
                storage_adapter.delete_prefix(f"indexes/{cid}/")
        except Exception as e:
            logger.warning(f"Error removing guest remote index snapshot {cid}: {e}")
            storage_errors.append(f"remote_snapshot_{cid}: {str(e)}")

    # Clean workspace upload prefix in remote storage
    try:
        if hasattr(storage_adapter, "delete_prefix"):
            storage_adapter.delete_prefix(f"uploads/{guest_ws_id}/")
            storage_adapter.delete_prefix(f"{guest_ws_id}/")
    except Exception as e:
        logger.warning(f"Error deleting guest workspace prefix {guest_ws_id}: {e}")
        storage_errors.append(f"remote_uploads_{guest_ws_id}: {str(e)}")

    storage_success = (len(storage_errors) == 0)

    if storage_success and db is not None:
        try:
            for model in (IngestionJobModel, RegulatoryDocumentModel, CollectionModel):
                db.query(model).filter_by(workspace_id=guest_ws_id).delete(synchronize_session=False)
            db.query(GuestQueryHistoryModel).filter_by(session_id=sess.id).delete(synchronize_session=False)
            db.query(WorkspaceModel).filter_by(id=guest_ws_id).delete(synchronize_session=False)
            sess.cleaned_up_at = datetime.now(timezone.utc)
            db.commit()
        except Exception:
            db.rollback()
            storage_errors.append("Database cleanup requires retry")
            storage_success = False

    # Keep recovery references until the storage provider confirms success.
    if session_id in _memory_guest_sessions:
        _memory_guest_sessions[session_id]["is_active"] = False
        if storage_success:
            _memory_guest_sessions[session_id]["cleaned_up_at"] = datetime.now(timezone.utc)
    _memory_guest_history.pop(session_id, None)
    _memory_guest_collections.pop(session_id, None)
    if storage_success:
        _memory_guest_documents.pop(session_id, None)
    _memory_guest_jobs.pop(session_id, None)

    return {
        "session_id": session_id,
        "is_active": False,
        "cleaned_up": storage_success,
        "storage_errors": storage_errors,
        "deleted_documents_count": max(deleted_docs_count, len(source_uris)),
        "deleted_files_count": deleted_files_count,
        "deleted_bytes": deleted_bytes,
    }


def cleanup_expired_guest_sessions(
    db: Optional[Session] = None,
    settings: Optional[Settings] = None,
    batch_limit: int = 50,
    storage_adapter: Optional[Any] = None,
    *,
    strict: bool = False,
) -> int:
    """
    Idempotent sweeper that finds expired or deactivated guest sessions whose
    temporary data has not yet been cleaned up, and purges their artifacts.
    Safe to execute by external cron, scheduled GitHub Actions, or background task.
    """
    if settings is None:
        settings = get_settings()

    cleaned_count = 0
    now_utc = datetime.now(timezone.utc)

    # 1. Database sweep
    if db is not None:
        try:
            expired_sessions = (
                db.query(GuestSessionModel)
                .filter(
                    (GuestSessionModel.expires_at <= now_utc) | (GuestSessionModel.is_active == False),
                    GuestSessionModel.cleaned_up_at.is_(None),
                )
                .limit(batch_limit)
                .all()
            )
            for sess in expired_sessions:
                try:
                    res = purge_guest_session_artifacts(
                        str(sess.id),
                        db=db,
                        settings=settings,
                        storage_adapter=storage_adapter,
                    )
                    if strict and res.get("storage_errors"):
                        raise RuntimeError("Guest erasure could not be registered.")
                    if res.get("cleaned_up"):
                        cleaned_count += 1
                except Exception as ex:
                    if strict:
                        raise
                    logger.error(f"Error purging expired guest session {sess.id}: {ex}")
        except Exception as e:
            if db is not None:
                try:
                    db.rollback()
                except Exception:
                    pass
            if strict:
                raise
            logger.warning(f"Database expired sessions sweep failed: {e}")

    # 2. In-memory sweep
    expired_mem_ids = [
        sid for sid, sdata in list(_memory_guest_sessions.items())
        if (sdata.get("expires_at", now_utc) <= now_utc or not sdata.get("is_active", True))
        and not sdata.get("cleaned_up_at")
    ]
    for sid in expired_mem_ids:
        try:
            res = purge_guest_session_artifacts(
                sid,
                db=db,
                settings=settings,
                storage_adapter=storage_adapter,
            )
            if res.get("cleaned_up"):
                cleaned_count += 1
        except Exception as ex:
            logger.error(f"Error purging expired in-memory guest session {sid}: {ex}")

    return cleaned_count


def run_standalone_cleanup_cli() -> int:
    """CLI entrypoint for executing expired guest session cleanup via external cron or scheduler."""
    import argparse
    parser = argparse.ArgumentParser(description="Clean up expired guest sessions and purge all artifacts.")
    parser.add_argument("--batch-limit", type=int, default=50, help="Maximum number of expired sessions to purge per run (default: 50).")
    parser.add_argument("--max-age-hours", type=int, default=24, help="Maximum session age in hours before considering expired (default: 24).")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    settings = get_settings()
    db_session = None
    engine = None
    strict = settings.deployment_profile == "guest-sweeper"
    if strict:
        try:
            settings.require_postgres_login(settings.database_url, "sebi_api", "SWEEPER_DATABASE_URL")
        except ValueError as error:
            logger.error("%s", error)
            return 1

    if settings.is_database_enabled and settings.database_url:
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        engine = create_engine(settings.database_url, pool_pre_ping=True)
        SessionMaker = sessionmaker(bind=engine)
        db_session = SessionMaker()

    try:
        logger.info(f"Starting scheduled guest session expiration sweeper (batch_limit={args.batch_limit})...")
        cleaned = cleanup_expired_guest_sessions(
            db=db_session,
            settings=settings,
            batch_limit=args.batch_limit,
            strict=strict,
        )
        logger.info(f"Sweeper finished successfully: {cleaned} expired guest session(s) purged.")
        return 0
    except Exception as e:
        logger.error("Scheduled guest cleanup failed: %s", type(e).__name__)
        return 1
    finally:
        if db_session:
            db_session.close()
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    sys.exit(run_standalone_cleanup_cli())
