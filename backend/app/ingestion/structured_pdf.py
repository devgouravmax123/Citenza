"""Layout, table, equation and caption extraction using the existing PDF engine."""
from collections import Counter, defaultdict
import csv
from io import StringIO
from math import sqrt
import os
import re
import subprocess
from time import monotonic

from app.core.document_formats import (
    PDF_ENCRYPTION_MESSAGE,
    PDF_PAGE_LIMIT_MESSAGE,
    PDF_UNREADABLE_MESSAGE,
    STRUCTURED_PDF_MAX_PAGES,
)
from app.ingestion.structured_document import DocumentElement, DocumentReadError, StructuredDocument
from app.ingestion.structured_formats import add_table
from app.schemas.source_locator import SourceLocator

_CAPTION = re.compile(r'^(figure|fig\.|table)\s*([A-Za-z]?\d+(?:\.\d+)*)\b', re.I)
_HEADING = re.compile(r'^(?:(?:section|chapter|appendix|annex|theorem|lemma|proof|definition|references|bibliography)\b|\d+(?:\.\d+)*[.)]\s)', re.I)
_EQUATION = re.compile(r'[=≈≡≤≥∑∫√∏∂]|[⁰¹²³⁴⁵⁶⁷⁸⁹₀₁₂₃₄₅₆₇₈₉]')
_EQUATION_REF = re.compile(r'\(([A-Za-z]?\d+(?:\.\d+)*)\)\s*$')
_NUMBER = re.compile(r'^\s*\d+(?:\s+of\s+\d+)?\s*$', re.I)
_LIMIT_OCR_PAGES = 12
_MAX_PIXELS = 2_400_000
_PDF_ACTION = re.compile(r'/(?:JavaScript|JS|Launch|RichMedia|EmbeddedFile|EmbeddedFiles|XFA)\b', re.I)


def _bounds(rect):
    return tuple(round(float(value), 2) for value in rect)


def _order(blocks, rect):
    """Keep spanning headings in vertical order and read inside conservative column bands."""
    middle = (rect.x0 + rect.x1) / 2
    separated = lambda block: block[0][2] <= middle + 3 or block[0][0] >= middle - 3
    left = [b for b in blocks if b[0][2] <= middle + 3]
    right = [b for b in blocks if b[0][0] >= middle - 3]
    if len(left) < 2 or len(right) < 2 or max(b[0][1] for b in left) < min(b[0][1] for b in right) or max(
        b[0][1] for b in right) < min(b[0][1] for b in left
    ):
        return sorted(blocks, key=lambda b: (b[0][1], b[0][0]))
    ordered, band = [], []
    for block in sorted(blocks, key=lambda b: (b[0][1], b[0][0])):
        if separated(block):
            band.append(block)
        else:
            ordered.extend(sorted(band, key=lambda b: (b[0][0] >= middle - 3, b[0][1])))
            band.clear()
            ordered.append(block)
    return ordered + sorted(band, key=lambda b: (b[0][0] >= middle - 3, b[0][1]))


def _ocr(page, fitz, executable):
    width, height = page.rect.width, page.rect.height
    if not 0 < width <= 4000 or not 0 < height <= 4000:
        raise DocumentReadError('Scanned page dimensions exceed the raster limit.')
    scale = min(2.5, sqrt((_MAX_PIXELS - 16_000) / (width * height)))
    if scale < .6:
        raise DocumentReadError('Scanned page cannot be rendered at a supported resolution.')
    pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY, alpha=False, annots=False)
    if pixmap.width * pixmap.height > _MAX_PIXELS:
        raise DocumentReadError('Scanned page exceeds the OCR pixel limit.')
    env = {**os.environ, 'OMP_THREAD_LIMIT': '1'}
    try:
        run = subprocess.run([executable, 'stdin', 'stdout', '-l', 'eng', '--psm', '3', 'tsv'],
                             input=pixmap.tobytes('pnm'), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=7, check=True, env=env)
    except (OSError, subprocess.SubprocessError) as exc:
        raise DocumentReadError('English OCR failed or timed out.') from exc
    if len(run.stdout) > 400_000:
        raise DocumentReadError('OCR output exceeds the supported text budget.')
    blocks = defaultdict(list)
    for row in csv.DictReader(StringIO(run.stdout.decode('utf-8')), delimiter='\t', quoting=csv.QUOTE_NONE):
        if row.get('level') != '5' or not row.get('text', '').strip():
            continue
        x, y, w, h = (int(row[k]) for k in ('left', 'top', 'width', 'height'))
        box = fitz.Rect(x * width / pixmap.width, y * height / pixmap.height,
                        (x + w) * width / pixmap.width, (y + h) * height / pixmap.height) * page.derotation_matrix
        blocks[(row['block_num'], row['par_num'])].append((box, row['text'].strip(), float(row['conf'])))
    result = []
    for words in blocks.values():
        area = fitz.Rect(words[0][0])
        for box, _, _ in words[1:]:
            area |= box
        result.append((area, ' '.join(word for _, word, _ in words), sum(conf for _, _, conf in words) / len(words)))
    if result and max(conf for _, _, conf in result) < 45:
        raise DocumentReadError('OCR could not establish a readable transcription.')
    return result


def _blocks(page, fitz):
    flags = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
    raw = page.get_text('dict', flags=flags, sort=False)['blocks']
    blocks = []
    for block in raw:
        lines = []
        span_sizes = []
        superscripts = []
        for line in block.get('lines', []):
            spans = line.get('spans', [])
            if not spans:
                continue
            lines.append(''.join(span['text'] for span in spans).strip())
            span_sizes.extend(span['size'] for span in spans if span.get('text', '').strip())
            superscripts.extend(span['text'] for span in spans if span.get('flags', 0) & 1)
        text = '\n'.join(line for line in lines if line)
        if text:
            blocks.append((fitz.Rect(block['bbox']), text, max(span_sizes, default=10), superscripts[:16]))
    return blocks


def read_pdf(path, *, ocr_executable=None):
    import pymupdf as fitz

    result = StructuredDocument('pdf')
    deadline = monotonic() + 82
    with fitz.open(path, filetype='pdf') as doc:
        if doc.needs_pass or (doc.metadata or {}).get('encryption'):
            raise DocumentReadError(PDF_ENCRYPTION_MESSAGE)
        if not doc.is_pdf or doc.page_count < 1:
            raise DocumentReadError(PDF_UNREADABLE_MESSAGE)
        if doc.page_count > STRUCTURED_PDF_MAX_PAGES:
            raise DocumentReadError(PDF_PAGE_LIMIT_MESSAGE)
        if doc.xref_length() > 24_000:
            raise DocumentReadError('The PDF exceeds the object count limit.')
        for number in range(1, doc.xref_length()):
            if monotonic() > deadline:
                raise DocumentReadError('PDF validation exceeded its processing limit.')
            definition = doc.xref_object(number, compressed=True)
            decoded = re.sub(r'#([0-9a-fA-F]{2})', lambda m: chr(int(m[1], 16)), definition)
            if _PDF_ACTION.search(decoded):
                raise DocumentReadError('PDFs with scripts, embedded files or active forms are unsupported.')
        layouts = []
        margins = Counter()
        count = 0
        for page in doc:
            if monotonic() > deadline:
                raise DocumentReadError('PDF layout extraction exceeded its processing limit.')
            blocks = _blocks(page, fitz)
            count += sum(len(text) for _, text, _, _ in blocks)
            if count > 2_000_000 or len(blocks) > 700:
                raise DocumentReadError('The PDF exceeds the native text or layout limit.')
            zone = lambda box: 'top' if box.y1 < page.rect.height * .1 else 'bottom' if box.y0 > page.rect.height * .88 else ''
            markers = [(zone(box), ' '.join(text.split())) for box, text, _, _ in blocks]
            margins.update(set(key for key in markers if key[0]))
            layouts.append((blocks, markers))

        section, heading, scanned = 0, None, 0
        for idx, (blocks, markers) in enumerate(layouts, 1):
            if monotonic() > deadline:
                raise DocumentReadError('PDF extraction exceeded its processing limit.')
            page = doc[idx - 1]
            images = [fitz.Rect(image['bbox']) for image in page.get_image_info()[:64]]
            blocks = [b for b, mark in zip(blocks, markers) if not (
                mark[0] and (margins[mark] >= max(3, (len(doc) * 3 + 3) // 4) or _NUMBER.fullmatch(mark[1]))
            )]
            native_chars = sum(len(re.sub(r'\W+', '', b[1])) for b in blocks)
            scan_like = any(box.get_area() >= .28 * page.rect.get_area() for box in images)
            if native_chars < 40 and scan_like:
                scanned += 1
                if not ocr_executable or scanned > _LIMIT_OCR_PAGES:
                    raise DocumentReadError(f'Page {idx} requires OCR or exceeds the OCR page limit.')
                try:
                    lines = _ocr(page, fitz, ocr_executable)
                except ValueError as exc:
                    raise DocumentReadError(f'Page {idx} could not be read with OCR.') from exc
                if not lines:
                    result.warnings.append(f'OCR found no text on page {idx}.')
                for box, text, confidence in lines:
                    result.add(DocumentElement('paragraph', text, SourceLocator(
                        format='pdf', label=f'Page {idx} · OCR', page=idx, bbox=_bounds(box), method='ocr',
                        confidence=round(confidence, 1), limitation='OCR transcription. Verify against the original page.'), heading, section))
                continue

            captions = [(box, text, _CAPTION.match(text)) for box, text, _, _ in blocks if _CAPTION.match(text)]
            table_areas = []
            if native_chars >= 20:
                # Empty and sparse pages bypass vector geometry. The child process enforces the overall time and memory limits.
                try:
                    tables = page.find_tables(strategy='lines_strict').tables[:12]
                except (RuntimeError, ValueError):
                    tables = []
                    result.warnings.append(f'Table detection failed on page {idx}.')
                for table_number, table in enumerate(tables, 1):
                    box = fitz.Rect(table.bbox)
                    rows = table.extract()
                    if not rows or len(rows) < 2 or len(rows[0]) < 2:
                        continue
                    caption = next((text.splitlines()[0] for coordinate, text, match in captions
                                    if match[1].lower() == 'table' and abs(coordinate.y1 - box.y0) < 36
                                    and coordinate.x0 <= box.x1 and coordinate.x1 >= box.x0), None)
                    spans = list(table.rows)

                    def table_location(n, _width):
                        return SourceLocator(format='pdf', label=f'Page {idx} · table {table_number}, row {n}', page=idx,
                                             start=n, end=n, bbox=_bounds(spans[n-1].bbox), method='structured_cells')
                    if len(rows) != len(spans) or any(len(r) != len(rows[0]) for r in rows):
                        result.warnings.append(f'An irregular table on page {idx} requires source inspection.')
                        continue
                    add_table(result, rows, table_location, caption=caption)
                    table_areas.append(box)

            for box, text, size, scripts in _order(blocks, page.rect):
                if any((box & table).get_area() >= .9 * box.get_area() for table in table_areas if box.get_area()):
                    continue
                line = text.splitlines()[0]
                match = _CAPTION.match(line)
                locator = SourceLocator(format='pdf', label=f'Page {idx}', page=idx, bbox=_bounds(box))
                if match and match[1].lower() != 'table':
                    nearby = [image for image in images if 0 <= box.y0 - image.y1 <= 70
                              and min(image.x1, box.x1) > max(image.x0, box.x0)]
                    illustration = min(nearby, key=lambda image: box.y0 - image.y1) if nearby else None
                    locator = locator.model_copy(update={'label': f'Page {idx} · Figure {match[2]}', 'method': 'caption',
                                                         'limitation': 'Caption evidence only. Inspect the original figure for visual details.'})
                    result.add(DocumentElement('figure', text, locator, heading, section, {
                        'figure_number': match[2], 'image_bbox': _bounds(illustration) if illustration else None}))
                elif len(line) <= 120 and (_HEADING.match(line) or size >= 15) and not _EQUATION.search(line):
                    section += 1
                    heading = line[:120]
                    kind = 'theorem' if re.match(r'^(theorem|lemma|proof)\b', line, re.I) else 'heading'
                    result.add(DocumentElement(kind, text, locator, heading, section))
                elif (equation := next((part for part in text.splitlines() if _EQUATION.search(part)
                                        and len(part.split()) <= 24), None)):
                    reference = _EQUATION_REF.search(equation)
                    label = f'Page {idx} · Equation {reference[1]}' if reference else f'Page {idx} · equation'
                    updated = locator.model_copy(update={'label': label, 'limitation': 'Native notation. Check the original layout for two-dimensional symbols.'})
                    result.add(DocumentElement('equation', text, updated, heading, section, {
                        'number': reference[1] if reference else None, 'superscript_spans': scripts}))
                else:
                    kind = ('footnote' if box.y0 >= page.rect.height * .8 and size < 9 else
                            'reference' if heading and heading.casefold() in {'references', 'bibliography'} else
                            'list' if re.match(r'^(?:[•●–-]|\d+[.)])\s', text) else 'paragraph')
                    result.add(DocumentElement(kind, text, locator, heading, section))
    return result
