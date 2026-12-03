"""Delete account data atomically and retry external identity removal."""
import asyncio
from datetime import datetime, timedelta, timezone
import logging
from threading import Event

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.firebase import delete_firebase_identity
from app.models.auth import FirebaseAccountDeletionModel, UserModel, WorkspaceModel
from app.models.collection import CollectionModel
from app.models.query_history import QueryHistoryModel
from app.persistence.models import RegulatoryDocumentModel

logger = logging.getLogger(__name__)
identity_cleanup_requested = Event()


def erase_account(db: Session, user: UserModel) -> bool:
    """Delete the account and owned workspaces. Collection triggers queue physical erasure."""
    user_id = user.id
    workspace_ids = db.scalars(
        select(WorkspaceModel.id)
        .where(WorkspaceModel.owner_id == user_id, WorkspaceModel.is_system.is_(False))
        .order_by(WorkspaceModel.id)
        .with_for_update()
    ).all()
    owned_collections = select(CollectionModel.id).where(CollectionModel.workspace_id.in_(workspace_ids))
    collection_ids = db.scalars(owned_collections.order_by(CollectionModel.id).with_for_update()).all()

    # History in other workspaces belongs to the account holder. Content in
    # those workspaces stays with their owners.
    db.execute(delete(QueryHistoryModel).where(
        (QueryHistoryModel.user_id == user_id) | QueryHistoryModel.workspace_id.in_(workspace_ids)
    ))
    if collection_ids:
        db.execute(delete(RegulatoryDocumentModel).where(
            RegulatoryDocumentModel.workspace_id.in_(workspace_ids),
            RegulatoryDocumentModel.collection_id.in_(collection_ids),
        ))
        db.execute(delete(CollectionModel).where(
            CollectionModel.workspace_id.in_(workspace_ids), CollectionModel.id.in_(collection_ids)
        ))
    db.execute(delete(WorkspaceModel).where(WorkspaceModel.id.in_(workspace_ids)))
    if user.firebase_uid:
        db.add(FirebaseAccountDeletionModel(firebase_uid=user.firebase_uid))
    db.execute(delete(UserModel).where(UserModel.id == user_id))
    db.commit()
    return bool(collection_ids)


def finish_firebase_deletion(db: Session, uid: str | None = None) -> bool:
    """Delete one Firebase identity. Keep the retry reference until Firebase confirms."""
    now = datetime.now(timezone.utc)
    due = select(FirebaseAccountDeletionModel).where(FirebaseAccountDeletionModel.next_attempt_at <= now)
    if uid is not None:
        due = due.where(FirebaseAccountDeletionModel.firebase_uid == uid)
    pending = db.scalar(due.order_by(FirebaseAccountDeletionModel.next_attempt_at).limit(1)
                        .with_for_update(skip_locked=True))
    if pending is None:
        return False
    try:
        delete_firebase_identity(pending.firebase_uid)
    except Exception as exc:
        logger.warning("Firebase account deletion will be retried (%s)", type(exc).__name__)
        pending.next_attempt_at = now + timedelta(minutes=2)
        db.commit()
        return False
    db.delete(pending)
    db.commit()
    return True


def _retry_identity_deletions(settings: Settings) -> None:
    from app.persistence.postgres import get_api_repository_factory

    with get_api_repository_factory(settings).session_factory() as db:
        for _ in range(5):
            if not finish_firebase_deletion(db):
                break
        if db.scalar(select(FirebaseAccountDeletionModel.firebase_uid).limit(1)) is not None:
            identity_cleanup_requested.set()


async def run_identity_cleanup(settings: Settings) -> None:
    # Recover pending deletions on startup. Avoid database polling when idle.
    identity_cleanup_requested.set()
    while True:
        if identity_cleanup_requested.is_set():
            identity_cleanup_requested.clear()
            try:
                await asyncio.to_thread(_retry_identity_deletions, settings)
            except Exception as exc:
                logger.warning("Firebase deletion retry unavailable (%s)", type(exc).__name__)
                identity_cleanup_requested.set()
        await asyncio.sleep(60)
