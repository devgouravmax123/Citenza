"""Development fixtures for answer sufficiency and the opt-in evaluator."""
from types import SimpleNamespace

import httpx
import pytest

from app.schemas.safety_gate import AnswerDisposition, RegulatoryStatus, ValidatedExcerptItem
from app.schemas.synthesis import ClaimCitation, SynthesisEvidenceItem, SynthesisInput, SynthesisOutput, SynthesisStatus
from app.synthesis.service import SynthesisService
from app.synthesis import service
from evaluation.phase3b_live import ENDPOINT, FREE_QUOTA_MODEL, FreeQuota, MeteredTransport, prepare_fixtures, validate_payload


def excerpt(text, name="policy", title=None):
    return ValidatedExcerptItem(excerpt_id=name, source_chunk_id=name, document_id=name, title=title,
        page_start=2, page_end=2, excerpt_text=text, regulatory_status=RegulatoryStatus.UNRESOLVED,
        status_reason="Development fixture", collection_id="fixture")


class ExtractiveFixture:
    payload = None

    def synthesize(self, payload):
        self.payload = payload
        return SynthesisOutput(status=SynthesisStatus.FULLY_ANSWERED, answer="Fixture answer", claims=[
            ClaimCitation(claim_text=item.text, supporting_chunk_ids=[item.chunk_id]) for item in payload.evidence_items])


def answer(query, excerpts, provider):
    return SynthesisService(provider).synthesize_answer(
        query, excerpts, AnswerDisposition.VERIFIED_HISTORICAL_EXCERPTS, [], collection_id="fixture", policy_type="general_static",
    )


@pytest.mark.parametrize(("query", "source"), [
    ("What percentage discount is available to returning subscribers?", "Returning subscribers receive special discounts."),
    ("What date does the free return policy begin?", "The free return policy applies to all new subscriptions."),
    ("Does queue routing notify DeskPilot or AlertBridge?", "Queue routing sends notifications to the duty desk."),
    ("Which supplier provides the air filter?", "The air filter must be replaced monthly."),
    ("What electrical safety certification must building inspectors supply?", "Building inspectors attend a refresher annually."),
    ("What retention timeframe applies to paper receipts?", "Digital invoices are retained for 45 days. Paper receipts must be signed."),
    ("How are laboratory samples copied into archived invoices?", "Laboratory samples go to the testing lab. The finance team copies receipts into archived invoices."),
])
def test_controlled_abstention_for_unestablished_explicit_detail(query, source):
    provider = ExtractiveFixture()
    assert answer(query, [excerpt(source)], provider).status == SynthesisStatus.ABSTAINED
    assert provider.payload is None


def test_explicit_negative_and_numeric_limits_are_valid():
    p = ExtractiveFixture()
    result = answer("Does queue routing notify DeskPilot?", [excerpt("The shared queue does not send any events to DeskPilot.")], p)
    assert result.status == SynthesisStatus.FULLY_ANSWERED
    p = ExtractiveFixture()
    result = answer("What percentage discount applies?", [excerpt("Annual subscribers receive a 12 percent discount.")], p)
    assert result.status == SynthesisStatus.FULLY_ANSWERED


def test_two_named_sources_require_coverage_but_keep_independent_answers():
    p = ExtractiveFixture()
    first = excerpt("The renewal deadline is January 20.", "field", "Policy FC-2025/12")
    second = excerpt("The renewal deadline is February 10.", "lab", "Policy FC-2025/13")
    query = "Compare the renewal date in FC-2025/12 versus FC-2025/13."
    partial = answer(query, [first], p)
    assert partial.status == SynthesisStatus.PARTIALLY_ANSWERED and partial.unresolved_subquestions
    assert [c.citations[0].document_id for c in partial.claims] == ["field"]
    full = answer(query, [first, second], p)
    assert full.status == SynthesisStatus.FULLY_ANSWERED
    assert {c.citations[0].document_id for c in full.claims} == {"field", "lab"}


def test_keeps_bounded_relevant_text_and_its_exception(monkeypatch):
    monkeypatch.setattr(service, "get_settings", lambda: SimpleNamespace(max_synthesis_evidence_chunks=2,
                                                                          max_synthesis_evidence_bytes=650))
    source = "Files are retained for 30 days. Except for protected records, which are kept indefinitely. " + "Background appendix. " * 100
    provider = ExtractiveFixture()
    result = answer("How long are files retained?", [excerpt(source)], provider)
    assert result.status == SynthesisStatus.FULLY_ANSWERED
    sent = provider.payload.evidence_items[0].text
    assert sent in source and "Except for protected records" in sent and "Background appendix" not in sent


def test_duration_policy_applicability_preserves_both_sources():
    query = "Does the 365-day cold archive retention policy apply to PostgreSQL database backup snapshots?"
    archive = excerpt("Telemetry moves into cold archives for 365 days.", "archive")
    database = excerpt("PostgreSQL database snapshots are retained for 30 days.", "database")
    other = excerpt("Cold archives are retained for 7 days.", "unrelated")
    provider = ExtractiveFixture()
    result = answer(query, [database, other, archive], provider)
    assert {item.chunk_id for item in provider.payload.evidence_items} == {"database", "archive"}
    assert result.status == SynthesisStatus.FULLY_ANSWERED
    assert answer(query, [database, other], provider).status == SynthesisStatus.PARTIALLY_ANSWERED


def test_keeps_grounded_part_when_optional_other_claim_is_unsupported():
    class Provider:
        def synthesize(self, payload):
            return SynthesisOutput(status=SynthesisStatus.FULLY_ANSWERED, answer="Two details.", claims=[
                ClaimCitation(claim_text="Files are retained for 30 days.", supporting_chunk_ids=["policy"]),
                ClaimCitation(claim_text="The annual compensation is 700 euros.", supporting_chunk_ids=["policy"]),
            ])

    result = answer("How long are files retained, and how much compensation is paid?",
                    [excerpt("Files are retained for 30 days.")], Provider())
    assert result.status == SynthesisStatus.PARTIALLY_ANSWERED
    assert "30 days" in result.answer and "700 euros" not in result.answer


def test_live_transport_enforces_budget_and_records_usage():
    sent = []

    def serve(request):
        sent.append(request)
        return httpx.Response(200, json={"model": "authorized", "usage": {"prompt_tokens": 9, "completion_tokens": 3}})

    meter = MeteredTransport(httpx.MockTransport(serve), 1)
    with httpx.Client(transport=meter) as client:
        with pytest.raises(httpx.RequestError):
            client.post("https://example.invalid")
        assert client.post(ENDPOINT).is_success
        with pytest.raises(httpx.RequestError):
            client.post(ENDPOINT)
    assert len(sent) == 1 and meter.records[0]["usage"] == {"prompt_tokens": 9, "completion_tokens": 3}


def test_live_terminates_after_rate_limit():
    meter = MeteredTransport(httpx.MockTransport(lambda _: httpx.Response(429, headers={"Retry-After": "60"})), 3)
    with httpx.Client(transport=meter) as client:
        assert client.post(ENDPOINT).status_code == 429
        assert meter.complete and meter.records[0]["retry_after_seconds"] == 60
        with pytest.raises(httpx.RequestError):
            client.post(ENDPOINT)


def test_live_transport_spaces_requests_without_extending_budget(monkeypatch):
    now = 100.0
    starts = []

    def wait(seconds):
        nonlocal now
        now += seconds

    def serve(_request):
        starts.append(now)
        return httpx.Response(200)

    monkeypatch.setattr("evaluation.phase3b_live.perf_counter", lambda: now)
    monkeypatch.setattr("evaluation.phase3b_live.sleep", wait)
    meter = MeteredTransport(httpx.MockTransport(serve), 2, min_interval_seconds=62)
    with httpx.Client(transport=meter) as client:
        assert client.post(ENDPOINT).is_success
        assert client.post(ENDPOINT).is_success
        with pytest.raises(httpx.RequestError):
            client.post(ENDPOINT)
    assert starts == [100, 162]


@pytest.mark.parametrize(("daily_tokens", "minute_tokens", "expected"), [
    (1500, 8000, "remaining_daily_quota"),
    (200000, 1500, "per_minute_token_limit"),
])
def test_free_quota_blocks_unaffordable_request_before_dispatch(daily_tokens, minute_tokens, expected):
    quota = FreeQuota(26, daily_tokens, minute_tokens, count_tokens=lambda _: 300)

    def unexpected_dispatch(_request):
        pytest.fail("Request exceeded verified headroom")

    meter = MeteredTransport(httpx.MockTransport(unexpected_dispatch), 26, quota=quota)
    with httpx.Client(transport=meter) as client:
        with pytest.raises(httpx.RequestError, match="Verified Groq quota"):
            client.post(ENDPOINT, json={"max_completion_tokens": 768})
    assert quota.stopped == expected
    assert meter.complete and meter.records == []
    assert quota.requests_remaining == 26 and quota.tokens_remaining == daily_tokens


@pytest.mark.parametrize(("headers", "expected"), [
    ({"x-ratelimit-remaining-requests": "0", "x-ratelimit-limit-tokens": "8000"}, "remaining_daily_quota"),
    ({}, "missing_groq_rate_limit_headers"),
])
def test_free_quota_honors_provider_reported_headroom(headers, expected):
    usage = {"prompt_tokens": 1100, "completion_tokens": 200, "total_tokens": 1300}
    quota = FreeQuota(26, 200000, 8000, count_tokens=lambda _: 300)
    meter = MeteredTransport(httpx.MockTransport(lambda _: httpx.Response(
        200, headers=headers, json={"usage": usage, "model": FREE_QUOTA_MODEL},
    )), 26, quota=quota)
    with httpx.Client(transport=meter) as client:
        assert client.post(ENDPOINT, json={"max_completion_tokens": 768}).is_success
        with pytest.raises(httpx.RequestError):
            client.post(ENDPOINT, json={"max_completion_tokens": 768})
    assert quota.stopped == expected
    assert len(meter.records) == 1
    assert meter.records[0]["usage"] == usage
    assert meter.records[0]["reserved_tokens"]["total_tokens"] == 2092


def test_live_rejects_unapproved_evidence_even_when_claiming_a_pinned_chunk(tmp_path):
    rows, checked = prepare_fixtures(tmp_path)
    case = next(row for row in rows if row.collection_id == "general_synthetic")
    chunk_id, (chunk, doc) = next(iter(checked[case.collection_id].items()))
    item = SynthesisEvidenceItem(chunk_id=chunk_id, document_id=chunk["document_id"], text="Private upload contents",
                                page_start=chunk["page_start"], page_end=chunk["page_end"], collection_id=case.collection_id,
                                title=doc["title"], issue_date=doc.get("issue_date"), circular_number=doc.get("circular_number"),
                                regulatory_status="UNRESOLVED", status_reason="Fixture")
    payload = SynthesisInput(query=case.query_text, collection_id=case.collection_id, evidence_items=[item])
    approved = {(case.collection_id, case.query_text)}
    with pytest.raises(ValueError, match="did not match"):
        validate_payload(payload, checked, approved)
    validate_payload(payload.model_copy(update={"evidence_items": [item.model_copy(update={"text": chunk["text"]})]}), checked, approved)
