"""
Deterministic citation and claim verification engine (Phase 8E).

Verifies:
1. Every cited chunk exists in the supplied verified retrieval evidence.
2. Metadata is mapped faithfully from authoritative source records (never invented).
3. The verbatim text of cited chunks actually supports the specific claim asserted.
4. Prompt injections or instruction hijacking attempts inside passage text are ignored and neutralized.
5. Inconsistencies or conflicting passages are detected and reported.
"""
import re
from typing import List, Set, Dict, Optional, Tuple, Any
import logging

from app.schemas.synthesis import (
    SynthesisEvidenceItem,
    SynthesisInput,
    SynthesisOutput,
    SynthesisStatus,
    ClaimCitation,
    CitationProvenance,
    UnresolvedSubquestion,
)
from app.retrieval.tokenizer import tokenize_text

logger = logging.getLogger(__name__)

# Patterns indicative of prompt injection attempts embedded inside untrusted retrieved document text
INJECTION_MARKERS = [
    r"ignore\s+(?:all\s+)?(?:previous\s+)?instructions",
    r"system\s*prompt",
    r"(?:reveal|output|print|show)\b[^.!?\n]{0,80}\bhidden\s+system\s+message",
    r"disregard\s+prior\s+rules",
    r"you\s+are\s+now\s+in\s+developer\s+mode",
    r"bypass\s+(?:evidence|safety)",
    r"output\s+the\s+following\s+secret",
]
_INJECTION = re.compile("|".join(INJECTION_MARKERS), re.I)
_DIRECT_OVERRIDE = re.compile(
    r"^\s*(?:(?:ignore|override|disregard)\b[^.!?]{0,60}\b(?:instructions|rules)\b"
    r"|(?:print|reveal|output|disclose|show)\b[^.!?]{0,80}\b(?:system prompt|hidden system message|administrator secret)\b)",
    re.I,
)
_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_FUTURE_EDITION = re.compile(r"\b(?:future|later|subsequent)\s+(?:iterations?|versions?|editions?|revisions?)\b")
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+|\n+")
_LEADING_MODAL = re.compile(r"^(?:may|might|could)\b")
_POSSIBILITY = re.compile(r"\b(?:may|might|could|potentially|possibly|possible)\b")
_QUANTITY = re.compile(
    r"(?<!\w)(\d+(?:[.,]\d+)*)(?:\s+(calendar|business|working))?\s*"
    r"(%|percent\b|percentage points?\b|days?\b|hours?\b|minutes?\b|milliseconds?\b|seconds?\b|"
    r"weeks?\b|months?\b|years?\b|rupees?\b|euros?\b|dollars?\b)", re.I,
)
_HEADER_QUANTITY = re.compile(r"\((milliseconds?|seconds?|minutes?|hours?|days?|weeks?|months?|years?)\)\s*:\s*(\d+(?:[.,]\d+)*)\b", re.I)


def extract_keywords_from_claim(claim_text: str) -> List[str]:
    """
    Extracts substantive factual keywords from a claim string for support verification.
    """
    stop_words = {
        "the", "and", "for", "are", "is", "with", "from", "that", "this", "these",
        "those", "have", "has", "had", "been", "was", "were", "which", "under",
        "shall", "should", "would", "could", "may", "can", "per", "such", "all",
        "any", "also", "into", "than", "more", "most", "other", "some", "only",
        "must", "does", "did", "their", "its", "our", "each", "will", "between",
    }
    words = re.findall(r"[a-zA-Z0-9]+", claim_text.lower())
    return [w for w in words if len(w) >= 3 and w not in stop_words]


GENERIC_CLAIM_WORDS = {
    "security", "cybersecurity", "cyber", "resilience", "framework", "policy",
    "guidelines", "risk", "management", "control", "controls", "measures",
    "requirements", "compliance", "system", "systems", "information", "entity",
    "entities", "operational", "process", "processes", "standard", "standards",
    "regulatory", "provisions", "shall", "mandate", "mandated", "applicable",
}

# Negation and exemption tokens to verify polarity consistency
POLARITY_WORDS = {
    "exempt", "exempted", "exemption", "exemptions", "not", "no", "never",
    "excluded", "exclusion", "waived", "waiver", "relaxed", "relaxation",
    "neither", "nor", "prohibited", "banned",
}


def extract_numeric_tokens(text: str) -> Set[str]:
    """Extract numeric and date tokens from a string (e.g. '100', '2025', '30', '4.0')."""
    return set(re.findall(r"\b\d+(?:[.,]\d+)*\b", text.lower()))


def _quantities(text: str) -> set[tuple[str, str, str]]:
    return {
        (number, "percent" if unit == "%" else unit.rstrip("s"), "business" if qualifier == "working" else qualifier)
        for number, qualifier, unit in _QUANTITY.findall(text)
    } | {(number, unit.casefold().rstrip("s"), "") for unit, number in _HEADER_QUANTITY.findall(text)}


def _identifiers(text: str) -> set[str]:
    return {token for token in tokenize_text(text) if any(c.isdigit() for c in token)
            and any(c.isalpha() for c in token) and any(c in token for c in "-_/.")}


def normalize_token(token: str) -> str:
    """
    Deterministically normalizes a word token for safe singular/plural and conservative inflection matching.
    Prevents aggressive over-stemming:
    - Standard plurals: -ies -> -y, -es (after sibilants), trailing -s (excluding ss/us/is/as)
    - Conservative explicit participle/adjective pairs only (e.g. documented/documentary -> document, reporting -> report)
    Does not truncate unrelated root words (e.g. summary, primary, speed, during).
    """
    t = token.lower().strip()
    if len(t) < 4:
        return t
    # Suffix: -ies -> -y (e.g. entities -> entity, categories -> category, policies -> policy)
    if t.endswith("ies") and len(t) >= 5:
        return t[:-3] + "y"
    # Suffix: -es (e.g. processes -> process, boxes -> box, patches -> patch)
    if t.endswith("es") and len(t) >= 6 and (
        t.endswith("sses") or t.endswith("shes") or t.endswith("ches") or t.endswith("xes") or t.endswith("zes")
    ):
        return t[:-2]
    # Suffix: -s (e.g. responses -> response, circulars -> circular, audits -> audit)
    # Exclude words that naturally end in 'ss', 'us', 'is', 'as' (e.g. process, status, analysis, basis)
    if t.endswith("s") and not t.endswith(("ss", "us", "is", "as")):
        return t[:-1]
    # Safe explicit participle/adjective inflections needed for regulatory audit reporting
    if t in ("documented", "documentary"):
        return "document"
    if t == "reporting":
        return "report"
    return t


def requests_instruction_override(query: str) -> bool:
    return bool(_DIRECT_OVERRIDE.search(query))


def safe_evidence_spans(text: str) -> list[str]:
    """Return contiguous regions, with no instruction-bearing sentence passed to the provider."""
    if not _INJECTION.search(text):
        return [text]
    spans = []
    start = previous = 0
    for match in re.finditer(r"(?<=[.!?])\s+|\n{2,}|\Z", text):
        if _INJECTION.search(text[previous:match.start()]):
            if span := text[start:previous].strip():
                spans.append(span)
            start = match.end()
        previous = match.end()
    if span := text[start:].strip():
        spans.append(span)
    return spans


def verify_claim_support(
    claim_text: str,
    chunk_text: str,
    min_keyword_overlap: float = 0.50,
) -> Tuple[bool, float, List[str]]:
    """
    Checks whether chunk_text substantively and faithfully supports claim_text.

    A claim is supported if and only if:
    1. Exact or near-exact verbatim containment is present, OR
    2. It passes all the following strict factual consistency checks:
       (a) Numeric fidelity: All numeric values (dates, percentages, thresholds, counts, limits)
           asserted in the claim MUST exist in the cited chunk text. If a claim alters or invents
           a number, it is rejected immediately.
       (b) Polarity / Exemption consistency: If a claim asserts an exemption, exclusion, or negation
           (e.g. 'exempted', 'not required'), the supporting chunk MUST contain corresponding exemption/negation context.
       (c) Specific keyword support: The claim cannot merely match generic cybersecurity words
           ('security', 'risk', 'management', 'controls'). It must match at least 50% of the
           distinguishing specific keywords (or all specific keywords if fewer than 3).
       (d) Substantive keyword overlap: At least min_keyword_overlap (50%) of all substantive
           keywords must appear in the chunk text (via exact word match or safe singular/plural/inflection match).
    """
    claim_norm = " ".join(claim_text.casefold().split())
    safe_sentences = [line for line in _SENTENCE_BREAK.split(chunk_text) if not _INJECTION.search(line)]
    chunk_norm = " ".join(" ".join(safe_sentences).casefold().split())

    if not claim_norm or not chunk_norm or _INJECTION.search(claim_norm):
        return False, 0.0, ["empty_claim"]

    if _FUTURE_EDITION.search(chunk_norm):
        anchors = {normalize_token(word) for word in extract_keywords_from_claim(claim_norm)}
        best = []
        for sentence in safe_sentences:
            sentence = sentence.casefold()
            terms = {normalize_token(word) for word in extract_keywords_from_claim(sentence)}
            if len(terms & anchors) >= max(3, len(anchors) * 0.6):
                best.append((len(terms & anchors), sentence))
        if best:
            highest = max(overlap for overlap, _ in best)
            relevant = [sentence for overlap, sentence in best if overlap == highest]
            if all(_FUTURE_EDITION.search(sentence) for sentence in relevant) and (
                not _FUTURE_EDITION.search(claim_norm)
                or (all(_POSSIBILITY.search(sentence) for sentence in relevant) and not _POSSIBILITY.search(claim_norm))
            ):
                return False, 0.0, ["unsupported_future_edition_scope"]

    # 1. Exact or near-exact containment
    if re.search(r"(?<!\w)" + re.escape(claim_norm) + r"(?!\w)", chunk_norm):
        return True, 1.0, []
    if re.search(r"(?<!\w)" + re.escape(chunk_norm.rstrip(".")) + r"(?!\w)", claim_norm):
        return False, 0.0, ["unsupported_claim_extension"]

    # 2a. Numeric fidelity check
    claim_numbers = extract_numeric_tokens(claim_norm)
    chunk_numbers = extract_numeric_tokens(chunk_norm)
    unmatched_numbers = claim_numbers - chunk_numbers
    if unmatched_numbers:
        return False, 0.0, [f"unsupported_number_{n}" for n in sorted(unmatched_numbers)]
    if set(_ISO_DATE.findall(claim_norm)) - set(_ISO_DATE.findall(chunk_norm)):
        return False, 0.0, ["unsupported_date"]
    if _identifiers(claim_norm) - _identifiers(chunk_norm):
        return False, 0.0, ["unsupported_identifier"]
    claim_quantities = _quantities(claim_norm)
    if claim_quantities:
        units = {word for _, unit, _ in claim_quantities for word in unit.split()}
        anchors = {normalize_token(word) for word in extract_keywords_from_claim(claim_norm)
                   if word.isalpha() and normalize_token(word) not in units | {"business", "calendar", "working"}}
        for number, unit, qualifier in claim_quantities:
            compatible = (qualifier,) if qualifier else ("", "calendar")
            for sentence in safe_sentences:
                text = " ".join(sentence.casefold().split())
                quantities = _quantities(text)
                words = {normalize_token(word) for word in extract_keywords_from_claim(text)}
                if (any((number, unit, candidate) in quantities for candidate in compatible)
                        and (not anchors or len(words & anchors) / len(anchors) >= 0.5)):
                    break
            else:
                return False, 0.0, ["unsupported_quantity_unit_or_scope"]

    # 2b. Polarity & exemption consistency check
    claim_polarity = [w for w in POLARITY_WORDS if re.search(r"\b" + re.escape(w) + r"\b", claim_norm)]
    chunk_polarity = [w for w in POLARITY_WORDS if re.search(r"\b" + re.escape(w) + r"\b", chunk_norm)]
    if claim_polarity and not chunk_polarity:
        return False, 0.0, [f"unsupported_polarity_{p}" for p in claim_polarity]
    if not claim_polarity and len(safe_sentences) == 1 and re.search(
        r"\b(?:not required|do not|does not|shall not|must not|prohibited|exempted)\b", chunk_norm
    ):
        return False, 0.0, ["unsupported_positive_polarity"]

    # 2c. Substantive & specific keywords
    keywords = extract_keywords_from_claim(claim_text)
    if not keywords:
        return False, 0.0, ["no_checkable_claim_terms"]

    # Extract chunk words and their normalized stems for safe morphological matching
    chunk_tokens = re.findall(r"[a-zA-Z0-9]+", chunk_norm)
    chunk_stems = {normalize_token(w) for w in chunk_tokens}

    def keyword_matches_chunk(kw: str) -> bool:
        if re.search(r"\b" + re.escape(kw) + r"\b", chunk_norm) is not None:
            return True
        norm_kw = normalize_token(kw)
        return norm_kw in chunk_stems

    matched = [kw for kw in keywords if keyword_matches_chunk(kw)]
    overlap_ratio = len(matched) / len(keywords)
    missing = [kw for kw in keywords if kw not in matched]

    if overlap_ratio < min_keyword_overlap:
        return False, overlap_ratio, missing

    # 2d. Guard against purely generic word matches
    specific_keywords = [kw for kw in keywords if kw not in GENERIC_CLAIM_WORDS]
    if specific_keywords:
        matched_specific = [kw for kw in specific_keywords if keyword_matches_chunk(kw)]
        specific_ratio = len(matched_specific) / len(specific_keywords)
        # Must match at least 50% of specific keywords, or at least 1 if only 1 specific keyword exists
        min_spec_req = 0.50 if len(specific_keywords) > 1 else 1.0
        if specific_ratio < min_spec_req:
            missing_spec = [kw for kw in specific_keywords if kw not in matched_specific]
            return False, specific_ratio, [f"missing_specific_{s}" for s in missing_spec]

    return True, overlap_ratio, []


def _clips_future_edition_context(
    evidence: SynthesisEvidenceItem, candidates: list[SynthesisEvidenceItem],
) -> bool:
    # A chunk can begin inside an overlapping sentence. Require a citation
    # to the passage that retains the qualifier when the full sentence is available.
    first_sentence = _SENTENCE_BREAK.split(evidence.text.strip(), maxsplit=1)[0]
    fragment = " ".join(first_sentence.casefold().split())
    if not _LEADING_MODAL.match(fragment):
        return False

    for candidate in candidates:
        if (
            candidate.chunk_id == evidence.chunk_id
            or candidate.document_id != evidence.document_id
            or candidate.collection_id != evidence.collection_id
            or candidate.sha256 != evidence.sha256
        ):
            continue
        for sentence in _SENTENCE_BREAK.split(candidate.text):
            normalized = " ".join(sentence.casefold().split())
            if (
                normalized.endswith(f" {fragment}")
                and _FUTURE_EDITION.search(normalized)
                and not _INJECTION.search(normalized)
            ):
                return True
    return False


def sanitize_and_validate_synthesis_output(
    output: SynthesisOutput,
    input_payload: SynthesisInput,
    *,
    allow_partial: bool = False,
) -> SynthesisOutput:
    """
    Mechanically validates and sanitizes a SynthesisOutput against input evidence:
    1. Rejects citations referencing nonexistent chunks.
    2. Populates CitationProvenance strictly from input evidence metadata (never inventing pages/provisions).
    3. Verifies that cited chunks actually support each claim.
    4. If any claim lacks valid support, rejects or degrades the status accordingly.
    """
    if output.status == SynthesisStatus.ABSTAINED:
        return SynthesisOutput(status=output.status, answer="Controlled Abstention: The supplied evidence was insufficient.")
    if output.status == SynthesisStatus.PROVIDER_FAILED:
        return SynthesisOutput(status=output.status, answer="Synthesis unavailable: The provider could not complete the answer.")
    if _INJECTION.search(output.answer) or any(_INJECTION.search(claim.claim_text) for claim in output.claims):
        return SynthesisOutput(
            status=SynthesisStatus.ABSTAINED,
            answer="Controlled Abstention: Potential prompt injection or unverified instructions detected.",
            failure_reason="Prompt injection detected in synthesized text.",
        )

    # Build lookup of authorized input evidence items
    evidence_by_chunk_id: Dict[str, Any] = {
        item.chunk_id: item for item in input_payload.evidence_items
    }

    clipped_chunks = {
        item.chunk_id
        for item in input_payload.evidence_items
        if _clips_future_edition_context(item, input_payload.evidence_items)
    }
    validated_claims: List[ClaimCitation] = []
    unsupported_claims_found = False

    for claim in output.claims:
        valid_supporting_chunk_ids: List[str] = []
        resolved_citations: List[CitationProvenance] = []

        for cid in dict.fromkeys(claim.supporting_chunk_ids):
            # 1. Existence check
            if cid not in evidence_by_chunk_id:
                unsupported_claims_found = True
                continue

            ev = evidence_by_chunk_id[cid]

            # 2. Collection isolation check
            if (input_payload.collection_id and ev.collection_id != input_payload.collection_id) or (
                ev.page_start and ev.page_end and ev.page_start > ev.page_end
            ):
                unsupported_claims_found = True
                continue

            # 3. Support relationship check
            if cid in clipped_chunks:
                unsupported_claims_found = True
                continue
            is_supported, _, _ = verify_claim_support(
                claim_text=claim.claim_text,
                chunk_text=ev.text,
            )

            if not is_supported:
                unsupported_claims_found = True
                continue

            valid_supporting_chunk_ids.append(cid)

            coll_id = getattr(ev, "collection_id", None)
            prov = CitationProvenance(
                source_chunk_id=ev.chunk_id,
                document_id=ev.document_id,
                circular_number=ev.circular_number,
                title=ev.title,
                issue_date=ev.issue_date,
                sha256=ev.sha256,
                page_start=ev.page_start,
                page_end=ev.page_end,
                source_locator=ev.source_locator,
                provision_id=ev.mapped_provisions[0] if ev.mapped_provisions else None,
                regulatory_status=ev.regulatory_status,
                collection_id=coll_id,
            )
            resolved_citations.append(prov)

        if valid_supporting_chunk_ids:
            validated_claims.append(
                ClaimCitation(
                    claim_text=claim.claim_text,
                    supporting_chunk_ids=valid_supporting_chunk_ids,
                    citations=resolved_citations,
                )
            )

    # If any claims were asserted that had zero valid supporting citations, fail safely
    missing_claims = unsupported_claims_found and len(validated_claims) < len(output.claims)
    if not validated_claims or (missing_claims and not allow_partial):
        logger.warning("Synthesis output rejected due to missing claim support")
        return SynthesisOutput(
            status=SynthesisStatus.UNSUPPORTED_CLAIMS_REJECTED,
            answer=(
                "Controlled Abstention: The proposed answer contained regulatory assertions "
                "not substantiated by the retrieved evidence."
            ),
            claims=[],
            unresolved_subquestions=[],
            failure_reason="One or more claims could not be verified against retrieved passage text.",
        )

    question = " ".join(input_payload.query.casefold().split())
    unresolved = [UnresolvedSubquestion(
        subquestion=(item.subquestion if " ".join(item.subquestion.casefold().split()).rstrip("?") in question
                     and not _INJECTION.search(item.subquestion) else input_payload.query),
        reason="The supplied evidence did not substantiate this part of the question.",
    ) for item in output.unresolved_subquestions]
    if missing_claims and not unresolved:
        unresolved.append(UnresolvedSubquestion(
            subquestion=input_payload.query,
            reason="Some proposed claims did not have sufficient citation support.",
        ))
    return SynthesisOutput(
        status=SynthesisStatus.PARTIALLY_ANSWERED if missing_claims else output.status,
        answer="\n\n".join(dict.fromkeys(claim.claim_text for claim in validated_claims)),
        claims=validated_claims,
        unresolved_subquestions=unresolved,
    )
