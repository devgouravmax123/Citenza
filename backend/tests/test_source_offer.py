from fastapi.testclient import TestClient

from app.main import app


def test_hosted_source_offer_pins_build_revision_without_authentication(monkeypatch):
    revision = "ab" * 20
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("RENDER_GIT_COMMIT", revision)

    response = TestClient(app).get("/source-code?revision=other", follow_redirects=False)

    assert response.status_code == 307
    assert response.headers["location"] == (
        f"https://github.com/devgouravmax123/sebi-circular-rag-assistant/blob/{revision}/docs/source-code.md"
    )
    assert response.headers["cache-control"] == "no-store"


def test_hosted_source_offer_fails_closed_when_revision_is_invalid(monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("RENDER_GIT_COMMIT", "main")

    response = TestClient(app).get("/source-code", follow_redirects=False)

    assert response.status_code == 503
    assert "location" not in response.headers
