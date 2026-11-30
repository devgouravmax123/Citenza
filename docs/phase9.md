# Phase 9 research workspace

The candidate starts from Phase 8 commit `a9051ef`. Phase 9 refines the existing application shell and evidence workflows. The local verification stack uses empty workspaces, synthetic files, structured ingestion, stable lexical retrieval and mock synthesis.

## UX audit and changes

| Area | Phase 8 audit | Phase 9 candidate |
|---|---|---|
| Landing, authentication and onboarding | The public page described PDF uploads and sent new users directly into an empty workspace. Sign-in and guest entry were already usable. | Lists formats from the running API and describes the first collection, upload and question. Advanced capabilities appear in onboarding once the flag is available. Guest and account entry remain visible. |
| Shell and settings | The desktop rail and mobile drawer already worked. Theme and collapse controls were dispersed. | Preserves the shell, persists desktop rail preference, returns focus from the mobile drawer and exposes system, light and dark appearance in account and guest settings. |
| Collections and uploads | A single-file form required repeated uploads. Queue status and catalog metadata were shown separately. | Batches up to six files with editable titles, drop or file-picker input, sequential transfer, byte progress and batch cancellation. The job and file rows show confirmed states, duplicates and partial failures. The library filters by title, format and status, sorts by date or name and shows format, size and date. |
| Research | Quick questions and research modes used separate navigation controls. Source details appeared below the findings. | Quick Ask and Advanced Research share the research screen. Mode descriptions, structured inputs and source version selection make the research path explicit. The evidence panel is contextual and stacks on narrower displays. |
| History | Scoped questions were searchable and replayable. | Adds collection filtering when relevant, accessible loading and error states, and a titled, bounded conversation in the active browser workspace. Saved questions can still be opened and replayed. |
| Evidence and exports | Citation excerpts were available. PDF viewing depended on the browser iframe and had no evidence overlay. Markdown was displayed in the research result. | Shows numbered citations with exact excerpts and format-specific locators. Renders a cited PDF page with page navigation and zoom. Offers Markdown, plain text, print-to-PDF, and CSV for comparison and extraction. |

## Design system

- Use the existing Georgia display family and Segoe UI/system interface family. Page headings use a fluid display scale. The interface uses 13–15 px text for forms and results, with semibold controls and higher-weight headings. The research result and evidence panel share the same type and spacing hierarchy as the composer.
- Use `--canvas`, `--surface`, `--subtle`, `--rail`, `--line`, `--ink` and `--muted` for surfaces and hierarchy. Use `--accent` and `--accent-strong` for controls and `--selected` for active state. `--focus` defines the two-pixel focus ring. `--danger` and the green, amber and red management palette accompany text labels for statuses.
- Use 6–12 px gaps within related controls, 14–22 px card padding and 8–12 px control and card radii. Keep borders on controls and panels. Reserve overlays and stronger shadows for dialogs. Controls use a 130 ms transition and respect reduced motion. Narrow screens use 44 px targets for core actions.
- The desktop navigation collapses to an icon rail and becomes a drawer at 900 px and below. The Advanced Research evidence panel stacks below 1120 px. The composer wraps at 620 px. Wide tables and zoomed PDFs scroll within named regions.

## Research, progress and provenance

Quick Ask retains up to six questions in memory. Recognized follow-ups send at most 180 characters of the previous user question within the existing 500-character request limit. Singular references can reuse a single cited document scope. Comparison wording keeps collection scope so retrieval can consider more than one document. Every answer runs fresh retrieval and verification. A new collection, new research, workspace change or session change clears the active conversation. Explicit older and newer version comparison remains available in Advanced Research.

The bounded progress design uses the existing JSON request and renders verified results when it completes. Upload percentages come from browser transfer events. Indexing uses the worker's status, with polling while work is active. Research shows one in-flight state, cancel and timeout behavior, retry after recoverable failures and complete, partial or insufficient results. Cancellation stops the browser request and discards any response. Work already accepted by the server can continue within its existing request budget. SSE would add long-lived connections without reliable intermediate events from the current synchronous verification path. No persistent research connection is needed for this candidate.

Original PDF bytes come from the existing authorized source route. When a version checksum is available, the browser compares the bytes before showing an exact overlay. PDF.js loads on demand. The preview bounds the file size and rendering dimensions and disables active annotations and XFA. Coordinates come from the indexed locator and the rendered page viewport. Missing or uncertain coordinates fall back to a cited page and labeled excerpt. Non-PDF previews show indexed excerpts and format-specific locations, including lines, paragraphs, slides, sheets and cell ranges where available. They do not open active document formats in the application.

Advanced exports and citation actions recheck the current access and exact version references. The Markdown and text outputs carry findings, locators, excerpts and limitations. The browser PDF path formats the verified text for printing. Structured CSV escapes quotes and prefixes formula-like values. No bibliography fields are inferred from file names. Existing query history follows its current authorization and deletion rules. Advanced outcomes and named conversations are transient.

## Release boundary and Phase 10 handoff

The existing schema can run this candidate. The research source API adds an optional checksum field. A future authorized rollout can deploy the API before the frontend for consistent PDF preview availability. The built frontend uses PDF.js 6.5.438 and needs a compatible Node runtime for installation. Local build verification used Node 24.19.0. Roll back the frontend and API to the Phase 8 candidate independently as needed. No database downgrade is needed.

Retryable ingestion continues through the existing worker. The UI retries unconfirmed upload transfers and guides users with unreadable files toward a corrected copy. A user-facing restart control for terminal jobs, document-title mutation, durable named conversations, individual history deletion, DOCX export and formal BibTeX, IEEE or APA export remain open. Prioritized follow-up work includes broader PDF and OCR highlighting fixtures, human screen-reader verification, supported-browser coverage and validation on authorized hosted environments. Phase 10 work remains outside this candidate.

[Verification and measurements](phase9-evaluation.md) · [Implementation checkpoint](phase9-checkpoint.md)
