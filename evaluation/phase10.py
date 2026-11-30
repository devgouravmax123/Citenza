"""Compose the Citenza offline benchmarks and optionally check release receipts."""
from argparse import ArgumentParser
import csv
from difflib import SequenceMatcher
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "evaluation" / "data"
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]
os.environ.update(APP_ENV="test", PYTHON_DOTENV_DISABLED="1", STORAGE_PROVIDER="local", SYNTHESIS_PROVIDER="mock",
                  HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", RETRIEVAL_MODE="lexical_only",
                  RETRIEVAL_STRATEGY="stable", MAX_SYNTHESIS_EVIDENCE_CHUNKS="3")
for name in ("DATABASE_URL", "DIRECT_DATABASE_URL", "WORKER_DATABASE_URL", "MIGRATION_DATABASE_URL",
             "GROQ_API_KEY", "GEMINI_API_KEY", "INGESTION_DISPATCH_TOKEN"):
    os.environ.pop(name, None)

from evaluation import phase6_benchmark as ranking
from evaluation import phase8_research as research


VARIANTS = ("baseline", "expanded_lexical", "ranked_lexical", "neighbors_only", "adaptive_lexical",
            "compact_hybrid", "compact_dense", "adaptive_compact")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def normalize(value):
    return re.sub(r"\W+", " ", value.casefold()).strip()


def validate_labels(payload):
    splits = payload["splits"]
    ids = set()
    for corpus in splits.values():
        for case in corpus["cases"]:
            assert case["id"] not in ids, "case IDs must be unique"
            ids.add(case["id"])
            assert len(case["gold"]) == len(case["passages"])
            for (doc, page), passage in zip(case["gold"], case["passages"], strict=True):
                assert passage in corpus["documents"][doc][page - 1], case["id"]
                assert case.get("document", doc) == doc, case["id"]
    for left, right in (
        ([row["question"] for row in splits["development"]["cases"]], [row["question"] for row in splits["held_out"]["cases"]]),
        ([" ".join(pages) for pages in splits["development"]["documents"].values()],
         [" ".join(pages) for pages in splits["held_out"]["documents"].values()]),
    ):
        assert all(SequenceMatcher(None, normalize(a), normalize(b)).ratio() < .80 for a in left for b in right)


def measure_ranking(payload):
    report = {}
    for split, fixture in payload["splits"].items():
        gen, cases = ranking.synthetic(split, fixture)
        legacy, _ = ranking.synthetic(split, fixture, structure_version=0)
        results = {}
        for variant in (*VARIANTS, "legacy_structure"):
            generation, selected = (legacy, "baseline") if variant == "legacy_structure" else (gen, variant)
            rows, latency = ranking.evaluate(generation, cases, selected, 4)
            misses = [row["id"] for row in rows if row["answerable"] and row["rank"]["recall@3"] < 1]
            results[variant] = ranking.summarize(rows, latency) | {"incomplete_at_3": misses}
        report[split] = results
    return report


def summarize_research():
    result = {}
    for split in ("development", "held_out"):
        rows = research.evaluate(split)
        result[split] = {"cases": len(rows), "passed": sum(row["pass"] for row in rows),
                         "citation_references": sum(row["citations"] for row in rows),
                         "invalid_citation_cases": sum(not row["valid_citations"] for row in rows),
                         "provider_requests": sum(row["provider_requests"] for row in rows),
                         "failures": [row["case"] for row in rows if not row["pass"]]}
    return result


def summarize_extraction(receipt):
    report = {"peak_parser_rss_mib": receipt.get("peak_parser_rss_mib")}
    for split in ("development", "held_out"):
        phases = {}
        for lane in ("legacy_pdf", "structured"):
            rows = list(receipt[split][lane].values())
            phases[lane] = {"targets": [sum(row["extracted_targets"] for row in rows), sum(row["expected_targets"] for row in rows)],
                            "locators": [sum(row["locator_correct"] for row in rows), len(rows)],
                            "recall_at_3": [sum(row["recall_at_3"] for row in rows), len(rows)],
                            "processing_ms_max": max(row["processing_ms"] for row in rows),
                            "chunk_json_bytes": sum(row["chunk_json_bytes"] for row in rows),
                            "specialized": {key: value for row in rows for key, value in row.items()
                                            if key in {"reading_order_correct", "cer", "wer", "image_caption_associated", "table_heading_association"}}}
        phases["invalid_inputs_rejected"] = all(receipt[split][key]["rejected"] for key in ("corrupt.pdf", "unsupported.exe"))
        report[split] = phases
    return report


def as_safe_cell(value):
    value = str(value or "")
    visible = value.lstrip(" \t\r\n\u200b\ufeff")
    return "'" + value if visible.startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")) else value


def write_answer_review(output, payload):
    from evaluation.phase3_quality import canonical_cases, evaluate_mock_api, evidence_hits

    generations, cases, _ = canonical_cases()
    rows = []
    result = evaluate_mock_api(cases, rows)
    destinations = {row["id"]: row for row in cases}
    header = ["case_id", "label_origin", "question", "expected_answer_or_key_facts", "status", "answer", "claim",
              "source_locations_and_exact_excerpts", "gold_passages_and_locators", "material_qualifier",
              "reviewer", "claim_entailment", "question_correctness", "question_completeness", "notes"]
    with (output / "source-review.csv").open("x", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(header)
        for row in rows:
            case = destinations[row["case_id"]]
            chunks = generations[case["collection"]].chunks
            gold = "\n".join(f"{item.document_id} p. {item.page_start}: {item.text}" for item in chunks
                             if evidence_hits(item, case["labels"]))
            excerpts = {item["source_chunk_id"]: item for item in row["excerpts"]}
            for claim_index, claim in enumerate(row["claims"] or [None]):
                cited = ([excerpts[item["source_chunk_id"]] for item in claim.get("citations", [])
                          if item["source_chunk_id"] in excerpts] if claim else row["excerpts"][:3])
                source = "\n".join(f'{item["title"]} p. {item["page_start"]}: {item["excerpt_text"]}' for item in cited)
                shared = [row["question"], "\n".join(row["expected_facts"]), row["status"], row["answer"]] if claim_index == 0 else [""] * 4
                values = [row["case_id"], "Pinned existing labels, mock answer", *shared, (claim or {}).get("claim_text"),
                          source, gold if claim_index == 0 else "", "", "", "", "", "", ""]
                writer.writerow(map(as_safe_cell, values))
        for corpus in payload["splits"].values():
            for case in corpus["cases"]:
                gold = "\n".join(f"{doc} p. {page}: {text}" for (doc, page), text in zip(case["gold"], case["passages"], strict=True))
                values = [case["id"], "Author-generated synthetic label", case["question"], case["expected"],
                          "Awaiting generation and reviewer", "", "", "", gold, case["qualifier"], "", "", "", "", ""]
                writer.writerow(map(as_safe_cell, values))
    return result


def package_version(name):
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def main():
    arguments = ArgumentParser(description=__doc__)
    arguments.add_argument("--output", type=Path, required=True, help="New directory for machine-readable measurements")
    arguments.add_argument("--extraction", type=Path, help="Raw extraction receipt from the isolated Linux worker")
    arguments.add_argument("--mock-answer-review", action="store_true", help="Evaluate the pinned 47-case suite and create a local reviewer worksheet")
    arguments.add_argument("--api-resources", type=Path, help="Phase 10 receipt with the deployed API pool settings")
    arguments.add_argument("--browser", type=Path, help="Phase 10 browser and axe receipt")
    arguments.add_argument("--retry", type=Path, help="Phase 10 registered retry browser receipt")
    args = arguments.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    fixture = DATA / "phase10_benchmark_v1.json"
    dataset = load(fixture)
    validate_labels(dataset)
    rankings = measure_ranking(dataset)
    outcomes = summarize_research()
    report = {"schema_version": 1, "dataset_sha256": hashlib.sha256(fixture.read_bytes()).hexdigest(),
              "python": sys.version.split()[0], "packages": {key: package_version(key) for key in ("fastapi", "numpy", "PyMuPDF", "sqlalchemy")},
              "configuration": {"default_retrieval": "lexical_only/stable", "synthesis": "mock", "parser": "structured_v1 (extraction receipt)",
                                "provider_requests": 0, "provider_tokens": 0},
              "ranking": rankings, "research": outcomes, "quality_gates": {
                  "gold_labels_match_sources": True,
                  "no_retrieval_scope_violations": all(row["scope_violations"] == 0 for split in rankings.values() for row in split.values()),
                  "stable_finds_all_labeled_units_at_3": rankings["held_out"]["baseline"]["metrics"]["recall@3"] == 1.0,
                  "research_fixture_and_exact_citations": all(row["passed"] == row["cases"] and row["invalid_citation_cases"] == 0 and
                                                             row["provider_requests"] == 0 for row in outcomes.values()),
              }}
    if args.extraction:
        report["extraction"] = summarize_extraction(load(args.extraction))
        split = report["extraction"]["held_out"]
        report["quality_gates"]["extraction_fixture"] = (split["structured"]["targets"] == [18, 18] and
                                                         split["structured"]["locators"] == [13, 13] and split["invalid_inputs_rejected"])
    if args.mock_answer_review:
        report["mock_answers"] = write_answer_review(args.output, dataset)
        mock = report["mock_answers"]
        report["quality_gates"]["mock_expected_abstention_and_citation"] = (mock["tp"] == 16 and mock["fn"] == 0 and mock["fp"] <= 2 and
                                                                           mock["valid_citations"] == mock["citations"] > 0)
    if args.api_resources:
        api = load(args.api_resources)
        report["api_resources"] = api
        report["quality_gates"]["bounded_api_and_source_selects"] = (
            api["profile"] == "phase10" and api["peak_api_rss_mib"] < 512 and api["peak_pg_connections_in_use"] <= 4
            and api["revalidate"]["version_selects_per_request"] == 1
            and api["occupied_research_slot_http"] == 503 and api["ordinary_during_occupied_slot_http"] == 200
            and not api["contention"]["unexpected_status_counts"]
        )
    if args.browser:
        browser = load(args.browser)
        report["quality_gates"]["responsive_keyboard_and_axe"] = (
            browser["passed"] and set(browser["widths"]) == {320, 360, 390, 768, 1024, 1280, 1440, 1920}
            and len(browser["responsiveViews"]) == 7 and len(browser["axe"]) == 6
            and all(not state["violations"] for state in browser["axe"].values())
        )
    if args.retry:
        retry = load(args.retry)
        report["quality_gates"]["registered_ingestion_retry"] = retry["passed"] and len(retry["checks"]) == 4
    with (args.output / "evaluation.json").open("x", encoding="utf-8") as target:
        json.dump(report, target, indent=2)
    print(json.dumps(report["quality_gates"], sort_keys=True))
    return not all(report["quality_gates"].values())


if __name__ == "__main__":
    sys.exit(main())
