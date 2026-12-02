"""Research workflows return source excerpts and narrowly classified relationships."""
from collections import defaultdict
from difflib import SequenceMatcher
from itertools import combinations, islice
import re

from app.research.evidence import EvidenceLedger, LimitReached, Passage, ResearchDocument
from app.research.planning import dimension_terms, terms
from app.research.statements import compare_statements, fact_context_safe, normalized, read_statement
from app.retrieval.document_intent import document_focus, evidence_priority
from app.retrieval.query_plan import plan_query


_AUTHOR_GAP = re.compile(r"\b(?:limitation[s]?|future work|further research|remains unknown|outside the scope)\b", re.I)
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4}\b", re.I)
_QUANTITY = re.compile(
    r"(?:(?:at least|at most|more than|less than|up to|approximately|about|[≤≥<>])\s*)?"
    r"[+-]?\d+(?:[.,]\d+)?(?:\s*(?:–|to|-)\s*[+-]?\d+(?:[.,]\d+)?)?"
    r"\s*(?P<unit>calendar days?|working days?|business days?|milliseconds?|seconds?|minutes?|hours?|days?|weeks?|months?|years?|bytes?|[kmg]i?b|%|percent)"
    r"(?!\w)", re.I,
)
_REQUIREMENT = re.compile(r"\b(?:must|shall|required|requirement)\b", re.I)
_DEFINITION = re.compile(r"\b(?:means|is defined as|denotes|represents)\b", re.I)
_REFERENCE = re.compile(r"\b(?:doi\s*:\s*10\.\d{4,9}/\S+|references?|bibliography|\[\d+\])\b", re.I)
_EQUATION_ID = re.compile(r"\bequation\s*\(?([a-z]?\d+(?:\.\d+)*)\)?(?=\W|$)", re.I)


def _kind(part: Passage):
    return part.chunk.metadata.get("element_type")


def _safe_rule(part: Passage) -> bool:
    locator = part.chunk.metadata.get("source_locator") or {}
    if part.chunk.is_ocr or locator.get("method") in {"ocr", "caption"} or _kind(part) == "equation":
        return False
    chunks = part.document.chunks
    position = chunks.index(part.chunk)
    previous = chunks[position - 1].text[-240:] + "\n" if position and not part.chunk.text[:part.start].strip() else ""
    line_end = part.start + len(part.text)
    later = ("\n" + chunks[position + 1].text[:240]
             if position + 1 < len(chunks) and not part.chunk.text[line_end:].strip() else "")
    return fact_context_safe(previous + part.chunk.text + later, len(previous) + part.start, part.text)


class ResearchWorkflows:
    def __init__(self, ledger: EvidenceLedger, documents: list[ResearchDocument]):
        self.ledger = ledger
        self.documents = documents

    def _choose(self, doc, question, *, dimension=False):
        anchors = dimension_terms(question) if dimension else terms(question)
        equation = _EQUATION_ID.search(question)
        if equation or (dimension and anchors == {"equation"}):
            chunks = [chunk for chunk in doc.chunks if chunk.metadata.get("element_type") == "equation"]
            if equation:
                number = equation[1].casefold()
                chunks = [chunk for chunk in chunks if (
                    (chunk.metadata.get("source_locator") or {}).get("label", "").casefold().endswith(f"equation {number}")
                    or chunk.text.rstrip().casefold().endswith(f"({number})"))]
            return next(self.ledger.spans(doc, chunks), None)
        query = " ".join(sorted(anchors))
        if not query:
            return None
        candidates = self.ledger.search(doc, query)
        if not candidates and not dimension:
            aliases = plan_query(question).aliases
            if aliases:
                candidates = self.ledger.search(doc, query + " " + " ".join(aliases))
                anchors |= terms(" ".join(aliases))
        ranked = []
        for part in self.ledger.spans(doc, candidates, "lexical"):
            metadata = part.chunk.metadata
            available = terms(part.text)
            section = terms(metadata.get("section_heading") or "")
            label = terms((metadata.get("source_locator") or {}).get("label", "")) if _kind(part) == "equation" else set()
            if anchors & (available | section | label):
                score = 3 * len(anchors & available) + len(anchors & section) + 4 * len(anchors & label)
                ranked.append((score, part))
        return max(ranked, key=lambda item: item[0], default=(0, None))[1]

    @staticmethod
    def _missing(doc):
        if doc.truncated or not doc.chunks:
            return "unavailable", "This source could not be searched in full within the indexed-text budget."
        return "not_found", "This detail was not found in the examined passages."

    def excerpts(self, question, mode):
        selected_passages = []
        focus = document_focus(question)
        if not focus and plan_query(question).summary_title:
            focus = "overview"
        for doc in self.documents:
            if focus and mode in {"summary", "question", "deep_research", "report"}:
                self.ledger.take_pass()
                ranked = ((evidence_priority(focus, part.text,
                                             part.chunk.metadata.get("section_heading") or ""), part)
                          for part in self.ledger.spans(doc) if len(part.text.split()) >= 5
                          and _kind(part) not in {"figure", "equation", "table", "heading"})
                selected = max((row for row in ranked if row[0]), key=lambda row: row[0], default=(0, None))[1]
            else:
                selected = self._choose(doc, question, dimension=mode == "comparison")
            if not selected:
                status, note = self._missing(doc)
                yield dict(status=status, label=doc.source.title, version_id=doc.source.version_id, note=note)
                continue
            related = []
            if _kind(selected) == "equation":
                related = self.equation_context(selected)
            selected_passages.append(selected)
            yield dict(status="source_excerpt", label=doc.source.title, version_id=doc.source.version_id,
                       evidence_ids=self.ledger.add_many(selected, *related),
                       note="Notation and context are quoted from the source." if related else "")
        if mode in {"deep_research", "report"}:
            for left, right in combinations(selected_passages, 2):
                if not (_safe_rule(left) and _safe_rule(right)):
                    continue
                a, b = read_statement(left.text), read_statement(right.text)
                if a and b:
                    conflict = self._conflict_pair(left, a, right, b)
                    if conflict:
                        yield conflict

    def equation_context(self, selected):
        src = selected.document
        index = src.chunks.index(selected.chunk)
        section = selected.chunk.metadata.get("section_index")
        neighbors = [chunk for chunk in src.chunks[max(0, index - 2):index + 3]
                     if chunk is not selected.chunk and chunk.metadata.get("section_index") == section
                     and chunk.page_start == selected.chunk.page_start]
        relevant = (part for part in self.ledger.spans(src, neighbors)
                    if re.search(r"\b(?:variable|represents|denotes|assuming|assumption|theorem|let)\b", part.text, re.I))
        return list(islice(relevant, 2))

    def verify(self, claim):
        target = read_statement(claim)
        support, opposition, context = [], [], []
        for doc in self.documents:
            for part in self.ledger.spans(doc):
                if not _safe_rule(part):
                    continue
                if normalized(part.text) == normalized(claim):
                    if len(support) < 2:
                        support.append(part)
                    continue
                if not target or not (fact := read_statement(part.text)):
                    continue
                comparison = compare_statements(target, fact)
                if comparison == "equal" and len(support) < 2:
                    support.append(part)
                elif comparison == "different" and not (doc.source.issue_date or doc.source.effective_date) and len(opposition) < 2:
                    opposition.append(part)
                elif comparison in {"different", "different_scope", "apparent_conflict", "incomparable"} and len(context) < 2:
                    context.append(part)
        status = ("conflicting" if support and opposition else "supported" if support else
                  "contradicted" if opposition else "insufficient")
        ids = self.ledger.add_many(*support, *opposition, *context)
        note = ("Comparable explicit statements differ. The result describes the selected corpus."
                if opposition else "An explicit matching statement is present in the selected corpus." if support else
                "The examined evidence did not establish the proposition. Missing evidence does not imply contradiction.")
        if context:
            note += " Related passages have a scope, unit or wording difference."
        yield dict(status=status, label=claim, note=note, evidence_ids=ids[:len(support)] + ids[len(support) + len(opposition):],
                   opposing_evidence_ids=ids[len(support):len(support) + len(opposition)])

    def conflicts(self, question):
        groups = defaultdict(list)
        focus = terms(question) - {"check", "comparable", "source", "statements", "contradiction", "contradictions",
                                   "inconsistency", "inconsistencies", "conflict", "conflicts", "identify", "across", "documents"}
        for doc in self.documents:
            for part in self.ledger.spans(doc):
                if not _safe_rule(part) or not (fact := read_statement(part.text)):
                    continue
                if focus and not focus.intersection(terms(fact.subject)):
                    continue
                group = groups[fact.key]
                if len(group) < 16 and not any(old.document.source.version_id == doc.source.version_id and prior == fact
                                                for old, prior in group):
                    group.append((part, fact))
        emitted = 0
        for group in groups.values():
            for (left, a), (right, b) in combinations(group, 2):
                self.ledger.check_time()
                if conflict := self._conflict_pair(left, a, right, b):
                    yield conflict
                    emitted += 1
                    if emitted >= 8:
                        raise LimitReached("The conflict pair limit was reached.")
        if not emitted:
            yield dict(status="insufficient", label="Comparable conflicting statements",
                       note="No explicit conflict was established within the examined evidence.")

    def _conflict_pair(self, left, a, right, b):
        outcome = compare_statements(a, b)
        if outcome in {"equal", "unrelated"}:
            return None
        x, y = left.document.source, right.document.source
        if x.document_id == y.document_id and x.version_id != y.version_id and outcome == "different":
            status, note = "superseded", "The difference occurs across explicitly indexed versions of the same document."
        elif outcome == "different":
            same_dates = (x.issue_date, x.effective_date) == (y.issue_date, y.effective_date)
            known_scope = bool(a.scope or a.condition or x.version_id == y.version_id)
            status = "direct_conflict" if same_dates and known_scope else "apparent_conflict"
            note = ("Matching explicit scope and units yield different statements." if status == "direct_conflict" else
                    "Review publication dates, scope and definitions before treating this difference as a contradiction.")
        else:
            status = outcome
            note = {"different_scope": "The statements name different populations or conditions.",
                    "incomparable": "The values use different kinds of units or require additional context.",
                    "apparent_conflict": "The scope, condition or definition needs interpretation."}[status]
        first, second = self.ledger.add_many(left, right)
        return dict(status=status, label=a.subject, evidence_ids=[first], opposing_evidence_ids=[second], note=note)

    def extraction(self, field):
        anchors = dimension_terms(field.name)
        for doc in self.documents:
            for part in self.ledger.spans(doc, self.ledger.search(doc, " ".join(sorted(anchors))), "lexical"):
                if not anchors.intersection(terms(part.text) | terms(part.chunk.metadata.get("section_heading") or "")):
                    continue
                extracted = _extract_value(part.text, field)
                if extracted is not None:
                    value, unit = extracted
                    yield dict(status="extracted", label=field.name, value=value, original_unit=unit,
                               version_id=doc.source.version_id, evidence_ids=self.ledger.add_many(part))
                    break
            else:
                status, note = self._missing(doc)
                yield dict(status=status, label=field.name, version_id=doc.source.version_id, note=note)

    def gaps(self, question):
        for doc in self.documents:
            authored = next((part for part in self.ledger.spans(doc) if _AUTHOR_GAP.search(part.text)
                             and dimension_terms(question).intersection(terms(part.text))), None)
            if authored:
                yield dict(status="author_stated_gap", label=doc.source.title, version_id=doc.source.version_id,
                           evidence_ids=self.ledger.add_many(authored), note="The source explicitly identifies this boundary.")
            elif not self._choose(doc, question, dimension=True):
                status = "unanswered" if doc.truncated or not doc.chunks else "corpus_gap"
                yield dict(status=status, label=doc.source.title, version_id=doc.source.version_id,
                           note="The requested dimension was not found in the examined passages. Treat it as a corpus-bounded lead.")

    def versions(self):
        older, newer = self.documents
        before = list(islice(self.ledger.spans(older, method="version_diff"), 129))
        after = list(islice(self.ledger.spans(newer, method="version_diff"), 129))
        before_limited, after_limited = len(before) > 128 or older.truncated, len(after) > 128 or newer.truncated
        if before_limited or after_limited:
            yield dict(status="unavailable", label="Version coverage",
                       note="The comparison is limited to the examined text. Additions and removals outside this slice are unknown.")
        before, after = before[:128], after[:128]
        key = lambda part: " ".join(part.text.split())
        left, right = list(map(key, before)), list(map(key, after))
        edits = SequenceMatcher(None, left, right, autojunk=False).get_opcodes()
        removed, added = [], []
        for tag, i, j, a, b in edits:
            if tag in {"delete", "replace"}:
                removed.extend(before[i:j])
            if tag in {"insert", "replace"}:
                added.extend(after[a:b])
        for original in removed:
            self.ledger.check_time()
            exact = next((candidate for candidate in added if key(original) == key(candidate)), None)
            if exact:
                added.remove(exact)
                yield _change(self.ledger, "reordered", original, exact)
                continue
            best, score = None, .55
            for candidate in added:
                self.ledger.check_time()
                similar = SequenceMatcher(None, key(original).split()[:100], key(candidate).split()[:100], autojunk=False)
                if similar.quick_ratio() >= score and (ratio := similar.ratio()) > score:
                    score, best = ratio, candidate
            if best:
                added.remove(best)
            if best or not after_limited:
                yield _change(self.ledger, "modified" if best else "removed", original, best)
        if not before_limited:
            for candidate in added:
                yield _change(self.ledger, "added", None, candidate)
        if not removed and not added:
            yield dict(status="source_excerpt", label="No substantive text changes in the examined slices",
                       evidence_ids=self.ledger.add_many(*(p[0] for p in (before, after) if p)))


def _extract_value(text, field):
    kind = field.kind
    labels = [line.partition(":") for line in text.splitlines() if ":" in line]
    matching = [(label, data.strip()) for label, _, data in labels
                if normalized(re.sub(r"\s*\([^)]{1,25}\)\s*$", "", label)) == normalized(field.name) and data.strip()]
    if len(matching) > 1 or (len(labels) > 1 and not matching):
        return None
    if matching and kind in {"quantity", "date", "entity", "text"}:
        label, text = matching[0]
        if kind == "entity":
            return text, None
        if kind == "quantity" and (unit := re.search(r"\(([^)]{1,25})\)\s*$", label)):
            if value := _QUANTITY.fullmatch(text + " " + unit[1]):
                return text, value["unit"]
    if kind == "quantity":
        matches = list(_QUANTITY.finditer(text))
        if len(matches) == 1:
            return matches[0][0], matches[0]["unit"]
        return None
    if kind == "date":
        dates = _DATE.findall(text)
        return (dates[0], None) if len(dates) == 1 else None
    patterns = {"definition": _DEFINITION, "requirement": _REQUIREMENT, "reference": _REFERENCE}
    if kind in patterns and not patterns[kind].search(text):
        return None
    if kind == "entity":
        label, sep, value = text.partition(":")
        if not sep or normalized(label) != normalized(field.name) or not value.strip():
            return None
        return value.strip(), None
    return text, None


def _change(ledger, status, old, new):
    items = [item for item in (old, new) if item]
    feature = _kind(items[0])
    text = [item.text for item in items]
    if status == "reordered":
        kind = "order"
    elif feature in {"heading", "theorem", "table", "equation"}:
        kind = "section" if feature in {"heading", "theorem"} else feature
    elif any(_REQUIREMENT.search(item) for item in text):
        kind = "requirement"
    elif any(_DEFINITION.search(item) for item in text):
        kind = "definition"
    elif any(_DATE.search(item) for item in text):
        kind = "date"
    elif any(re.search(r"\d", item) for item in text):
        kind = "number"
    else:
        kind = "text"
    ids = ledger.add_many(*items)
    return dict(status=status, label=f"{kind.capitalize()} {status}", change_type=kind,
                evidence_ids=ids[:1] if old else [], opposing_evidence_ids=ids[-1:] if new else [])
