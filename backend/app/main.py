import asyncio
from contextlib import asynccontextmanager, suppress
from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from pathlib import Path
import logging
import os
import re
from secrets import compare_digest

from app.core.config import Settings, get_settings
from app.core.document_formats import FORMATS
from app.core.firebase import is_firebase_configured
from app.retrieval.snapshot_store import SnapshotIntegrityError
from app.services.account_deletion import run_identity_cleanup

# Configure the 'app' logger hierarchy to emit INFO-level messages without altering third-party loggers
app_logger = logging.getLogger("app")
app_logger.setLevel(logging.INFO)
if not app_logger.handlers:
    # Use uvicorn default handler if available, otherwise fallback to StreamHandler with standard format
    uvicorn_logger = logging.getLogger("uvicorn")
    if uvicorn_logger.handlers:
        for _h in uvicorn_logger.handlers:
            app_logger.addHandler(_h)
    else:
        _sh = logging.StreamHandler()
        _sh.setFormatter(logging.Formatter("%(levelname)s:     %(message)s"))
        app_logger.addHandler(_sh)

logger = logging.getLogger(__name__)

settings = get_settings()
settings.validate_api_runtime()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if not (settings.is_database_enabled and is_firebase_configured()):
        yield
        return
    cleanup_task = asyncio.create_task(run_identity_cleanup(settings))
    try:
        yield
    finally:
        cleanup_task.cancel()
        with suppress(asyncio.CancelledError):
            await cleanup_task


app = FastAPI(
    title="Citenza API",
    description="Private document research API. [Corresponding source and licenses](/source-code).",
    version="0.1.0",
    lifespan=lifespan,
)


async def enforce_release_maintenance(request: Request, call_next):
    if request.method == "GET" and request.url.path in ("/health", "/ready"):
        return await call_next(request)
    supplied = request.headers.get("X-Citenza-Maintenance", "")
    if compare_digest(supplied.encode(), settings.release_maintenance_token.encode()):
        return await call_next(request)
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": "Citenza is temporarily unavailable for maintenance."},
        headers={"Cache-Control": "no-store", "Retry-After": "60"},
    )


if settings.release_maintenance_token is not None:
    app.middleware("http")(enforce_release_maintenance)

# Configure CORS using validated origins from Settings
try:
    allowed_origins = settings.allowed_cors_origins
except ValueError as e:
    logger.critical(f"Fatal CORS configuration error: {e}")
    raise SystemExit(f"Configuration error: {e}")

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


@app.exception_handler(SnapshotIntegrityError)
async def unverified_snapshot_handler(_: Request, __: SnapshotIntegrityError):
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": "The search index is temporarily unavailable."},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    if isinstance(exc, HTTPException):
        # Let FastAPI default http_exception_handler process status codes and details
        raise exc
    logger.exception(f"Unhandled error during request {request.method} {request.url.path}: {exc}")
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "An internal server error occurred. Please try again."},
    )


from app.api.v1.query import router as query_router
from app.api.v1.admin import router as admin_router
from app.api.v1.auth import router as auth_router
from app.api.v1.workspaces import router as workspaces_router
from app.api.v1.collections import (
    workspace_collections_router,
    collections_router,
)
from app.api.v1.query_history import router as query_history_router
from app.api.v1.guest import router as guest_router
from app.api.v1.research import router as research_router

app.include_router(query_router)
app.include_router(admin_router)
app.include_router(auth_router)
app.include_router(workspaces_router)
app.include_router(workspace_collections_router)
app.include_router(collections_router)
app.include_router(query_history_router)
app.include_router(guest_router)
app.include_router(research_router)


@app.get("/health")
def get_health() -> dict:
    """Liveness probe endpoint."""
    return {"status": "ok"}


@app.get("/source-code", response_class=RedirectResponse, summary="Corresponding source and licenses")
def get_source_code() -> RedirectResponse:
    revision = os.environ.get("RENDER_GIT_COMMIT", "")
    repository = "https://github.com/devgouravmax123/sebi-circular-rag-assistant"
    if re.fullmatch(r"[a-f0-9]{40}", revision):
        repository = f"{repository}/blob/{revision}/docs/source-code.md"
    elif os.environ.get("RENDER") == "true":
        raise HTTPException(503, "The release source revision is unavailable.")
    return RedirectResponse(repository, headers={"Cache-Control": "no-store"})


@app.get("/api/v1/document-formats")
def document_formats():
    return {"formats": list(FORMATS) if get_settings().document_processing == "structured_v1" else ["pdf"]}


from fastapi import Depends

@app.get("/ready")
def get_readiness(current_settings: "Settings" = Depends(get_settings)) -> dict:
    """
    Readiness probe endpoint distinguishing healthy dependencies from broken state.
    Checks:
    1. Active search index pointer existence, valid readable snapshot manifest, and embedding model compatibility.
    2. Database connectivity if DATABASE_URL is configured.
    """
    import json
    errors = []

    if current_settings.deployment_profile == "render-free":
        from app.services.readiness import hosted_readiness
        return hosted_readiness(current_settings)

    # 1. Search index readiness and manifest validity
    indexes_dir = Path(current_settings.indexes_dir)
    active_ptr_path = indexes_dir / "active_snapshot.json"
    index_active = active_ptr_path.exists()
    if not index_active:
        # A fresh Compose deployment starts empty and publishes indexes per collection.
        if current_settings.deployment_profile != "compose":
            errors.append("Active search index snapshot pointer missing or not published")
    else:
        try:
            with open(active_ptr_path, "r", encoding="utf-8") as f:
                ptr_data = json.load(f)
            snap_id = ptr_data.get("snapshot_id")
            if not snap_id:
                errors.append("Active search index pointer is missing 'snapshot_id'")
            else:
                snap_dir = indexes_dir / "snapshots" / snap_id
                if not snap_dir.exists() and ptr_data.get("collection_id"):
                    snap_dir = indexes_dir / ptr_data["collection_id"] / "snapshots" / snap_id
                manifest_path = snap_dir / "manifest.json"
                if not manifest_path.exists():
                    errors.append(f"Manifest for active snapshot '{snap_id}' does not exist on disk")
                else:
                    with open(manifest_path, "r", encoding="utf-8") as mf:
                        manifest_data = json.load(mf)
                    # Verify model compatibility only when in hybrid mode
                    if current_settings.uses_bge:
                        from app.retrieval.dense_embedder import DEFAULT_MODEL_NAME
                        snap_model = manifest_data.get("embedding_model")
                        if snap_model and snap_model != DEFAULT_MODEL_NAME:
                            errors.append(
                                f"Active snapshot embedding model '{snap_model}' does not match expected '{DEFAULT_MODEL_NAME}'"
                            )
                    # Verify core index files exist matching publisher assets
                    for required_file in ("chunks.json", "documents.json"):
                        if not (snap_dir / required_file).exists():
                            errors.append(f"Active snapshot is missing required index asset: {required_file}")
                    # Dense vector asset check only required when hybrid retrieval is active
                    if current_settings.uses_bge:
                        if not ((snap_dir / "dense_index.npy").exists() or (snap_dir / "embeddings.npy").exists()):
                            errors.append("Active snapshot is missing required index asset: dense_index.npy")
        except Exception as e:
            errors.append(f"Failed to read or validate active search index snapshot: {str(e)}")


    # 2. Database readiness if configured
    if current_settings.is_database_enabled and current_settings.database_url:
        try:
            from sqlalchemy import text
            from app.persistence.postgres import get_api_repository_factory
            with get_api_repository_factory(current_settings).engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception as e:
            logger.error(
                f"Database readiness probe failed for target '{current_settings.sanitized_database_url}': {type(e).__name__}"
            )
            errors.append("Database connectivity check failed.")

    if errors:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"status": "not_ready", "reasons": errors},
        )

    return {
        "status": "ready",
        "storage_mode": "postgresql" if current_settings.is_database_enabled else "file_backed",
        "index_active": index_active,
    }
