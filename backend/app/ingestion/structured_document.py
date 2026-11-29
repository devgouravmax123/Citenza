"""Transient document representation and versioned storage in existing chunk metadata."""
from dataclasses import dataclass, field
import re

from app.schemas.document import ChunkRecord
from app.schemas.source_locator import SourceLocator

SCHEMA_VERSION = "structure_v1"
MAX_ELEMENTS = 1800
MAX_TEXT = 2_000_000


class DocumentReadError(ValueError):
    """A user-safe, bounded processing diagnostic."""


@dataclass(frozen=True)
class DocumentElement:
    kind: str
    text: str
    locator: SourceLocator
    heading: str | None = None
    section: int = 0
    properties: dict = field(default_factory=dict)


@dataclass
class StructuredDocument:
    format: str
    elements: list[DocumentElement] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    chars: int = 0

    def add(self, element: DocumentElement) -> None:
        if not element.text.strip():
            return
        self.chars += len(element.text)
        if len(self.elements) >= MAX_ELEMENTS or self.chars > MAX_TEXT:
            raise DocumentReadError("The document exceeds the structured extraction limits.")
        self.elements.append(element)

    def chunks(self, document_id: str) -> list[ChunkRecord]:
        chunks = []
        for element_number, element in enumerate(self.elements, 1):
            element_id = f"{document_id}_e{element_number}"
            for text, start_char, end_char in _passages(element):
                index = len(chunks)
                if index >= MAX_ELEMENTS:
                    raise DocumentReadError("The document exceeds the evidence chunk limit.")
                locator = element.locator
                if element.kind == "paragraph" and locator.format in {"txt", "md"} and locator.start:
                    start = locator.start + element.text.count("\n", 0, start_char)
                    end = locator.start + element.text.count("\n", 0, end_char)
                    label = f"Line {start}" if start == end else f"Lines {start}–{end}"
                    locator = locator.model_copy(update={"start": start, "end": end, "label": label})
                # Existing storage requires positive coordinates. The non-PDF sentinel never becomes a public page.
                page = element.locator.page or 1
                metadata = {"chunk_index": index, "extraction_schema": SCHEMA_VERSION, "element_id": element_id,
                            "element_type": element.kind, "section_heading": element.heading, "section_index": element.section,
                            "source_locator": locator.model_dump(exclude_none=True)}
                if element.properties:
                    metadata["structure"] = element.properties
                if self.warnings and not chunks:
                    metadata["extraction_warnings"] = self.warnings[:8]
                chunks.append(ChunkRecord(chunk_id=f"{element_id}_{index}", document_id=document_id, text=text,
                                          page_start=page, page_end=page, is_ocr=element.locator.method == "ocr",
                                          chunk_type="table" if element.kind == "table" else "body", metadata=metadata))
        return chunks


def _passages(element: DocumentElement):
    if element.kind in {"table", "equation", "figure"}:
        if len(element.text) > 6000:
            raise DocumentReadError("One structured element exceeds the supported size.")
        yield element.text, 0, len(element.text)
        return
    tokens = list(re.finditer(r"\S+", element.text))
    if not tokens:
        return
    for start in range(0, len(tokens), 220):
        end = min(start + 250, len(tokens))
        first, last = tokens[start].start(), tokens[end - 1].end()
        passage = element.text[first:last]
        if len(passage) > 12_000:
            raise DocumentReadError("One document passage exceeds the supported size.")
        yield passage, first, last
        if end == len(tokens):
            break
