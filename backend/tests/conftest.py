"""
Global pytest fixtures and test-environment isolation for the backend test suite.
"""
import json
import os
from pathlib import Path
import shutil
import pytest

# Prevent accidental fallback to remote production/cloud database during test collection.
# If TEST_DATABASE_URL is not explicitly configured for local disposable testing,
# candidate database variables are neutralized so get_approved_test_db_url() returns None safely.
if not os.getenv("TEST_DATABASE_URL"):
    for _var in ("DATABASE_URL", "WORKER_DATABASE_URL", "DIRECT_DATABASE_URL", "MIGRATION_DATABASE_URL"):
        os.environ[_var] = ""

from app.core.config import get_settings
from app.core.rate_limiter import get_query_rate_limiter


@pytest.fixture
def published_indexes(tmp_path):
    """Materialize the checked-in lexical fixtures without using local index caches."""
    data = Path(__file__).resolve().parents[2] / "data"
    indexes = tmp_path / "indexes"
    for collection in ("general_synthetic", "cisa_playbooks", "demo_finops"):
        source = data / "indexes" / collection
        pointer = source / "active_snapshot.json"
        snapshot = json.loads(pointer.read_text(encoding="utf-8"))["snapshot_id"]
        target = indexes / collection / "snapshots" / snapshot
        target.mkdir(parents=True)
        shutil.copyfile(pointer, indexes / collection / pointer.name)
        for name in ("manifest.json", "documents.json", "chunks.json"):
            shutil.copyfile(source / "snapshots" / snapshot / name, target / name)
    return indexes


@pytest.fixture
def processed_cisa(published_indexes, tmp_path):
    """Use the tracked, public snapshot in the file repository's input format."""
    source = published_indexes / "cisa_playbooks"
    pointer = json.loads((source / "active_snapshot.json").read_text(encoding="utf-8"))
    snapshot = source / "snapshots" / pointer["snapshot_id"]
    docs = json.loads((snapshot / "documents.json").read_text(encoding="utf-8"))
    chunks = json.loads((snapshot / "chunks.json").read_text(encoding="utf-8"))
    processed = tmp_path / "processed"
    processed.mkdir()
    for document_id, doc in docs.items():
        directory = processed / document_id
        directory.mkdir()
        (directory / "document.json").write_text(json.dumps(doc), encoding="utf-8")
        (directory / "chunks.json").write_text(
            json.dumps([chunk for chunk in chunks if chunk["document_id"] == document_id]), encoding="utf-8"
        )
    manifest = {"documents": {key: {"sha256": doc["sha256"]} for key, doc in docs.items()}}
    (processed / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return processed


@pytest.fixture
def published_query_fixtures(monkeypatch, published_indexes, tmp_path):
    """Serve stable lexical data and mock synthesis while respecting route-level overrides."""
    from app.api.v1.query import get_collection_registry, get_retrieval_service, get_synthesis_service
    from app.ingestion.collection_registry import CollectionRegistry
    from app.main import app
    from app.retrieval.service import RetrievalService
    from app.storage.local import LocalStorageAdapter
    from app.synthesis.mock_provider import MockSynthesisProvider
    from app.synthesis.service import SynthesisService

    manifests = Path(__file__).resolve().parents[2] / "data" / "manifests"
    registry = CollectionRegistry(manifests_dir=manifests, indexes_dir=published_indexes)
    retrieval = RetrievalService(
        processed_dir=tmp_path / "processed",
        indexes_dir=published_indexes,
        retrieval_mode="lexical_only",
        storage_adapter=LocalStorageAdapter(tmp_path / "uploads"),
        repository_factory=None,
    )
    synthesis = SynthesisService(provider=MockSynthesisProvider())
    monkeypatch.setitem(app.dependency_overrides, get_collection_registry, lambda: registry)
    monkeypatch.setitem(app.dependency_overrides, get_retrieval_service, lambda: retrieval)
    monkeypatch.setitem(app.dependency_overrides, get_synthesis_service, lambda: synthesis)


@pytest.fixture(autouse=True)
def isolate_query_rate_limiter():
    """
    Ensures in-memory query rate-limiter state does not leak between independent tests.
    Resets request history and restores default configuration before and after each test.
    """
    settings = get_settings()
    limiter = get_query_rate_limiter()
    limiter.reset()
    limiter.requests_per_minute = settings.rate_limit_query_per_minute
    limiter.burst_limit = settings.rate_limit_query_burst
    try:
        yield
    finally:
        limiter.reset()
        limiter.requests_per_minute = settings.rate_limit_query_per_minute
        limiter.burst_limit = settings.rate_limit_query_burst
