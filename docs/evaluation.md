# Citenza — Evaluation & Benchmark Methodology

> **Your documents. Verified answers.**

## 1. Overview & Evaluation Goals

Citenza's evaluation framework measures:
1. **Retrieval Precision & Recall:** Ensuring top retrieved passages contain the substantive answers to user queries across active collections (`general_synthetic`, `cisa_playbooks`, etc.).
2. **Citation Veracity & Verbatim Precision:** Ensuring that 100% of generated claims accurately reflect source text without fabrication.
3. **Controlled Abstention Reliability:** Confirming that out-of-scope, unanswerable, or adversarial queries trigger deterministic abstention without false acceptance.

---

## 2. Evaluation Datasets

The evaluation suite runs across active collections:
- **`cisa_playbooks` Evaluation Set:** 15 focused queries evaluating incident response procedures, containment guidelines, and forensic artifact preservation.
- **`general_synthetic` Evaluation Set:** 32 operational and infrastructure queries evaluating recovery point objectives (RPO), password requirements, lockout policies, rate limits, and snapshot schedules.

---

## 3. Running Automated Benchmarks

```bash
# Run Stage D benchmark runner
python -m pytest backend/tests/test_stage_d_benchmark_runner.py -v

# Run Stage D dataset adapter tests
python -m pytest backend/tests/test_stage_d_dataset_adapter.py -v

# Run citation validation benchmarks
python -m pytest backend/tests/test_collection_citation_validation.py -v
```

## Phase 3B answer reliability

The 47-question comparison uses the original pinned CISA and broad general cases, scoring rules and mock provider. The seven baseline misses returned topic-related sentences without answering the explicit question.

| Case | Missing support in baseline |
| --- | --- |
| `broad_q15` | Disaster-recovery drills appeared in the evidence. A performance-bonus percentage did not. |
| `broad_q16` | The policy established FIDO2 authentication. It gave no vendor or brand. |
| `broad_q18` | The queue specification gave manual inspection timing. It gave no PagerDuty integration. |
| `broad_q19` | Contractor credentials appeared in the policy. Criminal background screening did not. |
| `broad_q20` | The handbook gave the database engine. Neither named connection pooler appeared. |
| `broad_q28` | Separate chunks discussed password lengths and queue inspection. No evidence linked the two. |
| `broad_q29` | The worker OS and archived telemetry came from distinct topics. Neither source described OS tiering. |

Both false abstentions, `broad_q30` and `broad_q31`, retrieved the corresponding source. The existing relevance stage rejected the paraphrases before synthesis. Of 30 missing exact fact phrases, 14 were present in sent evidence and missed by mock sentence selection, 11 differed from literal source wording, three were lost before evidence reached synthesis, and two were in verified excerpts that exceeded the synthesis budget. The completeness failures include CISA lifecycle and investigative roles, multi-fact deprovisioning and telemetry questions, and paraphrased condition or scope labels. Exact phrase counts cannot determine whether an answer conveyed an equivalent fact.

General synthesis now checks explicit quantities, dates, references and scoped premises in authorized text. An explicit multipart answer may retain independently verified claims and disclose missing support. When a full excerpt exceeds the budget, synthesis can use a contiguous relevant span with its following qualifier. The narrowed evidence is also used by the claim verifier. Strict SEBI grounding continues to use its existing policy.

### Opt-in Groq evaluation

Authorize a non-production account with free quota for the selected model and permission to send the pinned public CISA and synthetic Acme excerpts. Load `GROQ_API_KEY` through your local secret store into the process environment. Run from the repository root in PowerShell.

```powershell
$env:PYTHONPATH = 'backend'
python -m evaluation.phase3b_live --live --model openai/gpt-oss-120b --max-requests 3 --timeout 10 --output phase3b-groq.json
```

Use repeatable `--case` arguments to choose specific case IDs. The evaluator uses a serial HTTP transport with zero retries and stops dispatching on HTTP 401, 403 or 429. It stores token counts, latency and the reported model when available, together with answers, citations and sent evidence. It verifies fixture hashes and evidence provenance before dispatch. The configured default uses GPT-OSS 120B. [Groq model deprecations](https://console.groq.com/docs/deprecations) · [Groq rate limits](https://console.groq.com/docs/rate-limits)

The release follow-up is authorized for at most 26 completions, subject to verified Free-tier headroom. The pilot covers CISA Q01–Q03. The 44 remaining cases include 18 local-only paths and 26 expected provider calls. Run the local-only paths first. An offline pass reserved 88,891 daily tokens for all 26 calls, with a largest reservation of 4,884 combined tokens, 4,116 prompt tokens and 768 completion tokens. These reservations include response-schema tokens and framing margin. The provider's responses determine actual consumption.

Select the non-production project in Groq Console. Confirm the Free plan, check the model's organization and project limits, and use the smaller remaining allowances. Verify the latest request and token activity after other traffic sharing the allowance has paused and the Usage view has caught up. Record the remaining counts, excluding any unrelated workload. [Billing](https://console.groq.com/settings/billing/manage) · [Limits](https://console.groq.com/settings/limits) · [Usage](https://console.groq.com/settings/organization/usage)

For the guarded run, supply a local JSON file with `plan` set to `free`, `model` set to `openai/gpt-oss-120b`, `other_traffic_paused` set to `true`, and `verified_at` set to the observed UTC timestamp in ISO 8601 format. Use integer fields `requests_remaining`, `tokens_remaining` and `tokens_per_minute`. Include `input_tokens_per_minute` and `output_tokens_per_minute` if the Console lists separate limits. Load the scoped credential locally as `NON_PRODUCTION_GROQ_API_KEY`. Keep the quota file and evaluator output outside Git.

Use `tiktoken==0.12.0` in the evaluator environment for the quota guard. The tokenizer reads OpenAI's public `o200k_base` token table. It does not send fixture text over the network. The guard reserves tokens before dispatch, spaces requests by at least 62 seconds, and stops when remaining capacity, provider headers or token usage no longer support a safe estimate. It records both reservations and actual provider usage. [GPT-OSS token format](https://developers.openai.com/cookbook/articles/openai-harmony) · [Groq rate limit headers](https://console.groq.com/docs/rate-limits)

```powershell
$env:PYTHONPATH = 'backend'
$rows = Import-Csv docs/phase3b-review.csv
$noProviderNumbers = @(15..20) + @(25..31)
$localRows = $rows | Where-Object {
  ($_.case_id -match '^broad_q(\d{2})_' -and [int]$Matches[1] -in $noProviderNumbers) -or
    $_.case_id -match '^cisa_q1[1-5]_'
}
$providerRows = $rows | Where-Object {
  ($_.case_id -match '^broad_q(\d{2})_' -and [int]$Matches[1] -notin $noProviderNumbers) -or
    $_.case_id -match '^cisa_q(?:0[4-9]|10)_'
}
if ($localRows.Count -ne 18 -or $providerRows.Count -ne 26) { throw 'Unexpected release case selection.' }
$caseArgs = @( @($localRows) + @($providerRows) | ForEach-Object { '--case'; $_.case_id } )
$quotaFile = Join-Path $env:TEMP 'citenza-groq-free-quota.json'
python -m evaluation.phase3b_live --live --model openai/gpt-oss-120b --max-requests 26 --min-interval-seconds 62 --timeout 10 --free-quota-file $quotaFile --output (Join-Path $env:TEMP 'citenza-groq-qualification.json') @caseArgs
```

Join the pilot and follow-up JSON results to a local copy of the review worksheet by `case_id`. Have a reviewer independent of the implementation score against the pinned pages, record the reviewer and any unresolved judgments, and report denominators for complete, missing and undecidable cases. Check that refusals match unanswerable cases and quantify false rejection separately. Use the offline worksheet for SEBI. Keep provider reports and completed reviewer worksheets local.

The completed pilot and follow-up consumed 29 requests and 55,545 tokens. The local release worksheet includes proposed Codex assessments and blank independent reviewer fields. The provider logs saved by the evaluator contain delivered answers and excerpts. For rejected claims, review the delivered refusal and the passages it received. The discarded draft claim and citation IDs are unavailable for a retrospective verifier trace. The evaluation used the local lexical profile with up to five sent excerpts. The Render Free profile limits synthesis to three. [Release qualification](release-qualification.md#follow-up-source-review-and-offline-diagnosis)

For CISA Q10, the expected answer must preserve that the page 3 overview describes possible usefulness of **future iterations** outside the FCEB. The cited statement gives no recommendation to use the current playbooks. The Stage D adapter corrects the legacy annotation during normalization and retains the pinned record in provenance. When reviewing the saved answer, record the dropped qualifier as an error.

### Pinned SEBI archive and semantic review

Run `python -m evaluation.legacy_regulatory_pin --lexical` with `PYTHONPATH=backend` to verify the 32 original SEBI labels and their snapshot from local Git history. This preserves the labeled historical text, pages and chunk IDs for offline evaluation. The archived dense files are unavailable, and SEBI material is excluded from the live evaluator's outbound fixture list.

To reproduce the 47-case offline baseline, set `PYTHONPATH=backend`, `APP_ENV=test`, `RETRIEVAL_MODE=lexical_only` and `SYNTHESIS_PROVIDER=mock`, then run `python -m evaluation.phase3_quality --suite canonical --split all --mock-api --output <local-report-path>`. Phase 5A reproduced BM25 Recall@5 of 96.8%, 100% abstention recall, 88.9% abstention precision and answerable coverage of 29/31. All 52 rendered citations passed the mechanical check.

The pinned SEBI archive contains five documents, 168 chunks, 32 questions and 37 verified evidence quotes. For its 28 answerable questions, lexical Recall@5 is 73.2%, Recall@10 is 89.3%, and MRR@10 is 0.555. At rank five, 19 questions retrieve all gold chunks, three retrieve part of the required evidence, and six retrieve none. All gold chunks occur in the snapshot and eight of the nine misses at rank five already have all expected source documents. Four cases still have evidence outside rank ten, covering VAPT auditor eligibility, Cloud HSM, SOC retention, and the Board governance clarification. These misses limit passage coverage for historical SEBI questions under the free lexical profile. The pinned text and labels were preserved.

Use [the review worksheet](phase3b-review.csv) to score each answer after reading its cited excerpts. Mark correctness when the answer addresses the question accurately, completeness when it covers every material part, and entailment when every cited passage supports its associated claim. Record the number of unsupported claims and claims reviewed. Leave undecidable scores blank and explain them in notes. Report those cases separately from reviewed answers. A mechanical citation check establishes identity, scope and location, while semantic scoring depends on a reviewer's evidence judgment.
