"""Explicitly authorized, serial Groq evaluation of two hash-pinned public/synthetic collections."""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, sleep
from typing import Callable

import httpx

ROOT = Path(__file__).resolve().parents[1]
ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
FREE_QUOTA_MODEL = "openai/gpt-oss-120b"
FIXTURES = {
    "general_synthetic": (
        "snap_20261022_062310_395f75", "broader_general_evaluation_dataset.json",
        ("e55663dd0880e3b05d71fa27d1fee873b58c2012c093d3c6626dc006bcd69336",
         "1f3043183de7d11232416b3795cac432cd11917f9b2614600988f6e2dd24eb94",
         "f242d25935e1c247310554d770ca157e49f978c5c1f7b99d478a2dcf083dd013",
         "39c3b19fdb12daead43e8a04b1f6f950199e840c60302614e0fb5da1345b1372",
         "3ee17eb75e56cefb26e6e33c2769da3c309f6ae70f4e6b1841dee2060c60525e"),
    ),
    "cisa_playbooks": (
        "snap_20261030_093345_cd6f0d", "cisa_playbooks_evaluation_dataset.json",
        ("b4ef8b9e8a9215a6e933b56d8c10d9ec0b8104ef6c427502198c8f51e334921a",
         "d29846b497b74cd81cce125018f46d3e4b98139d0bfafbb322e3370ebf0c4ac8",
         "91066704ca2ad8d57de81700b2cbefd06e7722ad374066f710881a20b8abf37e",
         "a715738d73def939097121c55df125a8bb548ba93d659f3167717aa106540b7d",
         "6e75504122205543769501a09a7fcc5d5ecc60af0d7ab6740e6a7326b2ffbc78"),
    ),
}


def prepare_fixtures(target, root=ROOT):
    from evaluation.stage_d_dataset import StageDDatasetAdapter

    allowed = {}
    for collection, (snapshot, labels, hashes) in FIXTURES.items():
        partition = Path("data/indexes") / collection
        archive = partition / "snapshots" / snapshot
        names = [archive / key for key in ("manifest.json", "chunks.json", "documents.json")]
        names.extend((Path("data/manifests") / f"{collection}.json", Path("evaluation/data") / labels))
        for name, expected in zip(names, hashes, strict=True):
            content = (root / name).read_bytes().replace(b"\r\n", b"\n")
            if hashlib.sha256(content).hexdigest() != expected:
                raise ValueError(f"Unapproved fixture {name}")
            dest = target / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
        (target / partition / "active_snapshot.json").write_text(json.dumps({
            "snapshot_id": snapshot, "collection_id": collection, "manifest_checksum": hashes[0],
        }), encoding="utf-8")
        chunks = json.loads((target / archive / "chunks.json").read_text(encoding="utf-8"))
        documents = json.loads((target / archive / "documents.json").read_text(encoding="utf-8"))
        allowed[collection] = {c["chunk_id"]: (c, documents[c["document_id"]]) for c in chunks}
    adapter = StageDDatasetAdapter(repo_root=target)
    return [*adapter.load_cisa(), *adapter.load_general()], allowed


def validate_payload(payload, allowed, questions):
    if (payload.collection_id, payload.query) not in questions or not payload.evidence_items:
        raise ValueError("The request has no approved question or fixture evidence")
    for item in payload.evidence_items:
        origin = allowed[payload.collection_id].get(item.chunk_id)
        if not origin or item.collection_id != payload.collection_id:
            raise ValueError("Unapproved evidence identifier")
        chunk, doc = origin
        quote = " ".join(item.text.split())
        if not quote or quote not in " ".join(chunk["text"].split()) or any(
            getattr(item, field) != source.get(field) for source, fields in (
                (chunk, ("document_id", "page_start", "page_end")),
                (doc, ("title", "issue_date", "circular_number")),
            ) for field in fields
        ):
            raise ValueError("Evidence text or provenance did not match the approved fixture")


def reserve_tokens(request, count_tokens):
    content = request.content.decode("utf-8")
    body = json.loads(content)
    # Count the whole body, including the response schema. Leave room for
    # server-side chat framing and other tokens outside the serialized body.
    prompt = count_tokens(content) + 1024
    return prompt, body["max_completion_tokens"]


@dataclass
class FreeQuota:
    requests_remaining: int
    tokens_remaining: int
    tokens_per_minute: int
    count_tokens: Callable[[str], int]
    input_tokens_per_minute: int | None = None
    output_tokens_per_minute: int | None = None
    stopped: str | None = None

    def reserve(self, request):
        prompt, completion = reserve_tokens(request, self.count_tokens)
        total = prompt + completion
        if not self.requests_remaining or total > self.tokens_remaining:
            self.stopped = "remaining_daily_quota"
        elif (
            total > self.tokens_per_minute
            or (self.input_tokens_per_minute is not None and prompt > self.input_tokens_per_minute)
            or (self.output_tokens_per_minute is not None and completion > self.output_tokens_per_minute)
        ):
            self.stopped = "per_minute_token_limit"
        if self.stopped:
            raise httpx.RequestError("Verified Groq quota cannot cover this request")
        self.requests_remaining -= 1
        self.tokens_remaining -= total
        return {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": total}

    def reconcile(self, response, record):
        rate_limits = {}
        for field in ("remaining-requests", "remaining-tokens", "limit-tokens"):
            value = response.headers.get(f"x-ratelimit-{field}", "")
            if value.isdecimal():
                rate_limits[field] = int(value)
        record["rate_limits"] = rate_limits
        usage = record.get("usage", {})
        if not response.is_success:
            self.stopped = "groq_http_error"
        elif any(key not in rate_limits for key in ("remaining-requests", "limit-tokens")):
            self.stopped = "missing_groq_rate_limit_headers"
        elif any(key not in usage for key in ("prompt_tokens", "completion_tokens", "total_tokens")):
            self.stopped = "missing_groq_token_usage"
        elif record.get("model") != FREE_QUOTA_MODEL:
            self.stopped = "unexpected_groq_model"
        elif any(usage[key] > limit for key, limit in record["reserved_tokens"].items()):
            self.stopped = "reported_tokens_exceeded_reservation"
        else:
            self.requests_remaining = min(self.requests_remaining, rate_limits["remaining-requests"])
            self.tokens_per_minute = min(self.tokens_per_minute, rate_limits["limit-tokens"])
            if self.requests_remaining == 0:
                self.stopped = "remaining_daily_quota"


def load_free_quota(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if data["plan"].casefold() != "free" or data["model"] != FREE_QUOTA_MODEL or data["other_traffic_paused"] is not True:
        raise ValueError("Confirm the Free model quota and pause other traffic sharing the allowance")
    elapsed = datetime.now(timezone.utc) - datetime.fromisoformat(data["verified_at"])
    if not timedelta(0) <= elapsed <= timedelta(minutes=30):
        raise ValueError("Confirm the quota in Groq Console within the last 30 minutes")
    limits = {}
    for name in ("requests_remaining", "tokens_remaining", "tokens_per_minute",
                 "input_tokens_per_minute", "output_tokens_per_minute"):
        value = data.get(name)
        if name in ("input_tokens_per_minute", "output_tokens_per_minute") and value is None:
            continue
        if type(value) is not int or value <= 0:
            raise ValueError(f"Expected a positive verified value for {name}")
        limits[name] = value
    import tiktoken

    encoding = tiktoken.get_encoding("o200k_base")
    return FreeQuota(**limits, count_tokens=lambda value: len(encoding.encode_ordinary(value)))


class MeteredTransport(httpx.BaseTransport):
    def __init__(self, inner, budget, min_interval_seconds=0, quota=None):
        self.inner = inner
        self.budget = budget
        self.records = []
        self.min_interval_seconds = min_interval_seconds
        self.next_dispatch_at = 0.0
        self.quota = quota

    @property
    def complete(self):
        return (
            len(self.records) >= self.budget
            or bool(self.quota and self.quota.stopped)
            or any(row.get("http_status") in (401, 403, 429) for row in self.records)
        )

    def handle_request(self, request):
        if self.complete or request.method != "POST" or str(request.url) != ENDPOINT:
            raise httpx.RequestError("Live evaluation request was blocked")
        record = {"attempt": len(self.records) + 1}
        if self.quota:
            record["reserved_tokens"] = self.quota.reserve(request)
        wait = self.next_dispatch_at - perf_counter()
        if wait > 0:
            sleep(wait)
        self.records.append(record)
        started = perf_counter()
        self.next_dispatch_at = started + self.min_interval_seconds
        try:
            response = self.inner.handle_request(request)
            record["http_status"] = response.status_code
            if response.status_code == 429:
                delay = response.headers.get("retry-after", "")
                if delay.isdecimal():
                    record["retry_after_seconds"] = int(delay)
            response.read()
            if response.is_success:
                try:
                    raw = response.json()
                    record["model"] = raw.get("model") if isinstance(raw.get("model"), str) else None
                    usage = raw.get("usage") or {}
                    if isinstance(usage, dict):
                        record["usage"] = {key: usage[key] for key in ("prompt_tokens", "completion_tokens", "total_tokens")
                                           if type(usage.get(key)) is int and usage[key] >= 0}
                except (ValueError, AttributeError):
                    record["usage"] = {}
            if self.quota:
                self.quota.reconcile(response, record)
            return response
        except httpx.RequestError as exc:
            record["transport_error"] = type(exc).__name__
            if self.quota:
                self.quota.stopped = "uncertain_transport_usage"
            raise
        finally:
            record["latency_ms"] = round(1000 * (perf_counter() - started), 1)

    def close(self):
        self.inner.close()


def run_live(records, allowed, model, key, timeout, meter, results):
    from fastapi.testclient import TestClient
    from app.api.v1.query import get_synthesis_service
    from app.core.config import get_settings
    from app.core.rate_limiter import get_query_rate_limiter
    from app.main import app
    from app.synthesis.groq_provider import GroqSynthesisProvider
    from app.synthesis.service import SynthesisService

    scopes = {(row.collection_id, row.query_text): getattr(row, "document_id", None) for row in records}

    class FixtureProvider(GroqSynthesisProvider):
        def synthesize(self, payload):
            try:
                validate_payload(payload, allowed, scopes)
                document = scopes[payload.collection_id, payload.query]
                if document and any(item.document_id != document for item in payload.evidence_items):
                    raise ValueError("Evidence was outside the approved document scope")
            except ValueError:
                if meter.quota:
                    meter.quota.stopped = "fixture_scope_violation"
                raise
            self.input_payload = payload
            return super().synthesize(payload)

    get_settings(force_reload=True)
    with httpx.Client(transport=meter, timeout=timeout, trust_env=False, follow_redirects=False) as http:
        provider = FixtureProvider(key, model, timeout, http_client=http, max_retries=0)
        service = SynthesisService(provider)
        app.dependency_overrides[get_synthesis_service] = lambda: service
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                for row in records:
                    if meter.complete:
                        break
                    get_query_rate_limiter().reset()
                    provider.input_payload = None
                    first = len(meter.records)
                    started = perf_counter()
                    query = {"collection_id": row.collection_id, "query": row.query_text}
                    if document := getattr(row, "document_id", None):
                        query["document_id"] = document
                    response = client.post("/api/v1/query", json=query)
                    results.append({"case_id": row.query_id, "question": row.query_text, "collection": row.collection_id,
                                    "expected": row.normalized_outcome.value, "expected_documents": row.expected_document_ids,
                                    "expected_chunks": row.expected_chunk_ids, "expected_pages": row.expected_pages,
                                    "latency_ms": round(1000 * (perf_counter() - started), 1), "api_status": response.status_code,
                                    "mechanical_result": response.json() if response.is_success else None,
                                    "sent_evidence": [item.model_dump(mode="json") for item in provider.input_payload.evidence_items]
                                    if provider.input_payload else [], "requests": meter.records[first:]})
        finally:
            app.dependency_overrides.pop(get_synthesis_service, None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Authorize real requests using a non-production key and the pinned fixtures.")
    parser.add_argument("--max-requests", type=int, default=3)
    parser.add_argument("--case", action="append", help="Run a specific pinned case ID. May be repeated.")
    parser.add_argument("--model", default="openai/gpt-oss-120b")
    parser.add_argument("--timeout", type=float, default=10)
    parser.add_argument("--min-interval-seconds", type=int, default=0,
                        help="Minimum time between outbound request starts.")
    parser.add_argument("--free-quota-file", type=Path, help="Fresh, verified headroom for a Free non-production project.")
    parser.add_argument("--output", type=Path, required=True, help="New local JSON report path.")
    args = parser.parse_args()
    if not args.live:
        parser.error("Pass --live only after authorizing non-production Groq requests for the pinned fixtures")
    if not 1 <= args.max_requests <= 47 or not 2 <= args.timeout <= 30:
        parser.error("Use a request budget of 1–47 and a timeout of 2–30 seconds")
    if not 0 <= args.min_interval_seconds <= 120:
        parser.error("Use an outbound request interval of 0–120 seconds")
    quota = None
    key_variable = "GROQ_API_KEY"
    if args.free_quota_file:
        if args.model != FREE_QUOTA_MODEL or args.min_interval_seconds < 62:
            parser.error(f"Free quota enforcement uses {FREE_QUOTA_MODEL} and an interval of at least 62 seconds")
        try:
            quota = load_free_quota(args.free_quota_file)
        except (ImportError, KeyError, OSError, TypeError, ValueError):
            parser.error("Provide verified Free quota, its verification time and the local tiktoken dependency")
        key_variable = "NON_PRODUCTION_GROQ_API_KEY"
    key = os.environ.get(key_variable, "").strip()
    if not key:
        parser.error(f"Set the authorized non-production {key_variable} in the environment")

    output = args.output.resolve()
    old_directory = Path.cwd()
    logging.disable(logging.CRITICAL)
    with TemporaryDirectory(prefix="citenza-groq-fixtures-") as folder:
        target = Path(folder)
        records, allowed = prepare_fixtures(target)
        if args.case:
            known = {record.query_id: record for record in records}
            if set(args.case) - known.keys():
                parser.error("Every --case must identify a pinned question")
            records = [known[case] for case in dict.fromkeys(args.case)]
        for name in ("DATABASE_URL", "DIRECT_DATABASE_URL", "MIGRATION_DATABASE_URL", "WORKER_DATABASE_URL",
                     "DEPLOYMENT_PROFILE", "FIREBASE_PROJECT_ID", "FIREBASE_SERVICE_ACCOUNT_JSON",
                     "RELEASE_MAINTENANCE_TOKEN", "GROQ_API_KEY", "NON_PRODUCTION_GROQ_API_KEY"):
            os.environ.pop(name, None)
        os.environ.update(APP_ENV="test", PYTHON_DOTENV_DISABLED="1", STORAGE_PROVIDER="local",
                          SYNTHESIS_PROVIDER="mock", RETRIEVAL_MODE="lexical_only", HF_HUB_OFFLINE="1",
                          INDEXES_DIR=str(target / "data/indexes"), PROCESSED_DIR=str(target / "data/processed"))
        meter = MeteredTransport(httpx.HTTPTransport(retries=0, trust_env=False), args.max_requests,
                                 args.min_interval_seconds, quota)
        results = []
        with output.open("x", encoding="utf-8") as stream:
            try:
                os.chdir(target)
                run_live(records, allowed, args.model, key, args.timeout, meter, results)
            finally:
                os.chdir(old_directory)
                report = {"requested_model": args.model, "request_budget": args.max_requests,
                          "min_interval_seconds": args.min_interval_seconds,
                          "quota_stop_reason": quota.stopped if quota else None,
                          "requested_cases": len(records), "evaluated_cases": len(results),
                          "requests_made": len(meter.records), "results": results}
                escaped_key = json.dumps(key, ensure_ascii=False)[1:-1]
                stream.write(json.dumps(report, indent=2, ensure_ascii=False).replace(escaped_key, "[REDACTED]"))
    print(f"Saved {len(results)} case results from {len(meter.records)} requests to {str(output).replace(key, '[REDACTED]')}")


if __name__ == "__main__":
    main()
