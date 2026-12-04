"""Conservative evidence requirements for explicit, checkable parts of a question."""
from dataclasses import dataclass, replace
import re

from app.grounding.relevance import STOP_WORDS, QUESTION_FRAMING_TERMS, check_token_match
from app.retrieval.tokenizer import tokenize_text


_PARTS = re.compile(r"(?<=\?)\s+|[;,]?\s+and\s+(?=(?:what|how|when|which|who|where|does|is|are)\b)", re.I)
_COMPARE = re.compile(r"\b(?:compar\w+|differences?|versus|respectively)\b", re.I)
_NAMED_REFERENCE = re.compile(r"\b(?:[A-Za-z]+[a-z][A-Z][A-Za-z0-9]*|[A-Z][a-z]+(?:-[A-Z]{2,})|[A-Z][A-Z0-9]*(?:[./_-][A-Z0-9]+)+)\b")
_EXAMPLES = re.compile(r"\((?:\s*(?:e\.g\.|for example|such as)\s*,?).*?\)", re.I)
_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+|\n{2,}")
_NUM = r"(?:\d+(?:[.,]\d+)*|zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
_TIME_UNITS = r"milliseconds?|seconds?|minutes?|hours?|days?|weeks?|months?|years?"
_TIME = re.compile(rf"\b{_NUM}\s*(?:(?:business|working|calendar)\s+)?(?:{_TIME_UNITS})\b"
                   rf"|\((?:{_TIME_UNITS})\)\s*:\s*{_NUM}\b"
                   r"|\b(?:immediately|overnight|hourly|daily|weekly|monthly|quarterly|annually|next\s+(?:business\s+)?day|same\s+day)\b", re.I)
_DATE = re.compile(r"\b\d{4}[-/]\d{1,2}[-/]\d{1,2}\b|\b\d{1,2}/\d{1,2}/\d{2,4}\b|\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+\d{1,2}\b", re.I)
_PERCENT = re.compile(rf"\b{_NUM}\s*(?:%|percent\b|percentage points?\b)", re.I)
_NO_AMOUNT = re.compile(r"\b(?:no|without)\s+(?:charge|payment|fee|refund|compensation|limit)\b", re.I)
_MONEY = re.compile(rf"(?:[$€£₹]\s*\d|\b{_NUM}\s*(?:dollars?|rupees?|euros?|pounds?|cents?)\b)|{_NO_AMOUNT.pattern}", re.I)
_DATA_AMOUNT = re.compile(rf"\b{_NUM}\s*(?:[kmgt]i?b\b|bytes?\b|(?:kilo|mega|giga|tera)bytes?\b)", re.I)
_VENDOR = re.compile(r"\b(?:vendor|manufactur\w+|suppl(?:ier|ies)|brand(?:ed)?|made by|provided by)\b", re.I)
_TRANSFER = re.compile(r"^\s*how\b(.+?)\b(?:stored|moved|copied|tiered|archived|transferred)\s+(?:into|in|to)\s+(.+)", re.I)
_APPLIES = re.compile(r"^\s*(?:what|which)\b(.+?)(?:\b(?:timeframe|deadline|duration|schedule|limit)\b)\s+appl(?:y|ies)\s+to\s+(.+)", re.I)
_STANDARDS = re.compile(r"^\s*(?:what|which)\s+([\w -]{4,70}?)\s+(?:standard|certification|qualification)\s+(?:must|does|do|is|are)\b", re.I)


def evidence_sentences(text):
    """Yield complete contiguous sentences while retaining their original text."""
    start = 0
    for boundary in _SENTENCE_BOUNDARY.finditer(text):
        if sentence := text[start:boundary.start()].strip():
            yield sentence
        start = boundary.end()
    if sentence := text[start:].strip():
        yield sentence


def _has_reference(text, alternatives):
    return bool(alternatives.intersection(tokenize_text(text)))


def _terms(text):
    return tuple(dict.fromkeys(t for t in tokenize_text(text) if len(t) >= 3 and not t.isdigit()
                               and t not in STOP_WORDS and t not in QUESTION_FRAMING_TERMS))


@dataclass(frozen=True)
class EvidenceNeed:
    question: str
    value: re.Pattern | None = None
    references: tuple[frozenset[str], ...] = ()
    anchors: tuple[tuple[str, ...], ...] = ()

    @property
    def constrained(self):
        return bool(self.value or self.references or self.anchors)

    def matches(self, sentence, metadata=""):
        return (not self.value or self.value.search(sentence)) and all(
            _has_reference(sentence + " " + metadata, group) for group in self.references
        ) and all(any(check_token_match(term, sentence.casefold()) for term in terms) for terms in self.anchors)

    def spans(self, text, metadata=""):
        sentences = list(evidence_sentences(text))
        matches = [sentence for sentence in sentences if self.matches(sentence, metadata)]
        if matches or self.anchors or not (self.value and self.references):
            return matches
        # A heading, reference or regulation can precede its value in the next sentence.
        return [m.group(0).strip() for m in re.finditer(r"[^.!?\n]+[.!?]\s+[^.!?\n]+[.!?]?", text)
                if self.matches(m.group(0), metadata)]


def _need(question):
    focus = _EXAMPLES.sub("", question)
    lower = focus.casefold()
    references = []
    previous = 0
    for matched in _NAMED_REFERENCE.finditer(focus):
        token, = tokenize_text(matched[0])
        if references and re.fullmatch(r"\s*(?:or|/)\s*", focus[previous:matched.start()], re.I):
            references[-1] = references[-1] | {token}
        else:
            references.append(frozenset({token}))
        previous = matched.end()

    value = None
    anchors = ()
    relation = _APPLIES.search(focus) or _TRANSFER.search(focus)
    if relation:
        anchors = tuple(terms[:3] for phrase in relation.groups() if (terms := _terms(phrase)))
    if re.search(r"\b(?:what percentage|what percent|percentage points?)\b", lower):
        value = _PERCENT
    elif re.search(r"\b(?:what date|on which date|effective date|calendar date)\b", lower):
        value = _DATE
    elif re.search(r"\b(?:how long|how quickly|how soon|within what time|timeframe|what duration)\b", lower):
        value = _TIME
    elif re.search(r"\b(?:how much (?:money|compensation)|what (?:fee|refund|price|cost))\b", lower) or re.match(
        r"^what (?:is|was) (?:the )?(?:[\w-]+ ){0,5}(?:fee|refund|price|cost)[?.!]*$", lower.strip()
    ):
        value = _MONEY
    elif re.search(r"\b(?:threshold|size|limit)\s+in\s+(?:bytes|megabytes|kilobytes|gigabytes)\b", lower):
        value = _DATA_AMOUNT
    elif re.match(r"^\s*which\b", lower) and re.search(r"\b(?:vendor|brand|manufacturer|supplier)\b", lower):
        value = _VENDOR
    if standard := _STANDARDS.search(focus):
        terms = _terms(standard[1])
        if len(terms) >= 2:
            anchors = (*anchors, *((term,) for term in terms[-2:]))
    return EvidenceNeed(question, value, tuple(references), anchors)


def question_needs(query):
    # Applicability questions can cite one source for a rule and another for its target.
    scope = re.fullmatch(r"does\s+(?:the\s+)?(\d+)[ -](day|hour|week|month|year)s?\s+(.+?)\s+apply to\s+(.+?)\??", query.strip(), re.I)
    if scope:
        number, unit, rule, subject = scope.groups()
        target = _need(subject)
        terms = tuple(term for term in _terms(rule) if term not in {"policy", "rule", "limit"})
        if target.references and terms:
            duration = re.compile(rf"\b{number}[ -]+{unit}s?\b", re.I)
            return (EvidenceNeed(f"{number}-{unit} {rule}", value=duration, anchors=(terms,)), target)
    parts = tuple(_need(part) for part in _PARTS.split(query) if part.strip())
    if len(parts) == 1 and comparison_requested(query) and len(parts[0].references) > 1:
        return tuple(replace(parts[0], references=(reference,)) for reference in parts[0].references)
    return parts


def comparison_requested(query):
    return bool(_COMPARE.search(query))


def source_metadata(item):
    return " ".join(value for value in (item.document_id, item.title, item.circular_number) if value)
