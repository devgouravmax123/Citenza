"""Best-effort upload wake-up for the bounded hosted worker."""
from datetime import datetime, timedelta, timezone
import logging
import re
from threading import Lock, Thread
from time import monotonic

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)
_WORKFLOW = "scheduled-ingestion-worker.yml"
_GITHUB = "https://api.github.com"
_WAITING = {"requested", "queued", "pending", "waiting"}
_HOURLY_LIMIT = 8
_DAILY_LIMIT = 48
_lock = Lock()
_last_check = float("-inf")


def has_due_ingestion(jobs) -> bool:
    now = datetime.now(timezone.utc)
    return any(
        job.status == "queued" and (job.next_retry_at is None or job.next_retry_at <= now)
        for job in jobs
    )


def dispatch_worker(client: httpx.Client, repository: str, now: datetime, *, allow_follow_up: bool = True) -> bool:
    workflow = f"/repos/{repository}/actions/workflows/{_WORKFLOW}"
    since = now - timedelta(days=1)
    yesterday = since.isoformat(timespec="seconds").replace("+00:00", "Z")
    listing = client.get(
        f"{_GITHUB}{workflow}/runs",
        params={"branch": "main", "created": f">={yesterday}", "per_page": 100},
    )
    listing.raise_for_status()
    data = listing.json()
    runs = data["workflow_runs"]
    if data["total_count"] > len(runs) or any(run["status"] in _WAITING for run in runs):
        return False
    if not allow_follow_up and any(run["status"] == "in_progress" for run in runs):
        return False
    dispatches = [
        datetime.fromisoformat(run["created_at"])
        for run in runs if run["event"] == "workflow_dispatch"
    ]
    if len(dispatches) >= _DAILY_LIMIT or sum(
        at >= now - timedelta(hours=1) for at in dispatches
    ) >= _HOURLY_LIMIT:
        return False
    if dispatches and max(dispatches) >= now - timedelta(seconds=25):
        return False
    response = client.post(
        f"{_GITHUB}{workflow}/dispatches",
        json={"ref": "main", "inputs": {"prepare_model": "false"}},
    )
    response.raise_for_status()
    return True


def _wake_worker(repository: str, token: str, allow_follow_up: bool) -> None:
    try:
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
        with httpx.Client(headers=headers, timeout=4, follow_redirects=False, trust_env=False) as client:
            if dispatch_worker(client, repository, datetime.now(timezone.utc), allow_follow_up=allow_follow_up):
                logger.info("Requested hosted ingestion worker")
    except (httpx.HTTPError, TypeError, ValueError, KeyError) as exc:
        code = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else type(exc).__name__
        logger.warning("Hosted ingestion wake failed (%s). Durable queue remains scheduled for recovery.", code)
    finally:
        _lock.release()


def notify_ingestion(*, allow_follow_up: bool = True) -> None:
    """Wake a consumer after commit or recover an idle queue from a status request."""
    global _last_check
    settings = get_settings()
    repository = settings.ingestion_dispatch_repository
    token = settings.ingestion_dispatch_token
    if settings.deployment_profile != "render-free" or not token or not re.fullmatch(
        r"[\w.-]+/[\w.-]+", repository or "", flags=re.ASCII
    ):
        return
    if not _lock.acquire(blocking=False):
        return
    now = monotonic()
    if now - _last_check < 10:
        _lock.release()
        return
    _last_check = now
    try:
        Thread(target=_wake_worker, args=(repository, token, allow_follow_up), daemon=True).start()
    except RuntimeError:
        _lock.release()
        logger.warning("Hosted ingestion wake thread unavailable")
