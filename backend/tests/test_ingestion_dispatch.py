from datetime import datetime, timedelta, timezone
import json

import httpx
import pytest

from app.services.ingestion_dispatch import dispatch_worker


@pytest.mark.parametrize(
    ("recent_runs", "should_start"),
    [
        ([], True),
        ([(45, "in_progress")], True),
        ([(45, "queued")], False),
        ([(5, "completed")], False),
        ([(600, "completed")] * 8, False),
        ([(7200, "completed")] * 48, False),
    ],
)
def test_dispatch_respects_pending_runs_and_budget(recent_runs, should_start):
    now = datetime(2026, 11, 29, tzinfo=timezone.utc)
    runs = [
        {"event": "workflow_dispatch", "created_at": (now - timedelta(seconds=age)).isoformat(),
         "status": status}
        for age, status in recent_runs
    ]
    methods = []

    def handler(request):
        methods.append(request.method)
        assert request.url.host == "api.github.com"
        workflow = "/repos/example/citenza/actions/workflows/scheduled-ingestion-worker.yml"
        if request.method == "GET":
            assert request.url.path == f"{workflow}/runs"
            assert request.url.params["branch"] == "main"
            return httpx.Response(200, json={"total_count": len(runs), "workflow_runs": runs})
        assert request.url.path == f"{workflow}/dispatches"
        assert json.loads(request.content) == {"ref": "main", "inputs": {"prepare_model": "false"}}
        return httpx.Response(204)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert dispatch_worker(client, "example/citenza", now) is should_start
    assert methods == (["GET", "POST"] if should_start else ["GET"])
