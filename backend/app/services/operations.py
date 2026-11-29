"""Sanitized queue status shared by operations and the scheduled consumer."""
from sqlalchemy import text

QUEUE_STATUS = text("""
    SELECT
        count(*) FILTER (WHERE status = 'queued') AS pending_jobs,
        count(*) FILTER (WHERE status = 'queued'
            AND (next_retry_at IS NULL OR next_retry_at <= now())) AS due_jobs,
        count(*) FILTER (WHERE status = 'failed') AS failed_jobs,
        count(*) FILTER (WHERE status = 'processing' AND lease_expires_at <= now()) AS stale_jobs,
        EXTRACT(EPOCH FROM (now() - min(created_at) FILTER (WHERE status = 'queued')))::integer AS oldest_queue_seconds,
        (SELECT count(*) FROM app.private_erasure WHERE state <> 'complete') AS pending_erasure,
        (SELECT count(*) FROM app.private_erasure WHERE state <> 'complete' AND next_attempt <= now()) AS due_erasure,
        (SELECT count(*) FROM app.upload_reservation WHERE next_attempt <= now()) AS due_upload_reconciliation,
        (SELECT last_success_at FROM app.consumer_status WHERE singleton) AS last_successful_consumer_at,
        COALESCE((SELECT CASE WHEN last_success_at >= now() - interval '5 hours'
                            THEN 'recent' ELSE 'overdue' END
                  FROM app.consumer_status WHERE singleton), 'never_run') AS worker_health
    FROM public.ingestion_jobs
""")


def queue_status(session):
    return dict(session.execute(QUEUE_STATUS).mappings().one())


def record_consumer_success(session, processed_jobs):
    session.execute(text("""
        INSERT INTO app.consumer_status (singleton, last_success_at, processed_jobs)
        VALUES (true, now(), :jobs)
        ON CONFLICT (singleton) DO UPDATE
        SET last_success_at = EXCLUDED.last_success_at, processed_jobs = EXCLUDED.processed_jobs
    """), {"jobs": processed_jobs})
