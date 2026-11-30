"""Build a request-local ledger from authorized immutable chunk rows."""
from dataclasses import dataclass
from hashlib import sha256
from time import monotonic

from app.research.statements import source_lines
from app.retrieval.bm25 import BM25Index
from app.schemas.document import ChunkRecord
from app.schemas.research import ResearchBudget, ResearchEvidence, ResearchSource
from app.schemas.source_locator import SourceLocator, locator_from_metadata
from app.synthesis.verifier import safe_evidence_spans


@dataclass(frozen=True)
class ResearchDocument:
    source: ResearchSource
    chunks: tuple[ChunkRecord, ...]
    truncated: bool = False


@dataclass(frozen=True)
class Passage:
    document: ResearchDocument
    chunk: ChunkRecord
    start: int
    text: str
    method: str
    figure_region: SourceLocator | None = None


class LimitReached(Exception):
    pass


class EvidenceLedger:
    def __init__(self, scope: str, budget: ResearchBudget, started: float):
        self.scope = scope
        self.budget = budget
        self.deadline = started + budget.time_ms / 1000
        self.passes = 0
        self.bytes = 0
        self.items: dict[str, ResearchEvidence] = {}
        self.indexes: dict[str, BM25Index] = {}

    def check_time(self):
        if monotonic() >= self.deadline:
            raise LimitReached("The research time budget was reached.")

    def take_pass(self):
        self.check_time()
        if self.passes >= self.budget.retrieval_passes:
            raise LimitReached("The retrieval-pass budget was reached.")
        self.passes += 1

    def search(self, document: ResearchDocument, query: str):
        self.take_pass()
        version = document.source.version_id
        if version not in self.indexes:
            self.indexes[version] = BM25Index().build_from_chunks(list(document.chunks))
        results = self.indexes[version].search(query, top_k=6).results
        ids = {item.chunk_id: item for item in document.chunks}
        return [ids[item.chunk_id] for item in results]

    def spans(self, document: ResearchDocument, chunks=None, method="source_order", *, whole_figures=False):
        for chunk in document.chunks if chunks is None else chunks:
            self.check_time()
            kind = chunk.metadata.get("element_type")
            if kind in {"table", "equation"} or (whole_figures and kind == "figure"):
                raw = chunk.text.strip()
                if (raw and len(raw) <= 720 and not chunk.metadata.get("research_clipped")
                        and safe_evidence_spans(chunk.text) == [chunk.text]):
                    yield Passage(document, chunk, len(chunk.text) - len(chunk.text.lstrip()), raw, method)
                continue
            for start, text in source_lines(chunk.text):
                if len(text) <= 720 and not (chunk.metadata.get("research_clipped") and
                                             start + len(text) == len(chunk.text.rstrip())):
                    yield Passage(document, chunk, start, text, method)

    def add_many(self, *passages: Passage) -> list[str]:
        self.check_time()
        entries = {}
        ids = []
        for part in passages:
            version = part.document.source.version_id
            end = part.start + len(part.text)
            digest = sha256(f"{self.scope}|{version}|{part.chunk.chunk_id}|{part.start}|{end}".encode()).hexdigest()[:24]
            key = "e_" + digest
            ids.append(key)
            if key in self.items:
                continue
            if part.chunk.text[part.start:end] != part.text:
                raise ValueError("Evidence is outside its source span.")
            locator = locator_from_metadata(part.chunk.metadata)
            if not locator:
                lo, hi = part.chunk.page_start, part.chunk.page_end
                locator = SourceLocator(format="pdf", page=lo, label=f"Page {lo}" if lo == hi else f"Pages {lo}–{hi}",
                                        method="ocr" if part.chunk.is_ocr else "native",
                                        limitation="OCR transcription. Verify against the original." if part.chunk.is_ocr else None)
            entries[key] = ResearchEvidence(id=key, document_id=part.document.source.document_id,
                                            version_id=version, chunk_id=part.chunk.chunk_id, excerpt=part.text,
                                            locator=locator, element_type=part.chunk.metadata.get("element_type") or part.chunk.chunk_type,
                                            method=part.method, figure_region=part.figure_region,
                                            start_char=part.start, end_char=end)
        size = sum(len(item.model_dump_json().encode()) for item in entries.values())
        if self.bytes + size > self.budget.evidence_bytes or len(self.items) + len(entries) > self.budget.evidence_items:
            raise LimitReached("The evidence budget was reached.")
        self.items.update(entries)
        self.bytes += size
        return ids
