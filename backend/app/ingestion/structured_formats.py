"""Bounded, inert readers for UTF-8 and a subset of Open XML packages."""
import csv
from io import StringIO
from pathlib import Path, PurePosixPath
import posixpath
import re
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from app.ingestion.structured_document import DocumentElement, DocumentReadError, StructuredDocument
from app.schemas.source_locator import SourceLocator

_XML_LIMIT = 2_000_000
_ARCHIVE_LIMIT = 32_000_000
_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
NS = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main',
      'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
      'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
      's': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
      'm': 'http://schemas.openxmlformats.org/officeDocument/2006/math'}


def _text(node, path):
    return ''.join(child.text or '' for child in node.findall(path, NS))


def _column(n):
    letters = ''
    while n:
        n, digit = divmod(n - 1, 26)
        letters = chr(65 + digit) + letters
    return letters


def add_table(result, rows, locate, *, caption=None, merged=()):
    """Index one row at a time, retaining source labels and empty values."""
    if not rows:
        return
    width = max(map(len, rows))
    if len(rows) > 500 or not 1 <= width <= 48 or sum(map(len, rows)) > 8_000:
        raise DocumentReadError('The table exceeds the supported row or column limit.')
    cells = [list(row) + [None] * (width - len(row)) for row in rows]
    first = [str(value).strip() if value is not None else '' for value in cells[0]]
    has_headers = (len(rows) > 1 and all(first) and len(set(first)) == width and all(
        not re.fullmatch(r'[-+]?\d+(?:[.,]\d+)?', value) for value in first))
    labels = first if has_headers else [_column(i + 1) for i in range(width)]
    for ordinal, row in enumerate(cells, 1):
        if (ordinal == 1 and has_headers) or not any(value not in (None, '') for value in row):
            continue
        span = locate(ordinal, width)
        text = '\n'.join(f'{heading}: {value}' for heading, value in zip(labels, row) if value not in (None, ''))
        if caption:
            text = f'{caption}\n{text}'
        result.add(DocumentElement('table', text, span, properties={'columns': labels, 'cells': row,
                                                                    'merged_ranges': list(merged)[:32]}))


def read_plain(path: Path, kind: str) -> StructuredDocument:
    try:
        with path.open(encoding='utf-8-sig', newline='') as stream:
            raw = stream.read(2_000_001)
    except UnicodeError as exc:
        raise DocumentReadError('Text uploads must contain UTF-8 text.') from exc
    if '\0' in raw or len(raw) > 2_000_000:
        raise DocumentReadError('The text input exceeds the supported limits or contains binary data.')
    result = StructuredDocument(kind)
    if kind == 'csv':
        rows, locations = [], []
        reader = csv.reader(StringIO(raw, newline=''), strict=True)
        for row in reader:
            first = locations[-1][1] + 1 if locations else 1
            rows.append(row)
            locations.append((first, reader.line_num))
            if len(rows) > 500:
                raise DocumentReadError('CSV exceeds 500 records.')

        def csv_location(n, width):
            start, end = locations[n - 1]
            label = f'CSV row {n} · columns A–{_column(width)}'
            return SourceLocator(format='csv', label=label, start=start, end=end, cells=f'A{n}:{_column(width)}{n}',
                                 method='structured_cells')
        add_table(result, rows, csv_location)
        return result

    lines = raw.splitlines()
    heading, section = None, 0
    pending = []

    def emit():
        if pending:
            start, end = pending[0][0], pending[-1][0]
            label = f'Line {start}' if start == end else f'Lines {start}–{end}'
            result.add(DocumentElement('paragraph', '\n'.join(line for _, line in pending),
                                        SourceLocator(format=kind, label=label, start=start, end=end), heading, section))
            pending.clear()

    fence = None
    for n, line in enumerate(lines, 1):
        if kind == 'md' and (marker := re.match(r'^\s{0,3}(`{3,}|~{3,})', line)):
            if fence is None:
                fence = marker[1]
            elif marker[1][0] == fence[0] and len(marker[1]) >= len(fence):
                fence = None
        heading_match = re.match(r'^\s{0,3}#{1,6}\s+(.+)', line) if kind == 'md' and not fence else None
        if heading_match:
            emit()
            heading, section = heading_match[1][:120], section + 1
            result.add(DocumentElement('heading', line, SourceLocator(format=kind, label=f'Heading · line {n}',
                                                                        start=n, end=n), heading, section))
        elif not line.strip():
            emit()
        else:
            if pending and (len(pending) >= 12 or sum(len(value) for _, value in pending) + len(line) > 4000):
                emit()
            pending.append((n, line))
    emit()
    return result


class OfficePackage:
    def __init__(self, archive: ZipFile):
        self.archive = archive
        members = archive.infolist()
        total = sum(i.file_size for i in members)
        if len(members) > 320 or total > _ARCHIVE_LIMIT:
            raise DocumentReadError('Office archive exceeds the expansion budget.')
        self.names = {i.filename for i in members}
        if len(self.names) != len(members):
            raise DocumentReadError('Office archive contains duplicate paths.')
        for info in members:
            name = info.orig_filename
            parts = PurePosixPath(name).parts
            folded = name.casefold()
            if (not name or name.startswith('/') or '\\' in name or ':' in name or '..' in parts
                    or info.flag_bits & 1 or (info.external_attr >> 16) & 0o170000 == 0o120000
                    or info.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                    or info.file_size > 8_000_000 or info.file_size > 300 * max(info.compress_size, 1)
                    or folded.endswith(('.bin', '.exe', '.js', '.vbs')) or '/embeddings/' in folded
                    or 'vbaproject' in folded or '/activex/' in folded):
                raise DocumentReadError('Unsafe Office archive member or active content.')
        types = self.xml('[Content_Types].xml')
        if any('macroenabled' in elem.attrib.get('ContentType', '').casefold() for elem in types):
            raise DocumentReadError('Macro-enabled Office files are unsupported.')

    def xml(self, name):
        if name not in self.names or self.archive.getinfo(name).file_size > _XML_LIMIT:
            raise DocumentReadError('An Office XML part is missing or exceeds the allowed size.')
        try:
            with self.archive.open(name) as stream:
                raw = stream.read(_XML_LIMIT + 1)
            text = raw.decode('utf-8-sig')
            if len(raw) > _XML_LIMIT or '\0' in text or re.search(r'<!\s*(?:DOCTYPE|ENTITY)\b', text, re.I):
                raise DocumentReadError('External XML declarations are unsupported.')
            root = ET.fromstring(text)
            if sum(1 for _ in root.iter()) > 60_000:
                raise DocumentReadError('Office XML exceeds the element limit.')
            return root
        except (ET.ParseError, UnicodeError) as exc:
            raise DocumentReadError('Invalid Office XML.') from exc

    def parts(self, name):
        parent = posixpath.dirname(name)
        relationships = self.xml(f'{parent}/_rels/{posixpath.basename(name)}.rels')
        parts = {}
        for link in relationships:
            target = link.attrib.get('Target', '')
            if link.attrib.get('TargetMode') == 'External':
                continue
            if not target or ':' in target or '\\' in target:
                continue
            resolved = posixpath.normpath(target.lstrip('/') if target.startswith('/') else posixpath.join(parent, target))
            if resolved.startswith(parent + '/') and resolved in self.names:
                parts[link.attrib.get('Id')] = resolved
        return parts


def _docx(package, result):
    body = package.xml('word/document.xml').find('w:body', NS)
    if body is None:
        raise DocumentReadError('Word document contains no readable body.')
    heading, section, number, table_number = None, 0, 0, 0
    for node in body:
        tag = node.tag.rsplit('}', 1)[-1]
        if tag == 'p':
            number += 1
            text = _text(node, './/w:t')
            math = _text(node, './/m:t')
            prop = node.find('w:pPr/w:pStyle', NS)
            style = prop.get(f'{{{NS["w"]}}}val', '') if prop is not None else ''
            kind = 'heading' if style.startswith(('Title', 'Heading')) else 'paragraph'
            if kind == 'heading' and text:
                heading, section = text[:120], section + 1
            locator = SourceLocator(format='docx', label=f'Paragraph {number}', start=number, end=number)
            result.add(DocumentElement(kind, text, locator, heading, section))
            if math:
                result.add(DocumentElement('equation', math, locator.model_copy(update={
                    'limitation': 'Native equation text. Two-dimensional notation may be incomplete.'}), heading, section))
        elif tag == 'tbl':
            table_number += 1
            rows = [[_text(cell, './/w:t') for cell in row.findall('w:tc', NS)] for row in node.findall('w:tr', NS)]
            if node.find('.//w:gridSpan', NS) is not None or node.find('.//w:vMerge', NS) is not None:
                result.warnings.append('A Word table with merged cells was skipped to preserve column associations.')
                continue
            add_table(result, rows, lambda i, width: SourceLocator(format='docx', label=f'Table {table_number} · row {i}',
                                                                  start=i, end=i, cells=f'A{i}:{_column(width)}{i}',
                                                                  method='structured_cells'))


def _slides(package, result):
    parts = package.parts('ppt/presentation.xml')
    ids = package.xml('ppt/presentation.xml').findall('p:sldIdLst/p:sldId', NS)
    if len(ids) > 150:
        raise DocumentReadError('Presentation exceeds 150 slides.')
    for index, slide in enumerate(ids, 1):
        name = parts.get(slide.get(f'{{{_REL}}}id'))
        if not name or not name.startswith('ppt/slides/'):
            raise DocumentReadError('Presentation has a missing slide.')
        root = package.xml(name)
        locator = SourceLocator(format='pptx', label=f'Slide {index}', start=index, end=index)
        for shape in root.findall('.//p:sp', NS):
            paragraphs = [''.join(t.text or '' for t in p.findall('.//a:t', NS)) for p in shape.findall('.//a:p', NS)]
            result.add(DocumentElement('slide', '\n'.join(paragraphs), locator, section=index))
        for table_number, table in enumerate(root.findall('.//a:tbl', NS), 1):
            if any(cell.get('gridSpan') or cell.get('rowSpan') for cell in table.findall('.//a:tc', NS)):
                result.warnings.append('A slide table with merged cells was skipped.')
                continue
            rows = [[_text(cell, './/a:t') for cell in row.findall('a:tc', NS)] for row in table.findall('a:tr', NS)]
            add_table(result, rows, lambda i, width: locator.model_copy(update={
                'label': f'Slide {index} · table {table_number}, row {i}', 'method': 'structured_cells'}))


def _workbook(package, result):
    parts = package.parts('xl/workbook.xml')
    sheets = package.xml('xl/workbook.xml').findall('s:sheets/s:sheet', NS)
    if len(sheets) > 20:
        raise DocumentReadError('Workbook exceeds 20 sheets.')
    strings = [_text(node, './/s:t') for node in package.xml('xl/sharedStrings.xml')] if 'xl/sharedStrings.xml' in package.names else []
    for sheet in sheets:
        title = (sheet.get('name') or 'Worksheet')[:80]
        name = parts.get(sheet.get(f'{{{_REL}}}id'))
        if not name or not name.startswith('xl/worksheets/'):
            raise DocumentReadError('Workbook has a missing worksheet.')
        root = package.xml(name)
        stored = root.findall('s:sheetData/s:row', NS)
        if len(stored) > 500:
            raise DocumentReadError('Worksheet exceeds 500 populated rows.')
        rows, numbers = [], []
        merged = [node.get('ref') for node in root.findall('s:mergeCells/s:mergeCell', NS) if node.get('ref')]
        for source in stored:
            ordinal = int(source.get('r', '0'))
            if not 1 <= ordinal <= 1048576 or (numbers and ordinal <= numbers[-1]):
                raise DocumentReadError('Invalid worksheet row coordinate.')
            row = []
            for cell in source.findall('s:c', NS):
                address = re.fullmatch(r'([A-Z]{1,3})([0-9]{1,7})', cell.get('r', ''))
                if not address or int(address[2]) != ordinal:
                    raise DocumentReadError('Invalid worksheet cell coordinate.')
                column = 0
                for letter in address[1]:
                    column = column * 26 + ord(letter) - 64
                if not len(row) < column <= 48:
                    raise DocumentReadError('Invalid or unsupported worksheet column.')
                row.extend([None] * (column - len(row)))
                if cell.find('s:f', NS) is not None:
                    if 'Spreadsheet formula cells were skipped.' not in result.warnings:
                        result.warnings.append('Spreadsheet formula cells were skipped.')
                    continue
                value = cell.findtext('s:v', default='', namespaces=NS)
                kind = cell.get('t')
                if kind == 's':
                    if not value.isdecimal() or int(value) >= len(strings):
                        raise DocumentReadError('Invalid worksheet shared string reference.')
                    value = strings[int(value)]
                elif kind == 'inlineStr':
                    value = _text(cell, './/s:t')
                elif kind in ('e', 'b'):
                    value = {'0': 'FALSE', '1': 'TRUE'}.get(value, '') if kind == 'b' else ''
                row[-1] = value or None
            numbers.append(ordinal)
            rows.append(row)
        # Merged cells retain an explicit range. Values are never copied into covered positions.
        if merged:
            result.warnings.append('Merged worksheet cells are shown at their original coordinates only.')

        def sheet_location(n, width):
            row = numbers[n - 1]
            cells = f'A{row}:{_column(width)}{row}'
            return SourceLocator(format='xlsx', label=f'{title} · {cells}', sheet=title, cells=cells, method='structured_cells',
                                 limitation='Raw stored values. Display formatting and formulas are omitted.')
        add_table(result, rows, sheet_location, merged=merged)


def read_office(path: Path, kind: str) -> StructuredDocument:
    result = StructuredDocument(kind)
    try:
        with ZipFile(path) as archive:
            reader = {'docx': _docx, 'pptx': _slides, 'xlsx': _workbook}[kind]
            reader(OfficePackage(archive), result)
    except (BadZipFile, IndexError, OverflowError) as exc:
        raise DocumentReadError('Invalid Office file.') from exc
    return result
