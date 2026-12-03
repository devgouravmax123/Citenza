"""
Standalone Background Ingestion Worker Daemon Entrypoint (Phase 8F.1).

Runs the IngestionWorker in a continuous, supervised loop with:
- Signal handling (SIGINT, SIGTERM) for graceful shutdown.
- Stale lease recovery and exponential backoff retries.
- Exception supervision: single job failures do NOT crash the worker loop.
- Sanitized structured logging (never exposing raw secrets).
- Process exit codes (0 on clean termination, 1 on fatal configuration).

Usage:
    python -m app.ingestion.worker
    python -m app.ingestion.worker --poll-interval 1.5 --lease-timeout 60.0
"""
import argparse
from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import signal
import sys
import time
from typing import Optional

# Ensure backend root is on sys.path
backend_dir = Path(__file__).resolve().parent.parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from app.core.config import get_settings
from app.persistence.interfaces import StorageRepositoryFactory
from app.persistence.postgres import PostgresStorageRepositoryFactory
from app.persistence.file_repo import FileStorageRepositoryFactory
from app.ingestion.orchestrator import IngestionWorker, IngestionOrchestrator

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("ingestion_worker_daemon")


def get_repository_factory() -> StorageRepositoryFactory:
    settings = get_settings(force_reload=True)
    settings.validate_worker_runtime()

    # If worker_database_url is configured, use it directly with dedicated connection settings
    if settings.is_worker_database_enabled and settings.worker_database_url:
        logger.info(f"Worker connecting to PostgreSQL storage via dedicated worker URL: {settings.sanitized_worker_database_url}")
        return PostgresStorageRepositoryFactory(
            database_url=settings.worker_database_url,
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            pool_timeout=settings.db_pool_timeout,
            pool_recycle=settings.db_pool_recycle,
        )

    # Enforce strict separation: if general database is enabled (e.g. DATABASE_URL is set) but
    # WORKER_DATABASE_URL is absent, do NOT silently fall back to DATABASE_URL.
    if settings.is_database_enabled:
        raise ValueError(
            "Worker database configuration error: WORKER_DATABASE_URL must be explicitly configured "
            "when running in PostgreSQL database mode. Silent fallback to DATABASE_URL is strictly prohibited."
        )

    logger.info(f"Worker operating in file-backed storage mode (processed_dir={settings.processed_dir})")
    return FileStorageRepositoryFactory(processed_dir=settings.processed_dir)


def run_worker_daemon(
    poll_interval: float = 2.0,
    lease_timeout: float = 60.0,
    stale_recovery_interval: float = 30.0,
    max_jobs: Optional[int] = None,
    exit_when_idle: bool = False,
    timeout_seconds: Optional[float] = None,
    worker_id: Optional[str] = None,
    warm_model: bool = False,
) -> int:
    """
    Supervised worker loop execution.
    Attaches OS signal handlers for clean termination.
    Supports continuous daemon mode or bounded batch execution mode.
    """
    settings = get_settings()
    logger.info(f"Initializing IngestionWorker in environment '{settings.environment}'...")

    try:
        factory = get_repository_factory()
    except Exception as e:
        logger.critical(f"Fatal error initializing storage repository: {e}")
        return 1

    worker = IngestionWorker(
        repository_factory=factory,
        worker_id=worker_id,
        poll_interval_seconds=poll_interval,
        lease_timeout_seconds=lease_timeout,
        stale_recovery_interval_seconds=stale_recovery_interval,
    )

    # Attach signal handlers for graceful termination
    terminating = False

    def handle_signal(sig, frame):
        nonlocal terminating
        terminating = True
        sig_name = signal.Signals(sig).name
        logger.info(f"Received termination signal {sig_name}. Initiating graceful worker shutdown...")
        worker.stop()

    try:
        signal.signal(signal.SIGINT, handle_signal)
        signal.signal(signal.SIGTERM, handle_signal)
    except (ValueError, AttributeError):
        # In non-main thread environments or specific platforms
        pass

    logger.info(
        f"Ingestion worker '{worker.worker_id}' started. Polling every {poll_interval}s "
        f"(lease_timeout={lease_timeout}s, stale_recovery={stale_recovery_interval}s, "
        f"max_jobs={max_jobs or 'unlimited'}, exit_when_idle={exit_when_idle}, timeout={timeout_seconds or 'none'})."
    )

    processed = 0
    try:
        if settings.deployment_profile == "scheduled-worker":
            with factory.session_factory() as session:
                verify_worker_role(session)
        if warm_model and not terminating:
            worker.orchestrator.embedder.embed_texts(["Citenza worker readiness check"])
        # Perform startup cleanup of abandoned orphaned staging files older than 1 hour
        cleaned_orphans = worker.cleanup_orphan_staging_files(max_age_seconds=3600.0)
        if cleaned_orphans > 0:
            logger.info(f"Cleaned up {cleaned_orphans} orphaned staging file(s) on worker startup.")

        processed = worker.run_loop(
            max_jobs=max_jobs,
            exit_when_idle=exit_when_idle,
            timeout_seconds=timeout_seconds,
        )
        if settings.deployment_profile == "scheduled-worker" and not terminating:
            from app.services.operations import record_consumer_success
            with factory.session_factory.begin() as session:
                record_consumer_success(session, processed)
        logger.info(f"Worker loop stopped gracefully. Processed {processed} total job(s).")
        return 0
    except Exception as loop_err:
        logger.error(f"Supervised worker loop encountered unexpected fatal exception: {loop_err}", exc_info=True)
        return 1
    finally:
        # Guarantee disposal of worker-owned SQLAlchemy engine and connection pool
        if hasattr(factory, "engine") and factory.engine is not None:
            try:
                logger.info("Disposing worker database engine and connection pool...")
                factory.engine.dispose()
                logger.info("Worker database engine disposed successfully.")
            except Exception as disp_err:
                logger.warning(f"Error while disposing worker database engine: {disp_err}")


def verify_worker_role(session):
    from sqlalchemy import text
    if not session.scalar(text("""
        SELECT current_user = 'sebi_worker'
            AND pg_has_role(current_user, 'ingestion_worker_role', 'usage')
            AND NOT has_table_privilege(current_user, 'public.ingestion_jobs', 'DELETE')
    """)):
        raise RuntimeError("Worker database privileges are incompatible with the scheduled profile.")


def check_work() -> int:
    """Exit 10 for due work, 0 for idle, and 1 for configuration or database failure."""
    from app.services.operations import queue_status, record_consumer_success
    factory = None
    try:
        factory = get_repository_factory()
        with factory.session_factory.begin() as session:
            verify_worker_role(session)
            state = queue_status(session)
            if any(state[key] for key in ("due_jobs", "stale_jobs", "due_erasure", "due_upload_reconciliation")):
                return 10
            record_consumer_success(session, 0)
        return 0
    except Exception:
        logger.error("Scheduled consumer could not check its durable queue.")
        return 1
    finally:
        if factory is not None and hasattr(factory, "engine"):
            factory.engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="Standalone background ingestion worker daemon.")
    parser.add_argument("--check-work", action="store_true", help="Check the durable queue before installing ML dependencies.")
    parser.add_argument("--poll-interval", type=float, default=2.0, help="Polling interval in seconds (default: 2.0).")
    parser.add_argument("--lease-timeout", type=float, default=60.0, help="Lease timeout in seconds (default: 60.0).")
    parser.add_argument("--stale-recovery-interval", type=float, default=30.0, help="Stale recovery check interval in seconds (default: 30.0).")
    parser.add_argument("--max-jobs", type=int, default=None, help="Stop after processing max jobs (default: run indefinitely).")
    parser.add_argument("--exit-when-idle", action="store_true", default=False, help="Exit cleanly when queue is empty instead of polling indefinitely.")
    parser.add_argument("--timeout-seconds", type=float, default=None, help="Stop after maximum wall-clock seconds.")
    parser.add_argument("--worker-id", type=str, default=None, help="Explicit worker ID identifier.")
    parser.add_argument("--warm-model", action="store_true", help="Load the embedding model before polling the queue.")
    args = parser.parse_args()
    if args.check_work:
        return check_work()

    return run_worker_daemon(
        poll_interval=args.poll_interval,
        lease_timeout=args.lease_timeout,
        stale_recovery_interval=args.stale_recovery_interval,
        max_jobs=args.max_jobs,
        exit_when_idle=args.exit_when_idle,
        timeout_seconds=args.timeout_seconds,
        worker_id=args.worker_id,
        warm_model=args.warm_model,
    )


if __name__ == "__main__":
    sys.exit(main())
