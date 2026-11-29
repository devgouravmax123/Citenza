import hashlib
import re
from collections import Counter
from math import ceil
from pathlib import Path
from typing import List
from app.schemas.document import PageContent


def compute_sha256(file_path: str | Path) -> str:
    """Compute SHA-256 hash of a file."""
    hasher = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


class PDFExtractor:
    """Extracts text content page-by-page from PDF documents using PyMuPDF."""

    def __init__(self, min_char_threshold: int = 20, max_pages: int = 500, max_characters: int = 2_000_000,
                 *, preserve_layout: bool = False):
        self.min_char_threshold = min_char_threshold
        self.max_pages = max_pages
        self.max_characters = max_characters
        self.preserve_layout = preserve_layout

    def extract_pages(self, pdf_path: str | Path) -> List[PageContent]:
        """Extract text from all pages of a PDF file, preserving 1-indexed page numbering."""
        path = Path(pdf_path)
        if not path.exists():
            raise FileNotFoundError(f"PDF file not found: {pdf_path}")

        try:
            import fitz  # PyMuPDF
        except ImportError as err:
            raise RuntimeError(
                "PyMuPDF ('fitz') is required for PDF text extraction but is not installed. "
                "Install PyMuPDF or use pre-indexed snapshot collections."
            ) from err

        try:
            doc = fitz.open(str(path))
        except Exception as e:
            raise ValueError(f"Failed to parse PDF {pdf_path}: {e}") from e

        pages: List[PageContent] = []
        try:
            if len(doc) > self.max_pages:
                raise ValueError("PDF exceeds the maximum page count.")
            if self.preserve_layout:
                return self._extract_layout(doc, fitz.TEXTFLAGS_BLOCKS & ~fitz.TEXT_PRESERVE_IMAGES)
            total_characters = 0
            for page_idx in range(len(doc)):
                page = doc[page_idx]
                page_num = page_idx + 1
                text = page.get_text("text").strip()
                char_count = len(text)
                total_characters += char_count
                if total_characters > self.max_characters:
                    raise ValueError("PDF exceeds the extracted text limit.")

                quality = "ok"
                if char_count == 0:
                    quality = "empty"
                elif char_count < self.min_char_threshold:
                    quality = "sparse"

                pages.append(
                    PageContent(
                        page_number=page_num,
                        text=text,
                        is_ocr=False,
                        extraction_quality=quality,
                        char_count=char_count,
                    )
                )
        finally:
            doc.close()

        return pages

    def _extract_layout(self, document, flags):
        all_pages = []
        repeated_margins = Counter()
        total = 0
        for page in document:
            blocks = [block for block in page.get_text("blocks", flags=flags, sort=True) if block[4].strip()]
            total += sum(len(block[4]) for block in blocks)
            if total > self.max_characters:
                raise ValueError("PDF exceeds the extracted text limit.")
            bounds = page.rect
            margins = [_margin_signature(block, bounds.height) for block in blocks]
            repeated_margins.update({key for key in margins if key})
            all_pages.append((blocks, margins, bounds.width, bool(not blocks and page.get_images())))

        minimum_repeats = max(3, ceil(len(all_pages) * 0.75))
        pages = []
        for number, (blocks, margins, width, image_only) in enumerate(all_pages, 1):
            visible = [block for block, key in zip(blocks, margins) if not key or (
                repeated_margins[key] < minimum_repeats and not
                (key[0] == "footer" and re.fullmatch(rf"(?:page\s+)?{number}(?:\s+of\s+\d+)?", key[1]))
            )]
            text = "\n\n".join(_join_block_lines(block[4]) for block in _reading_order(visible, width))
            quality = "ok"
            if not text:
                quality = "scanned" if image_only else "empty"
            elif len(text) < self.min_char_threshold:
                quality = "sparse"
            pages.append(PageContent(page_number=number, text=text, char_count=len(text), extraction_quality=quality))
        return pages


def _margin_signature(block, height):
    text = " ".join(block[4].casefold().split())
    if len(text) > 100 or len(block[4].strip().splitlines()) > 1:
        return None
    if block[3] <= height * 0.08:
        return "header", text
    if block[1] >= height * 0.92:
        return "footer", text
    return None


def _reading_order(blocks, width):
    midpoint = width / 2
    left = [block for block in blocks if block[2] <= midpoint - 7 and len(block[4].strip()) >= 45]
    right = [block for block in blocks if block[0] >= midpoint + 7 and len(block[4].strip()) >= 45]
    if not left or not right:
        return blocks
    start = max(min(block[1] for block in left), min(block[1] for block in right))
    end = min(max(block[3] for block in left), max(block[3] for block in right))
    if end - start < 16:
        return blocks
    band_top = min(min(block[1] for block in left), min(block[1] for block in right))
    band_bottom = max(max(block[3] for block in left), max(block[3] for block in right))
    inside = [block for block in blocks if band_top <= block[1] < band_bottom]
    # A spanning block can be a title or separator inside the page. Leave such layouts in physical order.
    if any(block[0] < midpoint <= block[2] for block in inside):
        return blocks
    return ([block for block in blocks if block[1] < band_top]
            + sorted(inside, key=lambda block: (block[0] >= midpoint, block[1], block[0]))
            + [block for block in blocks if block[1] >= band_bottom])


def _join_block_lines(text):
    text = text.strip()
    lines = text.splitlines()
    if (not lines or all(re.search(r"\S[ \t]{2,}\S", line) for line in lines)
            or any(re.match(r"^\s*(?:[•▪◦]|[-–]\s|\d+(?:\.\d+)*[.)]\s)", line) for line in lines)):
        return text
    # An explicit soft hyphen is a layout hint. Keep hard hyphens as part of the visible spelling.
    text = re.sub(r"\u00ad\s*\n\s*", "", text)
    return " ".join(re.sub(r"(?<=\w)-[ \t]*\n[ \t]*(?=\w)", "-", text).split())
