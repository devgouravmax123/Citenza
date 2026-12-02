# Document understanding hotfix

The production Quick Ask question “What is this research paper about?” missed both the stable overview matcher and the adaptive summary planner. Both recognized “report” and “document” but omitted “paper.” Stable lexical normalization reduced the question to “this research paper.” BM25 could retrieve passages using those words while missing the passages that explain the subject. The general relevance filter then rejected the candidates for insufficient topical coverage. The query endpoint emits the reported message at this point, before either synthesis or claim verification.

A read-only check scoped by workspace and collection confirmed a completed ingestion job, an indexed document and nonempty text across five PDF pages. The incident response itself establishes that the query reached candidate assessment. The investigation used aggregate metadata. The synthetic regression reproduces the same normalization, a nonempty candidate set and the exact relevance decision code.

## Changes

Quick Ask and Advanced Research recognize whole document-level questions, including the reported wording, common paraphrases, requests for particular research sections and plain-language requests. Qualified and topical questions continue through factual retrieval. Quick Ask recognizes its existing follow-up envelope when the preceding question is also document-level.

Selection uses indexed section headings, section markers embedded in legacy PDF text and author statements. Overview retrieval also uses the title to prioritize opening prose. Focused requests need evidence for their requested section. Retrieval applies the active collection and all filters, including erasure exclusions, before resolving a single document or an exact title. Multiple eligible documents trigger clarification for singular requests.

Quick Ask uses the existing extractive provider for overviews and research sections. Plain-language rewriting uses the configured provider with the original question and bounded, authorized evidence. Claims still pass through the release verifier with the original source context. Advanced Research returns version-pinned excerpts under its existing budgets.

## Regression evidence

253 focused backend tests passed across the release regression suite and the additional provider and collection-isolation checks. The browser workflow passed separately.

- The synthetic corpus covers mathematics, computing, scientific field research, a regulatory requirement and technical documentation. Tests exercise headings, flattened text, named selection, ambiguity, focused follow-ups, missing evidence and qualified queries.
- The release grounding suite covers temporal and geographical scope, exclusions, eligibility, numerical limits, ranges and conditional claims. The hotfix is based on release revision `07c8c53`.
- A real Chrome session created a guest collection, uploaded a generated PDF, waited for publication, ran the reported question, opened its citation, asked a limitations follow-up and a factual question, and tested an unrelated question. The default Advanced Research workflow returned an excerpt from the uploaded version. After a second upload, Quick Ask returned clarification, and an exact-title request retrieved the specified document.
- The browser used local PostgreSQL, local object storage, the real ingestion worker, cached embeddings, legacy PDF processing, stable lexical retrieval and mock synthesis. The disposable PostgreSQL build lacked two extension packages. Its fixture migration skipped the unused UUID extension and supplied a local random-byte function for worker claims. No production migration or infrastructure change is required.
- The mock provider returned an off-topic but source-supported sentence for one location paraphrase. The browser check verifies retrieval for that paraphrase and checks the answer itself for a separate factual wording. Production-model paraphrase quality has not been measured. All model-provider checks were offline.

The browser regression is `evaluation/document_understanding_browser.cjs`. It generates both PDFs in memory with PyMuPDF. With the local frontend on port 5179 pointed at the disposable API and worker, run it with Node. Set `CITENZA_PYTHON` to the project Python and `CITENZA_PLAYWRIGHT` if Playwright is installed outside Node's normal lookup path.
