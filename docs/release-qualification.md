# Phase 5B release qualification

## Final release checkpoint · November 29, 2026

**Phase 5B HOLD. Phase 5C has not started.** Public production remains at `9773acdd91e12187e27aade675143c39157f81ea`. The candidate migration head is `0014_consumer_status`. The intended production Neon branch remains at `0012_generalize_document_model`.

| Gate | Latest evidence | Status |
| --- | --- | --- |
| Rehearsed providers | Both Neon migration paths and restricted-role lifecycle checks passed. B2 8/8 with zero residual versions or markers. Firebase 7/7 on Spark with zero residual test accounts. | Passed on isolated targets |
| Candidate regression | The post-fix isolated suite passed 1,069 backend and 72 frontend tests with zero skips. TypeScript and the hosted-mode Vite build passed and the bundle contains the approved Render origin. | Passed locally |
| Build and privacy | The corpus-free image built from the digest-pinned base and hash-locked dependencies. Local smoke under Render Free limits verified an empty image data directory, an empty public catalog, successful liveness and `pip check`. The TypeScript/Vite bundle excludes the landing-page research example. | Local verification passed |
| Answer quality | The AI-assisted assessment reported 19 of 20 answers correct, 16 complete and 18 citation-entailment passes. The owner accepted the documented limitations for a controlled initial release and explicitly waived the independent human review requirement. | Owner waiver recorded. No human verification completed. |
| Accessibility | Twenty automated browser checks passed. The operator confirmed the spoken skip-link and sign-in checks in the candidate Chrome fixture and explicitly deferred manual checks A, B and C. | Initial-release criterion met with recorded deferrals |
| Render runtime identity | The authenticated API matched the saved pooled target to production `neondb`. A public readiness request returned HTTP 200 and was followed by one `sebi_api` session on that branch, up from zero. The session had no uniquely identifiable tag. Read-only SQL verified revision `0012_generalize_document_model`, required extensions and separate restricted roles. | Require tagged runtime confirmation before migration |
| Actions | The hosted repository is public and standard hosted runners are eligible for free use. The current workflow still has the 15-minute/ten-job settings. Its latest three scheduled runs skipped and `ENABLE_SCHEDULED_WORKER` is unset. The candidate checks confirm four-hour serial execution and a five-job cap. `SWEEPER_DATABASE_URL` is missing. | Secret change and dispatch require separate approval |
| Git and rollout | The manifest has 145 release paths and 29 exclusion rules. The owner authorized all five Phase 5C steps and accepted the quality limitations. Production is at `9773acd`. | Require the corpus-free candidate and all critical deployment checks |

[Production frontend](https://sebi-circular-rag-assistant.vercel.app) · [Production API](https://sebi-circular-rag-assistant.onrender.com) · [Candidate manifest](release-manifest.tsv)

The candidate builds and local tests used an isolated copy containing tracked files and approved manifest paths. The 145-path release diff covers 104 tracked modifications and 41 new files. The frontend build verified the production API origin without using hosted Firebase configuration. The final scan covered credential patterns in 326 HEAD and 365 candidate text files, with five example or fixture matches in each. Dependency checks used npm's production audit, PyPI records for 103 lock pins, and the PyPI advisory record for the worker's hash-pinned PyTorch 2.13.0 release. Advisory and credential screening are point-in-time checks.

The existing Free Docker service has no linked environment group and lacks four explicit saved release settings observed in the environment list. During an approved change, set `DEPLOYMENT_PROFILE=render-free`, `DB_POOL_SIZE=4`, `DB_MAX_OVERFLOW=0`, and `MAX_UPLOAD_BYTES=10485760` and verify the other limits in the runbook. The new temporary maintenance gate keeps public application traffic paused while operators check the release. The runbook describes private database correlation, recovery points and the order of approvals. Accept the documented monitoring limits for Render Free and Vercel Hobby. Exact Neon billed storage, B2 account-level post-run consumption, and hosted dashboard metrics beyond those limits remain unavailable.

The release owner accepted the documented answer-quality limitations and manual Narrator deferrals for the initial release. The authorization covers the conditional sequence below. Keep the tagged runtime identity, recovery point and role checks ahead of migration. Obtain separate approval for deleting retained rehearsal resources. [Evaluation procedure](evaluation.md#opt-in-groq-evaluation) · [Deployment and recovery](deployment-runbook.md#ordered-release-procedure)

**Groq follow-up, November 29.** The non-production credential authenticated a read-only model lookup (HTTP 200). At approximately 6:04 PM IST the operator observed three requests and about 8K tokens across all projects for this model, consistent with the pilot's exact 8,023 tokens. Against the reported Free ceilings of 1,000 RPD and 200,000 TPD, estimated organization headroom was 997 requests and 191,977 tokens. The reported minute limits were 30 RPM and 8,000 TPM. Activity may lag by 15 minutes. At approximately 6:07 PM IST (receipt time), the operator confirmed inherited project limits, paused competing traffic and refreshed organization usage matching the pilot. The follow-up evaluated all 44 cases with 26 successful Groq responses on openai/gpt-oss-120b. The evaluator enforced 62-second spacing and reserved 88,891 tokens. Groq reported 41,967 prompt tokens and 5,555 completion tokens, totaling 47,522. The quota guard recorded no stop. Including the pilot, actual consumption was 29 requests and 55,545 tokens. The encrypted handoff was removed. The local per-case report is in the Windows Temp folder under `citenza-final-release/groq-followup-live.json`.

### Reproduction

#### Follow-up source review and offline diagnosis

The local review packet is `%TEMP%/citenza-final-release/independent-source-review-proposed.csv`. Its 79 rows include the 47 saved pilot and follow-up responses and 32 historical SEBI source-review rows. The live rows carry the delivered answer, delivered claim-to-chunk links, expected answer basis, and pinned source excerpts. The proposed Codex assessment is in its own column and the independent reviewer fields are blank. A refusal has no delivered claim citations. The full evidence sent for each case is preserved in its original JSON report. Use the referenced pages to check omissions and the surrounding context before scoring.

| Case | Expected answer | Evidence and diagnosis |
| --- | --- | --- |
| Acme Q30 | Critical tier-1 RPO 5 minutes and RTO 15 minutes | The infrastructure chunk ranked first in offline BM25 replay. Only 3 of 14 query terms matched. The 30% general relevance threshold removed it before synthesis. |
| Acme Q31 | Begin revocation immediately and remove AD and cloud IAM permissions within 60 seconds | The security chunk ranked second. Two of nine terms matched, below the minimum of three and 30% coverage. Both paraphrase cases made zero provider calls. |
| Acme Q02 | Service-account OAuth2 mTLS certificates expire every 12 hours | The exact duration and certificate type were sent in the security chunk. The provider path returned an abstention despite sufficient evidence. The saved public response removes its original explanation. |
| Acme Q03 | Designated department leads review access quarterly | The exact actor and cadence were sent. The application rejected the proposed claims. |
| Acme Q08 | gRPC and HTTPS, 10,000 events/s per tenant, bursting to 15,000 events/s for up to 60 s | All protocols, quantities and units were in the sent product specification. The application rejected the proposed claims. |
| Acme Q10 | Uncompressed streams cannot remain beyond 48 hours without tiering | The sent product specification contains the qualifying prohibition verbatim. The application rejected the proposed claims. |
| Acme Q11 | The 365-day archive covers telemetry. Production database snapshots have a 30-calendar-day retention period. | Both documents were verified. The named-reference filter retained only the handbook containing PostgreSQL and dropped the product specification explicitly distinguishing the policies. The offline fix represents the duration-qualified rule and its named target as separate evidence needs. The regression covers the two-source answer and the missing-rule partial answer. |
| Acme Q21 | Rotate cryptographic service keys and TLS certificates at least every 90 days | The source sentence, including its frequency and scope, reached the provider. The application rejected the proposed claims. |
| Acme Q32 | The SRE Lead signs off on recovery drills. The CISO approves contractor credential extensions. | Both role assignments reached the provider. The application rejected the proposed claims. |
| CISA Q05 | Federal Bureau of Investigation | In pinned replay the page 18–19 chunk ranked fourth in BM25 and seventh after topical reranking, outside the five delivered excerpts. A second FBI passage ranked eighteenth after reranking. The sent excerpts omitted the agency name. |
| CISA Q09 | Establish out-of-band coordination channels during preparation | The page 8 gold chunk ranked ninth in BM25 and twelfth after reranking. Another verified chunk mentioned out-of-band communications, but evidence fitting reduced its 2,640 characters to 171 and omitted that passage. The provider received incomplete evidence. |

For Q03, Q08, Q10, Q21 and Q32 the retained data identifies the rejection stage only. Sanitization discards the proposed claim text and citation IDs before the evaluator saves the response. An incorrect assertion, incorrect citation or excessive verification restriction cannot be distinguished retrospectively for those five cases. The release retains its citation checks. The Q11 fix establishes evidence availability in offline tests. Its effect on provider output has not been measured.

**Proposed source assessment.** Codex compared the 20 delivered answers with claims against the passages actually sent. CISA Q10 generalizes a statement about possible usefulness of future iterations outside the FCEB to the current playbooks. The supporting overview retains the “future iterations” qualifier and the other excerpt starts mid-sentence after it. CISA Q03 gives the correct executive order and simplifies its direction to DHS via CISA. Acme Q05 identifies the cadence and sign-off role and omits the documented sign-off qualifier. CISA Q07 has direct support in one passage and an additional excerpt with interleaved extraction that warrants checking the original page layout. The worksheet gives a case-specific proposed assessment for each of the 20 answers. These assessments are evidence for the independent reviewer.

**AI-assisted assessment reported by the operator.** A separate ChatGPT assessment examined all 79 rows. It reported 19 of 20 delivered answers correct and 16 of 20 complete. Citation entailment had 18 passes, one failure and one undecidable result. It identified 11 answerable misses, 16 apparently appropriate refusals pending corpus verification, and 32 historical SEBI rows without saved generated answers. These totals are from the operator's summary. The attachment was unavailable in the workspace, so individual ratings from that assessment could not be reconciled. The independent human review fields remain blank.

**Release-owner waiver.** On November 29, 2026, the owner explicitly waived independent human review as an internal gate for the controlled initial release and accepted the documented answer-quality limitations. The AI-assisted assessment keeps its original provenance and no human completion or scores are inferred. Security, production identity, recovery, migration and hosted verification remain release gates.

**CISA Q10 label correction.** Page 3 describes the possible usefulness of future iterations for organizations outside the FCEB seeking to standardize incident response practices. The passage gives no recommendation that those organizations use the current playbooks. The evaluation adapter and review worksheets now preserve that distinction. The adapter keeps the original annotation in provenance and the saved answer remains available as evidence of the qualifier error. The evaluation-only change passed 42 focused tests across dataset loading, answer reliability and offline quality. With the three-excerpt Render budget, the mock replay still answered 29 of 31 answerable questions, abstained on all 16 expected abstentions and passed 53 of 53 mechanical citation checks. The stricter label lowered the exact fact-phrase completeness count from 16 to 15 of 31. The deployed answer behavior has no new measurement.

**Independent review handoff.** Open `%TEMP%/citenza-final-release/independent-source-review.html` to read the 47 saved results, linked citations and full sent excerpts. Record scores in the linked local worksheet. Start with the 11 answerable misses and the four qualification or citation issues above. For the 20 delivered answers with claims, compare each claim and citation against the pinned source and mark question correctness, completeness, citation entailment and unsupported claims. For the 16 correctly labeled abstentions, verify that refusal was appropriate for the pinned collection and question. Keep undecidable judgments blank and record the evidence gap and the reviewer. Record the disposition of any material unsupported claim or qualifier loss before rollout. Report reviewed, incomplete and undecidable counts. The 32 SEBI rows use historical pinned sources and have no saved Groq answer to score. All independent judgments are pending.

The post-fix full regression ran on a fresh local pgvector database at migration 0014 with restricted logins. All 1,069 backend tests and 72 frontend tests passed, with zero skips. The backend report is `%TEMP%/citenza-postgroq-regression-1129/backend.xml`. The corpus-free change was then qualified by the affected suites and builds below. The private runtime identity check is required before production migration.

The post-fix offline replay preserved 29/31 answerable coverage and 16/16 abstentions on the expected abstention cases. All 53 rendered citations passed the mechanical check. The TypeScript/Vite production build used the approved Render origin. The post-fix API image passed `pip check` and has local digest `sha256:c5540f892eb7f8531b7b7f9d3df1941505a573a884b9cc6a0c42ea59e89bf189`. With networking disabled and limits of 0.1 CPU and 512 MiB, the image returned HTTP 200 for health, readiness and a cited mock answer. It peaked at 97.4 MiB, ran as UID 10001 and contained 17 approved data JSON files. The release inventory covers all 182 changed paths with 145 candidate paths and 29 exclusion rules. Application and build inputs matched the isolated regression copy after line-ending normalization. The working index is empty. The local inventory and the offline replay are available under `%TEMP%/citenza-final-release/release-candidate-inventory.json` and `%TEMP%/citenza-postgroq-regression-1129/phase3-postgroq.json`.

On November 29 at about 7:17–7:18 PM IST, read-only SQL on the intended Neon production branch showed zero `sebi_api` sessions before the Render readiness request and one after the HTTP 200. The query text did not match the readiness query in the database sample. This supports the configured target and leaves the deployed process identity unproven. The same branch has `pgcrypto`, `uuid-ossp` and `vector`. The API and worker logins are both restricted, with `app_user` membership for the API and `ingestion_worker_role` membership for the worker. The worker lacks membership in `app_user`. The maintainer must observe the unique application name from the gated candidate before applying migration 0013.

The offline mock benchmark also passed under the Render evidence budget of three excerpts and 12,000 bytes. It returned answers for 29 of 31 answerable cases, abstained on all 16 expected abstentions and mechanically verified all 53 citations. The local report is `%TEMP%/citenza-postgroq-regression-1129/phase3-render-budget.json`.

### Corpus-free initial release

The corpus-free Render candidate omits all repository snapshots, documents and embeddings from its container. The Render profile serves only workspace-owned, authorized collections. Readiness checks the schema, database role and B2 access and succeeds without a corpus. The landing page omits its example conversation. Local integration verified a newly created workspace had zero collections and zero history, then loaded, queried and revoked a private document through the existing workflow. The isolated regression passed 70 affected backend tests with no skips. The separate 64-test focused run covered additional synthesis and evaluation paths. The frontend passed all 72 tests and its production build. The verified local image digest is `sha256:d38138005e22a90adc196554acc726c4cc38cf47290193e7bda805e173ae5879`.

Read-only production inventory found five reserved system catalog rows, with no attached documents, ingestion jobs or history. Those rows are inaccessible to discovery and research through the new Render profile. The B2 version inventory found no versions or deletion markers under the four known fixture index prefixes. Two private collections, two private documents and 17 existing history records were outside the fixture inventory and were preserved. The PostgreSQL catalog contained zero users under the checked reserved test domains. Hosted verification must confirm a new account and guest session start empty and that any authorized smoke fixtures are cleaned up before enabling scheduled ingestion.

Production preflight confirmed Render Free on the previous SHA with automatic deploy disabled. Direct Neon owner access passed with a hostname-verified, read-only TLS session at migration 0012. The Windows resolver could not resolve the endpoint. The preflight used a publicly resolved address while retaining TLS hostname verification. Vercel access for controlling build and promotion is unavailable in this session. Hold pushes and maintenance until that control is verified. Create the tagged runtime confirmation and the coordinated encrypted Neon/B2 recovery point inside the approved write pause.

Use `APP_ENV=test`, `PYTHONPATH=backend`, `PYTHON_DOTENV_DISABLED=1` and the documented Vercel `FRONTEND_ORIGIN` for the focused backend run. Run `python -m pytest -q` against the following files in `backend/tests`.

- `test_free_tier_profile.py`, `test_firebase_auth.py`, `test_phase3_quality.py`, `test_synthesis_adversarial.py`, `test_multi_tenant_query_authorization.py`, `test_private_erasure.py`, `test_answer_reliability.py` (75 passed, 17 skipped).
- `test_guest_sessions.py`, `test_api_url_segregation.py` (10 passed).
- In `frontend`, run `npm ci`, `npm test`, and `npm run build` with the documented build origins. For the dependency inventory, run `npm audit --omit=dev --json --registry=https://registry.npmjs.org`.
- Run `docker build -f Dockerfile.demo -t citenza-api:release-local .`, `python -m pip check` in the image, and `git diff --check`.

## Earlier qualification evidence

Local preflight and the three-call Groq pilot passed their completed checks. The disposable Neon fresh and upgrade migrations and hosted lifecycle smoke passed, along with all eight live B2 checks and all seven live Firebase checks. B2 objects and Firebase test accounts were cleaned up. The existing hosting usage figures below were supplied by the operator. The provider results section records the subsequent authenticated checks.

The Phase 5A.1 baseline matched `main` at `9773acd`, migration head `0014_consumer_status`, and 104 modified and 61 untracked paths. Phase 5B local verification passed 31 readiness and evaluation tests, 35 mocked or emulated provider tests, 72 frontend tests, TypeScript, the production frontend build, and 20 keyboard and browser accessibility checks. The manifest has 145 candidate paths and 26 exclusions. Final Git status is 104 modified, 62 untracked and zero staged.

## Existing hosted deployments

| Service | Operator-verified account and deployment | Accepted free-tier visibility limit |
| --- | --- | --- |
| Render | Hobby workspace, Free Docker instance, production `9773acd`, and $0 monthly charges. Usage was 14.02 of 750 instance hours, 5 MB of 5 GB bandwidth and 4 of 500 pipeline minutes. Health, readiness, CORS, startup logs and environment variable names passed. | CPU and memory dashboard metrics require a paid plan. |
| Vercel | Hobby, production `9773acd`, Vite, `frontend` root, automatic build configuration, successful deployment, seven frontend environment variable names and Node.js 24.x. Usage was 23.42 MB Fast Data Transfer and 655 CDN requests. | The 24-hour runtime log view requires a paid plan. |

The earlier 72-test frontend run and production build used Node.js `24.19.0`. Node 24 satisfies the locked Vite, React plugin, TypeScript and Oxlint engine ranges. The existing Render deployment uses Docker.

| Gate | Approval and access | Proposed usage and cleanup |
| --- | --- | --- |
| Groq | The three-call pilot completed. Reuse a Free organization with a non-production `GROQ_API_KEY` only after separate approval to expand evaluation. Confirm actual organization limits. | Published GPT-OSS 120B Free limits are 30 requests/minute, 1,000/day, 8,000 tokens/minute and 200,000/day. Save evidence locally and stop on 401, 403 or 429. [Rate limits](https://console.groq.com/docs/rate-limits) · [Model permissions](https://console.groq.com/docs/model-permissions) |
| Backblaze B2 | The operator confirmed account headroom and disabled Object Lock on the private disposable bucket. Both scoped keys authenticated. All eight checks passed. | The live run used 79 requests, 7,861 bytes of successful PUT payloads, and 9,551 bytes of successful GET response payloads. A fresh read-only client verified zero residual objects, versions, or markers in both rehearsal namespaces. |
| Neon | Both approved branches reached `0014_consumer_status`. The fresh install and upgrade used direct TLS owner connections and separate pooled TLS connections for the two runtime roles. | Each rehearsal compute was fixed at 0.25 CU. Free limits include 100 CU-hours, 1 GB storage and 5 GB transfer per project per month. [Neon limits](https://neon.com/docs/introduction/plans) · [Pooling](https://neon.com/docs/connect/connection-pooling) |
| Firebase | All seven live checks passed, including password reset, access isolation and test-account cleanup. Final account inventory was zero. | Firebase accepted two verification emails and one reset email. Spark advertises 1,000 verification and 150 reset emails/day. [Auth limits](https://firebase.google.com/docs/auth/limits) · [Authorized domains](https://firebase.google.com/docs/auth/faq-and-troubleshooting) |
| Render and Vercel | Existing deployment checks are recorded above. | Candidate hosted measurements remain a Phase 5C gate. [Render Free](https://render.com/docs/free) · [Vercel Hobby](https://vercel.com/docs/plans/hobby) |
| GitHub | The authenticated repository owner session verified visibility, variable state, and secret names. Account usage still needs a redacted billing summary. | Standard hosted Linux runners are free for this public repository. Keep hosted dispatch and schedule changes for separate authorization. [Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions) |

## Groq pilot and independent review

The local `phase3b-groq.json` records three `openai/gpt-oss-120b` requests. All three returned HTTP 200 at Groq and FastAPI, with no recorded transport error or rate-limit response. All three questions were answerable CISA cases. The pilot yields no evidence about live abstention.

| Case | Groq latency | End-to-end latency | Input / output tokens | Preliminary evidence review |
| --- | ---: | ---: | ---: | --- |
| CISA Q01, two playbooks | 1,421.0 ms | 2,020.7 ms | 2,314 / 210 | Both playbooks named. Two citations point to pages 1–3. |
| CISA Q02, lifecycle phases | 866.9 ms | 1,033.9 ms | 2,651 / 199 | All five phases named. Citation points to pages 4–5. |
| CISA Q03, executive order | 1,225.0 ms | 1,494.4 ms | 2,441 / 208 | Correct order, 14028. The answer omits Section 6 and simplifies the source's direction to DHS via CISA. Citation points to pages 1–3. |

Total usage was **7,406 input and 617 output tokens**. All four citation occurrences matched authorized evidence sent to the provider and the pinned CISA chunk, page range and collection. The preliminary read found all core answers correct and two complete against the worksheet. Independent human review remains pending.

Hand off the local JSON and a copy of the [79-case worksheet](phase3b-review.csv) joined by `case_id`. Have a reviewer score correctness, entailment, completeness, unsupported claims, abstention and false rejection against the cited pages. Mark missing or undecidable cases and keep review judgments separate from mechanical checks. The 32 historical SEBI rows stay offline. Their pinned lexical Recall@5 is 73.2%.

The local review handoff preloads the three pilot answers and four citation references, marks pending and offline cases, and leaves all reviewer scores blank. The checked-in worksheet remains the scoring template.

The offline transport rehearsal predicted 29 calls across the 47 eligible cases. Excluding the three completed cases leaves **44 cases and approximately 26 additional completions**. If the remaining calls used the same average as the pilot, they would consume about **64,200 input and 5,350 output tokens**. The current completion cap allows at most 19,968 output tokens across 26 calls. Confirm the organization's minute and daily headroom, pace submissions against the token allowance and preserve the pinned fixture set. This estimate does not authorize another run.

The operator subsequently authorized up to 26 calls once the target project and organization had verified Free headroom. The operator confirmed the Free tier, inherited organization limits and $0 billing. Groq's published Free row for `openai/gpt-oss-120b` is 30 RPM, 1,000 RPD, 8,000 TPM and 200,000 TPD. [Groq rate limits](https://console.groq.com/docs/rate-limits)

The offline quota run matched the expected 26 outbound cases and 18 local-only cases. It reserved **88,891 daily tokens**, with at most **4,884 tokens in one minute** using one dispatch every 62 seconds. Separate minute limits, if present, must cover **4,116 input** and **768 output tokens**. The guard reserves before dispatch and uses the provider's rate-limit and usage responses to tighten its limits or stop. Its focused suite passed **19 tests**. The subsequent guarded run used the approved non-production key. See the checkpoint for measured consumption. [Guarded evaluation](evaluation.md#opt-in-groq-evaluation)

## Authenticated provider results and remaining access

| Provider | Verified on November 29, 2026 | Remaining gate |
| --- | --- | --- |
| Render | The operator reported a successful manual deployment of `9773acd` at **3:43 PM IST on November 29, 2026**, with HTTP 200 health checks and **Auto Deploy OFF**. An earlier authenticated inspection matched the saved service `DATABASE_URL` to `ep-frosty-water-a1fhdxsf-pooler.ap-southeast-1.aws.neon.tech` / `neondb` on Neon’s `production` branch. The deployment and environment APIs expose no applied configuration version, and the workspace audit endpoint returned HTTP 400 with a plan restriction. | The running database target remains independently unverified. Runtime shell access is unavailable on Free. [Render environment settings](https://render.com/docs/configure-environment-variables) · [Audit logs](https://render.com/docs/audit-logs) · [Free services](https://render.com/docs/free) |
| Neon production | Read-only MCP catalog queries verified PostgreSQL 18.7, Alembic `0012_generalize_document_model`, `uuid-ossp` 1.1, `pgcrypto` 1.4 and `vector` 0.8.6. Separate read-only logins for `sebi_api` and `sebi_worker` verified the intended role memberships and denial of migration-ledger access. | The archived `phase7-disposable` branch remained archived. All rehearsal writes used the separate approved project. |
| Neon Free capacity | The authenticated organization admin saw two existing projects. The provider caps are 1 GB per project and 20 GB per account. The visible branches reported 102,580,224 logical bytes in total before provisioning, an upper bound on current billable branch data under the published storage rules. The existing Citenza project reported 3.402 CU-hours and 4.71 MB egress for the period. | The detailed consumption-history endpoint returned HTTP 403 on Free. Exact billed storage remains unreported by that endpoint. [Neon Free limits and storage rules](https://neon.com/docs/introduction/plans) |
| Firebase | Official CLI authenticated through the browser. `document-rag-e6cb8` is active with one web app, no linked billing account and billing disabled. The Render setting and deployed Vercel bundle identify the same project. Email/password, verification and reset templates were present. No federated provider was enabled in the returned list. Authorized domains include the deployed frontend and `localhost`. The operator confirmed four Google Cloud project slots under **No organization**. | The disposable setup and rehearsal are recorded below. |
| Backblaze B2 | Earlier Native and S3 reads established privacy, versioning `Enabled`, and no lifecycle rules on the staging bucket. The cached staging authorization was scoped to that bucket. The operator supplied separate keys and confirmed Object Lock was disabled on the disposable bucket. | All write and delete operations in this rehearsal targeted the disposable bucket. Account-level post-run billing data remains unavailable to the scoped keys. [B2 caps](https://www.backblaze.com/docs/cloud-storage-data-caps-and-alerts) · [Key capabilities](https://www.backblaze.com/docs/cloud-storage-application-key-capabilities) |

## Approved disposable rehearsals

| Provider | Target and result | Next action |
| --- | --- | --- |
| Neon fresh | The separate Free project `citenza-phase5b-rehearsal` and `phase5b-fresh` were created. The empty branch passed role bootstrap and all 14 unmodified Alembic revisions to `0014_consumer_status` in 22.67 seconds. Database size was 9,248,768 bytes. | Migration and pooled-role checks passed. |
| Neon upgrade | `phase5b-upgrade` was branched from the separate project’s empty root. It reached `0012_generalize_document_model`, accepted a synthetic workspace, and applied `0013_private_erasure` and `0014_consumer_status` in 5.72 seconds. The workspace survived. Database size was 9,199,616 bytes. | Both branches reported PostgreSQL 18.7, `uuid-ossp` 1.1, `pgcrypto` 1.4 and `vector` 0.8.7. Both pooled roles passed the expected grants and denied ledger updates, unrestricted deletes, and public schema creation. |
| Neon lifecycle | On `phase5b-fresh`, separate pooled API and worker connections verified workspace-scoped repository reads, durable upload registration, correct, invalid and stale claim tokens, erasure transaction rollback, revoked identity rejection, retry after worker restart, and preservation of an unrelated document and object. The object fixture used local storage. | The separate live B2 result is recorded below. |
| Neon final resource usage | All three endpoints were `idle` with no pending state. Each uses fixed 0.25 CU and the Free plan’s default five-minute idle suspension. The complete operation history recorded three completed start/suspend cycles totaling 1,586 seconds, or approximately **0.110 CU-hours** at that setting. Logical branch sizes were 33,693,696 bytes for `phase5b-fresh`, 33,529,856 bytes for `phase5b-upgrade`, and 32,014,336 bytes for `main`. | The project API still returned zero for metered compute, transfer, and storage. The estimate uses operation timestamps and the sizes are logical branch sizes. The endpoints stayed idle and both branches were retained as rehearsal evidence. |
| Backblaze B2 | **8/8 passed** in `citenza-phase5b-verify-20261129`. The erasure receipt reached `complete` on attempt three. Independent listings verified zero remaining current objects, versions, or delete markers after cleanup. | The disposable container and local encrypted credential handoff were removed. The operator reported a 24-hour expiry for the two scoped keys. |
| Firebase | Firebase CLI created `citenza-phase5b-auth-20261129` under **No organization** and registered one web app named **Citenza Phase 5B Local**. The Cloud Billing API confirmed billing was disabled and unlinked. The Auth API confirmed `FIREBASE_AUTH`, email/password enabled, `localhost` authorized, both email templates present, and that the web SDK configuration matched the test project. | **7/7 live checks passed.** Both controlled accounts were deleted and the final inventory was zero. [Spark billing behavior](https://docs.cloud.google.com/billing/docs/how-to/modify-project) |

## Disposable rehearsal acceptance checks

### Firebase live authentication rehearsal

The local and remote checkpoints showed zero accounts and zero sends before the rehearsal resumed. The scoped Firebase lookup found no account collisions for the two controlled addresses. The backend checks used genuine Firebase ID tokens from the disposable Spark project against Citenza’s auth and workspace routes with an isolated local SQLite database.

| Requested live check | Actual result |
|---|---|
| 1. Registration | **Passed.** Two distinct test accounts registered through Firebase email/password sign-up. |
| 2. Email verification | **Passed.** Firebase accepted two verification emails. Both accounts subsequently reported `emailVerified=true`. |
| 3. Login and token validation | **Passed.** Both accounts signed in. Their verified Firebase ID tokens returned HTTP 200 from `/api/v1/auth/me`. |
| 4. Invalid and unverified tokens | **Passed.** Both genuine unverified tokens returned HTTP 403. A malformed token returned HTTP 401. |
| 5. Account and tenant isolation | **Passed.** Each account owned a distinct workspace and its workspace list contained only that workspace. Own-workspace reads returned HTTP 200 in both directions. Cross-workspace reads returned HTTP 404 in both directions. |
| 6. Password reset and new login | **Passed.** Firebase accepted one reset email. The action link reset the first account’s password. Firebase rejected the former password and accepted the replacement for the same account. |
| 7. Test account cleanup | **Passed.** Both accounts created by this run were deleted. Exact-ID lookups returned no matching accounts, and the final project-wide inventory returned zero. |

An independent post-run read confirmed zero Firebase accounts and billing still disabled with no linked account. The live run tested backend tenant enforcement. Frontend account-switch cache behavior was outside this Firebase run.

**B2 pre-write verification, 2026-11-29.** The operator reported 19 MB of 10 GB stored, 0 of 1 GB downloaded that day, 0 of 2,500 Class B transactions, 3 of 2,500 Class C transactions and $0 in current charges. Both rehearsal keys authenticated to the Native API and were restricted to `citenza-phase5b-verify-20261129`. The cleanup key has file write and delete capabilities. The read-only key has file list and read capabilities and lacks file write and delete capabilities. The bucket API returned `allPrivate` and an empty lifecycle-rule list. The operator confirmed **Object Lock Disabled** on the disposable bucket before the first upload.

Both keys independently resolved bucket ID `9161fb82dd5d2e64a8240b10` and the configured endpoint `https://s3.eu-central-003.backblazeb2.com`. Neither has a filename-prefix restriction. S3 reported versioning enabled for both. The cleanup key also has bucket-configuration write permissions within this bucket. Neither key has `readBucketRetentions`. Native withheld the Object Lock value and S3 returned `AccessDenied` to both Object Lock reads.

### B2 rehearsal results and resource use

Run `d0a175f6e104` completed in **49.31 seconds**. It used Citenza’s B2 adapter and restricted `sebi_api` and `sebi_worker` roles on a disposable local PostgreSQL 17 container. The successful run received responses to **79 requests**. The earlier preflight used 12 requests, and an initial local fixture setup attempt used two authorization requests before it stopped ahead of any B2 write.

| Operation | Requests in completed run |
|---|---:|
| Native authorization | 2 |
| S3 PUT / GET / HEAD | 10 / 18 / 12 |
| S3 version listings / current-object listings | 22 / 9 |
| S3 object-name deletes / multiversion deletion batches | 1 / 5 |

Successful PUTs totaled **7,861 payload bytes**. Successful GETs reported **9,551 payload bytes** in `Content-Length`. The rehearsal stayed within its planned limit of 10 MiB and 150 requests. These are client-side observations. Account-level Class B/C deltas and charges after the run were unavailable to the disposable keys.

| Requested live check | Actual result |
|---|---|
| 1. Synthetic upload and download | **Passed.** The 850-byte initial PDF matched byte-for-byte after downloading with the read-only key. |
| 2. Multiple object versions | **Passed.** Both historical version IDs returned the expected PDF checksums. |
| 3. Delete marker handling | **Passed.** B2 returned HTTP 204 and a version ID for the marker. The current GET returned 404 while concealed. A new current PDF was readable and retained two historical versions and the marker. |
| 4. Unauthorized deletion | **Passed.** The read-only key received HTTP 200 with four per-item `AccessDenied` responses. All target versions and the marker remained, and the erasure receipt was `retry` after attempt one. |
| 5. Physical erasure | **Passed.** Three document versions, one marker and six snapshot object versions were removed. A separate client verified absence from current-object and version listings. The revoked snapshot had no readable active pointer. |
| 6. Failure recovery and retry | **Passed.** A deliberate interruption followed one successful version deletion. Three target entries remained and the receipt stayed `retry` after attempt two. A restarted worker verified erasure and recorded `complete` on attempt three. |
| 7. Unrelated object preservation | **Passed.** The adjacent 822-byte control object remained readable and byte-identical after the target erase. |
| 8. Final cleanup | **Passed.** After removing the control, an independent read-only client returned **0 current objects, 0 historical versions and 0 delete markers** across the rehearsal upload and snapshot namespaces. The local Docker fixture was removed. |

The restricted worker also published one snapshot containing one document and one chunk. An empty-cache lexical retrieval returned the expected document, page 1 and SHA-256 provenance. The PDF downloaded through the read-only adapter matched the current bytes.

The upload namespace was `uploads/c2de36ca-0ea4-43f6-a3d0-48feffae0fbc/phase5b-b2-d0a175f6e104/`, with the exact filenames `fixture-d0a175f6e104.pdf` and `fixture-d0a175f6e104.pdf.control`. Snapshot objects used `indexes/phase5b-b2-d0a175f6e104/`.

| Target entry | B2 version ID |
|---|---|
| First PDF | `4_z9161fb82dd5d2e64a8240b10_f1089179e834faa4f_d20261129_m110151_c003_v0312049_t0009_u01795950111276` |
| Second PDF | `4_z9161fb82dd5d2e64a8240b10_f106ce918a18eed19_d20261129_m110153_c003_v0312034_t0019_u01795950113898` |
| Delete marker | `4_z9161fb82dd5d2e64a8240b10_f4478f753877c131c_d20261129_m110156_c003_v7007000_t0000_u01795950116467` |
| Final PDF | `4_z9161fb82dd5d2e64a8240b10_f1190317bfaf9163e_d20261129_m110157_c003_v0312047_t0040_u01795950117158` |

### Acceptance procedures

- **B2:** Upload a synthetic PDF in a unique test workspace, verify byte-for-byte authorized download, publish a test snapshot and hydrate from an empty cache. Create two historical versions, a delete marker and a new current version of one exact key. Record keys, version IDs and receipt states. Revoke access, run cleanup with the deny key and check retryable status. Resume using the scoped delete key. A fresh client must find no targeted keys or markers via `ListObjectsV2` and `ListObjectVersions` and must retrieve the unaffected control. Erase the control only after verifying preservation.
- **Neon:** Confirm owner and approved branch/database, run `scripts/bootstrap_neon_roles.sql`, check `uuid-ossp`, `pgcrypto` and `vector`, then time `python -m alembic upgrade head` through `0014_consumer_status` in each rehearsal database. Verify runtime roles from separate pooled connections, including denied owner DDL and restricted ledger writes. Exercise four-connection API and worker pools with zero overflow, the sequential sweeper, durable registration and erasure, worker claim and recovery, cross-workspace denial and snapshot metadata. Record migrations and observed connections without connection strings.
- **Firebase:** Verify sign-up, inbox verification, sign-in, token acceptance by FastAPI, rejected expired or invalid tokens and workspace role. Reset one password and verify old/new sign-in behavior. Sign out and switch test accounts, checking that the previous workspace, history and evidence are cleared. Record delivery and redirect limitations.
- **Hosting:** Check the deployed Git SHAs first. Inspect env variable names, exact HTTPS origin, CORS, free-plan allocation, `/health`, `/ready`, and bounded sanitized build and runtime logs. Compare preflight from the approved frontend origin and an unrelated one. The repository supports a root Vercel config using `frontend/dist` and a `frontend`-root config using `dist`. Confirm the deployed project uses the matching commands.

## Actions budget and local accessibility

Hosted `main` at `9773acd` still has a 15-minute schedule and ten-job cap. The repository variable list was empty, so `ENABLE_SCHEDULED_WORKER` is unset. The latest scheduled run was skipped, and the previous successful manual worker job took 137 seconds. The authenticated secret-name list contains `DATABASE_URL`, `WORKER_DATABASE_URL`, `STORAGE_PROVIDER` and all five candidate `S3_*` names. **The candidate's `SWEEPER_DATABASE_URL` is absent.** Account-level billing was unavailable from the existing session. Use the owner's Billing & licensing usage view for the Actions summary. [Hosted worker](https://github.com/devgouravmax123/sebi-circular-rag-assistant/blob/main/.github/workflows/scheduled-ingestion-worker.yml) · [Manual job](https://github.com/devgouravmax123/sebi-circular-rag-assistant/actions/runs/44095533262)

After approval to configure the repository secret, load the target's restricted `sebi_api` TLS DSN into the local `SWEEPER_DATABASE_URL` environment variable and run the following with an authorized GitHub CLI. Validate the identity and target beforehand. Keep `ENABLE_SCHEDULED_WORKER` unset. [GitHub secret setup](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets)

Before setting this secret, confirm privately that the DSN uses the expected pooled production endpoint, `neondb`, the `sebi_api` login and TLS. Check the actual login over that connection for `app_user` membership and absence of worker, owner and bypass-RLS privileges. Scope the secret to the sweeper step's `DATABASE_URL`. The queue preflight and worker continue to use `WORKER_DATABASE_URL` with `sebi_worker`. The prewarm run skips the sweeper and queue check. During the bounded ordinary run, verify the sweeper completes, restricted worker work succeeds and synthetic deletion receipts settle. Check the operations ledger and Free usage before activating the schedule.

```powershell
if (-not $env:SWEEPER_DATABASE_URL) { throw 'Load the approved sweeper DSN from the secret store.' }
@'
import os
import subprocess

subprocess.run(
    ['gh', 'secret', 'set', 'SWEEPER_DATABASE_URL', '--repo', 'devgouravmax123/sebi-circular-rag-assistant'],
    input=os.environ['SWEEPER_DATABASE_URL'].encode('utf-8'),
    check=True,
)
'@ | python -
```

The candidate workflow runs at minute 17 every four hours on the default branch when enabled, with one active consumer and no active-run cancellation. It allows five jobs, stops claiming by 250 seconds, and sends TERM at 300 seconds with a ten-second grace period. An ordinary job caps at nine minutes. Prewarm has a 16-minute cap and skips database steps. Cache keys cover the lean and CPU dependency locks and the pinned model. Sweeper and worker receive distinct database credentials. Only queue check and worker steps receive B2 credentials. Interrupted claims and erasure receipts are recovered in subsequent runs.

At 180 or 186 monthly runs, half idle at one minute and half busy at five minutes gives 540–558 minutes. At the nine-minute cap this rises to 1,620–1,674. Reserving one prewarm and one ordinary manual run gives a 31-day high estimate of 1,699 minutes, leaving 301 of the advertised private GitHub Free 2,000 minutes before other workloads and overhead. Public standard-runner jobs have a different allowance. Confirm account usage and cold/warm timings in Phase 5C. [Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions)

The free-tier profile assumes personal or demo use with idle wake delays and scheduled ingestion. Render recommends paid compute for production applications, and Vercel restricts Hobby to personal, non-commercial use. Confirm the intended release fits the plan limits before rollout. [Render Free](https://render.com/docs/free) · [Vercel Hobby](https://vercel.com/docs/plans/hobby)

Local Chromium checks exercised keyboard navigation, modal names and focus restoration, citation and PDF preview, form errors, queue, processing and publication live regions, light and dark contrast, and reduced motion. Forced-colors checks confirmed reflow at 320 px and a 2 px keyboard focus outline.

### Spoken accessibility observations

On November 29, 2026, the operator listened to Windows Narrator 10.0.26100.10075 in Chrome 158.0.8127.37 using the candidate frontend with local fixture responses.

| Test | Operator observation | Result |
| --- | --- | --- |
| 1. Skip to content | Narrator said “Skip to content, link” after Tab and announced the main content after Enter. | Passed |
| 2. Sign-in dialog, error and focus return | Narrator said “Sign In to Workspace” on opening and “Invalid credentials” after submission. Escape closed the dialog and Narrator announced the header’s Sign In button as focus returned. The operator reported no missing or duplicate announcements or unexpected focus. | Passed |
| A. Citation navigation and PDF preview | The operator opted to defer listening for the citation control, sources landmark, cited page information and return focus. | Deferred |
| B. Upload status | The operator opted to defer listening for validation, queue, processing and publication announcements. | Deferred |
| C. Delete dialog keyboard focus | The operator opted to defer listening for the dialog title, focus cycle and Escape focus return. | Deferred |

The initial-release accessibility criterion is the 20 completed automated browser checks and the two observed Narrator passes. A, B and C are outside the initial-release listening requirement at the operator's explicit direction. They carry no spoken pass result.

## Ordered Phase 5C rollout

1. Record the accepted answer-quality limitations and independent-review waiver. Confirm the corpus-free build, provider headroom, release SHA, operator roles and the prior Git and rollout approval. Pause automatic deploys and worker dispatch before any authorized push.
2. Stage only the manifest paths, inspect the staged diff, and commit and push the authorized release branch. Keep production automation paused. Run candidate smoke on approved disposable resources where available.
3. In the approved window, deploy the candidate in operator-only maintenance mode after approving the deployment and secret changes. Confirm application traffic is gated, worker dispatch is paused, and the running database target is verified. Record deployed SHAs, schema revision, queue and erasure counts. Verify a coordinated Neon/B2 recovery point covering pending erasure, reservations and revocations. Confirm the previous application revision can run against the migrated schema or prepare a forward recovery.
4. Under separate migration approval, migrate over direct TLS owner access and verify `0014_consumer_status` and restricted grants. Check the gated lexical API for liveness, readiness, database identity, resources and CORS. Promote the approved frontend after checking its build origin.
5. Run approved hosted smoke with disposable accounts, including upload, restricted worker claim, cited query, PDF preview, tenant denial, erasure and empty-cache restart. Review the operations ledger, backlog and measured budget. After sign-off, redeploy without the gate, repeat critical checks, and enable the schedule with approval. If a gate fails, pause writes and dispatch and restore only a compatible app revision or use an approved forward fix. [Deployment runbook](deployment-runbook.md)

### Scope of the consolidated production approval

The owner approved all five steps on November 29, 2026, accepted the quality limitations and waived the independent human review requirement for this release. The approval covers zero additional Groq calls and uses the existing free services. Verify the corpus-free delivery before reopening public writes. The tagged runtime check and coordinated recovery point take place inside the authorized maintenance window and must succeed before migration. Stop on a critical security, identity, recovery, migration or production verification failure.

1. Use base `9773acdd91e12187e27aade675143c39157f81ea` and the 145 manifest paths for one commit titled `Prepare Citenza release`. Compare the working files against the local inventory before staging. Confirm the staged file list and patch, then record the new SHA. Push that SHA to `release/citenza` and promote the same SHA to `main` on `devgouravmax123/sebi-circular-rag-assistant` when the provider Git build policies are controlled. Keep the scheduled worker disabled.
2. Deploy the exact SHA to the existing Render Free service `sebi-circular-rag-assistant` with the documented profile, a temporary maintenance token and a private database application name. Verify liveness and gated routes. Drain the prior instance and confirm that no worker is active. The candidate's readiness probe can report 503 on schema 0012. Establish tagged branch identity before migration and stop if the tag cannot be observed.
3. With writes and the worker paused, record the previous deployment IDs and pending reservations, revocations and erasures. Take a direct-TLS custom-format database dump, verify its catalog and digest, and record the corresponding B2 object versions and active snapshot pointers. Hold migration if the recovery point cannot be recovered within the available scope. Migrate production `neondb` from `0012_generalize_document_model` through `0013_private_erasure` to `0014_consumer_status` with the direct owner connection. Recheck readiness, restricted grants, and B2-backed retrieval on the gated service.
4. Promote the same SHA on the existing Vercel Hobby project `sebi-circular-rag-assistant`. Verify the deployed API origin and matching Firebase project. Set the GitHub secret `SWEEPER_DATABASE_URL` to the pooled TLS production `sebi_api` DSN using the private secret channel. Leave `WORKER_DATABASE_URL` scoped to `sebi_worker`. Dispatch one model-prewarm run and one bounded ordinary run. Use disposable accounts and synthetic PDFs for the hosted smoke and verify cleanup. Any additional live inference requires its own explicit request and token cap within verified Free headroom.
5. After hosted checks pass, redeploy the same Render SHA with the maintenance token removed, repeat the critical probes and identity check, and set `ENABLE_SCHEDULED_WORKER=true` for the four-hour schedule. Stop on gate, identity, migration, tenant isolation, erasure or budget failures. Keep writes and dispatch paused during recovery. Use a compatible prior app pair only after confirming its database and storage behavior. Otherwise apply an approved forward fix. Preserve durable erasure and reservation records and seek separate approval for any destructive restore or credential revocation. [Recovery procedure](deployment-runbook.md)
