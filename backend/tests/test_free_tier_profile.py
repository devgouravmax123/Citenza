from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest
from starlette.requests import Request

from app.core.config import Settings, get_settings
from app import main
from app.api.v1 import collections, query
from app.main import app
from app.persistence.postgres import get_api_repository_factory
from app.schemas.query import QueryRequest
from app.services import readiness


def test_hosted_profile_rejects_ephemeral_storage_and_wrong_identity():
    settings = Settings(
        environment="production", deployment_profile="render-free", retrieval_mode="lexical_only",
        admin_api_key="fixture-admin-key-long", auth_secret_key="fixture-auth-key-long-enough-for-test",
        frontend_origin="https://frontend.example.test",
        database_url="postgresql://sebi_api@localhost/fixture",
        synthesis_provider="groq", groq_api_key="fixture-key",
    )
    with pytest.raises(ValueError, match="STORAGE_PROVIDER"):
        settings.validate_api_runtime()
    storage = dict(storage_provider="b2", s3_endpoint_url="https://s3.example.test", s3_region_name="test",
                   s3_bucket_name="fixture", s3_access_key_id="fixture", s3_secret_access_key="fixture")
    settings.model_copy(update=storage).validate_api_runtime()
    with pytest.raises(ValueError, match="sebi_api"):
        settings.model_copy(update={**storage, "database_url": "postgresql+psycopg://sebi_worker@localhost/fixture"}).validate_api_runtime()
    worker = Settings(deployment_profile="scheduled-worker", worker_database_url="postgresql://sebi_worker@localhost/fixture", **storage)
    worker.validate_worker_runtime()
    with pytest.raises(ValueError, match="only the worker"):
        worker.model_copy(update={"database_url": settings.database_url}).validate_worker_runtime()


def test_release_maintenance_blocks_application_traffic_and_preserves_probe_access(monkeypatch):
    token = "fixture-maintenance-token-release-check"
    monkeypatch.setattr(main, "settings", Settings(release_maintenance_token=token))
    gated = FastAPI()
    gated.middleware("http")(main.enforce_release_maintenance)
    gated.include_router(app.router)
    gated.dependency_overrides[get_settings] = lambda: Settings(
        deployment_profile="render-free", admin_api_key="fixture-admin-key",
    )
    monkeypatch.setattr(readiness, "get_api_repository_factory", Mock(side_effect=OSError))
    monkeypatch.setattr(readiness, "get_storage_adapter", Mock(side_effect=OSError))
    client = TestClient(gated)

    assert client.get("/health").status_code == 200
    assert client.get("/ready").json()["detail"]["status"] == "not_ready"
    for path in ("/docs", "/api/v1/admin/operations"):
        response = client.get(path, headers={"X-Citenza-Maintenance": "wrong-token"})
        assert response.status_code == 503
        assert response.headers["Cache-Control"] == "no-store"
    assert client.post("/api/v1/query", json={}).status_code == 503
    assert client.get("/api/v1/admin/operations", headers={"X-Citenza-Maintenance": token}).status_code == 401
    assert client.post("/api/v1/query", json={}, headers={"X-Citenza-Maintenance": token}).status_code == 422


@pytest.mark.parametrize("token", ["", "short", "é" * 32, "a" * 32 + "\n"])
def test_invalid_release_maintenance_token_prevents_startup(token):
    settings = Settings(environment="test", release_maintenance_token=token)
    with pytest.raises(ValueError, match="RELEASE_MAINTENANCE_TOKEN"):
        settings.validate_api_runtime()
    assert "release_maintenance_token" not in settings.model_dump()
    assert "release_maintenance_token" not in repr(settings)


def test_one_api_pool_under_concurrent_factory_requests():
    settings = Settings(database_url="postgresql://sebi_api@localhost/fixture", db_pool_size=4, db_max_overflow=0)
    with ThreadPoolExecutor(8) as threads:
        factories = list(threads.map(get_api_repository_factory, [settings] * 20))
    assert len({id(factory.engine) for factory in factories}) == 1
    assert factories[0].engine.pool.size() == 4


def test_hosted_readiness_and_protected_operations_fail_closed(monkeypatch):
    settings = Settings(deployment_profile="render-free", admin_api_key="fixture-admin-key",
                        database_url="postgresql://sebi_api@localhost/fixture")
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)
    factory = Mock(side_effect=OSError("private database address"))
    storage = Mock(side_effect=OSError("private storage address"))
    monkeypatch.setattr(readiness, "get_api_repository_factory", factory)
    monkeypatch.setattr(readiness, "get_storage_adapter", storage)
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    failed = client.get("/ready")
    assert failed.status_code == 503
    assert failed.json()["detail"]["checks"] == dict(database=False, storage=False)
    assert "private" not in failed.text
    assert client.get("/api/v1/admin/operations").status_code == 401


def test_render_ready_without_a_preloaded_collection(monkeypatch, tmp_path):
    settings = Settings(deployment_profile="render-free", indexes_dir=str(tmp_path))
    factory = MagicMock()
    factory.session_factory.return_value.__enter__.return_value.scalar.return_value = True
    storage = Mock()
    storage.client.list_objects_v2.return_value = {"KeyCount": 0}
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)
    monkeypatch.setattr(readiness, "get_api_repository_factory", lambda _: factory)
    monkeypatch.setattr(readiness, "get_storage_adapter", lambda _: storage)

    result = TestClient(app).get("/ready")
    assert result.status_code == 200
    assert result.json()["checks"] == dict(database=True, storage=True)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("registered_in_database", [True, False])
def test_render_public_fixture_is_not_discoverable_or_queryable(monkeypatch, registered_in_database):
    settings = Settings(deployment_profile="render-free")
    monkeypatch.setattr(query, "get_settings", lambda: settings)
    monkeypatch.setattr(collections, "get_settings", lambda: settings)
    registry = Mock()
    retrieval = Mock()
    assert query.list_available_collections(registry, retrieval) == []
    registry.list_collections.assert_not_called()
    catalog_row = SimpleNamespace(id="cisa_playbooks", is_public=True, is_system=True)
    db = Mock()
    lookup = db.query.return_value.filter.return_value
    lookup.with_for_update.return_value.first.return_value = catalog_row if registered_in_database else None
    with pytest.raises(HTTPException) as error:
        query.query_documents.__wrapped__(
            QueryRequest(query="What does the playbook cover?", collection_id="cisa_playbooks"),
            Request({"type": "http", "headers": []}),
            retrieval, Mock(), Mock(), registry, None, None, db,
        )
    assert error.value.status_code == 404
    retrieval.search_hybrid.assert_not_called()
    if registered_in_database:
        lookup.first.return_value = catalog_row
        with pytest.raises(HTTPException) as detail_error:
            collections.get_collection("cisa_playbooks", user=Mock(), db=db)
        assert detail_error.value.status_code == 404


def test_scheduled_workflow_is_bounded_and_uses_separate_credentials():
    from pathlib import Path
    import yaml

    workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/scheduled-ingestion-worker.yml").read_text()
    assert "17 */4 * * *" in workflow
    assert "inputs.prepare_model && 16 || 9" in workflow
    assert "actions/cache/save@v4" in workflow
    assert "cache-dependency-path: backend/requirements-api.lock" in workflow
    assert "steps.worker-deps-cache.outputs.cache-primary-key" in workflow
    assert "steps.worker-deps-cache.outputs.cache-hit != 'true'" in workflow
    assert 'python -m venv "$RUNNER_TEMP/ingestion-venv"' in workflow
    assert '"$RUNNER_TEMP/ingestion-venv/bin/python" -m pip install --no-cache-dir --require-hashes' in workflow
    assert '"$RUNNER_TEMP/ingestion-venv/bin/python" -m app.ingestion.worker' in workflow
    assert "hashFiles('backend/requirements-worker.lock')" in workflow
    assert workflow.index("Revoke expired guests") < workflow.index("Process one bounded batch")
    assert workflow.index("Process one bounded batch") < workflow.index("Save installed worker dependencies")
    assert workflow.index("Process one bounded batch") < workflow.index("Save the pinned model cache")
    assert "ENABLE_SCHEDULED_WORKER" in workflow
    assert "cancel-in-progress: false" in workflow
    assert "SWEEPER_DATABASE_URL" in workflow
    assert "secrets.DATABASE_URL" not in workflow
    assert "timeout --kill-after=10s 300s" in workflow
    assert "steps.queue.outputs.due == 'true'" in workflow

    steps = yaml.safe_load(workflow)["jobs"]["consume"]["steps"]
    named_steps = {step["name"]: step for step in steps if "name" in step}
    for name in ("Install lean dependencies", "Revoke expired guests and resume guest cleanup",
                 "Check due work with the worker identity"):
        assert named_steps[name]["if"] == "github.event_name == 'schedule'"
    batch = named_steps["Process one bounded batch"]
    assert "github.event_name == 'workflow_dispatch'" in batch["if"]
    assert "inputs.prepare_model != true" in batch["if"]
    sweep = named_steps["Sweep expired guests after the upload batch"]
    assert steps.index(batch) < steps.index(sweep)
    assert "steps.consume.outcome" in sweep["if"]
    assert sweep["env"]["DATABASE_URL"] == "${{ secrets.SWEEPER_DATABASE_URL }}"
