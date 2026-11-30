"""Bounded experimental discovery using only the existing research evidence ledger."""
from collections import defaultdict
from dataclasses import replace
import re

from pydantic import ValidationError

from app.research.evidence import EvidenceLedger, Passage, ResearchDocument
from app.research.experimental_graph import SourceGraph
from app.research.experimental_math import calculation
from app.research.planning import terms
from app.research.workflows import ResearchWorkflows
from app.retrieval.query_plan import plan_query
from app.schemas.source_locator import SourceLocator, locator_from_metadata


_FIGURE = re.compile(r"\bfig(?:ure)?\.?\s*\(?([a-z]?\d+(?:\.\d+)*)\)?\b", re.I)
_EQUATION = re.compile(r"\b(?:equation|eq\.?)\s*\(?([a-z]?\d+(?:\.\d+)*)\)?\b", re.I)
_VARIABLE = re.compile(r"\b(?:variable|symbol|parameter)\s+([a-zα-ω])\b", re.I)
_GRAPH = re.compile(r"\b(?:depend\w*|uses?|relationship|connect\w*|linked|references?|defined|definitions?|derived|relat\w*|part of)\b", re.I)
_HIERARCHY = re.compile(r"\b(?:overview|summary|summarize|sections?|chapters?|methodology|assumptions?|limitations?)\b", re.I)
_STRUCTURED = re.compile(r"\b(?:figures?|charts?|images?|diagrams?|scanned|ocr|equations?|theorems?|variables?|symbol|tables?|cells?|rows?)\b", re.I)
_MAX_PASSAGES = 384
_MAX_FINDINGS = 4


def _key(part):
    return part.document.source.version_id, part.chunk.chunk_id, part.start


def _part_score(part, anchors):
    return len(anchors & terms(part.text))


def fuse(lists: list[tuple[float, list[Passage]]]) -> list[Passage]:
    scores: dict[tuple, float] = defaultdict(float)
    passages = {}
    for weight, candidates in lists:
        seen = set()
        for rank, part in enumerate(candidates[:8], 1):
            key = _key(part)
            if key not in seen:
                scores[key] += weight / (8 + rank)
                passages.setdefault(key, part)
                if part.figure_region:
                    passages[key] = part
                seen.add(key)
    # One finding per exact span, including repeats encountered through different strategies.
    return [passages[key] for key in sorted(scores, key=lambda key: (-scores[key], key))][:_MAX_FINDINGS]


class ExperimentalResearch:
    def __init__(self, ledger: EvidenceLedger, documents: list[ResearchDocument], collection: str):
        self.ledger = ledger
        self.documents = [replace(doc, chunks=tuple(chunk for chunk in doc.chunks
                          if chunk.document_id == doc.source.document_id and chunk.collection_id == collection))
                          for doc in documents]
        self.graph = SourceGraph(ledger.scope)
        self.workflows = ResearchWorkflows(ledger, self.documents)
        self.sections = defaultdict(list)
        self.structured = []
        self.clipped = False
        self.retrieval_limited = False
        self.indexed = False

    def build(self):
        if self.indexed:
            return
        count = 0
        for doc in self.documents:
            for part in self.ledger.spans(doc, whole_figures=True):
                if count == _MAX_PASSAGES:
                    self.clipped = True
                    break
                count += 1
                metadata = part.chunk.metadata
                heading = metadata.get("section_heading") or ""
                key = doc.source.version_id, metadata.get("section_index") or 0, heading
                self.sections[key].append(part)
                if (metadata.get("element_type") in {"figure", "equation", "table", "theorem"} or part.chunk.is_ocr
                        or _VARIABLE.search(part.text)):
                    self.structured.append(part)
                self.graph.add(part)
        self.indexed = True

    def lexical(self, question):
        anchors = terms(question)
        if not anchors:
            return []
        parts = []
        for doc in self.documents:
            if self.ledger.passes >= self.ledger.budget.retrieval_passes:
                self.retrieval_limited = True
                break
            chunks = self.ledger.search(doc, question)
            for part in self.ledger.spans(doc, chunks, "lexical"):
                score = _part_score(part, anchors)
                if score:
                    parts.append((score, len(parts), part))
        return [part for _, _, part in sorted(parts, key=lambda item: (-item[0], item[1]))[:8]]

    def hierarchy(self, question):
        self.ledger.take_pass()
        anchors = terms(question)
        sections = []
        for (_, _, heading), parts in self.sections.items():
            self.ledger.check_time()
            candidates = [part for part in parts if part.chunk.metadata.get("element_type") not in {"heading", "theorem"}]
            if not candidates:
                continue
            section_match = len(anchors & terms(heading))
            doc_match = len(anchors & terms(parts[0].document.source.title))
            if not section_match and not doc_match:
                continue
            best = max(candidates, key=lambda part: _part_score(part, anchors))
            sections.append((3 * section_match + doc_match + _part_score(best, anchors), replace(best, method="hierarchy")))
        return [part for _, part in sorted(sections, key=lambda row: -row[0])[:6]]

    @staticmethod
    def _figure_region(part):
        locator = locator_from_metadata(part.chunk.metadata)
        metadata = part.chunk.metadata
        box = metadata.get("figure_bbox") or (metadata.get("structure") or {}).get("image_bbox")
        if not locator or locator.format != "pdf" or locator.method != "caption" or not isinstance(box, (list, tuple)) or len(box) != 4:
            return None
        if not all(type(coordinate) in {int, float} and 0 <= coordinate <= 30_000 for coordinate in box):
            return None
        if box[0] >= box[2] or box[1] >= box[3]:
            return None
        try:
            return SourceLocator(format="pdf", page=locator.page, label=locator.label + " image region", bbox=box,
                                 method="caption", limitation="Indexed image region. Interpret it using the original figure.")
        except ValidationError:
            return None

    def structured_evidence(self, question):
        self.ledger.take_pass()
        anchors = terms(question)
        figure, equation, variable = _FIGURE.search(question), _EQUATION.search(question), _VARIABLE.search(question)
        results = []
        for part in self.structured:
            self.ledger.check_time()
            kind = part.chunk.metadata.get("element_type")
            label = (part.chunk.metadata.get("source_locator") or {}).get("label", "")
            matching = 0
            if figure:
                match = _FIGURE.search(label)
                if kind != "figure" or not match or match[1].casefold() != figure[1].casefold():
                    continue
                matching = 5
            if equation:
                match = _EQUATION.search(label)
                if kind != "equation" or not match or match[1].casefold() != equation[1].casefold():
                    continue
                matching = 5
            if variable:
                match = _VARIABLE.search(part.text)
                if not match or match[1] != variable[1]:
                    continue
                matching = 4
            score = matching + len(anchors & (terms(part.text) | terms(label)))
            if score:
                region = self._figure_region(part) if kind == "figure" else None
                results.append((score, replace(part, method="structured", figure_region=region)))
        return [part for _, part in sorted(results, key=lambda row: -row[0])[:8]]

    def relations(self, question):
        self.ledger.take_pass()
        return [replace(part, method="graph") for part in self.graph.discover(self.graph.seeds(question), self.ledger.check_time)]

    def retrieve(self, question, strategy="routed"):
        if strategy == "lexical":
            return self.lexical(question)[:_MAX_FINDINGS]
        self.build()
        operations = {"graph": self.relations, "hierarchy": self.hierarchy, "structured": self.structured_evidence}
        if strategy in operations:
            return operations[strategy](question)[:_MAX_FINDINGS]

        # Route using only the user objective and verified metadata. Fall back to lexical if a lane is empty.
        exact_pattern = next((pattern for pattern in (_FIGURE, _EQUATION, _VARIABLE) if pattern.search(question)), None)
        exact_reference = exact_pattern.search(question) if exact_pattern else None
        routed = []
        def run(weight, operation):
            if self.ledger.passes >= self.ledger.budget.retrieval_passes:
                self.retrieval_limited = True
                return
            routed.append((weight, operation(question)))

        if strategy == "fusion" or exact_reference or _STRUCTURED.search(question):
            run(2.2 if exact_reference else 1.1, self.structured_evidence)
        if exact_reference:
            if routed and routed[0][1]:
                return fuse(routed[:1])
            expected = exact_reference[1]
            return [part for part in self.lexical(question)
                    if any(match[1] == expected for match in exact_pattern.finditer(part.text))][:_MAX_FINDINGS]
        if strategy == "fusion" or _GRAPH.search(question) and self.graph.seeds(question):
            run(1.25, self.relations)
        if strategy == "fusion" or _HIERARCHY.search(question):
            run(1.15, self.hierarchy)
        weights = [(1.4, self.lexical(question)), *routed]
        selected = fuse(weights)
        if not selected and (aliases := plan_query(question).aliases):
            selected = self.lexical(question + " " + " ".join(aliases))[:_MAX_FINDINGS]
        return selected

    def findings(self, question):
        computed = calculation(question)
        if computed is not None:
            yield dict(status="calculated" if computed else "unavailable", label="System calculation", value=computed or None,
                       note="Exact arithmetic on the supplied expression. This result is separate from document evidence." if computed
                       else "Use short arithmetic or polynomial expressions. Division needs a nonzero constant denominator.")
            return
        selected = self.retrieve(question)
        if not selected:
            yield dict(status="unanswered", label="No matching source excerpts",
                       note="The selected versions did not supply matching passages within the research budget.")
        for part in selected:
            related = (self.workflows.equation_context(part)
                       if part.chunk.metadata.get("element_type") == "equation" else [])
            note = {
                "graph": "Related source statement found through explicitly named relationships. Verify context across versions.",
                "hierarchy": "Original passage located using the document title or section heading.",
                "structured": "Indexed structure guided retrieval. Figure captions and OCR supply text evidence.",
            }.get(part.method, "Lexical source match. Check the cited excerpt for scope and qualifications.")
            yield dict(status="source_excerpt", label=part.document.source.title, version_id=part.document.source.version_id,
                       evidence_ids=self.ledger.add_many(part, *related), note=note)
