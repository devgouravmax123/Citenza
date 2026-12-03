from datetime import datetime, timedelta, timezone
import json

import httpx
import pytest

from app.services.ingestion_dispatch import dispatch_worker


@pytest.mark.parametrize(
    ("recent_runs", "allow_follow_up", "should_start"),
    [
        ([], True, True),
        ([], False, True),
        ([(45, "in_progress")], True, True),
        ([(45, "in_progress")], False, False),
        ([(45, "queued")], True, False),
        ([(5, "completed")], True, False),
        ([(600, "completed")] * 8, True, True),
        ([(600, "completed")] * 8, False, True),
        ([(7200, "completed")] * 48, True, False),
    ],
)
def test_dispatch_respects_pending_runs_and_budget(recent_runs, allow_follow_up, should_start):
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
        assert dispatch_worker(client, "example/citenza", now, allow_follow_up=allow_follow_up) is should_start
    assert methods == (["GET", "POST"] if should_start else ["GET"])
