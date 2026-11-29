"""Verify the immutable SEBI gold questions and snapshot from local repository history."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess

from evaluation.stage_d_dataset import validate_sebi_record


ROOT = Path(__file__).resolve().parents[1]
COMMIT = "8840ae31df9b139a89f49e0cc468e0ca4328f781"
SNAPSHOT = "snap_20261011_104512_23a014"
COLLECTION = "sebi_cscrf"
_ARCHIVE_PARENT = f"data/indexes/snapshots/{SNAPSHOT}"
_ARTIFACTS = {
    "labels": ("evaluation/data/gold_evaluation_dataset.json", "bd95ed387f1d4444cedea7ee40e7c7edbefa01b43c793890ce711cc49b42f540"),
    "manifest": (f"{_ARCHIVE_PARENT}/manifest.json", "9f5bc64e3875652a95538ae7c07bea4e0d76eb5e62e4aa99fdcd320e1ae164c3"),
    "chunks": (f"{_ARCHIVE_PARENT}/chunks.json", "5694375765e7832ea710317aea5ccb258a07d4f74c0d894a2734aecd7d698286"),
    "documents": (f"{_ARCHIVE_PARENT}/documents.json", "0a40210063382a70c188a32275f48eea59ce69543fe967c6def16f8a707e8f84"),
}


def _read_archive():
    out = {}
    for name, (path, expected_sha) in _ARTIFACTS.items():
        result = subprocess.run(["git", "show", f"{COMMIT}:{path}"], cwd=ROOT, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, check=False,
                                env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_OPTIONAL_LOCKS": "0"})
        if result.returncode or hashlib.sha256(result.stdout).hexdigest() != expected_sha:
            raise ValueError(f"Local SEBI archive unavailable or mismatched for {name} at {COMMIT}")
        out[name] = result.stdout
    return out


def verify_pin(archive=None):
    archive = _read_archive() if archive is None else archive
    for name, (_, known_sha) in _ARTIFACTS.items():
        if hashlib.sha256(archive[name]).hexdigest() != known_sha:
            raise ValueError(f"SEBI artifact checksum mismatch for {name}")
    manifest = json.loads(archive["manifest"])
    documents = json.loads(archive["documents"])
    chunks = json.loads(archive["chunks"])
    those_chunks = {chunk["chunk_id"]: chunk for chunk in chunks}
    if (manifest["snapshot_id"] != SNAPSHOT or len(documents) != 5 or len(chunks) != 168
            or len(those_chunks) != len(chunks) or set(documents) != set(manifest["document_ids"])
            or set(those_chunks) != set(manifest["chunk_ids"]) or any(
                doc_id != entry["document_id"] or not doc_id.startswith(COLLECTION + "_")
                or entry["sha256"] != manifest["document_versions"].get(doc_id)
                or entry.get("collection_id") not in (None, COLLECTION) for doc_id, entry in documents.items()
            ) or any(chunk["document_id"] not in documents or chunk["page_end"] < chunk["page_start"]
                     or chunk.get("collection_id") not in (None, COLLECTION) for chunk in chunks)):
        raise ValueError("SEBI archived snapshot has inconsistent document or chunk provenance")
    for name in ("chunks", "documents"):
        normalized = archive[name].replace(b"\r\n", b"\n")
        digests = {hashlib.sha256(data).hexdigest() for data in (normalized, normalized.replace(b"\n", b"\r\n"))}
        if manifest["artifact_checksums"][name + ".json"] not in digests:
            raise ValueError(f"SEBI legacy manifest checksum mismatch for {name}")

    rows = [validate_sebi_record(raw, _ARTIFACTS["labels"][0]) for raw in json.loads(archive["labels"])["queries"]]
    if len(rows) != 32 or len({row.query_id for row in rows}) != len(rows):
        raise ValueError("Expected all 32 unique historical SEBI gold questions")
    verified_links = 0
    for row in rows:
        if set(row.expected_document_ids) - documents.keys() or set(row.expected_chunk_ids) - those_chunks.keys():
            raise ValueError(f"SEBI gold reference does not resolve for {row.query_id}")
        for item in row.sebi_payload.evidence_items:
            chunk = those_chunks.get(item["chunk_id"])
            if (chunk is None or chunk["document_id"] != item["document_id"]
                    or not chunk["page_start"] <= item["pdf_page"] <= chunk["page_end"]
                    or " ".join(item["verbatim_excerpt"].split()) not in " ".join(chunk["text"].split())):
                raise ValueError(f"SEBI gold quote does not resolve verbatim to its pinned page for {row.query_id}")
            verified_links += 1
    report = {"source_commit": COMMIT, "snapshot": SNAPSHOT, "documents": len(documents), "chunks": len(chunks),
              "questions": len(rows), "answerable": sum(row.normalized_outcome.value == "ANSWERABLE" for row in rows),
              "verified_gold_quotes": verified_links}
    return report, rows, documents, chunks


def run_lexical(rows, documents, chunks):
    from app.retrieval.bm25 import BM25Index
    from app.retrieval.service import RetrievalService
    from app.schemas.document import ChunkRecord, DocumentRecord
    from evaluation.phase3_quality import ranking_metrics

    # This overlay labels legacy records for evaluation only. It never enters the served collection catalog.
    index = BM25Index().build_from_chunks([ChunkRecord(**{**c, "collection_id": COLLECTION}) for c in chunks],
        {key: DocumentRecord(**{**row, "collection_id": COLLECTION}) for key, row in documents.items()})
    rates = []
    for row in rows:
        if row.normalized_outcome.value == "ANSWERABLE" and row.expected_chunk_ids:
            results = index.search(RetrievalService.preprocess_query(row.query_text), top_k=10, raw_query=row.query_text).results
            rates.append(ranking_metrics(results, {"chunks": row.expected_chunk_ids,
                                                    "documents": row.expected_document_ids, "pages": row.expected_pages}))
    return {"chunk_labeled_questions": len(rates), "recall_at_5": statistics.mean(row["recall"][5] for row in rates),
            "recall_at_10": statistics.mean(row["recall"][10] for row in rates),
            "mrr_at_10": statistics.mean(row["mrr10"] for row in rates)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lexical", action="store_true", help="Also measure offline lexical retrieval of verified chunks.")
    args = parser.parse_args()
    report, rows, documents, chunks = verify_pin()
    if args.lexical:
        os.environ.setdefault("APP_ENV", "test")
        report["lexical"] = run_lexical(rows, documents, chunks)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
