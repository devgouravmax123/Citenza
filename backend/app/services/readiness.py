"""Readiness checks for the supported durable API profile."""
from fastapi import HTTPException
from sqlalchemy import text

from app.persistence.postgres import get_api_repository_factory
from app.storage import get_storage_adapter


def hosted_readiness(settings):
    checks = {"database": False, "storage": False}
    try:
        with get_api_repository_factory(settings).session_factory() as session:
            checks["database"] = bool(session.scalar(text("""
                SELECT current_user = 'sebi_api'
                    AND pg_has_role(current_user, 'app_user', 'usage')
                    AND NOT has_table_privilege(current_user, 'public.ingestion_jobs', 'DELETE')
                    AND to_regclass('app.consumer_status') IS NOT NULL
            """)))
    except Exception:
        pass
    try:
        storage = get_storage_adapter(settings)
        storage.client.list_objects_v2(Bucket=storage.bucket_name, Prefix="indexes/", MaxKeys=1)
        checks["storage"] = True
    except Exception:
        pass
    if not all(checks.values()):
        raise HTTPException(503, {"status": "not_ready", "checks": checks})
    return {"status": "ready", "checks": checks}
