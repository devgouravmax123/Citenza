"""
Query API router implementing POST /api/v1/query.
"""
from typing import Optional, Set, List, Dict, Any
import logging
from threading import Lock
from time import monotonic
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.schemas.query import QueryRequest, QueryResponse
from app.schemas.safety_gate import (
    AnswerDisposition,
    CandidateExcerptDraft,
    ExcerptDraftPayload,
    SafetyGateResponse,
    ValidatedExcerptItem,
)
from app.retrieval.service import RetrievalService
from app.retrieval.snapshot_store import SnapshotIntegrityError
from app.retrieval.document_intent import definition_setting, definition_topic, document_focus
from app.retrieval.query_plan import has_equivalent_timing_evidence, plan_query
from app.retrieval.service import OverviewScopeError
from app.persistence.postgres import PostgresStorageRepositoryFactory, get_api_repository_factory
from app.grounding.safety_gate import AnswerSafetyGate
from app.grounding.validator import CitationValidator
from app.synthesis.service import ExtractiveOverviewProvider, SynthesisService, get_synthesis_service
from app.synthesis.verifier import requests_instruction_override
from app.core.rate_limiter import get_query_rate_limiter

from app.grounding.classifier import QueryIntent, classify_query_intent
from app.grounding.relevance import filter_relevant_candidates, RelevanceDecisionCode
from app.grounding.scope import evaluate_query_collection_scope, ScopeMatchStatus
from app.core.request_work import bounded_request
from app.core.config import Settings, get_settings
from app.ingestion.collection_registry import CollectionRegistry, UnknownCollectionError
from app.schemas.manifest import (
    CollectionManifest,
    CollectionStatus,
    CollectionSummary,
    GroundingPolicyDeclaration,
    GroundingPolicyType,
)
from app.schemas.document import resolve_collection_identity
from app.api.deps import get_db_session_optional, get_current_user_optional, get_current_guest_session_optional
from app.models.auth import UserModel, WorkspaceMembershipModel
from app.models.collection import CollectionModel
from app.models.query_history import QueryHistoryModel
from app.persistence.models import IngestionJobModel, RegulatoryDocumentModel
from sqlalchemy.orm import Session
from sqlalchemy import func

def _indexing_message(db, collection, name):
    statuses = {
        row[0] for row in db.query(IngestionJobModel.status).filter_by(
            workspace_id=collection.workspace_id, collection_id=collection.id,
        ).all()
    }
    if "processing" in statuses:
        return f"Documents in {name} are being indexed. You can ask questions when a document is ready."
    if "queued" in statuses:
        return f"Documents in {name} are queued for indexing. You can ask questions when a document is ready."
    if "failed" in statuses:
        return f"Indexing failed in {name}. Open Collections & Documents to check the upload."
    return f"No indexed documents in {name}. Upload a PDF in Collections & Documents to start."

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["query"])

# Service singletons (lazy-loaded or dependency-injected)
_retrieval_service: Optional[RetrievalService] = None
_safety_gate: Optional[AnswerSafetyGate] = None
_collection_registry: Optional[CollectionRegistry] = None


def get_collection_registry(settings: Settings = Depends(get_settings)) -> CollectionRegistry:
    """Dependency provider for the shared CollectionRegistry instance."""
    global _collection_registry
    if not isinstance(settings, Settings):
        settings = get_settings()
    if (
        _collection_registry is None
        or str(_collection_registry.indexes_dir) != settings.indexes_dir
    ):
        _collection_registry = CollectionRegistry(
            manifests_dir="data/manifests",
            indexes_dir=settings.indexes_dir,
        )
    return _collection_registry


_retrieval_init_lock = Lock()


def get_retrieval_service(settings: Settings = Depends(get_settings)) -> RetrievalService:
    """Dependency provider for the shared RetrievalService instance."""
    global _retrieval_service
    if not isinstance(settings, Settings):
        settings = get_settings()
    with _retrieval_init_lock:
        if (
            _retrieval_service is None
            or str(_retrieval_service.processed_dir) != settings.processed_dir
            or str(_retrieval_service.indexes_dir) != settings.indexes_dir
            or _retrieval_service.retrieval_mode != settings.retrieval_mode.strip().lower()
            or _retrieval_service.retrieval_strategy != settings.retrieval_strategy
            or _retrieval_service.dense_backend != settings.dense_backend
        ):
            service = RetrievalService(
                processed_dir=settings.processed_dir,
                indexes_dir=settings.indexes_dir,
                retrieval_mode=settings.retrieval_mode,
                retrieval_strategy=settings.retrieval_strategy,
                dense_backend=settings.dense_backend,
                repository_factory=get_api_repository_factory(settings) if settings.is_database_enabled else None,
            )
            if settings.deployment_profile != "render-free":
                service.load_and_index_corpus()
                service.load_and_index_dense()
            _retrieval_service = service
        return _retrieval_service


def get_safety_gate(
    settings: Settings = Depends(get_settings),
    retrieval_service: Optional[RetrievalService] = Depends(get_retrieval_service),
) -> AnswerSafetyGate:
    """Dependency provider for the shared AnswerSafetyGate instance."""
    global _safety_gate
    retrieval = retrieval_service if retrieval_service is not None else get_retrieval_service()
    # Check if safety gate cache needs initialization or refresh
    expected_chunks = len(retrieval.chunks) if retrieval else 0
    current_validator_chunks = (
        len(_safety_gate.validator.corpus_chunks)
        if _safety_gate and _safety_gate.validator and _safety_gate.validator.corpus_chunks
        else 0
    )
    if (
        _safety_gate is None
        or str(_safety_gate.processed_dir) != settings.processed_dir
        or (_safety_gate.retrieval_service is not retrieval)
        or (expected_chunks > 0 and current_validator_chunks == 0)
    ):
        corpus_chunks = {c.chunk_id: c for c in retrieval.chunks} if retrieval and retrieval.chunks else None
        corpus_docs = retrieval.documents if retrieval and retrieval.documents else None
        validator = CitationValidator(
            processed_dir=settings.processed_dir,
            corpus_chunks=corpus_chunks,
            corpus_documents=corpus_docs,
        )
        _safety_gate = AnswerSafetyGate(
            processed_dir=settings.processed_dir,
            validator=validator,
            retrieval_service=retrieval,
        )
    return _safety_gate


from app.schemas.retrieval import RetrievalFilter


def build_response_narrative(
    disposition: AnswerDisposition,
    verified_excerpts: List[ValidatedExcerptItem],
    historical_superseded_excerpts: List[ValidatedExcerptItem],
    include_superseded: bool,
    intent: Optional[QueryIntent] = None,
    domain: Optional[str] = None,
    candidate_count: Optional[int] = None,
    abstention_reason: Optional[str] = None,
    collection_name: Optional[str] = None,
    policy: Optional[GroundingPolicyDeclaration] = None,
) -> str:
    """
    Constructs a deterministic, accurate summary narrative matching the exact visible returned excerpts.
    Respects collection identity and grounding policy type.
    """
    is_general_static = policy is not None and policy.policy_type == GroundingPolicyType.GENERAL_STATIC
    if collection_name:
        corpus_label = collection_name
    elif domain:
        corpus_label = f"{domain} corpus"
    else:
        corpus_label = "document collection"

    if disposition == AnswerDisposition.CONTROLLED_ABSTENTION:
        if intent == QueryIntent.OUT_OF_SCOPE_OR_UNESTABLISHED:
            return f"Controlled Abstention: The query is outside the demonstrated scope of {corpus_label}."
        if len(historical_superseded_excerpts) > 0 and not verified_excerpts:
            return (
                f"Controlled Abstention: All relevant excerpts in {corpus_label} for this query "
                "are SUPERSEDED by subsequent updates."
            )
        if candidate_count is not None and candidate_count > 0 and not verified_excerpts:
            return (
                f"Controlled Abstention: Candidate passages were retrieved from {corpus_label}, "
                "but failed server-side safety and quotation verification."
            )
        return f"Controlled Abstention: Zero candidate passages found in {corpus_label} for this query."

    if disposition == AnswerDisposition.REJECTED_UNSAFE:
        return "Draft payload rejected: malformed structure, unexpected fields, or duplicate excerpt IDs."

    # For verified/qualified responses:
    v_count = len(verified_excerpts)
    s_count = len(historical_superseded_excerpts)

    if is_general_static:
        return f"Verified Excerpts: {v_count} excerpt(s) verified against authoritative {corpus_label}."

    if disposition == AnswerDisposition.VERIFIED_HISTORICAL_EXCERPTS:
        if include_superseded and s_count > 0:
            return (
                f"Verified Historical Excerpts: {v_count} active excerpt(s) with fully resolved graph status, "
                f"plus {s_count} separated historical superseded excerpt(s)."
            )
        return (
            f"Verified Historical Excerpts: {v_count} excerpt(s) verified against authoritative {corpus_label} "
            f"with fully resolved graph status."
        )

    # QUALIFIED_HISTORICAL_EXCERPTS
    if v_count > 0:
        if include_superseded and s_count > 0:
            return (
                f"Qualified Historical Excerpts: {v_count} excerpt(s) verified as authentic text from {corpus_label} "
                f"(with {s_count} separated historical superseded excerpt(s)). Provisions with UNRESOLVED status reflect historical "
                f"circular content; active legal currency is not independently established beyond the pilot."
            )
        return (
            f"Qualified Historical Excerpts: {v_count} excerpt(s) verified as authentic text from {corpus_label}. "
            f"Provisions with UNRESOLVED status reflect historical circular content; active legal currency "
            f"is not independently established beyond the pilot."
        )
    elif s_count > 0:
        return (
            f"Historical Excerpts: {s_count} excerpt(s) verified from earlier circulars, "
            f"which are superseded in the current framework."
        )

    return "Controlled Abstention: No verified excerpts returned."


@router.get(
    "/collections",
    response_model=List[CollectionSummary],
    status_code=status.HTTP_200_OK,
    summary="List available queryable document collections",
    description="Returns discovery metadata for enabled collections that have an active published snapshot.",
)
def list_available_collections(
    collection_registry: Optional[CollectionRegistry] = Depends(get_collection_registry),
    retrieval_service: Optional[RetrievalService] = Depends(get_retrieval_service),
) -> List[CollectionSummary]:
    """
    Returns public discovery summaries for registered collections.
    Strictly filters to collections that are enabled AND have an active, verified published snapshot.
    """
    if get_settings().deployment_profile == "render-free":
        return []
    if collection_registry is None or not hasattr(collection_registry, "list_collections"):
        collection_registry = get_collection_registry()
    if retrieval_service is None or not hasattr(retrieval_service, "get_active_snapshot_dir"):
        retrieval_service = get_retrieval_service()

    summaries: List[CollectionSummary] = []
    # Deterministic alphabetical iteration over registered collections
    for manifest in collection_registry.list_collections():
        cid = manifest.collection_id
        status_val = collection_registry.get_collection_status(cid)
        # Exclude disabled or unpublished collections
        if status_val != CollectionStatus.ACTIVE or not manifest.enabled:
            continue

        # Double-check usable published snapshot directory via retrieval_service
        snap_dir = retrieval_service.get_active_snapshot_dir(cid)
        if snap_dir is None or not snap_dir.exists():
            continue

        summaries.append(
            CollectionSummary(
                collection_id=cid,
                name=manifest.name,
                description=manifest.description,
                domain=manifest.domain,
                regulator=manifest.regulator,
                policy_type=manifest.policy.policy_type,
                status=CollectionStatus.ACTIVE,
            )
        )

    return summaries


@router.post(
    "/query",
    response_model=QueryResponse,
    status_code=status.HTTP_200_OK,
    summary="Query document collections with deterministic grounding",
    description=(
        "Executes hybrid retrieval over the authorized collection, "
        "verifies excerpts through the AnswerSafetyGate, and returns grounded excerpts or controlled abstention."
    ),
)
@bounded_request
def query_documents(
    request: QueryRequest,
    http_request: Request,
    retrieval_service: Optional[RetrievalService] = Depends(get_retrieval_service),
    safety_gate: Optional[AnswerSafetyGate] = Depends(get_safety_gate),
    synthesis_service: Optional[SynthesisService] = Depends(get_synthesis_service),
    collection_registry: Optional[CollectionRegistry] = Depends(get_collection_registry),
    current_user: Optional[UserModel] = Depends(get_current_user_optional),
    guest_session: Optional[Dict[str, Any]] = Depends(get_current_guest_session_optional),
    db: Optional[Session] = Depends(get_db_session_optional),
) -> QueryResponse | JSONResponse:
    # Phase 10.1.20: Enforce in-memory sliding-window rate limit on public query endpoint
    limiter = get_query_rate_limiter()
    limiter.check_rate_limit(http_request)

    if retrieval_service is None or not hasattr(retrieval_service, "search_hybrid"):
        retrieval_service = get_retrieval_service()
    if safety_gate is None or not hasattr(safety_gate, "evaluate_draft"):
        safety_gate = get_safety_gate()
    if synthesis_service is None or not hasattr(synthesis_service, "synthesize_answer"):
        synthesis_service = get_synthesis_service()
    if collection_registry is None or not hasattr(collection_registry, "has_collection"):
        collection_registry = get_collection_registry()

    # Step 1 & 2: Authoritative Collection & Multi-Tenant Authorization Resolution
    if not request.collection_id or not request.collection_id.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A valid collection_id must be specified.",
        )
    requested_cid = request.collection_id.strip()

    # Enforce database catalog check first to determine multi-tenant ownership
    db_col = None
    if db is not None:
        try:
            db_col = (
                db.query(CollectionModel)
                .filter(func.lower(CollectionModel.id) == requested_cid.lower())
                .with_for_update(read=True)
                .first()
            )
        except Exception as e:
            try:
                db.rollback()
            except Exception:
                pass
            raise HTTPException(503, "Collection authorization is temporarily unavailable.") from None

    settings = get_settings()
    workspace_only = settings.deployment_profile == "render-free"
    if workspace_only and (db_col is None or db_col.is_public or db_col.is_system):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found.")

    # Internal system collection: system_legacy_jobs is strictly unavailable for queries
    if requested_cid.lower() == "system_legacy_jobs" or (db_col and db_col.id == "system_legacy_jobs"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Collection not found.",
        )

    # If collection is known in the DB as private (not public / not system), authorize strictly
    if db_col and (not db_col.is_public and not db_col.is_system):
        if current_user is not None:
            # Check active workspace membership for current_user
            membership = (
                db.query(WorkspaceMembershipModel)
                .filter(
                    WorkspaceMembershipModel.workspace_id == db_col.workspace_id,
                    WorkspaceMembershipModel.user_id == current_user.id,
                )
                .first()
            )
            if not membership:
                logger.warning(
                    f"Unauthorized private collection query attempt: user={current_user.id} col={db_col.id} ws={db_col.workspace_id}"
                )
                # Generic 404 to eliminate tenant enumeration
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Collection not found.",
                )
        elif guest_session is not None:
            # Verify collection belongs to this guest session's workspace
            if db_col.workspace_id != guest_session.get("workspace_id"):
                logger.warning(
                    f"Unauthorized guest collection query attempt: session={guest_session.get('session_id')} col={db_col.id} ws={db_col.workspace_id}"
                )
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Collection not found.",
                )
        else:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required to access private collection.",
                headers={"WWW-Authenticate": "Bearer"},
            )

    # In-memory mode guest collection authorization check
    if db is None and requested_cid.startswith("guest_col_"):
        if guest_session is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required to access guest collection.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        from app.services.guest_service import get_guest_canonical_collection_id
        expected_cid = get_guest_canonical_collection_id(guest_session["session_id"])
        if requested_cid != expected_cid:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Collection not found.",
            )

    grounding_policy: Optional[GroundingPolicyDeclaration] = None

    # Check declarative collection registry for manifest & published snapshot existence
    if workspace_only or not collection_registry.has_collection(requested_cid):
        if db_col is not None:
            if workspace_only and retrieval_service.get_active_snapshot_dir(db_col.id) is None:
                raise HTTPException(409, _indexing_message(db, db_col, db_col.name))
            has_data = False
            if hasattr(retrieval_service, "has_collection_data"):
                has_data = retrieval_service.has_collection_data(requested_cid)
            else:
                snap_dir = retrieval_service.get_active_snapshot_dir(requested_cid)
                has_data = snap_dir is not None and snap_dir.exists()

            if not has_data:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"No documents in {db_col.name} are indexed yet.",
                )
            if db_col.enforce_regulatory_graph:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Collection '{requested_cid}' requires a registered regulatory grounding policy.",
                )
            grounding_policy = GroundingPolicyDeclaration(
                policy_type=GroundingPolicyType.GENERAL_STATIC,
                enforce_regulatory_graph=False,
            )
            collection_manifest = CollectionManifest(
                collection_id=db_col.id,
                name=db_col.name,
                description=db_col.description or f"Private collection {db_col.name}",
                domain="GENERAL",
                regulator="INTERNAL",
                policy=grounding_policy,
                enabled=True,
            )
            collection_name = db_col.name
        else:
            # If it's not in the registry and not in DB, fail closed with 404
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Collection '{requested_cid}' is not registered.",
            )
    else:
        coll_status = collection_registry.get_collection_status(requested_cid)
        if coll_status == CollectionStatus.DISABLED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Collection '{requested_cid}' is disabled.",
            )
        if coll_status == CollectionStatus.UNPUBLISHED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Collection '{requested_cid}' is unpublished; no active published index snapshot was found.",
            )
        try:
            collection_manifest = collection_registry.get_collection(requested_cid)
            collection_name = collection_manifest.name if collection_manifest else requested_cid
        except Exception:
            collection_manifest = None
            collection_name = requested_cid

    resolved_cid = requested_cid

    # Phase 2.2B.2: Authoritatively resolve collection's grounding policy from validated manifest
    if grounding_policy is None:
        try:
            grounding_policy = collection_registry.get_grounding_policy(resolved_cid)
        except Exception as e:
            logger.error(f"Failed to resolve grounding policy for collection '{resolved_cid}': {str(e)}")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Collection '{resolved_cid}' has an invalid or unresolvable grounding policy.",
            )

    if grounding_policy is None or not hasattr(grounding_policy, "policy_type"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Collection '{resolved_cid}' declares an unsupported or invalid grounding policy.",
        )

    # Define collection-aware scope notice based on authoritative policy
    collection_scope_notice = (
        f"Verified document collection: excerpts verified verbatim from {collection_name}."
    )

    query = request.query.strip()
    if requests_instruction_override(query):
        reason = "Ask a question about the indexed documents."
        return QueryResponse(query=query, disposition=AnswerDisposition.CONTROLLED_ABSTENTION,
                             technical_validation_passed=True, summary_narrative=reason, abstention_reason=reason,
                             pilot_corpus_scope_limitation=collection_scope_notice, synthesis_status="ABSTAINED")
    document_plan = plan_query(query)
    private_general_collection = (
        db_col is not None and not db_col.is_system and not db_col.is_public
        and grounding_policy.policy_type == GroundingPolicyType.GENERAL_STATIC
    )
    selected_ids = request.selected_document_ids
    if request.document_ids and db_col is not None and not db_col.is_public and not db_col.is_system:
        matching_ids = {row[0] for row in db.query(RegulatoryDocumentModel.id).filter(
            RegulatoryDocumentModel.workspace_id == db_col.workspace_id,
            RegulatoryDocumentModel.collection_id == resolved_cid,
            RegulatoryDocumentModel.id.in_(selected_ids),
        ).all()}
        if matching_ids != selected_ids:
            raise HTTPException(404, "One or more selected documents are unavailable in this collection.")
    expand_query = private_general_collection and (document_plan.wide or bool(document_plan.aliases))
    plan = document_plan if settings.retrieval_strategy == "adaptive" or expand_query else None
    if plan and plan.intent == "ambiguous" and grounding_policy.policy_type == GroundingPolicyType.GENERAL_STATIC:
        raise HTTPException(400, 'Specify the document or topic, or ask for a collection overview.')
    overview = private_general_collection and document_plan.intent == "summary"
    topic = definition_topic(query) if private_general_collection and document_plan.intent == "definition" else ()
    top_k = request.top_k
    include_superseded = request.include_superseded

    # Construct optional multi-domain retrieval filter
    filters = None
    if any([request.domain, selected_ids, request.start_date, request.end_date, request.regulator]):
        filters = RetrievalFilter(
            regulator=request.regulator,
            domain=request.domain,
            document_id=request.document_id,
            document_ids=frozenset(request.document_ids),
            start_date=request.start_date,
            end_date=request.end_date,
        )

    # 1. Execute server-side hybrid retrieval with collection dispatch
    factory = getattr(retrieval_service, "repository_factory", None)
    shares_request_db = (db is not None and isinstance(factory, PostgresStorageRepositoryFactory)
                         and db.get_bind() is factory.engine)
    request_connection = {"db": db} if shares_request_db else {}
    search_options = {"expand_query": True} if expand_query and isinstance(retrieval_service, RetrievalService) else {}
    retrieval_started = monotonic()
    try:
        definition = retrieval_service.search_definition(
            query, topic, resolved_cid, top_k, filters, **request_connection,
        ) if topic and isinstance(retrieval_service, RetrievalService) else None
        matched_definition = bool(definition and definition.results)
        if matched_definition:
            retrieval_response = definition
        elif overview:
            retrieval_response = retrieval_service.search_overview(query, resolved_cid, top_k, filters, **request_connection)
        else:
            retrieval_response = retrieval_service.search_hybrid(
                query=query,
                top_k=(36 if plan.wide else 24) if plan else 50,
                candidate_k=50,
                rrf_k=60,
                filters=filters,
                collection_id=resolved_cid,
                **request_connection, **search_options,
            )
    except OverviewScopeError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc), "code": "document_scope_required"})
    except SnapshotIntegrityError:
        raise
    except Exception as e:
        logger.error("event=retrieval_failed exception_type=%s", type(e).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An internal error occurred while searching the collection index.",
        )

    logger.info("event=retrieval_complete duration_ms=%.1f candidates=%d overview=%s",
                (monotonic() - retrieval_started) * 1000, len(retrieval_response.results), overview)

    # 2. Filter candidates through relevance safeguards
    if overview or matched_definition:
        relevant_results, intent, assessments = retrieval_response.results, QueryIntent.GENERAL_REQUIREMENT, []
    else:
        relevant_results, intent, assessments = filter_relevant_candidates(
            query=query,
            candidates=retrieval_response.results,
            policy_type=grounding_policy.policy_type,
        )
        if plan and grounding_policy.policy_type == GroundingPolicyType.GENERAL_STATIC:
            covered = {}
            for part in plan.parts:
                matches, _, _ = filter_relevant_candidates(part, retrieval_response.results, grounding_policy.policy_type)
                if matches:
                    covered.setdefault(matches[0].chunk_id, matches[0])
            for item in relevant_results:
                covered.setdefault(item.chunk_id, item)
            if not covered:
                for item in retrieval_response.results:
                    if has_equivalent_timing_evidence(plan, item.text):
                        covered[item.chunk_id] = item
            relevant_results = list(covered.values())

    # Enforce strict collection ownership on retrieved candidates before evidence assembly
    isolated_relevant_results = []
    service_chunks = None
    if hasattr(retrieval_service, "get_chunks"):
        try:
            res = retrieval_service.get_chunks(resolved_cid)
            if isinstance(res, list):
                service_chunks = res
        except Exception:
            service_chunks = None
    if not isinstance(service_chunks, list):
        service_chunks = getattr(retrieval_service, "chunks", None)
    service_chunk_map = {c.chunk_id: c for c in service_chunks} if isinstance(service_chunks, list) else {}
    if workspace_only and not service_chunk_map and not retrieval_response.results:
        raise HTTPException(409, _indexing_message(db, db_col, collection_name))

    service_docs = None
    if hasattr(retrieval_service, "get_documents"):
        try:
            res = retrieval_service.get_documents(resolved_cid)
            if isinstance(res, dict):
                service_docs = res
        except Exception:
            service_docs = None
    if not isinstance(service_docs, dict):
        service_docs = getattr(retrieval_service, "documents", None)
    service_docs = service_docs if isinstance(service_docs, dict) else {}

    for r in relevant_results:
        if selected_ids and r.document_id not in selected_ids:
            continue
        chunk_coll = getattr(r, "collection_id", None) or (r.metadata.get("collection_id") if hasattr(r, "metadata") and r.metadata else None)
        resolved_chunk_coll = resolve_collection_identity(r.document_id, chunk_coll)
        # Check against loaded collection state chunks and documents if available
        if not resolved_chunk_coll and r.chunk_id in service_chunk_map:
            sc = service_chunk_map[r.chunk_id]
            resolved_chunk_coll = resolve_collection_identity(sc.document_id, getattr(sc, "collection_id", None))
        if not resolved_chunk_coll and r.document_id in service_docs:
            sd = service_docs[r.document_id]
            resolved_chunk_coll = resolve_collection_identity(sd.document_id, getattr(sd, "collection_id", None))

        if resolved_chunk_coll == resolved_cid:
            isolated_relevant_results.append(r)
        else:
            logger.warning(
                "Quarantining candidate chunk '%s' (doc '%s'): collection '%s' does not match requested collection '%s'.",
                r.chunk_id,
                r.document_id,
                resolved_chunk_coll,
                resolved_cid,
            )

    relevant_results = isolated_relevant_results[:top_k]

    corpus_label = f"{request.domain} corpus" if request.domain else collection_name

    scope_mismatch_reason = None
    # Framework matching is specific to curated collections. Private general
    # collections establish scope from their authorized document evidence.
    if not private_general_collection:
        scope_eval = evaluate_query_collection_scope(
            query=query,
            collection_id=resolved_cid,
            collection_name=collection_name,
            regulator=collection_manifest.regulator if collection_manifest else None,
            domain=collection_manifest.domain if collection_manifest else None,
            candidate_excerpts_text=" ".join(result.text for result in relevant_results),
        )
        if scope_eval.status == ScopeMatchStatus.EXPLICIT_MISMATCH:
            scope_mismatch_reason = scope_eval.reason

    def _persist_history_if_authenticated(resp: QueryResponse) -> None:
        if current_user is not None:
            try:
                ws_id = db_col.workspace_id if db_col else None
                opts = {
                    "top_k": top_k,
                    "include_superseded": include_superseded,
                }
                if request.regulator:
                    opts["regulator"] = request.regulator
                if request.domain:
                    opts["domain"] = request.domain
                if request.document_id:
                    opts["document_id"] = request.document_id
                if request.document_ids:
                    opts["document_ids"] = request.document_ids
                if request.start_date:
                    opts["start_date"] = request.start_date
                if request.end_date:
                    opts["end_date"] = request.end_date

                serialized_claims = []
                for c in (resp.claim_citations or []):
                    if hasattr(c, "model_dump"):
                        serialized_claims.append(c.model_dump())
                    elif isinstance(c, dict):
                        serialized_claims.append(c)

                disp_val = (
                    resp.disposition.value
                    if hasattr(resp.disposition, "value")
                    else str(resp.disposition)
                )

                if factory is not None and not shares_request_db:
                    h_getter = getattr(retrieval_service.repository_factory, "get_query_history_repository", getattr(retrieval_service.repository_factory, "create_query_history_repository", None))
                    history_repo = h_getter() if h_getter else None
                    entry = history_repo.create_entry(
                        user_id=current_user.id,
                        workspace_id=ws_id,
                        collection_id=resolved_cid,
                        query_text=query,
                        query_options=opts,
                        disposition=disp_val,
                        summary_narrative=resp.summary_narrative,
                        answer_text=resp.answer_text,
                        claim_citations=serialized_claims,
                        verified_excerpts_count=len(resp.verified_excerpts),
                        technical_validation_passed=resp.technical_validation_passed,
                    )
                    logger.info(f"Persisted query history: id={entry.id} user={current_user.id} col={resolved_cid}")
                elif db is not None:
                    history_entry = QueryHistoryModel(
                        user_id=current_user.id,
                        workspace_id=ws_id,
                        collection_id=resolved_cid,
                        query_text=query,
                        query_options=opts,
                        disposition=disp_val,
                        summary_narrative=resp.summary_narrative,
                        answer_text=resp.answer_text,
                        claim_citations=serialized_claims,
                        verified_excerpts_count=len(resp.verified_excerpts),
                        technical_validation_passed=resp.technical_validation_passed,
                    )
                    db.add(history_entry)
                    db.commit()
                    logger.info(f"Persisted query history: id={history_entry.id} user={current_user.id} col={resolved_cid}")
            except Exception as e:
                if db is not None:
                    try:
                        db.rollback()
                    except Exception:
                        pass
                logger.error("event=query_history_write_failed exception_type=%s", type(e).__name__)
        elif guest_session is not None:
            try:
                from app.services.guest_service import _memory_guest_history
                from app.models.guest import GuestSessionModel
                import uuid as _uuid_mod
                from datetime import datetime as _dt_mod, timezone as _tz_mod
                sid = guest_session.get("session_id")
                if sid:
                    ghist = _memory_guest_history.get(sid, [])
                    history_entry = {
                        "id": f"ghist_{_uuid_mod.uuid4().hex[:8]}",
                        "query_text": query,
                        "collection_id": resolved_cid,
                        "disposition": resp.disposition.value if hasattr(resp.disposition, "value") else str(resp.disposition),
                        "answer_text": resp.answer_text,
                        "created_at": _dt_mod.now(_tz_mod.utc).isoformat(),
                        "citations_count": len(resp.verified_excerpts),
                    }
                    ghist.insert(0, history_entry)
                    _memory_guest_history[sid] = ghist
                    if db is not None:
                        try:
                            from app.models.guest import GuestQueryHistoryModel
                            db_entry = GuestQueryHistoryModel(
                                id=_uuid_mod.uuid4(),
                                session_id=_uuid_mod.UUID(sid),
                                collection_id=resolved_cid,
                                query_text=query,
                                disposition=resp.disposition.value if hasattr(resp.disposition, "value") else str(resp.disposition),
                                answer_text=resp.answer_text,
                                citations_count=len(resp.verified_excerpts),
                            )
                            db.add(db_entry)
                            sess_m = db.query(GuestSessionModel).filter(GuestSessionModel.id == _uuid_mod.UUID(sid)).first()
                            if sess_m:
                                sess_m.queries_count = len(ghist)
                            db.commit()
                        except Exception as dbe:
                            try:
                                db.rollback()
                            except Exception:
                                pass
                            logger.warning("event=guest_history_write_failed exception_type=%s", type(dbe).__name__)
            except Exception as e:
                logger.warning("event=guest_history_record_failed exception_type=%s", type(e).__name__)

    if scope_mismatch_reason or intent == QueryIntent.OUT_OF_SCOPE_OR_UNESTABLISHED:
        abstention_msg = scope_mismatch_reason or f"Query subject is outside the scope of {corpus_label}."
        narrative_msg = f"Controlled Abstention: {abstention_msg}"
        early_resp = QueryResponse(
            query=query,
            disposition=AnswerDisposition.CONTROLLED_ABSTENTION,
            verified_excerpts=[],
            historical_superseded_excerpts=[],
            summary_narrative=narrative_msg,
            technical_validation_passed=False,
            retrieval_candidate_count=len(retrieval_response.results),
            abstention_reason=abstention_msg,
            regulatory_warnings=[],
            pilot_corpus_scope_limitation=collection_scope_notice,
            synthesis_status="ABSTAINED",
            answer_text=narrative_msg,
            claim_citations=[],
            unresolved_subquestions=[],
            synthesis_failure_reason=abstention_msg,
        )
        _persist_history_if_authenticated(early_resp)
        return early_resp

    authorized_chunk_ids: Set[str] = {r.chunk_id for r in relevant_results}

    # 3. Check for zero relevant candidates -> Controlled Abstention
    if not relevant_results or len(authorized_chunk_ids) == 0:
        # Check if any candidates were evaluated and rejected for insufficient topical coverage
        low_coverage_assessments = [
            a for a in assessments if a.decision_code == RelevanceDecisionCode.INSUFFICIENT_RELEVANCE
        ]
        if low_coverage_assessments:
            abstention_reason = (
                f"Insufficient evidence: candidate passages in {corpus_label} do not substantively cover the query topic."
            )
            narrative = (
                f"Controlled Abstention: Insufficient evidence found in {corpus_label} to substantiate an answer for this query."
            )
        else:
            if grounding_policy.policy_type == GroundingPolicyType.GENERAL_STATIC:
                abstention_reason = f"No relevant document passages identified in the registered {corpus_label}."
            else:
                abstention_reason = f"No relevant circular passages identified in the registered {corpus_label}."
            narrative = f"Controlled Abstention: Zero candidate passages found in {corpus_label} for this query."

        zero_cand_resp = QueryResponse(
            query=query,
            disposition=AnswerDisposition.CONTROLLED_ABSTENTION,
            verified_excerpts=[],
            historical_superseded_excerpts=[],
            summary_narrative=narrative,
            technical_validation_passed=False,
            retrieval_candidate_count=len(retrieval_response.results),
            abstention_reason=abstention_reason,
            regulatory_warnings=[],
            pilot_corpus_scope_limitation=collection_scope_notice,
            synthesis_status="ABSTAINED",
            answer_text=narrative,
            claim_citations=[],
            unresolved_subquestions=[],
            synthesis_failure_reason=abstention_reason,
        )
        _persist_history_if_authenticated(zero_cand_resp)
        return zero_cand_resp

    # 4. Form deterministic excerpt draft from authorized relevant candidates
    candidate_excerpts = []
    for idx, r in enumerate(relevant_results):
        candidate_excerpts.append(
            CandidateExcerptDraft(
                excerpt_id=f"excerpt_{idx + 1}",
                source_chunk_id=r.chunk_id,
                proposed_excerpt_text=r.text,
            )
        )

    draft_payload = ExcerptDraftPayload(
        query=query,
        excerpts=candidate_excerpts,
    )

    # 4. Evaluate through AnswerSafetyGate using validated manifest grounding policy
    try:
        gate_response: SafetyGateResponse = safety_gate.evaluate_draft(
            payload=draft_payload,
            retrieval_candidates=authorized_chunk_ids,
            policy=grounding_policy,
            collection_id=resolved_cid,
        )
    except Exception as e:
        logger.error("event=query_verification_failed exception_type=%s", type(e).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An internal error occurred during regulatory safety verification.",
        )

    # 5. Handle include_superseded flag: if False, filter out historical_superseded_excerpts from response list
    superseded_to_return = gate_response.historical_superseded_excerpts if include_superseded else []

    # 6. Rebuild summary narrative based strictly on the final returned visible excerpts
    final_narrative = build_response_narrative(
        disposition=gate_response.disposition,
        verified_excerpts=gate_response.verified_excerpts,
        historical_superseded_excerpts=superseded_to_return,
        include_superseded=include_superseded,
        intent=intent,
        domain=request.domain,
        candidate_count=gate_response.retrieval_candidate_count,
        abstention_reason=gate_response.abstention_reason,
        collection_name=collection_name,
        policy=grounding_policy,
    )

    # Stamp resolved collection_id onto verified and superseded excerpts for provenance traceability
    for exc in gate_response.verified_excerpts:
        if hasattr(exc, "collection_id"):
            exc.collection_id = resolved_cid
    for exc in superseded_to_return:
        if hasattr(exc, "collection_id"):
            exc.collection_id = resolved_cid

    # Phase 2.2B.7 / Phase 5.2B: Apply authoritative collection_scope_notice
    # 7. Execute Grounded Synthesis over verified excerpts with authoritative policy
    # Allowed strictly for validated GENERAL_STATIC and related policies.
    policy_str = (
        grounding_policy.policy_type.value
        if hasattr(grounding_policy.policy_type, "value")
        else str(grounding_policy.policy_type)
    )

    answer_service = synthesis_service
    if overview and document_focus(query) != "plain":
        headings = {r.chunk_id: r.metadata.get("section_heading") or "" for r in relevant_results}
        answer_service = SynthesisService(ExtractiveOverviewProvider(headings))
    definition_options = {}
    if matched_definition:
        definition_options["definition_settings"] = frozenset(
            r.chunk_id for r in relevant_results
            if r.metadata.get("element_type") == "list" or definition_setting(r.text)
        )
    synthesis_result = answer_service.synthesize_answer(
        query=query,
        verified_excerpts=gate_response.verified_excerpts,
        disposition=gate_response.disposition,
        regulatory_warnings=gate_response.regulatory_warnings,
        domain=request.domain,
        collection_id=resolved_cid,
        policy_type=policy_str,
        keep_verified_claims=private_general_collection,
        **definition_options,
    )

    final_resp = QueryResponse(
        query=gate_response.query,
        disposition=gate_response.disposition,
        verified_excerpts=gate_response.verified_excerpts,
        historical_superseded_excerpts=superseded_to_return,
        summary_narrative=final_narrative,
        technical_validation_passed=gate_response.technical_validation_passed,
        retrieval_candidate_count=gate_response.retrieval_candidate_count,
        abstention_reason=gate_response.abstention_reason,
        regulatory_warnings=gate_response.regulatory_warnings,
        pilot_corpus_scope_limitation=collection_scope_notice,
        answer_text=synthesis_result.answer,
        synthesis_status=synthesis_result.status.value,
        claim_citations=synthesis_result.claims,
        unresolved_subquestions=synthesis_result.unresolved_subquestions,
        synthesis_failure_reason=synthesis_result.failure_reason,
    )

    # Step 7: Persist final user-visible query/answer record for authenticated users
    _persist_history_if_authenticated(final_resp)
    return final_resp
