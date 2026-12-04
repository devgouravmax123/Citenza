# Phase 7 structured document processing

Phase 7 starts at Phase 6 commit `f066c07`. The production-compatible settings are `DOCUMENT_PROCESSING=pdf_legacy`, `RETRIEVAL_MODE=lexical_only`, and `RETRIEVAL_STRATEGY=stable`. Set `DOCUMENT_PROCESSING=structured_v1` on the candidate API to accept new structured uploads. The API validates the upload type and stores the original. The worker performs extraction, OCR and indexing. Immediate upload dispatch and the four-hour recovery workflow continue to use the existing durable queue.

## Supported formats

| Format | Indexed content | Source in Citenza | Extraction boundaries |
|---|---|---|---|
| PDF | Native paragraphs and headings, common two-column layouts, lists, footnotes, references, ruled tables, native equation text and figure captions. Selective English OCR fills supported scanned pages. | Physical page, table and row, equation or figure identifier, and bounding box where available. Authorized original PDF preview. | Complex layouts and unruled and continuation tables need source inspection. Formula order and typography may be incomplete. Figure interpretation uses caption text and related passages. |
| TXT and Markdown | UTF-8 text and Markdown headings. | Exact line or inclusive line range, with section metadata for Markdown. | Text stays inert. Markdown rendering is limited to the existing safe research components. |
| CSV | Comma-separated UTF-8 records, quoted values and multiline fields, with row and column associations. | Record number, cell range and physical line range. | First complete, unique, nonnumeric row may supply headings. Check irregular and headerless data against the original. |
| DOCX | Body paragraphs and heading styles, simple tables and native Office Math text. | Body paragraph or table and row. | Merged Word tables are skipped with a diagnostic. Layout, embedded media and footnotes can require the original. |
| PPTX | Slide text and simple tables in presentation order. | Slide or slide, table and row. | Table merges, charts, animations and speaker notes are outside the initial extraction scope. |
| XLSX | Raw stored cell values, worksheet order and addresses, and original merged-cell coordinates. | Worksheet and cell range. | Formulas and cached formula values are skipped. Formatting-dependent dates, implied units and values in covered cells require inspection. |

Encrypted, malformed, macro-enabled and legacy binary Office files are rejected. Only PDF has inline original-page preview. Citation cards show located excerpts and extraction notes for all supported formats. Table answers can cite individual rows and comparable values. Computed aggregates and differences remain outside the verified path. Figures preserve detected image bounds and a source caption, and the PDF viewer lets readers inspect the original. Separate image artifacts, chart digitization, mathematical OCR, and proof verification are outside this phase.

## Representation and publication

`StructuredDocument` is transient and carries the format, ordered elements, and bounded extraction warnings. Each element carries a kind, source text, locator, section heading and ordinal, and optional table, equation or figure properties. Within a given source and parser version, IDs derive from the immutable document ID and element and chunk order. Changing extraction can change offsets and IDs, so a reprocessed source needs a new published version.

| Persisted field | Meaning |
|---|---|
| `extraction_schema` | `structure_v1` metadata in the existing chunk record |
| `element_id`, `element_type`, `chunk_index` | Stable element identity, kind and reading sequence |
| `section_heading`, `section_index` | Heading text and section order for ranking and bounded neighboring evidence |
| `source_locator` | Original format, display label, physical PDF page or format-specific inclusive coordinates, optional sheet and cells, PDF bounding box in points, method, OCR confidence and limitation |
| `structure` | Table headings, raw row cells and known merged ranges, native equation numbers and superscript spans, or figure number and optional image bounds |
| `extraction_warnings` | Bounded document-level diagnostics attached to the first chunk |

PDF boxes use unrotated source-page coordinates. TXT and Markdown line ranges are 1-based. Table rows, paragraphs and slides are 1-based. Spreadsheets preserve the original cell addresses. Non-PDF chunks use the existing positive page sentinel in storage. Authoritative citation output suppresses that sentinel for non-PDF formats.

Tables, equations and captions remain whole through chunking. Prose splits at word boundaries with overlap. Stable BM25 includes bounded heading and element metadata. The configurable adaptive retriever can include neighboring passages for context. A direct numbered-equation query can quote a unique matched native equation through the existing claim verifier. OCR and caption citation cards carry method limitations. Relevance and citation verification bind answers to authorized source text and server-assigned coordinates. The phase adds no database migration and stores no separate OCR, rendered page or figure copies.

Uploaded document IDs carry a server-generated format marker. The same mapping resolves the canonical object name for upload, worker validation, scoped download and exact erasure. Existing IDs keep their PDF path and parser. New jobs check the registered content hash before extraction. The existing job lease, heartbeat, retry, version and snapshot publication paths still control visibility. Terminal parser errors leave the file unpublished. Erasure still removes original versions and derived assets through the existing durable cleanup ledger.

## Resource and security design

The structured parser has a 95-second wall budget and a 512 MiB Linux address-space cap. It returns at most 12 MB of serialized evidence. PDF validation caps sources at 150 pages and 24,000 PDF objects. OCR runs with one thread, a maximum of 12 pages, 2.4 megapixels and 7 seconds per OCR call. Image-only and low-text pages with substantial image coverage qualify. Pages where OCR finds no text are recorded in extraction warnings. Citations retain the original page numbers. PDF rotation metadata is respected when mapping OCR coordinates back to the source. Sideways or low-quality scans may require a clearer original. Native text on qualifying mixed PDFs stays native.

The Open XML reader applies extension, ZIP and XML limits before interpreting text. The package cap is 320 ZIP members and 32 MB declared expansion, with ZIP-ratio and individual-part limits. Each XML read is limited to 2 MB and 60,000 elements. The reader rejects traversal, symlinks, duplicate member paths, entity declarations, encryption and common active-content members. Relationship resolution stays within the archive. Spreadsheet processing caps worksheet count, row count and column count. Plain text is limited to 2 million characters. All formats share a cap of 1,800 elements and 1,800 chunks. Failure details in public workflow output stay aggregated.

The Linux subprocess receives a minimal environment and only its staged input. Landlock ABI 3 or later permits reads from the parser, runtime and language-data paths and the staged file. It blocks regular-file writes and reads from the worker's process and secret directories. Seccomp denies socket creation, selected cross-process access and creation of new process groups. The combination is defense in depth for untrusted native parsers. Linux workers fail closed if isolation is unavailable. Windows local parsing supports functional development. Use the Linux worker profile for untrusted input verification. [Linux Landlock documentation](https://www.kernel.org/doc/html/latest/userspace-api/landlock.html)

### Dependency choices and advisory scope

| Option | Decision |
|---|---|
| PyMuPDF | Keep the existing rendering and text stack and adopt the hash-pinned 1.28.2 wheel for Phase 7. It is about 25.8 MB for Linux x64 and has no required Python runtime dependencies at that version. The project offers AGPL and commercial licensing. [Pinned release](https://pypi.org/project/pymupdf/1.28.2/) |
| pdfplumber | MIT-licensed geometry and text alternative for machine-generated PDFs. It uses pdfminer.six and does not provide OCR. A second parser would add a dependency stack and separate coordinate behavior. [Project documentation](https://github.com/jsvine/pdfplumber) |
| Docling and Unstructured | Review for future complex-layout work. Their advanced PDF paths introduce additional inference dependencies. Docling's code is MIT and model licenses are separate. Unstructured's open-source library is Apache-2.0. These paths have no comparative latency or memory result in Phase 7. [Docling](https://github.com/docling-project/docling) · [Unstructured](https://github.com/Unstructured-IO/unstructured) |
| Tesseract and PaddleOCR | Tesseract is the selected Apache-2.0 worker OCR engine and uses a local English data package. PaddleOCR is an Apache-2.0 alternative with its own model and inference stack. Phase 7 measures Tesseract on native Linux. [Tesseract](https://github.com/tesseract-ocr/tesseract) · [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) |
| Office and text | Use Python's ZIP, XML and CSV readers within format-specific bounds. This limits the package surface and supports data-only extraction. Full Office layout and compatibility remain outside the candidate. |

PyMuPDF advisories for annotation callout mutation and CLI font output concern code paths the Phase 7 parser does not invoke. This is a code-path assessment. The candidate still uses native PDF decoding and needs a current package audit before hosted enablement. The repository has no tracked project license file. Confirm applicable PyMuPDF distribution terms before enabling this candidate on hosted infrastructure. Linux containment is required for the scheduled worker. [Annotation advisory](https://github.com/pymupdf/PyMuPDF/issues/5112) · [Font output advisory](https://security-tracker.debian.org/tracker/CVE-2026-82035) · [PyMuPDF licensing](https://pypi.org/project/pymupdf/1.28.2/)

## Deployment and rollback

1. Keep the stable API flags. In an isolated Linux environment, confirm Landlock and libseccomp, the pinned dependencies and English OCR. The scheduled workflow includes a synthetic isolation probe before the worker claims jobs when its structured setting is enabled.
2. Qualify the format-aware worker, storage and erasure code before routing structured uploads to it. Leave the workflow's separate `DOCUMENT_PROCESSING=structured_v1` variable enabled while any typed OCR jobs remain pending.
3. With deployment authorization, enable `DOCUMENT_PROCESSING=structured_v1` for a limited pilot and verify the queue, erasure and corpus-free onboarding before broad availability. Use only new or explicitly re-uploaded documents. Existing documents keep their original IDs and indexes.
4. Roll back new upload acceptance by switching the API to `pdf_legacy`. Keep the upgraded worker, format-aware storage, download and erasure paths until the typed jobs have drained and retained documents are handled. Returning to old server code before that can leave non-PDF originals inaccessible to that server.

The [evaluation report](phase7-evaluation.md) records offline findings and remaining hosted verification. Phase 8 can build on authoritative source locators and worker diagnostics after targeted validation of real documents.
