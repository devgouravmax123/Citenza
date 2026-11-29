# Phase 8 evidence-based research

The candidate starts at Phase 7 commit `48ba97d`. Enable it locally with `RESEARCH_ENABLED=true` on the API. Use the **Advanced research** button in AI Research after selecting a private collection and signing in or starting a guest session. The ordinary question route continues using stable lexical retrieval, its existing synthesis provider, and the existing history and evidence checks.

## Audit and design

| Existing component | Phase 8 use |
|---|---|
| Query API, collection policies and Phase 6 planner | Keep the ordinary API contract. Reuse bounded independent-part parsing and aliases for advanced research. Explicitly selected advanced modes take precedence. |
| Stable BM25, adaptive retrieval and Phase 7 source metadata | Use stable BM25 per selected document version on a bounded persisted chunk slice. Search across versions uses independent budgets within the shared pass limit. The experimental adaptive and compact configurations retain their previous status. |
| Citation verification, synthesis and research history | Reuse the instruction detector and authoritative locators. Advanced findings use verbatim, validated source spans and typed deterministic rules. The strict distinction between span validation and source-statement interpretation is recorded in each workflow. Advanced reports and evidence live in the response and current React view. |
| Authorization, versions and worker | Read indexed versions and their chunks through the existing SQLAlchemy API login. The ordinary ingestion worker and existing durable erasure paths continue serving all formats. |
| Frontend and evaluation | Add a lazy research panel within the existing tab. Reuse route authorization, input styling, comparison-table patterns and local real-browser testing. |

## Research modes

| Mode | What the result contains |
|---|---|
| Automatic | Conservative patterns route clear requests. Other requests seek source passages within the selected documents. |
| Find evidence and document summary | Lexically matched passages or an introductory extract per selected version. |
| Deep research | A bounded list of user-selected or planned subquestions. Each step retrieves independently per document, can try existing aliases on an empty initial result, deduplicates exact spans and flags comparable explicit differences in retrieved evidence. |
| Compare documents | A row per dimension and a cell per selected version. The same retrieval depth is applied to each document. Missing cells and unavailable slices are explicit. Defaults cover objectives, methods, results and limitations or the technical dimensions appropriate to an equation request. |
| Verify a claim | A result per proposition and an aggregate outcome. Direct support, opposite obligations, comparable numerical differences and missing or context-limited evidence have separate paths. |
| Investigate conflicts | Explicit single-valued quantities, ISO dates, some obligations and definition differences. Results distinguish direct conflicts, apparent conflicts, different scope, superseded versions and incomparable units. Both sides retain their citations. |
| Compare versions | Exactly two explicitly chosen sources, older first. Uses the already indexed historical version when retained. It detects changed, added, removed and reordered extracted passages, classifies changes and returns before and after citations. Users may explicitly designate two separate uploaded files as revisions. |
| Extract fields | Named fields with closed types `text`, `entity`, `date`, `quantity`, `definition`, `requirement` and `reference`. Fields are available in structured JSON. The UI accepts one per line, such as `Deadline: date` or `Retention: quantity`. Only bound source text is returned. |
| Research gaps | Author-stated limitations and future work, missing dimensions scoped to the selected corpus, and questions that exceed the available evidence. |
| Research report | Structured findings plus escaped Markdown with an executive summary, objective, versions, approach, cited findings, open questions, conclusion and version-specific source references. |

The mathematical lane quotes native equations and retrieves nearby variable definitions and assumptions when available. Comparing equation notation establishes differences in extracted text. It does not establish mathematical equivalence or support proof verification. OCR and caption extracts remain identifiable as source excerpts. The deterministic comparison rules exclude them from claim and contradiction classification.

## Provenance and access

The `research_v1` response includes the resolved scope, version IDs, bounded steps, findings, evidence ledger, status, limitations and measured execution usage. Each ledger entry carries an identifier derived from scope, version, chunk and exact character range. The cited locator comes from the stored chunk. Character offsets refer to indexed extraction text. An excerpt only enters the ledger if it matches that text at those offsets. Findings reference both sides when they classify a conflict or change.

The private API exposes status, a paginated source picker, execution and reference validation under `/api/v1/research/v1`. Members supply their workspace ID. Guests can use their canonical session collection. The server authorizes the collection before looking up versions and qualifies every chunk query with workspace, collection, document, indexed status and version. Ordinary advanced selections use current indexed versions. Explicit version and conflict investigations may inspect retained historical versions. The server rechecks current selections before returning and on citation navigation. The browser discards results on workspace changes, collection changes, unmount, and failed reference validation. A result previously copied by a user remains in that user's possession.

The result path has no database writes, new durable documents, shared evidence cache or background jobs. Existing document deletion or guest revocation makes affected references unavailable. Source and report bodies are returned with private, no-store caching. Untrusted source instructions create no tool or network actions. React renders excerpts as text, and Markdown escapes HTML and syntax from untrusted passages.

## Operating bounds

| Limit | Bound |
|---|---:|
| Selected versions | 1–4 |
| Source picker page | 40 versions |
| Subquestions | 4 default, 6 maximum |
| Lexical passes | 12 default, 24 maximum |
| Evidence | 20 entries and 18,000 bytes by default, up to 30 and 24,000 bytes |
| Input envelope | 12,000 bytes, with a 1,000-character objective |
| Per indexed version | First 128 chunks, up to 2,000 characters per chunk |
| Execution | 4 seconds default, up to 5 seconds with cooperative checks |
| Database | Individual statement and lock timeouts of 1.2 seconds and 350 ms inside the scoped request transaction |
| Concurrency and provider usage | One advanced handler per process, inside the existing bounded request pool. Zero provider requests and tokens for every advanced mode. |

Limits produce a partial result when evidence has already been cited. Database and admission failures return a recoverable response. There are no automatic retries or research dispatch calls. Browser cancellation aborts the client request and suppresses the result. Server work ends at its cooperative checkpoints and database timeouts. Authentication and transport time are outside the local engine timer. Transaction-local PostgreSQL timeouts reset with the request transaction. [PostgreSQL SET](https://www.postgresql.org/docs/current/sql-set.html)

## Limits and rollout

- Research reads the bounded prefix of each selected version. Large documents can produce partial results. Some layout or row changes in structured sources need original-source examination.
- Matching uses literal statements, exact units and supported condition patterns. Ambiguous numerical relationships, nonstandard qualifiers and open-ended semantic entailment require reader review. A citation proves where the passage came from. The applications of that passage remain bounded by its corpus and context.
- Historical comparison relies on available indexed text and locators. Inline original-file preview for historical versions is outside this candidate. The existing ordinary document viewer still serves authorized originals.
- The feature uses no schema migration, new credentials, or change to the ingestion schedule. A future authorized pilot can switch `RESEARCH_ENABLED=true`, qualify access and performance on private synthetic sources, and disable it with the same flag. The frontend hides the advanced entry point when the API reports the feature disabled.
- The Phase 7 hosted parser, dependency and licensing qualification still applies to hosted structured ingestion. Consult the [Phase 7 rollout plan](phase7.md).

Phase 9 can build on `research_v1` for persistent or streamed research and exports. Any saved report design needs explicit access revalidation, retention and document-erasure integration. The current evidence ledger stays transient. See the [measured evaluation and handoff](phase8-evaluation.md).
