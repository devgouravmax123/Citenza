import re
from typing import List
from app.schemas.document import PageContent, ChunkRecord


_HEADING = re.compile(r"^(?:(?:section|chapter|appendix|annex(?:ure)?|article|clause|part)\b|\d+(?:\.\d+)*[.)]\s)", re.I)


def _is_heading(line: str) -> bool:
    return len(line) <= 100 and not line.endswith((".", ";", "?")) and bool(_HEADING.match(line))


def _is_table(paragraph: str) -> bool:
    rows = paragraph.splitlines()
    return len(rows) >= 3 and all(re.search(r"\S[ \t]{2,}\S", row) for row in rows)


class TextChunker:
    """Deterministic chunker with word-level sliding window across page boundaries."""

    def __init__(self, chunk_size_words: int = 350, chunk_overlap_words: int = 40, *, structure_aware: bool = False,
                 structure_version: int = 1):
        if chunk_overlap_words < 0 or chunk_overlap_words >= chunk_size_words:
            raise ValueError("chunk_overlap_words must be strictly smaller than chunk_size_words")
        self.chunk_size_words = chunk_size_words
        self.chunk_overlap_words = chunk_overlap_words
        self.structure_aware = structure_aware
        self.structure_version = structure_version

    def chunk_document(self, document_id: str, pages: List[PageContent]) -> List[ChunkRecord]:
        """Convert page contents into deterministic chunk records with stable IDs and page boundaries."""
        if not pages:
            return []
        if self.structure_aware:
            return self._chunk_sections(document_id, pages)

        # Build list of words with word-to-page tracking to preserve exact page provenance
        word_tokens: List[str] = []
        word_pages: List[int] = []
        is_ocr_present = any(p.is_ocr for p in pages)

        for page in pages:
            if not page.text.strip():
                continue
            words = page.text.split()
            for w in words:
                word_tokens.append(w)
                word_pages.append(page.page_number)

        if not word_tokens:
            return []

        chunks: List[ChunkRecord] = []
        step = self.chunk_size_words - self.chunk_overlap_words
        total_words = len(word_tokens)
        chunk_idx = 0

        for start_idx in range(0, total_words, step):
            end_idx = min(start_idx + self.chunk_size_words, total_words)
            chunk_words = word_tokens[start_idx:end_idx]
            chunk_text = " ".join(chunk_words)

            page_start = word_pages[start_idx]
            page_end = word_pages[end_idx - 1]

            chunk_id = f"{document_id}_p{page_start}_{chunk_idx}"
            chunks.append(
                ChunkRecord(
                    chunk_id=chunk_id,
                    document_id=document_id,
                    text=chunk_text,
                    page_start=page_start,
                    page_end=page_end,
                    is_ocr=is_ocr_present,
                    chunk_type="body",
                    metadata={
                        "word_count": len(chunk_words),
                        "chunk_index": chunk_idx,
                    },
                )
            )
            chunk_idx += 1

            if end_idx >= total_words:
                break

        return chunks

    def _chunk_sections(self, document_id: str, pages: List[PageContent]) -> List[ChunkRecord]:
        """Keep paragraphs, tables and physical pages intact when they fit the word budget."""
        chunks = []
        heading = None
        section = 0
        version = self.structure_version
        step = self.chunk_size_words - self.chunk_overlap_words

        def emit(text, page, kind):
            words = list(re.finditer(r"\S+", text))
            start = 0
            while start < len(words):
                end = min(start + self.chunk_size_words, len(words))
                if version == 2 and kind == "body" and end < len(words):
                    minimum = start + max(self.chunk_overlap_words + 1, self.chunk_size_words * 3 // 4)
                    end = next((pos for pos in range(end, minimum - 1, -1)
                                if re.search(r"[.!?][\"'’”)]*$", words[pos - 1][0])), end)
                index = len(chunks)
                chunks.append(ChunkRecord(
                    chunk_id=f"{document_id}_s{version}_p{page.page_number}_{index}", document_id=document_id,
                    text=text[words[start].start():words[end - 1].end()], page_start=page.page_number,
                    page_end=page.page_number, is_ocr=page.is_ocr, chunk_type=kind,
                    metadata={"chunk_index": index, "word_count": end - start,
                              "section_heading": heading, "chunking_strategy": f"structure_v{version}",
                              **({"section_index": section} if version == 2 else {})},
                ))
                if end == len(words):
                    break
                start = end - self.chunk_overlap_words if version == 2 else start + step

        for page in pages:
            paragraphs = re.split(r"\n[ \t]*\n", page.text.strip())
            if version == 2:
                paragraphs = [part for para in paragraphs for part in re.split(r"\n(?=[ \t]*(?:section|chapter|appendix|annex|article|clause|part)\b)", para, flags=re.I)]
            pending = []
            pending_words = 0
            for paragraph in filter(None, paragraphs):
                first_line = paragraph.splitlines()[0].strip()
                starts_section = _is_heading(first_line) or (
                    version == 2 and len(first_line) <= 100 and 1 <= len(first_line.split()) <= 8 and first_line.isupper()
                    and any(c.isalpha() for c in first_line) and not first_line.endswith((".", ";", "?"))
                )
                is_table = _is_table(paragraph)
                words = len(paragraph.split())
                if pending and (starts_section or is_table or pending_words + words > self.chunk_size_words):
                    emit("\n\n".join(pending), page, "body")
                    pending, pending_words = [], 0
                if starts_section:
                    heading = first_line
                    section += 1
                if is_table:
                    emit(paragraph, page, "table")
                else:
                    pending.append(paragraph)
                    pending_words += words
            if pending:
                emit("\n\n".join(pending), page, "body")
        return chunks
