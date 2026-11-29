# Phase 7 local verification

The benchmark uses two synthetic splits. Each has seven PDF cases and six additional-format cases, with 18 labeled extraction targets. The cases cover native, scanned, mixed and multi-column PDFs, ruled tables, native equations, figure captions and all enabled additional formats. Each split also includes a malformed PDF and an unsupported file. Neither split provides a real-world accuracy estimate.

| Held-out metric | Legacy PDF path | Structured worker |
|---|---:|---:|
| Labeled extraction targets | 8/18 | 18/18 |
| Expected format-aware locators | 0/13 | 13/13 |
| BM25 Recall@1 | 4/13 | 12/13 |
| BM25 Recall@3 | 4/13 | 12/13 |
| BM25 Recall@5 | 4/13 | 13/13 |
| Cross-column reading order | Failed | Passed |
| Correct ruled-table retrieval row with both labeled values | Failed | Passed |
| Expected image and caption association | Unavailable | Passed |
| Scanned and mixed OCR CER and WER, both fixtures | 100% each without OCR | 0% each |

The legacy path uses the pinned PDF engine's original text extraction and chunking. It supports existing physical PDF pages. The locator score requires the more specific expected versioned locator and includes non-PDF formats. The development split has the same aggregate counts. The held-out two-column target was ranked outside the top three. The malformed and unsupported inputs were rejected in both splits. The [raw benchmark](../evaluation/data/phase7_document_processing.json) records individual outcomes and timings.

## Local performance and operating envelope

The extraction benchmark ran with two CPUs, a 768 MiB container limit and Tesseract 5.5.0 with English data. The held-out child parser took 0.92–1.89 seconds. The largest measurement was the mixed PDF. Peak parser RSS across the run was 137.8 MiB. The legacy extraction routine took up to 3.84 ms on the same held-out inputs and also skipped formats and image text outside its scope. Total serialized held-out chunk metadata and text occupied 12,667 bytes with structured extraction and 1,643 bytes with legacy extraction. This measurement excludes original files, embeddings and final index and database overhead.

The real Chrome guest workflow used a localhost API, durable PostgreSQL with separate API and worker logins, private local storage, a two-CPU worker, and the existing cached BGE embeddings model. The first native PDF became visibly Ready in 16.4 seconds. Subsequent synthetic uploads reached their final state in about 8.6–8.8 seconds, including UI polling. The worker container's peak memory was about 632 MiB. Its 2 GiB test limit covered the existing embedding model and parser together. The scheduled worker runs away from the memory-constrained API.

Two simultaneous local uploads, a ruled-table PDF and an XLSX workbook, reached completed in 7.4 and 8.5 seconds with one worker. The table answer cited the correct row and returned 24 months. The pair totaled 3,890 original bytes and 16,349 local snapshot bytes. Its four chunk rows occupied 3,104 bytes and four embedding rows occupied 6,648 bytes by PostgreSQL row size, before index, WAL and storage versioning overhead. When the first worker reached its test deadline, queued uploads remained pending and the test sessions removed those uploads before the restarted run. This is a small concurrency and cleanup check.

The corpus-free API image uses the existing lean dependency lock. The offline image probe used a 512 MiB memory ceiling and 0.1 CPU. Peak RSS was 104.5 MiB. Application import and startup took 17.8 seconds. The p95 for one health check plus one format discovery request was 196 ms over 30 in-process pairs. The API and worker images passed `pip check`. The API probe confirmed an empty public catalog and no data files or installed native PDF and embedding libraries. Hosted cold starts, network round trips and live answer latency were outside this probe.

The GitHub worker uses the existing dependency cache and pinned embedding model. The local Tesseract executable, its core library, the English data and libseccomp used about 10.2 MiB of installed package space before transitive dependencies and optional orientation data. Structured parsing adds no downloaded ML model. Hosted package installation time, GitHub dispatch delays, quota use, and Neon and B2 growth are unmeasured. Original objects retain their original file sizes. Structured chunk metadata and embeddings grow with accepted chunk count. Provider limits and observed hosted throughput belong in a later authorized pilot. [Render Free](https://render.com/docs/free) · [GitHub Actions usage](https://docs.github.com/en/billing/concepts/product-billing/github-actions) · [Neon plans](https://neon.com/pricing) · [B2 pricing](https://www.backblaze.com/cloud-storage/pricing)

## Reproduce the offline evaluation

1. On native Linux, install the hash-locked worker requirements and English Tesseract. Use a kernel with Landlock ABI 3 or newer and libseccomp.
2. Run `python evaluation/phase7_documents.py --directory /tmp/citenza-phase7-fixtures --output /tmp/citenza-phase7-metrics.json`. The script creates all fixtures, compares the legacy and structured parsers, and writes aggregate diagnostics without source prose. Use a fresh destination for each run.
3. Start a disposable local API on `127.0.0.1:8192`, a Vite instance on `127.0.0.1:5175`, and the worker on the same temporary PostgreSQL and storage roots. Set `DOCUMENT_PROCESSING=structured_v1` on the API and use stable lexical retrieval, mock synthesis and offline model caches. The worker's source tree and staged files need a native Linux filesystem when Windows bind mounts do not support Landlock path checks.
4. Set `CITENZA_PLAYWRIGHT` to the installed `playwright-core` location, then run `node evaluation/phase7_browser.cjs /tmp/citenza-phase7-fixtures/held_out /tmp/citenza-phase7-browser.json`. Run the worker until physical erasure completes and verify the disposable database and storage.

## Regression and browser verification

- The final backend suite passed 1,104 tests with three existing development warnings. The frontend passed 74 tests, TypeScript and the Vite production build. Local PostgreSQL used the existing migration head `0014_consumer_status`.
- Actual Chrome components covered ten valid guest uploads and one malformed PDF. Each valid case rendered the expected source locator. All ten delivered a cited offline or deterministic answer after the targeted equation fix. The malformed PDF stayed unpublished with a readable failure state. The scanned PDF opened an authorized original-page preview.
- The authenticated browser flow checked empty onboarding, uploaded a CSV, confirmed its scoped download byte-for-byte, obtained a verified row citation and deleted the document. A different guest could neither download nor query the members' collection. The guest cases also checked cross-session denial and revocation after ending the session. After the browser and concurrency trials, the disposable database had zero document, version, chunk, embedding and job rows, zero pending erasures and zero outstanding upload reservations. The trial upload, index, processed and worker staging locations contained zero files.
- The exact equation probe initially produced a verified excerpt with zero mock claims because the mock scored ordinary words. The narrowly scoped direct equation quote now passes through the existing claim verifier and produces one authoritative citation in Chrome. Live mathematical explanations, chart interpretation and table arithmetic remain unverified.

The Linux isolation probe allowed the input read and denied opening a network socket, a neighboring decoy file and `/proc/self/environ`. It also denied source modification, creating new files and changing the process group. The S3 emulator verified exact erasure of two versions of a typed CSV object. The backend regression covers the existing queue and lease recovery, tenant checks, source integrity, versioned object erasure and instruction-injection guards. These checks used synthetic sources, zero live model calls and zero hosted deployments.
