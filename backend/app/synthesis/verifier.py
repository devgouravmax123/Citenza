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
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+|\n+")
_ASSERTION_BREAK = re.compile(r"(?<=[.!?])\s+|\n\s*\n")
_MISSING_SUBJECT = re.compile(r"^(?:may|might|could|can|shall|must|will|and|or)\s+[a-z]", re.I)
_DANGLING_QUALIFIER = re.compile(r"\b(?:if|unless|except|only|when|subject to|before|after)\s*$", re.I)
_REVISION = re.compile(r"\b(?:revision|version|edition)\s+\d+(?:\.\d+)*\b")
_DATE = r"\d{4}(?:-\d{2}(?:-\d{2})?)?\b"
_GROUP = (
    r"(?:areas?|regions?|districts?|territor(?:y|ies)|countries|cities|sites?|"
    r"locations?|branches?|offices?|schools?|communities|residents?|staff|employees?|"
    r"operators?|workers?|contractors?|tenants?|members?|participants?|applicants?|"
    r"customers?|organizations?|agencies|departments?|workloads?|kits?|accounts?|"
    r"users?|children|adults|households?|divisions?|teams?|students?|patients?|firms?|suppliers?|vendors?)"
)
_PREDICATE = r"(?:is|are|was|were|has|have|need|may|can|shall|must|will|qualif\w*|receiv\w*|appl\w*|exclud\w*|get\w*|obtain\w*)"
_CLAUSE = r"(?:[^.;]|(?<=\d)\.(?=\d))+?"
_SPAN_END = r"(?=[;]|\.(?!\d)|,(?!\d)|\s+(?:provided|unless|except|excluding|when|during|before|after|and excludes?|and (?:do|does|did) not|and no|and not)\b|$)"
_SCOPE_RULES = tuple((name, re.compile(pattern)) for name, pattern in (
    ("scope", rf"\b(?:appl\w* (?:only )?to|(?:limited|restricted) to|only (?:for|to|by|in))\s+({_CLAUSE}){_SPAN_END}"),
    ("scope", rf"\b(?:for|in|within|across|throughout)\s+((?:[\w-]+\s+){{0,6}}?{_GROUP}\b)(?! safety\b)"),
    ("outside", rf"\boutside(?: of)?\s+({_CLAUSE})(?=[.;,]|\s+to\b|$)"),
    ("eligibility", rf"\b({_GROUP}\s+(?:with|holding|who|whose|aged)\s+{_CLAUSE})\s+{_PREDICATE}\b"),
    ("eligibility", rf"^\s*(?:only\s+)?((?:(?!the\b|all\b)[\w-]+\s+){{1,5}}{_GROUP})\s+{_PREDICATE}\b"),
    ("eligibility", rf"\bonly\s+((?!(?:if|when|for|to|by|in|during|after|before)\b){_CLAUSE})\s+{_PREDICATE}\b"),
    ("condition", rf"\b(?:only if|if|when|upon|provided(?: that)?|subject to)\s+({_CLAUSE}){_SPAN_END}"),
    ("exception", rf"\bunless\s+({_CLAUSE}){_SPAN_END}"),
    ("exclusion", rf"\b(?:exclud(?:e|es|ing)|exceptions?:|except(?: for)?|other than|(?:do|does|did) not (?:apply to|include))\s+({_CLAUSE}){_SPAN_END}"),
    ("future", r"\b(?:future|later|subsequent|next)\s+(iterations?|versions?|editions?|revisions?)\b"),
    ("start", rf"\b(?:effective (?:from|on)|as of|starting (?:from|on)|from)\s+({_DATE})"),
    ("during", rf"\bduring\s+({_CLAUSE}){_SPAN_END}"),
    ("before", rf"\bbefore\s+({_CLAUSE})(?=\s+for\s+\d|{_SPAN_END})"),
    ("after", rf"\bafter\s+({_CLAUSE}){_SPAN_END}"),
    ("until", rf"\b(?:until|through(?=\s+\d))\s+({_CLAUSE}){_SPAN_END}"),
    ("denominator", rf"\bper\s+({_CLAUSE}){_SPAN_END}"),
    ("negative", rf"^\s*({_CLAUSE})\s+(?:is|are|was|were)\s+(?:prohibited|forbidden|banned)\b"),
    ("negative", rf"\b(?:(?:not|never)\s+(?!exceed\b|apply to\b|include\b|only\b)|(?:no|neither)\s+(?!more than\b|less than\b)|(?:cannot|without|prohibited from)\s+)({_CLAUSE}){_SPAN_END}"),
))
_PLACE = re.compile(r"\b(in|outside|within)(?: of)?\s+([A-Z][\w-]+(?:\s+[A-Z][\w-]+){0,3})\b")
_LIMIT_NAME = r"(?:\s+of|(?:\s+[a-z-]+){1,6}\s+is)?"
_LIMIT = re.compile(
    rf"\b(?P<max>at most|no more than|up to|maximum{_LIMIT_NAME}|not exceed|no later than|within)\b"
    rf"|\b(?P<min>at least|no less than|minimum{_LIMIT_NAME})\b"
    r"|\b(?P<above>more than|greater than|higher than|over)\b"
    r"|\b(?P<below>less than|fewer than|under)\b"
    r"|(?P<max_symbol><=|\u2264)|(?P<min_symbol>>=|\u2265)|(?P<above_symbol>>)|(?P<below_symbol><)"
)
_MAGNITUDE = r"\d+(?:[.,]\d+)*"
_BOUND = re.compile(rf"\s*({_MAGNITUDE})\b")
_RANGE = re.compile(rf"\b(?:between\s+({_MAGNITUDE})\s+and\s+({_MAGNITUDE})|({_MAGNITUDE})\s+(?:to|[\u2013\u2014])\s+({_MAGNITUDE}))\b")
_MEASUREMENT = re.compile(
    rf"(?<!\w)({_MAGNITUDE})\s*(?:(business|working|calendar)\s+)?"
    r"(milligrams?|kilograms?|grams?|tonnes?|millimeters?|centimeters?|kilometers?|meters?|"
    r"milliliters?|liters?|kg|mg|km|cm|mm|ml|g|m|l|kwh|kw|mw|gb|mb|kb|"
    r"megabytes?|kilobytes?|gigabytes?|seconds?|minutes?|hours?|days?|weeks?|months?|years?|"
    r"credits?|dollars?|euros?|rupees?|events?|percent(?:age points?)?)\b|(?<!\w)(\d+(?:[.,]\d+)*)\s*%"
)
_UNIT_ALIASES = {
    "kilogram": "kg", "milligram": "mg", "gram": "g", "kilometer": "km", "meter": "m",
    "centimeter": "cm", "millimeter": "mm", "liter": "l", "milliliter": "ml",
    "megabyte": "mb", "kilobyte": "kb", "gigabyte": "gb", "working": "business",
}
_QUALIFIER_FOLLOWUP = re.compile(
    r"^(?:unless|except|excluding|only if|provided|subject to|exceptions?:)"
    r"|^(?:it|this(?: (?:amount|limit|policy|rule|requirement|allowance|measure))?)\s+"
    r"(?:appl\w*|exclud\w*|does not (?:apply|include)|is (?:only|limited|restricted))\b", re.I
)
_EXPANDED_ABBREVIATION = re.compile(r"([A-Za-z]+(?: [A-Za-z]+){1,8}) \(([A-Z]{2,8})\)")
_SCOPE_INFLECTIONS = {"written": "write", "writing": "write", "termination": "terminate", "terminated": "terminate",
                      "employee": "staff", "employees": "staff"}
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

    # Preserve hard numeric and polarity failures before evaluating claim scope.
    claim_numbers = extract_numeric_tokens(claim_norm)
    chunk_numbers = extract_numeric_tokens(chunk_norm)
    unmatched_numbers = claim_numbers - chunk_numbers
    if unmatched_numbers:
        return False, 0.0, [f"unsupported_number_{n}" for n in sorted(unmatched_numbers)]
    if set(_ISO_DATE.findall(claim_norm)) - set(_ISO_DATE.findall(chunk_norm)):
        return False, 0.0, ["unsupported_date"]
    if _identifiers(claim_norm) - _identifiers(chunk_norm):
        return False, 0.0, ["unsupported_identifier"]
    claim_polarity = [w for w in POLARITY_WORDS if re.search(r"\b" + re.escape(w) + r"\b", claim_norm)]
    chunk_polarity = [w for w in POLARITY_WORDS if re.search(r"\b" + re.escape(w) + r"\b", chunk_norm)]
    if claim_polarity and not chunk_polarity:
        return False, 0.0, [f"unsupported_polarity_{p}" for p in claim_polarity]

    assertions = _assertions(chunk_text)
    best = _matching_assertions(claim_text, assertions)
    if best and all(
        (assertion == assertions[0] and _MISSING_SUBJECT.match(assertion))
        or (assertion == assertions[-1] and _DANGLING_QUALIFIER.search(assertion))
        for assertion in best
    ):
        return False, 0.0, ["incomplete_assertion"]
    if reasons := _missing_qualifiers(claim_text, assertions, best):
        return False, 0.0, reasons

    # A verbatim match is safe only after checking the surrounding qualifiers.
    if re.search(r"(?<!\w)" + re.escape(claim_norm) + r"(?!\w)", chunk_norm):
        return True, 1.0, []
    if re.search(r"(?<!\w)" + re.escape(chunk_norm.rstrip(".")) + r"(?!\w)", claim_norm):
        return False, 0.0, ["unsupported_claim_extension"]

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


def _assertions(text: str) -> list[str]:
    assertions = []
    continues = False
    for raw in _ASSERTION_BREAK.split(text):
        sentence = " ".join(raw.split())
        if not sentence or _INJECTION.search(sentence):
            continues = False
            continue
        if continues and _QUALIFIER_FOLLOWUP.match(sentence):
            assertions[-1] += " " + sentence
        else:
            assertions.append(sentence)
        continues = True
    return assertions


def _terms(text: str) -> frozenset[str]:
    return frozenset(normalize_token(word) for word in extract_keywords_from_claim(text))


def _compact_abbreviation(match: re.Match[str]) -> str:
    words, abbreviation = match[1].split(), match[2]
    count = len(abbreviation)
    if "".join(word[0] for word in words[-count:]).upper() != abbreviation:
        return match[0]
    return " ".join([*words[:-count], abbreviation])


def _scope_terms(text: str) -> frozenset[str]:
    text = _EXPANDED_ABBREVIATION.sub(_compact_abbreviation, text)
    words = re.findall(r"[a-z]+|\d+(?:[.,]\d+)*", text.casefold())
    return frozenset(_SCOPE_INFLECTIONS.get(word, normalize_token(word)) for word in words if word not in {
        "the", "a", "an", "and", "that", "of", "to", "in", "for", "or", "is", "are",
        "be", "was", "were", "by", "only", "has", "have", "both", "either",
    })


def _qualifiers(text: str) -> set[tuple[str, frozenset[str]]]:
    normalized = _EXPANDED_ABBREVIATION.sub(_compact_abbreviation, text).casefold()
    result = set()
    for kind, rule in _SCOPE_RULES:
        for match in rule.finditer(normalized):
            if terms := _scope_terms(match[1]):
                result.add((kind, terms))
                if kind in {"condition", "exception", "eligibility"} and re.search(r"\bor\b", match[1]):
                    result.add((f"{kind}_alternative", terms))
    result.update((match[1].casefold(), _scope_terms(match[2])) for match in _PLACE.finditer(text))
    result.update(
        (limit.lastgroup.removesuffix("_symbol"), frozenset((bound[1],)))
        for limit in _LIMIT.finditer(normalized)
        if (bound := _BOUND.match(normalized, limit.end()))
    )
    result.update(
        ("range", frozenset(value for value in match.groups() if value))
        for match in _RANGE.finditer(normalized)
    )
    return result


def _measurements(text: str) -> set[tuple[str, str, str]]:
    measurements = set()
    for number, qualifier, unit, percent in _MEASUREMENT.findall(text.casefold()):
        if percent:
            measurements.add((percent, "", "percent"))
        else:
            unit = unit.rstrip("s")
            measurements.add((number, _UNIT_ALIASES.get(qualifier, qualifier), _UNIT_ALIASES.get(unit, unit)))
    return measurements


def _matching_assertions(claim: str, assertions: list[str]) -> list[str]:
    anchors = _terms(claim)
    numbers = extract_numeric_tokens(claim)
    scored = []
    for assertion in assertions:
        matches = len(anchors & _terms(assertion))
        same_numbers = len(numbers & extract_numeric_tokens(assertion))
        if matches >= min(3, len(anchors)) or (same_numbers and matches >= 2):
            scored.append(((same_numbers, matches), assertion))
    if not scored or not anchors:
        return []
    best = max(score for score, _ in scored)
    return [assertion for score, assertion in scored if score == best]


def _missing_qualifiers(claim: str, assertions: list[str], best: list[str]) -> list[str]:
    if not best:
        return []
    supplied = _qualifiers(claim)
    claim_terms = _scope_terms(claim)
    claim_nums = extract_numeric_tokens(claim)
    claim_measures = _measurements(claim)
    claim_revisions = set(_REVISION.findall(claim.casefold()))
    source_revisions = set(_REVISION.findall(assertions[0].casefold()))
    failures = []
    for assertion in best:
        missing = set()
        requirements = _qualifiers(assertion)
        for kind, terms in requirements:
            # Naming the source revision preserves which version specified the rule.
            if kind == "start" and claim_revisions and claim_revisions == source_revisions:
                continue
            if kind == "future":
                preserves = any(label == kind for label, _ in supplied)
                preserves &= not _POSSIBILITY.search(assertion.casefold()) or bool(_POSSIBILITY.search(claim.casefold()))
            elif kind in {"scope", "eligibility", "in", "within"}:
                preserves = terms <= claim_terms and not any(
                    label == "outside" and terms <= words for label, words in supplied
                )
            else:
                declared = set().union(*(words for label, words in supplied if label == kind))
                if kind == "condition":
                    declared.update(word for label, words in supplied if label == "eligibility" for word in words)
                preserves = terms <= declared
                if kind in {"before", "after"}:
                    # Separate measurements on either side of a transition.
                    # The earlier action's boundary does not qualify a quoted
                    # measurement wholly inside the later action.
                    prefix, marker, suffix = assertion.casefold().partition(f" {kind} ")
                    exact_claim = claim.casefold().rstrip(".!?")
                    if marker and claim_nums and claim_nums.isdisjoint(extract_numeric_tokens(prefix)):
                        preserves |= exact_claim in suffix
                if kind == "before" and len(terms) >= 4 and not any(word[0].isdigit() for word in terms):
                    # Retain the time boundary when the action is paraphrased.
                    preserves |= len(terms & declared) >= max(3, len(terms) - 2)
            if not preserves:
                missing.add(kind)
        for label, words in supplied:
            if label.endswith("_alternative") and not any(
                source_label == label and words <= source_words for source_label, source_words in requirements
            ):
                missing.add(label)
        if any(label == "negative" for label, _ in supplied) and not any(
            label in {"negative", "exclusion"} for label, _ in requirements
        ):
            # A separate negative claim can be supported by another sentence in
            # the same citation. It must match the negated proposition there.
            negatives = [words for label, words in supplied if label == "negative"]
            evidence_negatives = [words for sentence in assertions for label, words in _qualifiers(sentence)
                                  if label in {"negative", "exclusion"}]
            if not all(any(words <= other for other in evidence_negatives) for words in negatives):
                missing.add("negative")

        for number, qualifier, unit in _measurements(assertion):
            if number in claim_nums and (number, qualifier, unit) not in claim_measures:
                missing.add("measurement")
        if not missing:
            return []
        failures.append(missing)
    return [f"unsupported_qualifier_{kind}" for kind in sorted(set.union(*failures))]


def _clips_qualified_context(claim: str, assertions: list[str], siblings: list[str]) -> bool:
    best = _matching_assertions(claim, assertions)
    for boundary in dict.fromkeys([*assertions[:1], *assertions[-1:]]):
        # The boundary must be relevant among the other sentences in its cited passage.
        if boundary not in best:
            continue
        fragment = boundary.casefold().rstrip(".!?")
        for context in siblings:
            complete = context.casefold().rstrip(".!?")
            if (complete != fragment
                    and re.search(r"(?<!\w)" + re.escape(fragment) + r"(?!\w)", complete)
                    and (_qualifiers(context) - _qualifiers(boundary)
                         or _measurements(context) - _measurements(boundary))):
                return True
    return False


def sanitize_and_validate_synthesis_output(
    output: SynthesisOutput,
    input_payload: SynthesisInput,
    *,
    allow_partial: bool = False,
    source_context: tuple[SynthesisEvidenceItem, ...] = (),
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

    by_source: dict[tuple[str | None, str, str | None, str | None], list[str]] = {}
    cited_assertions = {cid: _assertions(item.text) for cid, item in evidence_by_chunk_id.items()}
    for item in (*evidence_by_chunk_id.values(), *source_context):
        if item.page_start and item.page_end and item.page_start > item.page_end:
            continue
        identity = (item.collection_id, item.document_id, item.sha256, item.issue_date)
        by_source.setdefault(identity, []).extend(_assertions(item.text))

    validated_claims: List[ClaimCitation] = []
    only_qualifier_gaps = True

    for claim in output.claims:
        qualifier_gap = True
        valid_supporting_chunk_ids: List[str] = []
        resolved_citations: List[CitationProvenance] = []

        for cid in dict.fromkeys(claim.supporting_chunk_ids):
            # 1. Existence check
            if cid not in evidence_by_chunk_id:
                qualifier_gap = False
                continue

            ev = evidence_by_chunk_id[cid]

            # 2. Collection isolation check
            if (input_payload.collection_id and ev.collection_id != input_payload.collection_id) or (
                ev.page_start and ev.page_end and ev.page_start > ev.page_end
            ):
                qualifier_gap = False
                continue

            # 3. Support relationship check
            source = (ev.collection_id, ev.document_id, ev.sha256, ev.issue_date)
            if _clips_qualified_context(claim.claim_text, cited_assertions[cid], by_source[source]):
                continue
            is_supported, _, reasons = verify_claim_support(
                claim_text=claim.claim_text,
                chunk_text=ev.text,
            )

            if not is_supported:
                qualifier_gap &= bool(reasons) and all(
                    reason.startswith("unsupported_qualifier_") or reason == "incomplete_assertion"
                    for reason in reasons
                )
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
        else:
            only_qualifier_gaps &= qualifier_gap

    # An incomplete assertion should not suppress an independently supported
    # one. Keep the existing policy for any other kind of unsupported claim.
    missing_claims = len(validated_claims) < len(output.claims)
    if not validated_claims or (missing_claims and not (allow_partial or only_qualifier_gaps)):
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
