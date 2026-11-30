"""Measure the actual API in a constrained Linux container on a disposable corpus."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import math
import resource
import sys
from time import perf_counter


def timed(client, route, body, headers, count, verify):
    times = []
    reply_size = 0
    for _ in range(count):
        start = perf_counter()
        response = client.post(route, json=body, headers=headers)
        times.append((perf_counter() - start) * 1000)
        assert response.status_code == 200, (route, response.status_code)
        verify(response.json())
        reply_size = max(reply_size, len(response.content))
    times.sort()
    return {"samples": count, "p50_ms": round(times[count // 2], 2),
            "p95_ms": round(times[math.ceil(.95 * count) - 1], 2), "max_response_bytes": reply_size}


def main():
    fixture = json.load(sys.stdin)
    headers = {"Authorization": "Bearer " + fixture["token"]}
    collection = fixture["collection_id"]
    t0 = perf_counter()
    from app.main import app
    from fastapi.testclient import TestClient
    from sqlalchemy import event

    from app.core.config import get_settings
    from app.persistence.postgres import get_api_repository_factory

    settings = get_settings()
    assert get_settings().synthesis_provider == "mock"
    profile = fixture["profile"]
    assert profile in {"phase7", "phase8", "phase9", "phase10", "phase11"}
    database = f"citenza_{profile}_browser" if profile in {"phase9", "phase10", "phase11"} else "citenza_phase8_browser"
    assert settings.database_url.rsplit("/", 1) == ["postgresql+psycopg://sebi_api@127.0.0.1:5432", database]
    engine = get_api_repository_factory(settings).session_factory.kw["bind"]
    open_connections = peak = 0
    version_queries = 0

    @event.listens_for(engine, "before_cursor_execute")
    def count_source_queries(conn, cursor, statement, parameters, context, executemany):
        nonlocal version_queries
        if statement.lstrip().upper().startswith("SELECT") and "document_versions" in statement and "chunks" not in statement:
            version_queries += 1

    @event.listens_for(engine, "checkout")
    def checked_out(*_):
        nonlocal open_connections, peak
        open_connections += 1
        peak = max(peak, open_connections)

    @event.listens_for(engine, "checkin")
    def returned(*_):
        nonlocal open_connections
        open_connections -= 1

    def check_ordinary(reply):
        assert reply["verified_excerpts"], "ordinary question did not produce verified evidence"

    def check_research(reply):
        assert reply["evidence"], "advanced research did not produce evidence"
        assert reply["usage"]["provider_requests"] == reply["usage"]["provider_tokens"] == 0

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/api/v1/collections").json() == []
        report = {"startup_ms": round((perf_counter() - t0) * 1000, 2), "profile": fixture["profile"]}
        query = {"collection_id": collection, "query": "How long is archive retention for Nordic subscribers?"}
        timed(client, "/api/v1/query", query, headers, 1, check_ordinary)
        report["ordinary"] = timed(client, "/api/v1/query", query, headers, 20, check_ordinary)
        if profile in {"phase8", "phase9", "phase10", "phase11"}:
            from app.api.v1.research import _research_slot

            route = "/api/v1/research/v1"
            sources = fixture["sources"]
            common = {"collection_id": collection, "sources": sources}
            for mode, extra in (
                ("deep_research", {"objective": "Investigate archive retention", "dimensions": ["Methodology", "Archive retention"]}),
                ("comparison", {"dimensions": ["Archive retention"]}),
                ("extraction", {"fields": [{"name": "Deadline", "kind": "date"}]}),
            ):
                report[mode] = timed(client, route, common | {"mode": mode} | extra, headers, 12, check_research)
            if profile in {"phase9", "phase10", "phase11"}:
                def check_current(reply):
                    assert reply["valid"] is True

                before = version_queries
                report["revalidate"] = timed(client, route + "/validate", common, headers, 12, check_current)
                if profile in {"phase10", "phase11"}:
                    report["revalidate"]["version_selects_per_request"] = (version_queries - before) / 12
            assert _research_slot.acquire(blocking=False)
            try:
                with ThreadPoolExecutor(max_workers=2) as clients:
                    advanced = clients.submit(client.post, route, json=common | {"mode": "summary"}, headers=headers)
                    ordinary = clients.submit(client.post, "/api/v1/query", json=query, headers=headers)
                    report["occupied_research_slot_http"] = advanced.result().status_code
                    report["ordinary_during_occupied_slot_http"] = ordinary.result().status_code
                    assert (report["occupied_research_slot_http"], report["ordinary_during_occupied_slot_http"]) == (503, 200)
            finally:
                _research_slot.release()
            if profile == "phase11":
                enabled = fixture.get("experimental", False)
                status = client.get(route + "/status").json()
                assert status.get("experimental", False) is enabled
                report["experimental_enabled"] = enabled
                request = common | {"mode": "experimental", "objective": "What dependencies connect Cobalt Relay to other components?"}
                if enabled:
                    def check_experimental(reply):
                        check_research(reply)
                        assert any(row["method"] == "graph" and "Evening Clock" in row["excerpt"] for row in reply["evidence"])

                    report["experimental_graph"] = timed(client, route, request, headers, 12, check_experimental)
                elif hasattr(settings, "experimental_research_enabled"):
                    assert client.post(route, json=request, headers=headers).status_code == 404
            if profile in {"phase10", "phase11"}:
                contention_samples = fixture.get("contention_samples", 32)
                assert contention_samples in {12, 32}

                def request_load(sample):
                    start = perf_counter()
                    route_name, payload = (route, common | {"mode": "summary"}) if sample % 4 == 0 else ("/api/v1/query", query)
                    response = client.post(route_name, json=payload, headers=headers)
                    if response.status_code == 200:
                        (check_research if route_name == route else check_ordinary)(response.json())
                    expected = response.status_code == 200 or (response.status_code == 503 and response.headers.get("Retry-After") == "3")
                    return response.status_code, (perf_counter() - start) * 1000, expected

                start = perf_counter()
                with ThreadPoolExecutor(max_workers=4) as clients:
                    outcomes = list(clients.map(request_load, range(contention_samples)))
                duration = perf_counter() - start
                accepted = sorted(ms for status, ms, _ in outcomes if status == 200)
                report["contention"] = {"clients": 4, "samples": len(outcomes), "status_counts": dict(Counter(s for s, _, _ in outcomes)),
                                        "unexpected_status_counts": dict(Counter(s for s, _, safe in outcomes if not safe)),
                                        "accepted_per_second": round(len(accepted) / duration, 2),
                                        "accepted_p95_ms": round(accepted[math.ceil(.95 * len(accepted)) - 1], 2)}
    report["peak_pg_connections_in_use"] = peak
    report["peak_api_rss_mib"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2)
    print(json.dumps(report))


if __name__ == "__main__":
    main()
