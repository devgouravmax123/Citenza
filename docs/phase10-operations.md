# Phase 10 operating envelope and review gates

## Free-tier capacity

These are published limits and engineering estimates. Current account usage, per-project overrides, hosted cold starts, and billing caps were not measured in Phase 10. Confirm live headroom before activating a hosted candidate or provider run.

| Service | Published allowance and capacity implications |
|---|---|
| Render Free | 0.1 CPU, 512 MB RAM and 750 active Free instance-hours per workspace per month. Free instances can sleep and lose local state. Check workspace transfer and build allowances. Keep parsing and embeddings on the worker. [Compute plans](https://render.com/docs/compute-plans) · [Free services](https://render.com/docs/free) |
| Vercel Hobby | The fair-use guideline is 100 GB monthly Fast Data Transfer. Hobby is for personal noncommercial use. The current frontend can use static delivery with lazy viewer assets. [Hobby fair use](https://vercel.com/docs/limits/fair-use-guidelines) |
| Neon Free | 100 compute-unit hours, 1 GB of PostgreSQL storage and 5 GB of public transfer per project. At 0.25 CU, 400 active hours consume the compute allowance. Repeated polling and five-minute scale-to-zero windows affect actual compute hours. [Plan limits](https://neon.com/docs/introduction/plans) |
| Backblaze B2 | The first 10 GB of storage are free. Standard free egress is three times average monthly stored size. Include object versions, snapshots, backups and preview downloads in the account calculation. [Pricing](https://www.backblaze.com/cloud-storage/pricing?trk=public_post_comment-text) · [Data caps](https://help.backblaze.com/hc/en-us/articles/217931138-How-to-use-B2-data-caps-alerts) |
| Firebase Authentication | Spark limits depend on the auth product and operation. Auth with Identity Platform lists 3,000 Tier 1 daily active users and separate account creation and email limits. Check the actual deployment configuration. [Authentication limits](https://firebase.google.com/docs/auth/limits) |
| GitHub Actions | Standard hosted runners are free for public repositories. Private repositories draw on account-specific included minutes and storage. Use the existing worker cache for locked packages and the pinned public model only. [Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions) |
| Groq Free | The published `openai/gpt-oss-120b` ceilings are 30 RPM, 1,000 RPD, 8,000 TPM and 200,000 TPD. Shared org traffic and project limits can reduce headroom. Advance with measured available capacity. [Model rate limits](https://console.groq.com/docs/rate-limits) |

An illustrative fleet uploads two documents per active user per week at 2 MiB each. Allow an additional 25% for derived objects, 128 KiB per document for indexed database material, and one preview per upload. Each active user makes three ordinary questions and one deterministic advanced run daily. Assume half of ordinary questions call Groq, using an estimated 2,600 total tokens per call. The worker budget illustration assumes 186 scheduled minutes per 31-day month and a three-minute dispatched batch per document. Actual batches can serve several documents. OCR-heavy uploads can take longer and postpone other work.

| Workload | 10 active users | 50 active users | 100 active users |
|---|---:|---:|---:|
| Ordinary / advanced questions daily | 30 / 10 | 150 / 50 | 300 / 100 |
| Estimated provider requests / tokens daily | 15 / 39,000 | 75 / 195,000 | 150 / 390,000 |
| Uploads per four-week month | 80 | 400 | 800 |
| Newly retained B2 objects per month | 200 MiB | 1,000 MiB | 2,000 MiB |
| Estimated database growth per month | 10 MiB | 50 MiB | 100 MiB |
| Preview egress from source files per month | 160 MiB | 800 MiB | 1,600 MiB |
| Illustrative Actions minutes per 31-day month | 426 | 1,386 | 2,586 |

Groq's daily token budget is the first projected shared limit at 50 users in this mix. Bursts can reach TPM sooner. For an OCR-heavy or upload-heavy mix, runner availability, queue latency and kept storage versions become more important. The constrained candidate peaked at the deployed cap of four checked-out connections under four concurrent clients. Preserve the small pool, ingestion dispatch caps and research work ceilings. Keep free-tier use below actual billing caps. Track normalized queue age, held-out failures and project-level utilization before changing limits.

## One live-model authorization plan

Live semantic evaluation is pending. Proposed sample is 24 distinct cases, stratified across the new and pinned historical fixtures. Include six factual, paraphrase, numeric or conditional questions, four broad summary or mathematics cases, four cross-document or multi-part cases, four partial or previous verification misses, and six unanswerable, ambiguity or document-injection controls. Deterministic advanced research remains an offline comparator. Use CISA Q10's current-versus-future distinction and the archived miss list when selecting historical controls. Treat the sample as targeted regression evidence with wide statistical uncertainty.

- Model and scope are `openai/gpt-oss-120b` on the existing non-production project, with pinned public or synthetic fixtures. Use an ephemeral credential and local restricted receipts. Record provider request count, usage, latency, disposition and per-claim outcomes.
- Preflight cap per outbound request is **3,200 input tokens** including system, chat and schema overhead, and **768 completion tokens**. Check the complete pinned-model request with a compatible offline counter before submitting. Skip cases that exceed the cap and record why. Reserve at most **24 outbound requests, 76,800 input tokens, 18,432 completion tokens and 95,232 total tokens**. Cases that terminate in deterministic abstention do not reserve a second call.
- Space outbound starts by at least **62 seconds**. Disable provider retries. Stop after **27 minutes**, one authentication failure, 429, missing usage metadata, a larger-than-reserved request, loss of scope or evidence, or sufficient evidence of a security or cost problem. Tight provider or user-requested budgets take precedence.
- Before running, require explicit approval, provider evidence of at least **30 daily requests and 120,000 daily tokens remaining**, matching project caps, and idle workloads sharing the model. Daily ceilings alone never establish remaining headroom. Aggregate counts and anonymized citations are publishable. Store raw responses privately.

Review each material claim as supported, partially supported, contradicted, unsupported or undecidable. Mark correctness and completeness at answer level. A correct document and locator is a mechanical match and needs a separate entailment judgment. Count unsupported factual claims over all assessable material claims and false abstentions over labeled answerable cases. Keep undecidable claims visible and separate. No independent judgment is included in the candidate metrics.

## Manual spoken accessibility checklist

Use the actual candidate interface and an isolated workspace when a listener is available. Record what Narrator or NVDA actually speaks, including repeated, missing and premature announcements.

1. Tab to the skip link and activate it. Confirm the main region receives focus. Open sign-in, produce the synthetic error, press Escape, and listen for the dialog name, error and focus return.
2. Select a synthetic batch and start uploading. Listen for confirmation, job status transitions and one announcement when retry is accepted or fails. Confirm pending uploads and indexed status are distinguishable.
3. Use the advanced mode picker and a comparison. Listen for the selected mode, running and canceled states, partial result, table row and column headings, and numbered citation activation.
4. Follow an exact equation citation to the PDF and back. Confirm the dialog title, page count, excerpt and focus return. Repeat with a document that offers an excerpt without a reliable overlay.
5. Open the narrow-screen menu by keyboard, press Escape, and confirm focus returns to the menu control. Confirm reader behavior in both themes with reduced motion.

## Phase 11 feasibility boundary

Graph or entity retrieval should consume immutable authorized document versions and return existing evidence spans. Use labeled entity linking and graph retrieval relevance tests before enabling any production experiment. Store derived graph records only if tenant isolation, deletion, version invalidation and storage overhead can be verified.

Visual experiments belong in the bounded worker. Require source page coordinates, separate visual reasoning scores from OCR transcription and caption matching, and measure Linux resource costs. Keep licensed model assets outside the API. Preserve deterministic lexical access when the optional path is off.

Agentic research can start with an explicit bounded plan in the existing research budget. Treat retrieved document text as data, validate tool inputs and scopes, limit calls and eliminate unrestricted tools. Use offline fixtures for instruction resistance, cross-tenant isolation, partial evidence and failure recovery. No new service, graph database, model execution or Phase 11 feature is included here.
