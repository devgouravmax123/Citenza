"""
Synthesis orchestrator service for Citenza.

Coordinates:
1. Converting verified SafetyGate / Retrieval candidates into bounded SynthesisInput.
2. Invoking the configured SynthesisProvider with execution bounds and safe timeout handling.
3. Validating and sanitizing claim-level citations through the verifier engine.
4. Failing safely on provider errors without exposing raw internal errors or leaking credentials.
"""
import logging
import re
from typing import Optional, List, Dict, Any

from app.retrieval.document_intent import definition_statement, definition_topic, document_focus, evidence_priority
from app.core.config import get_settings
from app.schemas.synthesis import (
    SynthesisInput,
    SynthesisOutput,
    SynthesisStatus,
    SynthesisEvidenceItem,
    ClaimCitation,
    UnresolvedSubquestion,
)
from app.schemas.manifest import GroundingPolicyType
from app.schemas.safety_gate import ValidatedExcerptItem, AnswerDisposition
from app.synthesis.provider import (
    SynthesisProvider,
    SynthesisTimeoutError,
    SynthesisUnavailableError,
    SynthesisMalformedOutputError,
)
from app.synthesis.mock_provider import MockSynthesisProvider
from app.synthesis.verifier import safe_evidence_spans, sanitize_and_validate_synthesis_output
from app.synthesis.sufficiency import evidence_sentences, question_needs, source_metadata
from app.grounding.relevance import extract_substantive_query_tokens, check_token_match

logger = logging.getLogger(__name__)

_COMPARISON = re.compile(r"\b(?:compar\w+|differences?|versus|respectively|each\s+(?:document|source))\b", re.I)
_EQUATION_REQUEST = re.compile(r"(?:what is|show|quote) (?:the )?equation\s+\(?([a-z]?\d+(?:\.\d+)*)\)?[?.]?", re.I)


def _numbered_equation(payload):
    """Quote one unambiguous native equation for a direct locator request."""
    match = _EQUATION_REQUEST.fullmatch(payload.query.strip())
    if payload.policy_type != "general_static" or not match:
        return None
    number = match[1].casefold()
    matches = []
    for item in payload.evidence_items:
        locator = item.source_locator
        if not locator or locator.format != "pdf" or locator.method != "native":
            continue
        if not locator.label.casefold().endswith(f" · equation {number}"):
            continue
        matches.extend((item, line.strip()) for line in item.text.splitlines()
                       if line.strip().casefold().endswith(f"({number})") and line.strip() != f"({number})")
    if len(matches) != 1:
        return None
    item, equation = matches[0]
    return SynthesisOutput(status=SynthesisStatus.FULLY_ANSWERED, answer=equation,
                           claims=[ClaimCitation(claim_text=equation, supporting_chunk_ids=[item.chunk_id])])


def _evidence_order(excerpts, query, policy):
    if policy != "general_static" or not _COMPARISON.search(query):
        return excerpts
    first_by_document = {}
    remaining = []
    for excerpt in excerpts:
        if excerpt.document_id in first_by_document:
            remaining.append(excerpt)
        else:
            first_by_document[excerpt.document_id] = excerpt
    return [*first_by_document.values(), *remaining]


def _fit_evidence(item, remaining_bytes, preferred, query_terms):
    if len(item.model_dump_json().encode("utf-8")) <= remaining_bytes:
        return item
    spans = preferred or list(evidence_sentences(item.text))
    for span in sorted(spans, key=lambda s: -sum(check_token_match(t, s.casefold()) for t in query_terms)):
        if not preferred and not any(check_token_match(t, span.casefold()) for t in query_terms):
            break
        start = item.text.index(span)
        suffix = item.text[start + len(span):]
        end = start + len(span)
        for qualifier in evidence_sentences(suffix):
            if not re.match(r"^(?:unless|except|only if|provided|however|but|otherwise|this (?:limit|rule|exception)|subject to)\b", qualifier, re.I):
                break
            end = item.text.index(qualifier, end) + len(qualifier)
        span = item.text[start:end]
        shortened = item.model_copy(update={"text": span})
        if len(shortened.model_dump_json().encode("utf-8")) <= remaining_bytes:
            return shortened
    return None


def _missing_requirements(needs, evidence):
    return [part for part in needs if part.constrained and not any(
        part.spans(item.text, source_metadata(item)) for item in evidence
    )]


def _prioritize_coverage(candidates, needs):
    """Reserve the best-ranked source for each explicitly checkable requirement."""
    selected = {}
    for part in needs:
        if not part.constrained:
            continue
        best = next((item for item in candidates if part.spans(item.text, source_metadata(item))), None)
        if best:
            selected.setdefault(best.chunk_id, best)
    for item in candidates:
        selected.setdefault(item.chunk_id, item)
    return list(selected.values())


def _quote_requested_details(payload, needs):
    """Recover bounded verbatim candidates for explicitly checkable parts of a question."""
    claims = {}
    for part in (part for part in needs if part.constrained):
        terms = set(extract_substantive_query_tokens(part.question)) - {"long", "much", "many", "quickly", "soon"}
        if not terms:
            continue
        for item in payload.evidence_items:
            for span in part.spans(item.text, source_metadata(item))[:2]:
                if len(span) > 480 or not all(check_token_match(term, span.casefold()) for term in terms):
                    continue
                marker = (item.chunk_id, span)
                claims.setdefault(marker, ClaimCitation(claim_text=span, supporting_chunk_ids=[item.chunk_id]))
                if len(claims) >= 6:
                    return list(claims.values())
    return list(claims.values())


def _quote_definition(payload, source_context, setting_ids):
    """Keep the original statement and its settings together if the provider abstains."""
    topic = definition_topic(payload.query)
    full_texts = {item.chunk_id: item.text for item in source_context}
    complete = [item for item in payload.evidence_items if item.text == full_texts.get(item.chunk_id)]
    settings = [item for item in complete if item.chunk_id in setting_ids]
    if not topic or len(settings) != len(setting_ids):
        return []
    for item in complete:
        text = item.text.strip()
        if (item.chunk_id in setting_ids or not text.endswith((".", "?", "!"))
                or not definition_statement(text, topic)):
            continue
        if not settings and re.match(r"^(?:equivalently|there exist(?:s)?)\b", text, re.I):
            continue
        return [ClaimCitation(claim_text=excerpt.text.strip(), supporting_chunk_ids=[excerpt.chunk_id])
                for excerpt in [*settings, item]]
    return []


def _create_default_provider() -> SynthesisProvider:
    """Creates the default configured synthesis provider based on environment settings."""
    settings = get_settings()
    provider_name = (settings.synthesis_provider or "mock").strip().lower()

    if provider_name == "gemini":
        api_key = settings.gemini_api_key
        if not api_key or not api_key.strip():
            logger.error("SYNTHESIS_PROVIDER is set to 'gemini' but GEMINI_API_KEY is not configured.")
            raise ValueError(
                "Configuration error: SYNTHESIS_PROVIDER is set to 'gemini' but GEMINI_API_KEY is not configured in the backend environment."
            )
        from app.synthesis.gemini_provider import GeminiSynthesisProvider
        return GeminiSynthesisProvider(
            api_key=api_key,
            model=settings.gemini_model,
            timeout_seconds=settings.synthesis_timeout_seconds,
        )

    if provider_name == "groq":
        api_key = settings.groq_api_key
        if not api_key or not api_key.strip():
            logger.error("SYNTHESIS_PROVIDER is set to 'groq' but GROQ_API_KEY is not configured.")
            raise ValueError(
                "Configuration error: SYNTHESIS_PROVIDER is set to 'groq' but GROQ_API_KEY is not configured in the backend environment."
            )
        from app.synthesis.groq_provider import GroqSynthesisProvider
        return GroqSynthesisProvider(
            api_key=api_key,
            model=settings.groq_model,
            timeout_seconds=settings.synthesis_timeout_seconds,
        )

    return MockSynthesisProvider()


class SynthesisService:
    """
    High-level orchestration service for answer synthesis.
    """

    def __init__(self, provider: Optional[SynthesisProvider] = None):
        self._provider = provider or _create_default_provider()

    def set_provider(self, provider: SynthesisProvider) -> None:
        """Dynamically configure the synthesis provider (useful for tests and dependency injection)."""
        self._provider = provider

    def synthesize_answer(
        self,
        query: str,
        verified_excerpts: List[ValidatedExcerptItem],
        disposition: AnswerDisposition,
        regulatory_warnings: List[str],
        domain: Optional[str] = None,
        collection_id: Optional[str] = None,
        policy_type: Optional[str] = None,
        *,
        keep_verified_claims: bool = False,
        definition_settings: Optional[frozenset[str]] = None,
    ) -> SynthesisOutput:
        """
        Executes bounded, grounded synthesis over verified regulatory excerpts.

        Rule:
        - If disposition is CONTROLLED_ABSTENTION or REJECTED_UNSAFE, or if zero excerpts exist,
          synthesis is NOT called; a safe abstention output is returned immediately.
        - policy_type must be a supported grounding policy.
          Missing, empty, or unrecognized policy fails closed safely.
        """
        # 1. Safety Gate Pre-Check: Do NOT call provider if gate abstained or rejected
        if disposition in (AnswerDisposition.CONTROLLED_ABSTENTION, AnswerDisposition.REJECTED_UNSAFE) or not verified_excerpts:
            logger.info(
                "Synthesis skipped (pre-provider abstention): disposition=%s, verified_excerpts=%d",
                disposition.value if hasattr(disposition, "value") else str(disposition),
                len(verified_excerpts) if verified_excerpts else 0,
            )
            return SynthesisOutput(
                status=SynthesisStatus.ABSTAINED,
                answer="Controlled Abstention: No verified evidence available to synthesize an answer.",
                claims=[],
                unresolved_subquestions=[],
                failure_reason="Safety gate abstained or zero verified excerpts available.",
            )

        # 2. Policy-Resolution & Fail-Closed Validation
        if not policy_type or not policy_type.strip():
            logger.error("Synthesis rejected: missing or empty policy_type (fail-closed)")
            return SynthesisOutput(
                status=SynthesisStatus.ABSTAINED,
                answer="Controlled Abstention: Synthesis policy could not be resolved from collection manifest.",
                claims=[],
                unresolved_subquestions=[],
                failure_reason="Missing authoritative grounding policy_type.",
            )

        norm_policy = policy_type.strip().lower()
        if norm_policy not in (GroundingPolicyType.REGULATORY_STRICT, GroundingPolicyType.GENERAL_STATIC):
            logger.error("Synthesis rejected: unsupported policy_type '%s' (fail-closed)", policy_type)
            return SynthesisOutput(
                status=SynthesisStatus.ABSTAINED,
                answer="Controlled Abstention: Unrecognized grounding policy type for target collection.",
                claims=[],
                unresolved_subquestions=[],
                failure_reason=f"Unsupported grounding policy_type: '{policy_type}'.",
            )

        settings = get_settings()
        max_chunks = settings.max_synthesis_evidence_chunks
        keep_verified_claims = keep_verified_claims and norm_policy == GroundingPolicyType.GENERAL_STATIC

        # Assemble authorized evidence. Keep the full passages for checking whether a fitted excerpt lost a qualifier.
        candidates: List[SynthesisEvidenceItem] = []
        seen = set()
        for exc in _evidence_order(verified_excerpts, query, norm_policy):
            exc_coll_id = getattr(exc, "collection_id", None) or collection_id or ""
            if collection_id and exc_coll_id != collection_id:
                continue
            spans = safe_evidence_spans(exc.excerpt_text)
            if not spans:
                continue
            evidence_text = max(spans, key=len)
            identity = (exc.document_id, evidence_text)
            if identity in seen:
                continue
            item = SynthesisEvidenceItem(
                    chunk_id=exc.source_chunk_id,
                    document_id=exc.document_id,
                    text=evidence_text,
                    page_start=exc.page_start,
                    page_end=exc.page_end,
                    source_locator=exc.source_locator,
                    circular_number=exc.circular_number,
                    title=exc.title,
                    issue_date=exc.issue_date,
                    regulatory_status=exc.regulatory_status.value,
                    status_reason=exc.status_reason,
                    mapped_provisions=[],
                    applicable_edge_ids=exc.applicable_edge_ids,
                    collection_id=exc_coll_id,
            )
            candidates.append(item)
            seen.add(identity)

        source_context = tuple(candidates)
        needs = question_needs(query) if norm_policy == "general_static" else ()
        if getattr(settings, "retrieval_strategy", "stable") == "adaptive" and len(needs) > 1:
            candidates = _prioritize_coverage(candidates, needs[:3])
        query_terms = extract_substantive_query_tokens(query)
        preferred = {item.chunk_id: [span for part in needs if part.constrained
                     for span in part.spans(item.text, source_metadata(item))] for item in candidates}
        if isinstance(self._provider, ExtractiveOverviewProvider) and not any(part.constrained for part in needs):
            query_terms = []
            for item in candidates:
                preferred[item.chunk_id] = self._provider.ranked_sentences(query, item)
        if needs and all(part.constrained for part in needs):
            # Once a question asks only for explicit requirements, unrelated matches do not enter the prompt.
            candidates = [item for item in candidates if preferred[item.chunk_id]]
            if not candidates:
                return SynthesisOutput(
                    status=SynthesisStatus.ABSTAINED,
                    answer="Controlled Abstention: The verified excerpts do not establish the requested detail.",
                    failure_reason="Missing explicit support for the requested detail.",
                )

        evidence_items: List[SynthesisEvidenceItem] = []
        remaining_bytes = settings.max_synthesis_evidence_bytes
        for item in candidates:
            if len(evidence_items) >= max_chunks:
                break
            fitted = (_fit_evidence(item, remaining_bytes, preferred[item.chunk_id], query_terms)
                      if norm_policy == "general_static" else item)
            if fitted is not None and (size := len(fitted.model_dump_json().encode("utf-8"))) <= remaining_bytes:
                evidence_items.append(fitted)
                remaining_bytes -= size

        if not evidence_items:
            return SynthesisOutput(
                status=SynthesisStatus.ABSTAINED,
                answer="Controlled Abstention: No authorized evidence fit the synthesis context.",
                claims=[], unresolved_subquestions=[], failure_reason="No eligible evidence within the context limit.",
            )

        provider_name = self._provider.__class__.__name__
        logger.info(
            "Starting answer synthesis: provider=%s, evidence_chunks=%d, collection=%s, policy=%s",
            provider_name,
            len(evidence_items),
            collection_id,
            norm_policy,
        )

        payload = SynthesisInput(
            query=query,
            evidence_items=evidence_items,
            regulatory_warnings=regulatory_warnings,
            domain=domain,
            collection_id=collection_id or "",
            policy_type=norm_policy,
        )

        # 3. Quote an exact equation when possible. Other questions use the configured provider.
        try:
            raw_output = _numbered_equation(payload)
            if raw_output is None:
                raw_output = self._provider.synthesize(payload)
            else:
                provider_name = "ExtractiveEquation"
        except SynthesisTimeoutError as e:
            logger.warning(
                "Synthesis provider timed out: provider=%s, error=%s",
                provider_name,
                str(e),
            )
            return SynthesisOutput(
                status=SynthesisStatus.PROVIDER_FAILED,
                answer="Synthesis unavailable: The answer generation provider timed out.",
                claims=[],
                unresolved_subquestions=[],
                failure_reason="Synthesis provider execution timed out.",
            )
        except SynthesisUnavailableError as e:
            logger.warning(
                "Synthesis provider unavailable: provider=%s, error=%s",
                provider_name,
                str(e),
            )
            return SynthesisOutput(
                status=SynthesisStatus.PROVIDER_FAILED,
                answer="Synthesis unavailable: The regulatory synthesis service is currently offline.",
                claims=[],
                unresolved_subquestions=[],
                failure_reason="Synthesis provider backend unavailable.",
            )
        except SynthesisMalformedOutputError as e:
            logger.error(
                "Synthesis provider returned malformed output: provider=%s, error=%s",
                provider_name,
                str(e),
            )
            return SynthesisOutput(
                status=SynthesisStatus.PROVIDER_FAILED,
                answer="Synthesis error: The synthesis provider returned invalid output.",
                claims=[],
                unresolved_subquestions=[],
                failure_reason="Provider output failed structural validation.",
            )
        except Exception as e:
            logger.error(
                "Unexpected error in synthesis provider: provider=%s, error=%s",
                provider_name,
                str(e),
            )
            return SynthesisOutput(
                status=SynthesisStatus.PROVIDER_FAILED,
                answer="Synthesis unavailable: An internal error occurred during answer generation.",
                claims=[],
                unresolved_subquestions=[],
                failure_reason="Internal synthesis execution failure.",
            )

        # 4. Mechanical citation support verification and metadata sanitization
        validated_output = sanitize_and_validate_synthesis_output(
            output=raw_output,
            input_payload=payload,
            allow_partial=keep_verified_claims or (len(needs) > 1 and any(part.constrained for part in needs)),
            source_context=source_context,
        )
        if (keep_verified_claims and definition_settings is not None
                and (raw_output.status == SynthesisStatus.ABSTAINED
                     or validated_output.status == SynthesisStatus.UNSUPPORTED_CLAIMS_REJECTED)):
            quoted = _quote_definition(payload, source_context, definition_settings)
            if quoted:
                recovered = sanitize_and_validate_synthesis_output(
                    output=SynthesisOutput(
                        status=SynthesisStatus.PARTIALLY_ANSWERED,
                        answer="\n\n".join(claim.claim_text for claim in quoted),
                        claims=quoted,
                    ),
                    input_payload=payload,
                    source_context=source_context,
                )
                if len(recovered.claims) == len(quoted):
                    validated_output = recovered
        if keep_verified_claims and validated_output.status == SynthesisStatus.UNSUPPORTED_CLAIMS_REJECTED:
            quoted = _quote_requested_details(payload, needs)
            if quoted:
                recovered = sanitize_and_validate_synthesis_output(
                    output=SynthesisOutput(
                        status=SynthesisStatus.PARTIALLY_ANSWERED,
                        answer="\n\n".join(claim.claim_text for claim in quoted),
                        claims=quoted,
                    ),
                    input_payload=payload,
                    allow_partial=True,
                    source_context=source_context,
                )
                if recovered.claims:
                    validated_output = recovered
        if validated_output.claims and needs:
            cited_ids = {chunk for claim in validated_output.claims for chunk in claim.supporting_chunk_ids}
            cited_items = [item for item in evidence_items if item.chunk_id in cited_ids]
            missing = _missing_requirements(needs, cited_items)
            distinct_sources_missing = bool(re.search(r"\b(?:both|two|each)\s+(?:documents|reports|sources|guides)\b", query, re.I)
                                            and _COMPARISON.search(query)
                                            and len({item.document_id for item in cited_items}) < 2)
            if missing and len(missing) == len(needs):
                return SynthesisOutput(
                    status=SynthesisStatus.ABSTAINED,
                    answer="Controlled Abstention: The cited passages do not establish the requested detail.",
                    failure_reason="The answer cited evidence without the required detail.",
                )
            if missing or distinct_sources_missing:
                unresolved = [UnresolvedSubquestion(subquestion=part.question, reason="No cited passage established this part.")
                              for part in missing]
                if distinct_sources_missing and not unresolved:
                    unresolved.append(UnresolvedSubquestion(
                        subquestion=query, reason="The comparison lacks a second cited document."
                    ))
                validated_output = validated_output.model_copy(update={
                    "status": SynthesisStatus.PARTIALLY_ANSWERED,
                    "unresolved_subquestions": unresolved,
                })

        if validated_output.status == SynthesisStatus.UNSUPPORTED_CLAIMS_REJECTED:
            logger.warning(
                "Synthesis output rejected by citation/grounding validation: provider=%s, raw_status=%s, raw_claims=%d",
                provider_name,
                raw_output.status.value,
                len(raw_output.claims),
            )
        else:
            logger.info(
                "Synthesis completed successfully: provider=%s, status=%s, validated_claims=%d, unresolved_subquestions=%d",
                provider_name,
                validated_output.status.value,
                len(validated_output.claims),
                len(validated_output.unresolved_subquestions),
            )

        return validated_output


class ExtractiveOverviewProvider:
    """Select source sentences for the requested document section."""

    def __init__(self, headings=None):
        self.headings = headings or {}

    def ranked_sentences(self, query: str, item: SynthesisEvidenceItem) -> list[str]:
        focus = document_focus(query) or "overview"
        heading = self.headings.get(item.chunk_id, "")
        scored = [(evidence_priority(focus, sentence, heading), sentence)
                  for sentence in evidence_sentences(item.text)
                  if 5 <= len(sentence.split()) and len(sentence) <= 480]
        scored.sort(key=lambda row: row[0], reverse=True)
        return [sentence for priority, sentence in scored if priority]

    def synthesize(self, payload: SynthesisInput) -> SynthesisOutput:
        claims = []
        seen = set()
        for item in payload.evidence_items:
            for sentence in self.ranked_sentences(payload.query, item):
                if sentence not in seen:
                    claims.append(ClaimCitation(claim_text=sentence, supporting_chunk_ids=[item.chunk_id]))
                    seen.add(sentence)
                    break
        if not claims:
            return SynthesisOutput(
                status=SynthesisStatus.ABSTAINED,
                answer="The indexed excerpts contain no complete sentences for an overview.",
            )
        return SynthesisOutput(
            status=SynthesisStatus.FULLY_ANSWERED,
            answer=" ".join(claim.claim_text for claim in claims),
            claims=claims,
        )


# Singleton getter for FastAPI dependency injection
_synthesis_service: Optional[SynthesisService] = None


def get_synthesis_service() -> SynthesisService:
    global _synthesis_service
    if _synthesis_service is None:
        _synthesis_service = SynthesisService()
    return _synthesis_service
