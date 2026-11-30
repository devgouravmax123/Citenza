import pytest

from app.schemas.synthesis import ClaimCitation, SynthesisEvidenceItem, SynthesisInput, SynthesisOutput, SynthesisStatus
from app.synthesis.verifier import sanitize_and_validate_synthesis_output, verify_claim_support


@pytest.mark.parametrize(
    ("source", "supported", "unsupported"),
    [
        pytest.param(
            "Rental subsidies are available in Recife.",
            "Rental subsidies are available in Recife.",
            "Rental subsidies are available.",
            id="named-geography",
        ),
        pytest.param(
            "Weather grants are offered for the island districts and exclude equipment replacement.",
            "For island districts, weather grants are offered and exclude replacement equipment.",
            "Weather grants are offered for the island districts.",
            id="scope-and-exclusion",
        ),
        pytest.param(
            "From 2035-02-21, night ferries operate during spring term.",
            "Starting on 2035-02-21, night ferries operate during spring term.",
            "Night ferries operate during spring term.",
            id="effective-date",
        ),
        pytest.param(
            "Later editions may describe a satellite calibration method.",
            "Later editions may describe a satellite calibration method.",
            "The edition describes a satellite calibration method.",
            id="edition-and-possibility",
        ),
        pytest.param(
            "Drilling permits renew automatically after 90 days unless the review board issues a suspension.",
            "After 90 days, drilling permits renew automatically unless the review board issues a suspension.",
            "Drilling permits renew automatically after 90 days.",
            id="exception",
        ),
        pytest.param(
            "Storage crates may hold no more than 25 kilograms per pallet.",
            "Storage crates may hold at most 25 kg per pallet.",
            "Storage crates may hold 25 kg per crate.",
            id="maximum-and-denominator",
        ),
        pytest.param(
            "The minimum clearance is 8 meters.",
            "The required clearance is at least 8 meters.",
            "The clearance is at most 8 meters.",
            id="bound-direction",
        ),
        pytest.param(
            "The motor operates between 11 and 17 kilowatts.",
            "The motor operates between 11 and 17 kilowatts.",
            "The motor operates at 17 kilowatts.",
            id="range",
        ),
        pytest.param(
            "Only licensed installers can commission the equipment.",
            "Licensed installers can commission the equipment.",
            "Installers can commission the equipment.",
            id="eligibility",
        ),
        pytest.param(
            "The backup motor starts only if both sensors are offline and the panel is unlocked.",
            "The backup motor starts when both sensors are offline and provided the panel is unlocked.",
            "The backup motor starts when both sensors are offline.",
            id="conjunctive-condition",
        ),
        pytest.param(
            "Operators with a current certificate can restart the valve.",
            "Operators with a current certificate can restart the valve.",
            "Operators can restart the valve.",
            id="relative-eligibility",
        ),
        pytest.param(
            "The alarm sounds if the hall is clear and an operator confirms.",
            "The alarm sounds when the hall is clear and an operator confirms.",
            "The alarm sounds if the hall is clear or an operator confirms.",
            id="conjunction-versus-alternative",
        ),
        pytest.param(
            "Remote transfers cannot contain personal records. Personal records have a separate store.",
            "Remote transfers cannot contain personal records.",
            "Remote transfers contain personal records.",
            id="negative-modal",
        ),
        pytest.param(
            "Sensor logs do not include calibration data. Calibration data is documented separately.",
            "Sensor logs do not include calibration data.",
            "Sensor logs include calibration data.",
            id="negation-with-distractor",
        ),
        pytest.param(
            "Liquid samples are kept at room temperature for 9 business days.",
            "Liquid samples are kept for 9 working days at room temperature.",
            "Liquid samples are kept at room temperature for 9 calendar days.",
            id="measurement-qualifier",
        ),
        pytest.param(
            "Each vial contains 12 milligrams of tracer.",
            "Each vial contains 12 mg of tracer.",
            "Each vial contains 12 grams of tracer.",
            id="measurement-unit",
        ),
        pytest.param(
            "The restriction applies to contracted laboratory staff.",
            "The restriction applies to contracted laboratory staff.",
            "The restriction applies to laboratory staff.",
            id="organizational-population",
        ),
        pytest.param(
            "Library cards are free. This policy applies to residents of Harbor County.",
            "Library cards are free for residents of Harbor County.",
            "Library cards are free.",
            id="adjacent-scope",
        ),
        pytest.param(
            "Courier bags weigh 14 kilograms. Gearboxes weigh 14 pounds.",
            "Courier bags weigh 14 kilograms.",
            "Courier bags weigh 14 pounds.",
            id="same-number-unrelated-unit",
        ),
    ],
)
def test_material_qualifier_discrimination(source, supported, unsupported):
    assert verify_claim_support(supported, source)[0]
    assert not verify_claim_support(unsupported, source)[0]


def evidence(chunk_id, text, *, collection="field", page=1):
    return SynthesisEvidenceItem(
        chunk_id=chunk_id, document_id="guide", collection_id=collection, sha256="a" * 64,
        page_start=page, page_end=page, title="Field guide", text=text,
        regulatory_status="UNRESOLVED", status_reason="Synthetic fixture.",
    )


def verify(claim, citations, excerpts, *, context=(), allow_partial=False, other_claim=None):
    claims = [ClaimCitation(claim_text=claim, supporting_chunk_ids=citations)]
    if other_claim:
        claims.append(other_claim)
    payload = SynthesisInput(query="What does the field guide say?", collection_id="field", evidence_items=excerpts)
    raw = SynthesisOutput(status=SynthesisStatus.FULLY_ANSWERED, answer=claim, claims=claims)
    return sanitize_and_validate_synthesis_output(raw, payload, source_context=context, allow_partial=allow_partial)


@pytest.mark.parametrize(
    ("fragment", "whole", "unsupported"),
    [
        ("Research grants are available.", "From 2040-01-01, research grants are available.",
         "Research grants are available."),
        ("The service fee is 17 credits", "The service fee is 17 credits for municipal offices.",
         "The service fee is 17 credits."),
        ("Freight refunds are available.", "Freight refunds are available. This policy excludes overseas shipments.",
         "Freight refunds are available."),
        ("publish anonymous aggregate statistics.", "Operators may not publish anonymous aggregate statistics.",
         "Operators publish anonymous aggregate statistics."),
    ],
)
def test_shared_boundaries_require_complete_citation(fragment, whole, unsupported):
    clipped = evidence("clipped", fragment, page=2)
    full = evidence("full", whole, page=3)
    rejected = verify(unsupported, ["clipped"], [clipped, full])
    assert rejected.status is SynthesisStatus.UNSUPPORTED_CLAIMS_REJECTED

    retained = verify(whole, ["clipped", "full"], [clipped, full])
    assert retained.status is SynthesisStatus.FULLY_ANSWERED
    cite, = retained.claims[0].citations
    assert (cite.source_chunk_id, cite.document_id, cite.collection_id, cite.page_start) == ("full", "guide", "field", 3)


def test_prompt_trimming_keeps_original_context_and_partial_independent_answer():
    clipped = evidence("report", "Visitor parking is free. The service desk opens at 10 a.m.")
    complete = evidence("report", "After 6 p.m., visitor parking is free. The service desk opens at 10 a.m.")
    other = ClaimCitation(claim_text="The service desk opens at 10 a.m.", supporting_chunk_ids=["report"])
    result = verify("Visitor parking is free.", ["report"], [clipped], context=(complete,), other_claim=other)
    assert result.status is SynthesisStatus.PARTIALLY_ANSWERED
    reply, = result.claims
    assert reply.claim_text == other.claim_text
    assert reply.citations[0].source_chunk_id == "report"


def test_unrelated_scope_and_foreign_source_do_not_change_ordinary_fact():
    note = evidence("report", "The library opens at nine. During examinations the archive is unavailable.")
    foreign = evidence("foreign", "From 2050-06-01, the library opens at nine.", collection="other")
    result = verify("The library opens at nine.", ["report"], [note], context=(foreign,))
    assert result.status is SynthesisStatus.FULLY_ANSWERED
    assert result.claims[0].citations[0].collection_id == "field"


@pytest.mark.parametrize(
    ("fragment", "unsupported"),
    [
        ("may distribute training kits to new volunteers.", "The handbook may distribute training kits to new volunteers."),
        ("Community grants are available only if", "Community grants are available."),
    ],
)
def test_incomplete_boundary_cannot_supply_a_standalone_claim(fragment, unsupported):
    clipped = evidence("clipped", fragment)
    result = verify(unsupported, ["clipped"], [clipped])
    assert result.status is SynthesisStatus.UNSUPPORTED_CLAIMS_REJECTED
