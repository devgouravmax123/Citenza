from io import BytesIO
from subprocess import CompletedProcess
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from app.core.document_formats import (
    document_format,
    new_document_id,
    object_name,
    processing_failure,
    upload_format,
    uses_structured_parser,
)
from app.ingestion.structured_document import DocumentReadError
from app.ingestion.structured_formats import read_office, read_plain
from app.ingestion.structured_pdf import read_pdf
from app.ingestion.structured_runner import extract_chunks
from app.schemas.source_locator import SourceLocator
from app.schemas.safety_gate import AnswerDisposition, ValidatedExcerptItem
from app.synthesis.mock_provider import MockSynthesisProvider
from app.synthesis.service import SynthesisService
from app.services.erasure import erase_source, upload_reference
from app.storage import LocalStorageAdapter


def test_storage_and_erasure_share_canonical_format(tmp_path):
    storage = LocalStorageAdapter(tmp_path)
    did = new_document_id('csv', guest=True)
    stored = storage.save_upload_stream('ws', 'col', did, BytesIO(b'Name,Value\nAlpha,14\n'), 'anonymous.csv')
    assert document_format(did) == 'csv' and object_name(did).endswith('.csv')
    assert stored.source_uri == upload_reference({'workspace_id': 'ws', 'collection_id': 'col', 'document_id': did})
    assert storage.exists(stored.source_uri)
    erase_source(storage, stored.source_uri, True)
    assert not storage.exists(stored.source_uri)
    old = new_document_id('pdf')
    assert not uses_structured_parser(old) and object_name(old).endswith('.pdf')
    with pytest.raises(ValueError, match='Only PDF'):
        upload_format('fixture.txt', False)


@pytest.mark.parametrize("structured", [True, False])
def test_upload_reports_the_storage_cap_independently_of_the_document_format(structured):
    document_id = new_document_id("pdf", structured=structured)
    reason = "Cannot download file, download bandwidth or transaction (Class B) cap exceeded."
    assert processing_failure(document_id, reason) == (
        "Document storage reached its daily read limit. Try again after 00:00 UTC."
    )


def test_csv_associates_values_and_multiline_source_ranges(tmp_path):
    path = tmp_path/'table.csv'
    path.write_text('System,Latency (ms),Notes\nCedar,170,"temporary\n calibration"\nBirch,65,\n', encoding='utf-8')
    chunks = read_plain(path, 'csv').chunks('test')
    assert 'Latency (ms): 170' in chunks[0].text
    assert chunks[0].metadata['source_locator']['start'] == 2
    assert chunks[0].metadata['source_locator']['end'] == 3
    assert chunks[1].metadata['structure']['cells'] == ['Birch', '65', '']
    assert 'page' not in chunks[1].metadata['source_locator']


def test_markdown_code_fences_do_not_create_sections(tmp_path):
    path = tmp_path/'notes.md'
    path.write_text('# Real heading\n\n```\n# Example, not a heading\n```\n\nA valid finding.\n', encoding='utf-8')
    chunks = extract_chunks(path, 'fixture', 'md')
    assert [chunk.metadata['element_type'] for chunk in chunks] == ['heading', 'paragraph', 'paragraph']
    assert chunks[-1].metadata['source_locator']['label'] == 'Line 7'
    assert chunks[-1].metadata['section_heading'] == 'Real heading'


@pytest.mark.parametrize('bad_name', ('../escape.xml', 'word\\escape.xml', 'word/embeddings/object.bin', 'word/vbaProject.bin'))
def test_office_rejects_unsafe_archive_members(tmp_path, bad_name):
    path = tmp_path/'unsafe.docx'
    with ZipFile(path, 'w', ZIP_DEFLATED) as archive:
        archive.writestr(bad_name.replace('\\', '/'), 'fixture')
    if '\\' in bad_name:
        path.write_bytes(path.read_bytes().replace(bad_name.replace('\\', '/').encode(), bad_name.encode()))
    with pytest.raises(DocumentReadError, match='Unsafe Office'):
        read_office(path, 'docx')


def test_zip_expansion_budget_and_xml_entities(tmp_path):
    path = tmp_path/'bomb.docx'
    with ZipFile(path, 'w', ZIP_DEFLATED) as archive:
        archive.writestr('word/document.xml', 'A'*1_000_000)
    with pytest.raises(DocumentReadError, match='Unsafe Office'):
        read_office(path, 'docx')
    with ZipFile(path, 'w') as archive:
        archive.writestr('[Content_Types].xml', '<Types/>')
        archive.writestr('word/document.xml', '<!DOCTYPE root [<!ENTITY external SYSTEM "https://example.test/private">]><root/>')
    with pytest.raises(DocumentReadError, match='External XML'):
        read_office(path, 'docx')


def test_office_preserves_inert_stored_values_and_skips_formula_cache(tmp_path):
    path = tmp_path/'formula.xlsx'
    sheet = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    with ZipFile(path, 'w') as archive:
        archive.writestr('[Content_Types].xml', '<Types/>')
        archive.writestr('xl/workbook.xml', f'<workbook xmlns="{sheet}" xmlns:r="{rel}"><sheets><sheet name="Data" r:id="1"/></sheets></workbook>')
        archive.writestr('xl/_rels/workbook.xml.rels', '<Relationships><Relationship Id="1" Target="worksheets/sheet1.xml"/></Relationships>')
        archive.writestr('xl/worksheets/sheet1.xml', f'<worksheet xmlns="{sheet}"><sheetData><row r="1"><c r="A1"><v>6</v></c>'
                         '<c r="B1"><f>A1+2</f><v>99999</v></c></row></sheetData></worksheet>')
    result = read_office(path, 'xlsx')
    chunk, = result.chunks('fixture')
    assert chunk.text == 'A: 6'
    assert chunk.metadata['source_locator']['cells'] == 'A1:B1'
    assert 'Spreadsheet formula cells were skipped.' in chunk.metadata['extraction_warnings']


def test_pdf_refuses_an_active_catalog(tmp_path):
    fitz = pytest.importorskip('fitz')
    path = tmp_path/'active.pdf'
    with fitz.open() as doc:
        doc.new_page().insert_text((60, 80), 'Benign visible text.')
        doc.xref_set_key(doc.pdf_catalog(), 'OpenAction', '<< /S /JavaScript /JS (void) >>')
        doc.save(path)
    with pytest.raises(DocumentReadError, match='active forms'):
        read_pdf(path)


def test_structured_pdf_accepts_150_pages_and_explains_the_limit(tmp_path):
    fitz = pytest.importorskip('fitz')
    supported = tmp_path / 'supported.pdf'
    oversized = tmp_path / 'oversized.pdf'
    with fitz.open() as doc:
        for i in range(150):
            doc.new_page().insert_text((60, 140), f'Page {i + 1} contains native text for indexing.')
        doc.save(supported)
        doc.new_page()
        doc.save(oversized)
    assert read_pdf(supported).chunks('fixture')[-1].page_start == 150
    with pytest.raises(DocumentReadError, match='up to 150 pages') as failure:
        read_pdf(oversized)
    assert processing_failure(new_document_id('pdf', structured=True), str(failure.value)) == str(failure.value)


def test_pdf_keeps_readable_pages_when_ocr_returns_no_text(tmp_path, monkeypatch):
    fitz = pytest.importorskip('fitz')
    path = tmp_path / 'mixed.pdf'
    with fitz.open() as doc:
        blank_image = fitz.Pixmap(fitz.csGRAY, (0, 0, 300, 400), False)
        blank_image.clear_with(255)
        scan = doc.new_page()
        scan.insert_image(scan.rect, pixmap=blank_image)
        doc.new_page().insert_text((60, 140), 'A readable paragraph from the second page.')
        doc.save(path)
    monkeypatch.setattr('app.ingestion.structured_pdf.subprocess.run', lambda *args, **kwargs: CompletedProcess(
        args, 0, stdout=b'level\ttext\n1\t\n'))
    chunks = read_pdf(path, ocr_executable='tesseract').chunks('fixture')
    assert [chunk.page_start for chunk in chunks] == [2]
    assert chunks[0].metadata['extraction_warnings'] == ['OCR found no text on page 1.']


def test_non_pdf_cannot_carry_a_physical_pdf_page():
    with pytest.raises(ValueError, match='Only a physical PDF'):
        SourceLocator(format='docx', label='Paragraph 5', page=1)


def test_native_equation_request_returns_verbatim_claim_and_citation():
    locator = SourceLocator(format='pdf', label='Page 1 · Equation 2', page=1)
    excerpt = ValidatedExcerptItem(excerpt_id='ev1', source_chunk_id='chunk1', document_id='doc1',
                                   collection_id='science', page_start=1, page_end=1, source_locator=locator,
                                   excerpt_text='α = β + x² (2)', regulatory_status='ACTIVE_CURRENT', status_reason='fixture')
    service = SynthesisService(MockSynthesisProvider(simulate_unavailable=True))
    args = ([excerpt], AnswerDisposition.VERIFIED_HISTORICAL_EXCERPTS, [], None, 'science', 'general_static')
    result = service.synthesize_answer('What is Equation 2?', *args)
    assert result.answer == excerpt.excerpt_text
    assert result.claims[0].citations[0].source_locator == locator
    assert service.synthesize_answer('Explain Equation 2.', *args).status.value == 'PROVIDER_FAILED'
