"""Conservative, finite rules for comparing explicit source statements."""
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
import re

from app.synthesis.verifier import safe_evidence_spans


_SCOPE = r"(?:(?:for|in|under) (?P<scope>[^,.;]{2,100}),\s*)?"
_PROPERTY = r"(?P<subject>[\w][\w /-]{1,90}?)"
_CONDITION = r"(?:\s+(?P<condition>(?:if|when|unless|except|only (?:if|when)|under|during)\s+[^\n]{2,100}))?"
_VALUES = r"(?P<value>\d{4}-\d{2}-\d{2}|[+-]?\d{1,12}(?:\.\d{1,8})?)"
_UNITS = r"(?P<unit>milliseconds?|seconds?|minutes?|hours?|calendar days?|business days?|working days?|days?|weeks?|months?|years?|bytes?|[kmg]ib|[kmg]b|%|percent)"
_MEASURE = re.compile(_SCOPE + _PROPERTY + r" (?:is|equals|is set to) " + _VALUES + r"(?:\s*" + _UNITS + r")?" + _CONDITION, re.I)
_OBLIGATION = re.compile(_SCOPE + _PROPERTY + r" must (?P<negative>not )?(?P<action>[\w][\w /-]{1,100}?)" + _CONDITION, re.I)
_DEFINITION = re.compile(_SCOPE + _PROPERTY + r" (?:means|is defined as) (?P<value>[^\n]{2,160})", re.I)
_SINGLE_VALUE = re.compile(r"\b(?:retention|deadline|due date|effective date|timeout|temperature|capacity|length|width|height|limit|threshold|rate|latency|voltage|period|duration|frequency|size|speed|count)\b")
_WEAK_SCOPE = re.compile(r"\b(?:example|illustration|propos\w*|typically|may|might|around|about|approximately|target|estimated|assum\w*|optional|at least|at most|up to|minimum|maximum)\b", re.I)
_NEARBY_QUALIFIER = re.compile(r"^(?:however|otherwise|only|exception|except|unless|provided|this (?:rule|limit|applies)|in this example|subject to)\b", re.I)
_ENDS = re.compile(r"(?<=[.!?])\s+|\n+")
_TIME_FACTORS = {
    "millisecond": Fraction(1, 1000), "second": 1, "minute": 60, "hour": 3600,
    "day": 86400, "calendar day": 86400, "week": 604800,
}
_SIZE_FACTORS = {"byte": 1, "kb": 1000, "mb": 1000**2, "gb": 1000**3,
                 "kib": 1024, "mib": 1024**2, "gib": 1024**3}


def normalized(text: str) -> str:
    return " ".join(text.casefold().split()).rstrip(".?!")


def source_lines(text: str):
    """Yield original contiguous spans and protect qualifications around rule matches."""
    if safe_evidence_spans(text) != [text]:
        return
    start = 0
    regions = []
    for end in _ENDS.finditer(text):
        regions.append((start, end.start()))
        start = end.end()
    regions.append((start, len(text)))
    for start, end in regions:
        raw = text[start:end]
        line = raw.strip()
        if line:
            yield start + len(raw) - len(raw.lstrip()), line


def fact_context_safe(text: str, offset: int, excerpt: str) -> bool:
    before = text[:offset].strip()
    after = text[offset + len(excerpt):].strip()
    previous = _ENDS.split(before)[-1] if before else ""
    return not (_WEAK_SCOPE.search(previous) or previous.endswith(":") or _NEARBY_QUALIFIER.match(after))


@dataclass(frozen=True)
class Statement:
    subject: str
    kind: str
    scope: str
    condition: str
    value: str | Fraction | date
    unit: str
    original_value: str
    original_unit: str | None = None

    @property
    def key(self):
        return self.kind, self.subject


def _normalize_quantity(number: str, unit: str):
    value = Fraction(number)
    unit = unit.lower().removesuffix("s")
    if unit in _TIME_FACTORS:
        return value * _TIME_FACTORS[unit], "time"
    if unit in _SIZE_FACTORS:
        return value * _SIZE_FACTORS[unit], "storage"
    return value, "percent" if unit in {"%", "percent"} else unit


def read_statement(text: str) -> Statement | None:
    line = " ".join(text.split()).rstrip(".?!")
    if len(line) > 320 or _WEAK_SCOPE.search(line):
        return None
    if match := _MEASURE.fullmatch(line):
        subject = normalized(match["subject"])
        if not _SINGLE_VALUE.search(subject):
            return None
        raw, original_unit = match["value"], match["unit"]
        scope, condition = normalized(match["scope"] or ""), normalized(match["condition"] or "")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
            if original_unit:
                return None
            try:
                return Statement(subject, "measure", scope, condition, date.fromisoformat(raw), "date", raw)
            except ValueError:
                return None
        value, unit = _normalize_quantity(raw, original_unit or "number")
        return Statement(subject, "measure", scope, condition, value, unit, raw, original_unit)
    if match := _OBLIGATION.fullmatch(line):
        action = normalized(match["action"])
        if re.search(r"\b(?:for|in|to|during|without|and|or)\b", action):
            return None
        subject = normalized(match["subject"]) + " must " + action
        return Statement(subject, "obligation", normalized(match["scope"] or ""),
                         normalized(match["condition"] or ""), "prohibited" if match["negative"] else "required",
                         "polarity", line)
    if match := _DEFINITION.fullmatch(line):
        return Statement(normalized(match["subject"]), "definition", normalized(match["scope"] or ""),
                         "", normalized(match["value"]), "definition", match["value"])
    return None


def compare_statements(left: Statement, right: Statement) -> str:
    if left.key != right.key:
        return "unrelated"
    if (left.scope, left.condition) != (right.scope, right.condition):
        return "different_scope" if left.scope and right.scope and left.scope != right.scope else "apparent_conflict"
    if left.unit != right.unit:
        return "incomparable"
    if left.value == right.value:
        return "equal"
    if left.kind == "definition":
        return "apparent_conflict"
    return "different"
