"""Shared format identities for uploads, objects, downloads and durable erasure."""
import re
from pathlib import PurePosixPath
from uuid import uuid4

FORMATS = {
    "pdf": "application/pdf",
    "txt": "text/plain",
    "md": "text/markdown",
    "csv": "text/csv",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
OFFICE = frozenset(("docx", "pptx", "xlsx"))
STRUCTURED_PDF_MAX_PAGES = 150
PDF_PAGE_LIMIT_MESSAGE = f"PDFs can have up to {STRUCTURED_PDF_MAX_PAGES} pages. Split the file into smaller PDFs."
PDF_ENCRYPTION_MESSAGE = "This PDF is encrypted. Upload an unencrypted copy."
PDF_UNREADABLE_MESSAGE = "This PDF could not be opened as a document with readable pages."
_TYPED_ID = re.compile(r"(?:guest_)?doc_(txt|md|csv|docx|pptx|xlsx)_[a-f0-9]{32}")
_STRUCTURED_PDF_ID = re.compile(r"(?:guest_)?doc_pdfv1_[a-f0-9]{32}")


def upload_format(filename: str, structured: bool) -> str:
    extension = PurePosixPath(filename).suffix.lower().removeprefix(".")
    if extension not in (FORMATS if structured else ("pdf",)):
        raise ValueError("Upload a PDF, TXT, Markdown, CSV, DOCX, PPTX or XLSX file." if structured else
                         "Only PDF documents (.pdf) are supported.")
    return extension


def document_format(document_id: str) -> str:
    match = _TYPED_ID.fullmatch(document_id)
    return match[1] if match else "pdf"


def new_document_id(fmt: str, *, guest: bool = False, structured: bool = False) -> str:
    prefix = "guest_doc_" if guest else "doc_"
    marker = "pdfv1_" if fmt == "pdf" and structured else ("" if fmt == "pdf" else f"{fmt}_")
    return prefix + marker + uuid4().hex


def uses_structured_parser(document_id: str) -> bool:
    return bool(_TYPED_ID.fullmatch(document_id) or _STRUCTURED_PDF_ID.fullmatch(document_id))


def object_name(document_id: str) -> str:
    return f"{document_id}.{document_format(document_id)}"


def check_header(kind: str, header: bytes) -> None:
    if kind == "pdf" and not header.startswith(b"%PDF-"):
        raise ValueError("Invalid PDF signature: file does not begin with '%PDF-'.")
    if kind in OFFICE and not header.startswith(b"PK\x03\x04"):
        raise ValueError("Invalid Office file signature. Encrypted or legacy Office documents are unsupported.")
    if kind in {"txt", "md", "csv"} and (not header or b"\0" in header or header.startswith((b"%PDF-", b"PK\x03\x04"))):
        raise ValueError("Text uploads must contain UTF-8 text.")


def processing_failure(document_id: str, reason: str | None) -> str | None:
    normalized_reason = (reason or "").casefold()
    if "cap exceeded" in normalized_reason and (
        "download bandwidth" in normalized_reason or "class b" in normalized_reason
    ):
        return "Document storage reached its daily read limit. Try again after 00:00 UTC."
    if not uses_structured_parser(document_id):
        return None
    if reason in (PDF_PAGE_LIMIT_MESSAGE, PDF_ENCRYPTION_MESSAGE, PDF_UNREADABLE_MESSAGE):
        return reason
    if reason and re.fullmatch(r"Page [1-9]\d{0,2} (?:could not be read with OCR|requires OCR or exceeds the OCR page limit)\.", reason):
        return reason
    if reason and ("exceeds" in reason or "resource budget" in reason or "timed out" in reason):
        return "The document exceeded an extraction limit. Try a smaller file."
    return "The worker could not read this file. Check the format, encryption, and document contents."
