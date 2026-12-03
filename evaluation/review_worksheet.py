"""Generate the blank human-review worksheet for the pinned benchmark questions."""
import argparse
import csv
from pathlib import Path

from evaluation.legacy_regulatory_pin import verify_pin
from evaluation.stage_d_dataset import StageDDatasetAdapter


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    adapter = StageDDatasetAdapter()
    _, sebi, _, _ = verify_pin()
    cases = [*adapter.load_general(), *adapter.load_cisa(), *sebi]
    with args.output.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["case_id", "collection", "question", "expected_outcome", "gold_evidence", "expected_details",
                         "answer_correct_0_or_1", "all_citations_entail_0_or_1", "complete_0_or_1",
                         "unsupported_claim_count", "claims_reviewed", "reviewer", "notes"])
        for case in cases:
            references = [*case.expected_document_ids, *case.expected_chunk_ids]
            if case.expected_pages:
                references.append("PDF pages " + ", ".join(map(str, case.expected_pages)))
            writer.writerow([case.query_id, case.collection_id, case.query_text, case.normalized_outcome.value,
                             " | ".join(references), " | ".join(case.key_facts_to_preserve) or case.rationale or "",
                             "", "", "", "", "", "", ""])


if __name__ == "__main__":
    main()
