"""Closed document-level question forms and evidence cues shared by both query paths."""
import re

from app.retrieval.tokenizer import tokenize_text

_DEFINITION_REQUEST = re.compile(
    r"(?:what (?:is|are) |define |state |give (?:me )?the definition of )"
    r"(?:the |an? )?(?P<topic>[\w’' -]{2,90})[?.!]*", re.I,
)
_MEANING_REQUEST = re.compile(r"what does (?P<topic>[\w’' -]{2,90}) mean[?.!]*", re.I)
_TOPIC_QUALIFIER = re.compile(
    r"\b(?:in|from|for|on|with|without|under|about|according|and|or|if|when|unless|"
    r"after|before|except|compared|earlier|why|how|this|that|these|those|it|they)\b", re.I,
)
_SETTING = re.compile(r"^(?:given|assume|suppose|let|setting|hypotheses|conditions|prerequisites)\b", re.I)
_STATEMENT = re.compile(
    r"\b(?:is defined as|refers to|states that|means that)\b|"
    r"^(?:equivalently\b|there exist(?:s)?\b|(?:theorem|lemma|definition|statement)\s*:)", re.I,
)


def definition_topic(question: str) -> tuple[str, ...]:
    """Match a standalone request for a term or a named result."""
    text = question.strip()
    match = _DEFINITION_REQUEST.fullmatch(text) or _MEANING_REQUEST.fullmatch(text)
    if match is None or _TOPIC_QUALIFIER.search(match["topic"]):
        return ()
    terms = tuple(tokenize_text(match["topic"]))
    return terms if 1 <= len(terms) <= 8 else ()


def definition_statement(text: str, topic: tuple[str, ...]) -> bool:
    """Recognize substantive definitional prose or a formal statement."""
    if len(text.split()) < 6 or not re.search(r"[.!?](?:\s|$)", text):
        return False
    if _STATEMENT.search(text):
        return True
    words = tokenize_text(text)
    if words[:1] in (["a"], ["an"], ["the"]):
        words = words[1:]
    return tuple(words[:len(topic)]) == topic and words[len(topic):len(topic) + 1] in (["is"], ["are"], ["means"])


def definition_setting(text: str) -> bool:
    return len(text.split()) >= 6 and bool(_SETTING.match(text))

_DOC = (r"(?:(?:this|that|these|those|the|my|our) )?(?:(?:uploaded|selected) )?(?:(?:research|technical|scientific) )?"
        r"(?:papers?|stud(?:y|ies)|articles?|reports?|documents?|pdfs?|files?|manuals?|guides?|collection)")
_REF = rf"(?:{_DOC}|it|this)"
_PLAIN = r"(?:in (?:simple|plain|everyday) (?:terms|words|language|english)|in layman's terms|for (?:a beginner|beginners|a layperson))"
_OVERVIEW = re.compile(
    rf"(?:what (?:is|are) {_REF} (?:about|mainly about)|what does {_REF} (?:cover|discuss)"
    rf"|(?:summari[sz]e|explain|outline|describe) {_REF}"
    rf"|(?:what is|explain) the (?:main idea|central theme|topic) of {_REF}"
    rf"|what are the (?:key points|main points|main ideas|main topics)(?: (?:of|in|from) {_REF})?"
    rf"|what is {_DOC}'s (?:main idea|central theme)"
    rf"|(?:summari[sz]e|outline) the (?:key|main) points(?: (?:of|in) {_REF})?"
    rf"|(?:give me |provide )?(?:an? )?(?:brief |short )?(?:summary|overview) of {_REF})"
)
_FACETS = {
    "findings": r"(?:findings?|results?|takeaways?|outcomes?)",
    "objectives": r"(?:research )?(?:objectives?|aims?|goals?|purpose|research questions?)",
    "methodology": r"(?:methodology|methods?|approach|experimental design)",
    "contributions": r"(?:contributions?(?: and novelty)?|novelty|innovations?)",
    "conclusions": r"conclusions?",
    "limitations": r"(?:limitations?|weaknesses?|constraints?)",
    "future_work": r"(?:future work|next steps|future directions|further research)",
}
_FORMS = {
    name: re.compile(rf"(?:(?:what(?: (?:is|are|were|was|about))?|which|summari[sz]e|explain|describe|list|outline) )?"
                     rf"(?:(?:the|its|their|{_DOC}'s) )?(?:(?:main|key|major|research) )?{noun}"
                     rf"(?: (?:of|in|for) {_REF}| (?:did|does) (?:{_REF}|they|the authors) (?:use|identify|report|propose)"
                     rf"| (?:were|are) used(?: in {_REF})?)?")
    for name, noun in _FACETS.items()
}
_VERBAL = {
    "findings": rf"what (?:did (?:{_REF}|the authors|they) find|does {_REF} (?:find|show))",
    "conclusions": rf"what (?:does|did) (?:{_REF}|the authors) conclude",
    "contributions": rf"what(?: is|'s) (?:new|novel) (?:in|about) {_REF}",
    "methodology": rf"how was {_DOC} (?:conducted|carried out)",
    "objectives": (rf"what (?:does|did) {_REF} (?:aim|set out) to (?:do|achieve|investigate)"
                   rf"|what (?:problem|question) (?:does|did) {_REF} (?:address|solve|study)"),
}


def document_focus(question: str) -> str | None:
    current, separator, earlier = question.partition("\nEarlier question: ")
    if separator:
        # Quick Ask appends earlier user text. A factual or qualified antecedent must
        # stay on the ordinary retrieval path with its full context intact.
        if not _standalone_focus(earlier):
            return None
    return _standalone_focus(current)


def _standalone_focus(question: str) -> str | None:
    text = " ".join(question.casefold().replace("’", "'").split()).rstrip("?.!")
    text = re.sub(r"^what's ", "what is ", text)
    text = re.sub(r"^(?:(?:can|could|would) you )?(?:please )?(?:tell me )?", "", text)
    plain = re.search(rf" {_PLAIN}$", text)
    if plain:
        text = text[:plain.start()]
    if re.fullmatch(r"(?:summari[sz]e|(?:give me |provide )?(?:an? )?(?:brief |short )?(?:summary|overview))", text):
        return "plain" if plain else "overview"
    if _OVERVIEW.fullmatch(text) and (text not in {"explain it", "explain this"} or plain):
        return "plain" if plain else "overview"
    if re.fullmatch(rf"(?:(?:what (?:are|were)|summari[sz]e|list|outline) )?(?:the )?(?:key |main )?"
                    rf"(?:findings|results) and (?:the )?conclusions(?: (?:of|in|from) {_REF})?", text):
        return "findings_and_conclusions"
    for name, pattern in _FORMS.items():
        if pattern.fullmatch(text) or re.fullmatch(_VERBAL.get(name, r"(?!)"), text):
            return name
    return None


# Headings may survive as metadata, a separate line, or inline in legacy PDF chunks.
_SECTIONS = {
    "overview": r"abstract|executive summary|introduction|purpose|overview",
    "findings": r"results?|findings?",
    "objectives": r"objectives?|goals?|purpose|aims?",
    "methodology": r"methodology|methods|materials and methods|experimental (?:setup|design)",
    "contributions": r"contributions?|novelty",
    "conclusions": r"conclusions?|concluding remarks",
    "limitations": r"limitations?|study limitations",
    "future_work": r"future (?:work|research|directions)|further research|next steps",
}
_HEADINGS = {name: re.compile(rf"\b(?:{pattern})\b", re.I) for name, pattern in _SECTIONS.items()}
_INLINE = {name: re.compile(rf"(?:^|(?<=[.!?])\s+|\n)(?:\d+(?:\.\d+)*[.)]?\s+)?"
                            rf"(?i:{pattern})(?:\s*[:.\-]\s*|\s+(?=[A-Z])|\n)")
           for name, pattern in _SECTIONS.items()}
_STATEMENTS = {
    "overview": r"we (?:present|study|investigate)|this (?:study|paper|guide|manual) (?:examines|describes|presents|explains)",
    "findings": r"we (?:found|observed|show)|(?:results|findings|experiments) (?:show|indicate|suggest|demonstrate)",
    "objectives": r"aims? to|(?:our|the) (?:goal|purpose|objective) (?:is|was)|we (?:investigate|study|examine)",
    "methodology": r"(?:methodology|approach) (?:uses|involves|evaluates)|we (?:used|sampled|measured|trained|surveyed|interviewed)|data were collected",
    "contributions": r"we (?:introduce|propose|present)|we are the first|our (?:main )?contribution",
    "conclusions": r"we conclude|in conclusion|taken together",
    "limitations": r"our (?:study|analysis) is limited|limited to|outside (?:the|our) scope",
    "future_work": r"future (?:work|research|studies) (?:will|should|could|may)|we plan to",
}
_STATEMENTS = {name: re.compile(rf"\b(?:{pattern})\b", re.I) for name, pattern in _STATEMENTS.items()}


def evidence_priority(focus: str, text: str, heading: str = "") -> int:
    """Zero means the passage lacks evidence for this document-level question."""
    if focus == "findings_and_conclusions":
        return max(evidence_priority("findings", text, heading), evidence_priority("conclusions", text, heading))
    broad = focus in {"overview", "plain"}
    name = "overview" if broad else focus
    if re.match(r"^(?:references|bibliography|contents|acknowledg(?:e)?ments)\b", heading or text, re.I):
        return 0
    if re.search(r"\b(?:table of contents|all rights reserved|copyright notice)\b", text[:100], re.I):
        return 0
    if focus == "plain" and re.search(r"\b(?:plain language|lay|nontechnical) summary\b", heading or text[:80], re.I):
        return 5
    if _HEADINGS[name].search(heading):
        return 4
    if _INLINE[name].search(text) or _STATEMENTS[name].search(text):
        return 3
    if broad and any(_HEADINGS[key].search(heading) or _INLINE[key].search(text) or _STATEMENTS[key].search(text)
                     for key in ("findings", "conclusions", "methodology")):
        return 2
    return int(broad and bool(re.search(r"[.!?](?:\s|$)", text)))
