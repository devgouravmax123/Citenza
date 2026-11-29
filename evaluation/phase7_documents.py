"""Generate isolated document fixtures and measure extraction and lexical retrieval offline."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import re
import sys
from time import perf_counter
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
os.environ.update(APP_ENV='test', PYTHON_DOTENV_DISABLED='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')

from app.ingestion.chunker import TextChunker
from app.ingestion.extractor import PDFExtractor
from app.ingestion.structured_runner import extract_chunks
from app.retrieval.bm25 import BM25Index

_R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
_W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
_P = 'http://schemas.openxmlformats.org/presentationml/2006/main'
_A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
_S = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'


def office(path, parts):
    with ZipFile(path, 'w', ZIP_DEFLATED) as archive:
        archive.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        for name, text in parts.items():
            archive.writestr(name, text)


def pdf_fixtures(root, edition):
    import pymupdf as fitz

    word = 'Orchid' if edition == 'development' else 'Juniper'
    value = 18 if edition == 'development' else 24
    expected = {}

    def save(name, document, terms, label):
        path = root / (name + '.pdf')
        document.save(path)
        document.close()
        expected[name] = {'path': path.name, 'gold': terms, 'label': label, 'query': terms[-1]}

    document = fitz.open()
    page = document.new_page()
    page.insert_text((60, 75), 'SECTION 1. TELEMETRY', fontsize=17)
    page.insert_text((60, 125), f'{word} telemetry records are retained for {value} months.', fontsize=13)
    save('native', document, [f'{word} telemetry records are retained for {value} months.'], 'Page 1')

    text = f'{word} optical scans must be reviewed within seven days.'
    paper = fitz.open()
    original = paper.new_page()
    original.insert_text((65, 150), text, fontsize=15)
    image = original.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
    for name in ('scanned', 'mixed'):
        scan = fitz.open()
        if name == 'mixed':
            scan.new_page().insert_text((70, 60), 'The digital page explains the optical review program.', fontsize=12)
        scan.new_page().insert_image(original.rect, pixmap=image)
        save(name, scan, [text], f'Page {2 if name == "mixed" else 1} · OCR')
        expected[name]['ocr_truth'] = text
    paper.close()

    columns = fitz.open()
    page = columns.new_page()
    order = [f'{word} left column first paragraph.', 'Left column second paragraph.',
             'Right column first paragraph.', 'Right column second paragraph.']
    for index, line in enumerate(order):
        page.insert_text((60 if index < 2 else 335, 130 + (index % 2) * 50), line, fontsize=11)
    save('columns', columns, order, 'Page 1')
    expected['columns']['reading_order'] = order

    table = fitz.open()
    page = table.new_page()
    page.insert_text((60, 70), 'Table 1. Retention by system', fontsize=13)
    x = (60, 190, 340, 480)
    y = (84, 116, 148, 180)
    for left in x:
        page.draw_line((left, y[0]), (left, y[-1]))
    for top in y:
        page.draw_line((x[0], top), (x[-1], top))
    for row, values in enumerate((('System', 'Retention (months)', 'Unit'), (word, str(value), 'months'), ('Quartz', '4', 'months'))):
        for col, cell in enumerate(values):
            page.insert_text((x[col] + 5, y[row] + 20), cell, fontsize=11)
    save('table', table, [f'System: {word}', f'Retention (months): {value}'], 'table 1, row 2')
    expected['table']['query'] = f'{word} Retention months'

    math = fitz.open()
    page = math.new_page()
    page.insert_text((70, 70), 'Theorem 1. Optical growth', fontsize=15)
    candidates = [Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'), Path('C:/Windows/Fonts/arial.ttf')]
    font = next((path for path in candidates if path.is_file()), None)
    equation = 'α = β + x² (2)' if font else 'a = b + x^2 (2)'
    if font:
        page.insert_text((70, 130), equation, fontname='equationfont', fontfile=str(font), fontsize=13)
    else:
        page.insert_text((70, 130), equation, fontsize=13)
    page.insert_text((70, 175), 'The variable x represents the sensor distance under a fixed input.', fontsize=11)
    save('equations', math, [equation, 'The variable x represents the sensor distance'], 'Equation 2')
    expected['equations']['query'] = 'Find Equation 2 optical growth'

    drawing = fitz.open()
    tile = drawing.new_page(width=200, height=100)
    tile.draw_rect((10, 10, 180, 90), fill=(.4, .8, .8))
    raster = tile.get_pixmap(alpha=False)
    figures = fitz.open()
    page = figures.new_page()
    page.insert_image((60, 100, 350, 250), pixmap=raster)
    caption = f'Figure 3. {word} sensor installation schematic.'
    page.insert_text((60, 273), caption, fontsize=12)
    save('figures', figures, [caption], 'Figure 3')
    drawing.close()
    return expected


def generate(root, edition):
    root.mkdir(parents=True, exist_ok=True)
    expected = pdf_fixtures(root, edition)
    word, value = ('Orchid', 18) if edition == 'development' else ('Juniper', 24)
    phrase = f'{word} telemetry records are retained for {value} months.'
    for kind, body, locator, gold in (
        ('txt', f'Overview\n\n{phrase}\n', 'Line 3', phrase),
        ('md', f'# Optical retention\n\n{phrase}\n', 'Line 3', phrase),
        ('csv', f'System,Months,Units\n{word},{value},months\nQuartz,4,months\n', 'CSV row 2', f'Months: {value}'),
    ):
        path = root / f'format.{kind}'
        path.write_text(body, encoding='utf-8')
        expected[kind] = {'path': path.name, 'gold': [gold], 'label': locator, 'query': f'{word} months'}
    office(root/'format.docx', {'word/document.xml': f'<w:document xmlns:w="{_W}"><w:body><w:p><w:r><w:t>{escape(phrase)}</w:t></w:r></w:p></w:body></w:document>'})
    expected['docx'] = {'path':'format.docx', 'gold':[phrase], 'label':'Paragraph 1', 'query':f'{word} months'}
    rel = lambda target: f'<Relationships><Relationship Id="r1" Target="{target}"/></Relationships>'
    office(root/'format.pptx', {'ppt/presentation.xml':f'<p:presentation xmlns:p="{_P}" xmlns:r="{_R}"><p:sldIdLst><p:sldId r:id="r1"/></p:sldIdLst></p:presentation>',
        'ppt/_rels/presentation.xml.rels':rel('slides/slide4.xml'),
        'ppt/slides/slide4.xml':f'<p:sld xmlns:p="{_P}" xmlns:a="{_A}"><p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>{escape(phrase)}</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>'})
    expected['pptx'] = {'path':'format.pptx', 'gold':[phrase], 'label':'Slide 1', 'query':f'{word} months'}
    office(root/'format.xlsx', {'xl/workbook.xml':f'<workbook xmlns="{_S}" xmlns:r="{_R}"><sheets><sheet name="Retention" r:id="r1"/></sheets></workbook>',
        'xl/_rels/workbook.xml.rels':rel('worksheets/sheet1.xml'),
        'xl/worksheets/sheet1.xml':f'<worksheet xmlns="{_S}"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>System</t></is></c><c r="B1" t="inlineStr"><is><t>Months</t></is></c></row><row r="2"><c r="A2" t="inlineStr"><is><t>{word}</t></is></c><c r="B2"><v>{value}</v></c></row></sheetData></worksheet>'})
    expected['xlsx'] = {'path':'format.xlsx', 'gold':[f'Months: {value}'], 'label':'Retention · A2:B2', 'query':f'{word} months'}
    (root/'corrupt.pdf').write_bytes(b'%PDF-broken')
    (root/'unsupported.exe').write_bytes(b'MZ')
    return expected


def distance(left, right):
    row = list(range(len(right) + 1))
    for index, source in enumerate(left, 1):
        new = [index]
        for j, target in enumerate(right, 1):
            new.append(min(new[-1] + 1, row[j] + 1, row[j - 1] + (source != target)))
        row = new
    return row[-1]


def evaluate(root, manifest, structured):
    observations = {}
    for name, label in manifest.items():
        path = root/label['path']
        fmt = path.suffix.lstrip('.')
        started = perf_counter()
        error = None
        try:
            if structured:
                chunks = extract_chunks(path, 'fixture', fmt)
            elif fmt == 'pdf':
                chunks = TextChunker().chunk_document('fixture', PDFExtractor().extract_pages(path))
            else:
                chunks, error = [], 'unsupported'
        except (RuntimeError, ValueError) as exc:
            chunks, error = [], type(exc).__name__
        elapsed = (perf_counter() - started) * 1000
        source = ' '.join(' '.join(chunk.text.split()) for chunk in chunks)
        found = [item for item in label['gold'] if ' '.join(item.split()) in source]
        expected_locator = label['label']
        locator_match = any(expected_locator in c.metadata.get('source_locator', {}).get('label', '') for c in chunks)
        ranked = BM25Index().build_from_chunks(chunks).search(label['query'], top_k=5).results
        relevant = [r.rank for r in ranked if label['gold'][0] in ' '.join(r.text.split())]
        row = {'processing_ms':round(elapsed, 2), 'input_bytes':path.stat().st_size,
               'chunk_json_bytes':sum(len(chunk.model_dump_json().encode()) for chunk in chunks),
               'extracted_targets':len(found), 'expected_targets':len(label['gold']), 'locator_correct':locator_match,
               'recall_at_1':1 in relevant, 'recall_at_3':any(rank <= 3 for rank in relevant),
               'recall_at_5':bool(relevant), 'error':error}
        if 'reading_order' in label:
            positions = [source.find(item) for item in label['reading_order']]
            row['reading_order_correct'] = min(positions) >= 0 and positions == sorted(positions)
        if 'ocr_truth' in label:
            actual = ' '.join(' '.join(c.text.split()) for c in chunks if c.is_ocr)
            truth = label['ocr_truth']
            row.update(cer=distance(truth, actual)/len(truth), wer=distance(truth.split(), actual.split())/len(truth.split()))
        if name == 'figures':
            row['image_caption_associated'] = any(c.metadata.get('structure', {}).get('image_bbox') for c in chunks)
        if name == 'table':
            row['table_heading_association'] = any(set(label['gold']).issubset(c.text.splitlines()) for c in chunks)
        observations[name] = row
    return observations


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    report = {}
    for edition in ('development', 'held_out'):
        root = args.directory/edition
        labels = generate(root, edition)
        report[edition] = {'legacy_pdf':evaluate(root, labels, False), 'structured':evaluate(root, labels, True)}
        for name, fmt in (('corrupt.pdf', 'pdf'), ('unsupported.exe', 'exe')):
            try:
                extract_chunks(root/name, 'fixture', fmt)
                rejected = False
            except ValueError:
                rejected = True
            report[edition][name] = {'rejected':rejected}
    if sys.platform == 'linux':
        import resource
        report['peak_parser_rss_mib'] = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss/1024
        report['peak_harness_rss_mib'] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024
    with args.output.open('x', encoding='utf-8') as result:
        json.dump(report, result, indent=2)


if __name__ == '__main__':
    main()
