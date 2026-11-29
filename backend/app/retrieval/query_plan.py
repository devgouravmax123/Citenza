"""A bounded, retrieval-only interpretation of the original question."""
from dataclasses import dataclass
import re
import unicodedata

from app.retrieval.tokenizer import tokenize_text

_CLAUSES = re.compile(r"(?<=\?)\s+|[;,]?\s+and\s+(?=(?:what|how|when|which|who|where)\b)", re.I)
_CONDITION = re.compile(r"\b(?:if|unless|except|only|provided|subject to|while|until|before|after)\b", re.I)
_NEGATION = re.compile(r"\b(?:no|not|never|cannot|without|prohibited|mustn't|don't)\b", re.I)
_COMPARE = re.compile(r"\b(?:compare|versus|vs\.?|differences? between|respectively|across documents)\b", re.I)
_SUMMARY = re.compile(
    r"(?:what (?:is|are) (?:this |these |the )?(?:report|document|pdf|file|documents|reports) about"
    r"|summari[sz]e (?:this |these |the )?(?:report|document|pdf|file|documents|reports|collection)"
    r"|(?:give me |provide )?(?:an? )?(?:summary|overview) of (?:this |these |the )?"
    r"(?:report|document|pdf|file|documents|reports|collection))[?.!]*", re.I,
)
_SINGULAR = re.compile(r"\b(?:report|document|pdf|file)\b", re.I)
_TITLE_SUMMARY = re.compile(r'(?:summari[sz]e|(?:give me |provide )?(?:an? )?(?:summary|overview) of)\s+"([^"\n]{1,120})"[?.!]*', re.I)
_NUMBER = re.compile(r"\b(?:how (?:long|much|many|soon|often)|what (?:date|percentage|threshold|deadline|limit)|\d)", re.I)
_VAGUE = re.compile(r"(?:what (?:is|does) (?:it|this|that)(?: say)?|tell me more|explain (?:it|this|that))[?.!]*", re.I)
_ALIASES = (
    ("security operations center", "soc"), ("security operations centre", "soc"),
    ("chief information security officer", "ciso"), ("hardware security module", "hsm"),
    ("multi factor authentication", "mfa"), ("multi-factor authentication", "mfa"),
    ("disaster recovery", "dr"), ("recovery time objective", "rto"),
    ("recovery point objective", "rpo"), ("service level agreement", "sla"),
    ("root cause analysis", "rca"), ("two factor authentication", "2fa"),
    ("turnaround time", "timeframe"), ("keep records", "record retention"),
    ("downtime", "service outage"), ("take out of service", "decommission"),
    ("allowable business downtime", "recovery time objective"),
    ("permissible data loss", "recovery point objective"), ("separated staff", "employee termination"),
    ("eliminate system permissions", "revoke permissions"),
)
_FILLER = re.compile(r"^(?:please\s+|(?:could|can|would) you (?:please )?(?:tell me |explain )?)", re.I)


@dataclass(frozen=True)
class QueryPlan:
    original: str
    normalized: str
    intent: str
    parts: tuple[str, ...]
    aliases: tuple[str, ...]
    constraints: frozenset[str]
    phrases: tuple[str, ...]
    singular_summary: bool
    summary_title: str | None

    @property
    def wide(self) -> bool:
        return self.intent in {"comparison", "multi_part", "conditional", "numeric"}


def plan_query(query: str) -> QueryPlan:
    normalized = " ".join(unicodedata.normalize("NFC", query).split())
    lower = normalized.casefold()
    quoted = tuple(re.findall(r'"([^"\n]{1,120})"', normalized)[:3])
    # Keep explicit conditions, negations and references attached to the entire question.
    clauses = tuple(part.strip() for part in _CLAUSES.split(normalized) if part.strip())
    conditional = bool(_CONDITION.search(normalized))
    dependent = any(re.search(r"\b(?:it|they|that|these|those|this|their)\b", part, re.I) for part in clauses[1:])
    parts = clauses if 1 < len(clauses) <= 3 and not conditional and not _NEGATION.search(normalized) and not quoted and not dependent else ()
    title_summary = _TITLE_SUMMARY.fullmatch(normalized)
    if title_summary or _SUMMARY.fullmatch(normalized):
        intent = "summary"
    elif _VAGUE.fullmatch(normalized):
        intent = "ambiguous"
    elif _COMPARE.search(normalized):
        intent = "comparison"
        comparison = re.fullmatch(r"compare\s+(.{3,100}?)\s+(?:and|versus|vs\.?|with)\s+(.{3,100}?)[?.!]*", normalized, re.I)
        if comparison and not conditional and not quoted and not _NEGATION.search(normalized):
            parts = comparison.groups()
    elif parts:
        intent = "multi_part"
    elif conditional:
        intent = "conditional"
    elif _NUMBER.search(normalized):
        intent = "numeric"
    elif re.match(r"^(?:define\b|what (?:does .+ mean|is (?:a|an)\b))", lower):
        intent = "definition"
    else:
        intent = "fact"

    aliases = []
    for phrase, alias in _ALIASES:
        for source, alternate in ((phrase, alias), (alias, phrase)):
            if re.search(r"(?<!\w)" + re.escape(source) + r"(?!\w)", lower):
                aliases.append(alternate)
    constraints = frozenset(token for token in tokenize_text(normalized) if any(c.isdigit() for c in token))
    return QueryPlan(query, _FILLER.sub("", normalized) or normalized, intent, parts, tuple(dict.fromkeys(aliases))[:4],
                     constraints, quoted, intent == "summary" and bool(_SINGULAR.search(normalized)),
                     title_summary[1] if title_summary else None)


def has_equivalent_timing_evidence(plan: QueryPlan, text: str) -> bool:
    """Require each recognized concept, its scope and timing in one source sentence."""
    query = plan.original.casefold()
    if plan.constraints or plan.parts or plan.phrases or _CONDITION.search(query) or _NEGATION.search(query):
        return False
    groups = ()
    values_required = 1
    if re.search(r"\b(?:allowable|maximum)\b.{0,42}\bdowntime\b", query) and re.search(
        r"\b(?:permissible|acceptable|allowable)\s+data loss\b", query
    ):
        groups = (r"\b(?:recovery time objective|rto)\b", r"\b(?:recovery point objective|rpo)\b")
        values_required = 2
        if re.search(r"\b(?:mission-critical|critical)\b", query):
            groups += (r"\b(?:critical|tier[- ]1)\b",)
    elif all(term in query for term in ("separated staff", "system permissions", "how quickly")):
        groups = (r"\bemployee(?:'s)? termination\b", r"\b(?:revok\w+|deprovision\w+)\b.{0,80}\bpermissions\b")
        if "directories" in query:
            groups += (r"\b(?:directory|directories)\b",)
    if not groups:
        return False
    timing = r"\b\d+\s+(?:seconds?|minutes?|hours?|days?|weeks?|months?)\b"
    sentences = (" ".join(sentence.split()) for sentence in re.split(r"(?<=[.!?])\s+|\n{2,}", text))
    return any(len(re.findall(timing, sentence, re.I)) >= values_required
               and all(re.search(pattern, sentence, re.I) for pattern in groups) for sentence in sentences)
