"""Private read-only research endpoints. Ordinary question answering is independent."""
import logging
from datetime import datetime, timezone
from threading import BoundedSemaphore
from time import monotonic
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.routing import APIRoute
from pydantic import ValidationError
from sqlalchemy import and_, func, or_, select, text, tuple_
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, aliased

from app.api.deps import get_current_guest_session_optional, get_current_user_optional, get_db_session_optional
from app.core.config import Settings, get_settings
from app.core.rate_limiter import get_query_rate_limiter
from app.core.request_work import bounded_request
from app.models.auth import UserModel, WorkspaceMembershipModel
from app.models.collection import CollectionModel
from app.persistence.models import ChunkModel, DocumentVersionModel, RegulatoryDocumentModel
from app.schemas.research import ResearchCatalog, ResearchReferenceCheck, ResearchRequest, ResearchResult, ResearchSource, SourceId
from app.services.guest_service import get_guest_canonical_collection_id


class ResearchRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def limited(request: Request):
            if request.method != "POST":
                return await handler(request)
            body = bytearray()
            async for data in request.stream():
                if len(body) + len(data) > 12000:
                    raise HTTPException(413, "Research request exceeds the size limit.")
                body.extend(data)

            async def receive():
                return {"type": "http.request", "body": bytes(body), "more_body": False}

            return await handler(Request(request.scope, receive))

        return limited


router = APIRouter(prefix="/api/v1/research", tags=["research"], route_class=ResearchRoute)
_research_slot = BoundedSemaphore(1)
_DOC, _VERSION, _CHUNK = RegulatoryDocumentModel, DocumentVersionModel, ChunkModel
_CHUNK_LIMIT = 128
_TEXT_LIMIT = 2000
logger = logging.getLogger(__name__)


def _transient(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


def _setting(settings: Settings) -> None:
    if not settings.research_enabled:
        raise HTTPException(404, "Advanced research is unavailable.")


@router.get("/v1/status")
def research_status(response: Response, settings: Settings = Depends(get_settings)):
    _transient(response)
    return {"enabled": settings.research_enabled, **(
        {"experimental": True} if settings.research_enabled and settings.experimental_research_enabled else {}
    )}


def _scope(db, workspace_id, collection_id, user, guest):
    if not user and not guest:
        raise HTTPException(401, "Sign in or start a guest session.")
    if db is None:
        raise HTTPException(503, "Research sources are temporarily unavailable.")
    if guest and not user:
        expires_at = guest.get("expires_at")
        if expires_at is not None and expires_at <= datetime.now(timezone.utc):
            raise HTTPException(401, "Guest session expired.")
        if (workspace_id not in {None, guest["workspace_id"]} or
                collection_id != get_guest_canonical_collection_id(guest["session_id"])):
            raise HTTPException(404, "Research collection not found.")
        workspace_id = guest["workspace_id"]
    if workspace_id is None:
        raise HTTPException(404, "Research collection not found.")
    db.execute(text("SET LOCAL statement_timeout = '1200ms'"))
    db.execute(text("SET LOCAL lock_timeout = '350ms'"))
    query = select(CollectionModel.id).where(
        CollectionModel.workspace_id == workspace_id, CollectionModel.id == collection_id,
        CollectionModel.is_system.is_(False), CollectionModel.is_public.is_(False),
    )
    if user:
        member = select(WorkspaceMembershipModel.user_id).where(
            WorkspaceMembershipModel.workspace_id == workspace_id, WorkspaceMembershipModel.user_id == user.id,
        )
        query = query.where(member.exists())
    if db.scalar(query.with_for_update(read=True, of=CollectionModel)) is None:
        raise HTTPException(404, "Research collection not found.")
    return workspace_id


def _sources(workspace, collection):
    other = aliased(_VERSION)
    latest = ~select(other.id).where(other.document_id == _VERSION.document_id,
                                     other.version_number > _VERSION.version_number,
                                     other.extraction_status == "indexed").exists()
    return (select(_DOC.id.label("document_id"), _VERSION.id.label("version_id"),
                   func.left(_DOC.title, 240).label("title"), _VERSION.version_number, latest.label("is_latest"),
                   _VERSION.issue_date, _VERSION.effective_date, _VERSION.sha256)
            .join(_VERSION, _VERSION.document_id == _DOC.id)
            .where(_DOC.workspace_id == workspace, _DOC.collection_id == collection, _VERSION.extraction_status == "indexed"))


@router.get("/v1/sources", response_model=ResearchCatalog)
@bounded_request
def research_sources(
    collection_id: SourceId, response: Response, workspace_id: UUID | None = None,
    offset: int = Query(0, ge=0, le=2000),
    db: Session | None = Depends(get_db_session_optional),
    user: UserModel | None = Depends(get_current_user_optional),
    guest: dict[str, Any] | None = Depends(get_current_guest_session_optional),
    settings: Settings = Depends(get_settings),
):
    _setting(settings)
    _transient(response)
    try:
        workspace = _scope(db, workspace_id, collection_id, user, guest)
        rows = db.execute(_sources(workspace, collection_id).order_by(_DOC.id, _VERSION.version_number.desc())
                          .offset(offset).limit(41)).mappings().all()
        return ResearchCatalog(sources=[ResearchSource(**row) for row in rows[:40]], more=len(rows) > 40)
    except DBAPIError:
        raise HTTPException(503, "Research sources are temporarily unavailable.", headers={"Retry-After": "3"}) from None


def _resolve(db, workspace, request, *, historical):
    catalog = _sources(workspace, request.collection_id).subquery()
    if not request.sources:
        rows = db.execute(select(catalog).where(catalog.c.is_latest)
                          .order_by(catalog.c.document_id).limit(5)).mappings().all()
        if len(rows) > 4:
            raise HTTPException(422, "Choose up to four documents for Advanced Research. Quick Ask can search the whole collection.")
        if not rows:
            raise HTTPException(409, "No documents are ready for research in this collection.")
        return [ResearchSource(**row) for row in rows]
    current_ids = [item.document_id for item in request.sources if item.version_id is None]
    pinned = [(item.document_id, item.version_id) for item in request.sources if item.version_id is not None]
    matches = []
    if current_ids:
        matches.append(and_(catalog.c.document_id.in_(current_ids), catalog.c.is_latest))
    if pinned:
        matches.append(tuple_(catalog.c.document_id, catalog.c.version_id).in_(pinned))
    query = select(catalog).where(or_(*matches))
    if not historical:
        query = query.where(catalog.c.is_latest)
    rows = db.execute(query).mappings().all()
    by_pair = {(row["document_id"], row["version_id"]): row for row in rows}
    latest = {row["document_id"]: row for row in rows if row["is_latest"]}
    selected = []
    for item in request.sources:
        row = latest.get(item.document_id) if item.version_id is None else by_pair.get((item.document_id, item.version_id))
        if row is None:
            raise HTTPException(404, "One or more research sources are unavailable.")
        selected.append(ResearchSource(**row))
    if len({source.version_id for source in selected}) != len(selected):
        raise HTTPException(422, "Select each document version once.")
    return selected


def _read_document(db, workspace, collection, source, *, experimental=False):
    from app.research.evidence import ResearchDocument
    from app.schemas.document import ChunkRecord
    from app.schemas.source_locator import SourceLocator

    metadata = _CHUNK.metadata_json
    region_columns = [metadata["structure"]["image_bbox"].label("figure_bbox")] if experimental else []
    query = (select(_CHUNK.id, _CHUNK.chunk_index, func.left(_CHUNK.text, _TEXT_LIMIT + 1).label("excerpt"),
                    _CHUNK.pdf_page_start, _CHUNK.pdf_page_end, _CHUNK.is_ocr, _CHUNK.chunk_type,
                    metadata["extraction_schema"].label("extraction_schema"),
                    metadata["section_heading"].label("section_heading"), metadata["section_index"].label("section_index"),
                    metadata["element_type"].label("element_type"), metadata["source_locator"].label("source_locator"),
                    *region_columns)
             .join(_VERSION, _VERSION.id == _CHUNK.version_id)
             .join(_DOC, _DOC.id == _VERSION.document_id)
             .where(_VERSION.id == source.version_id, _DOC.id == source.document_id,
                    _DOC.workspace_id == workspace, _DOC.collection_id == collection, _VERSION.extraction_status == "indexed")
             .order_by(_CHUNK.chunk_index).limit(_CHUNK_LIMIT + 1))
    rows = db.execute(query).mappings().all()
    chunks = []
    truncated = len(rows) > _CHUNK_LIMIT
    for row in rows[:_CHUNK_LIMIT]:
        clipped = len(row["excerpt"]) > _TEXT_LIMIT
        truncated |= clipped
        info = {key: row[key] for key in ("extraction_schema", "section_heading", "section_index",
                                          "element_type", "source_locator", "chunk_index") if row[key] is not None}
        if experimental and row["figure_bbox"] is not None:
            info["figure_bbox"] = row["figure_bbox"]
        try:
            if "source_locator" in info:
                SourceLocator.model_validate(info["source_locator"])
            elif info.get("extraction_schema") == "structure_v1":
                truncated = True
                continue
            chunks.append(ChunkRecord(chunk_id=row["id"], document_id=source.document_id, collection_id=collection,
                                      text=row["excerpt"][:_TEXT_LIMIT], page_start=row["pdf_page_start"],
                                      page_end=row["pdf_page_end"], is_ocr=row["is_ocr"], chunk_type=row["chunk_type"],
                                      metadata={**info, "research_clipped": clipped}))
        except ValidationError:
            truncated = True
    return ResearchDocument(source, tuple(chunks), truncated)


@router.post("/v1", response_model=ResearchResult)
@bounded_request
def research(
    request: ResearchRequest, http_request: Request, response: Response,
    db: Session | None = Depends(get_db_session_optional),
    user: UserModel | None = Depends(get_current_user_optional),
    guest: dict[str, Any] | None = Depends(get_current_guest_session_optional),
    settings: Settings = Depends(get_settings),
):
    _setting(settings)
    _transient(response)
    experimental = request.mode == "experimental"
    if experimental and not settings.experimental_research_enabled:
        raise HTTPException(404, "Experimental research is unavailable.")
    get_query_rate_limiter().check_rate_limit(http_request)
    if not _research_slot.acquire(blocking=False):
        raise HTTPException(503, "Research is busy. Retry shortly.", headers={"Retry-After": "3"})
    try:
        from app.research.engine import execute_research
        from app.research.evidence import ResearchDocument
        from app.research.planning import research_plan

        started = monotonic()
        workspace = _scope(db, request.workspace_id, request.collection_id, user, guest)
        mode, _, _ = research_plan(request)
        historical = mode in {"version_comparison", "contradictions"}
        sources = _resolve(db, workspace, request, historical=historical)
        scoped = request.model_copy(update={"workspace_id": workspace})
        documents = []
        for source in sources:
            if monotonic() >= started + request.budget.time_ms / 1000:
                documents.append(ResearchDocument(source, (), truncated=True))
                continue
            documents.append(_read_document(db, workspace, request.collection_id, source, experimental=experimental))
        result = execute_research(scoped, documents, started=started)
        _scope(db, workspace, request.collection_id, user, guest)
        if [src.version_id for src in _resolve(db, workspace, request, historical=historical)] != [src.version_id for src in sources]:
            raise HTTPException(409, "A selected source changed. Run the research again.")
        logger.info("event=research_complete mode=%s status=%s duration_ms=%.1f sources=%d evidence=%d",
                    mode, result.status, (monotonic() - started) * 1000, len(sources), len(result.evidence))
        return result
    except DBAPIError:
        raise HTTPException(503, "Research sources are temporarily unavailable.", headers={"Retry-After": "3"}) from None
    finally:
        _research_slot.release()


@router.post("/v1/validate")
@bounded_request
def validate_research_sources(
    request: ResearchReferenceCheck, response: Response,
    db: Session | None = Depends(get_db_session_optional),
    user: UserModel | None = Depends(get_current_user_optional),
    guest: dict[str, Any] | None = Depends(get_current_guest_session_optional),
    settings: Settings = Depends(get_settings),
):
    _setting(settings)
    _transient(response)
    try:
        workspace = _scope(db, request.workspace_id, request.collection_id, user, guest)
        _resolve(db, workspace, request, historical=request.historical)
        return {"valid": True}
    except DBAPIError:
        raise HTTPException(503, "Source validation is temporarily unavailable.", headers={"Retry-After": "3"}) from None
