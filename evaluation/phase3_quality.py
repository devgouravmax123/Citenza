"""Offline retrieval and mock API evaluation using pinned and synthetic corpora."""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import statistics
from time import perf_counter
from types import SimpleNamespace

from evaluation.stage_d_benchmark import StageDBenchmarkRunner
from evaluation.stage_d_dataset import APPROVED_SNAPSHOT_MAPPINGS, NormalizedOutcome
from app.ingestion.chunker import TextChunker
from app.retrieval.bm25 import BM25Index
from app.retrieval.dense import DenseIndex
from app.retrieval.dense_embedder import DenseEmbedder
from app.retrieval.rrf import reciprocal_rank_fusion
from app.retrieval.service import RetrievalService, SnapshotGeneration
from app.schemas.document import DocumentRecord, PageContent


CUTOFFS = (1, 3, 5, 10)
ROOT = Path(__file__).resolve().parents[1]


def evidence_hits(result, labels):
    if labels["chunks"]:
        return {result.chunk_id} & set(labels["chunks"])
    if result.document_id not in labels["documents"]:
        return set()
    if labels["pages"]:
        return {page for page in labels["pages"] if result.page_start <= page <= result.page_end}
    return {result.document_id}


def ranking_metrics(results, labels):
    gold_count = len(labels["chunks"] or labels["pages"] or labels["documents"])
    if not gold_count:
        raise ValueError("An answerable query must label at least one evidence unit")
    seen = set()
    gains = []
    coverage = [0]
    for result in results[:10]:
        hits = evidence_hits(result, labels)
        gains.append(bool(hits - seen))
        seen.update(hits)
        coverage.append(len(seen))
    rr = next((1 / rank for rank, hit in enumerate(gains, 1) if hit), 0.0)
    ideal_dcg = sum(1 / math.log2(rank + 1) for rank in range(1, min(10, gold_count) + 1))
    return {
        "recall": {k: coverage[min(k, len(gains))] / gold_count for k in CUTOFFS},
        "precision": {k: sum(gains[:k]) / k for k in CUTOFFS},
        "mrr10": rr,
        "ndcg10": sum(hit / math.log2(rank + 1) for rank, hit in enumerate(gains, 1)) / ideal_dcg,
    }


def canonical_cases():
    for mapping in APPROVED_SNAPSHOT_MAPPINGS.values():
        snapshot = ROOT / mapping.relative_snapshot_dir
        manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
        for name in ("dense_index.npy", "dense_index_meta.json"):
            path = snapshot / name
            expected_hash = manifest["artifact_checksums"][name]
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected_hash:
                raise RuntimeError(f"Pinned benchmark artifact is missing or mismatched: {path.relative_to(ROOT)}")
    runner = StageDBenchmarkRunner(repo_root=ROOT)
    runner.initialize_retrievers()
    cases = [
        {"id": q.query_id, "text": q.query_text, "collection": q.collection_id,
         "answerable": q.normalized_outcome == NormalizedOutcome.ANSWERABLE,
         "key_facts": q.key_facts_to_preserve,
         "labels": {"chunks": q.expected_chunk_ids, "documents": q.expected_document_ids,
                    "pages": q.expected_pages if q.collection_id == "cisa_playbooks" else []}}
        for q in runner.adapter.load_all() if q.collection_id in runner._generations
    ]
    for generation in runner._generations.values():
        if generation.dense_index is None:
            raise RuntimeError(f"Pinned dense snapshot unavailable for {generation.collection_id}")
    return runner._generations, cases, {"label_provenance": "existing Stage D repository annotations"}


def synthetic_cases(split, chunking):
    payload = json.loads((ROOT / "evaluation/data/phase3_generalization.json").read_text(encoding="utf-8"))
    collection = "phase3_generalization"
    chunker = TextChunker(chunk_size_words=90, chunk_overlap_words=12, **chunking)
    documents = {}
    chunks = []
    for entry in payload["documents"]:
        identifier = entry["id"]
        documents[identifier] = DocumentRecord(document_id=identifier, title=entry["title"],
                                               circular_number=entry.get("reference"), source_url="fixture://" + identifier,
                                               sha256="0" * 64, pdf_path=identifier + ".pdf", collection_id=collection)
        pages = [PageContent(page_number=i, text=body) for i, body in enumerate(entry["pages"], 1)]
        chunks.extend(chunker.chunk_document(identifier, pages))
    started = perf_counter()
    lexical = BM25Index().build_from_chunks(chunks, documents)
    lexical_ms = (perf_counter() - started) * 1000
    embedder = DenseEmbedder()
    started = perf_counter()
    embedder.embed_texts(["warm the embedding model"])
    load_ms = (perf_counter() - started) * 1000
    started = perf_counter()
    dense = DenseIndex(embedder=embedder).build_from_chunks(chunks, documents)
    dense_ms = (perf_counter() - started) * 1000
    generation = SnapshotGeneration(collection, None, lexical, dense, chunks, documents)
    cases = [{"id": q["id"], "text": q["question"], "collection": collection,
              "answerable": bool(q["documents"]), "labels": {"chunks": [], "pages": [], "documents": q["documents"]}}
             for q in payload["queries"] if split == "all" or q["split"] == split]
    return {collection: generation}, cases, {
        "label_provenance": payload["label_provenance"], "split": split, "lexical_index_ms": lexical_ms,
        "dense_index_ms": dense_ms, "model_first_call_ms": load_ms,
        "snapshot_payload_bytes": dense.embeddings.nbytes + sum(len(c.model_dump_json().encode()) for c in chunks),
    }


def evaluate_retrieval(generations, cases):
    per_mode = {}
    for generation in generations.values():
        generation.search_dense("warm the embedding model", top_k=1)
    for mode in ("bm25", "dense", "hybrid"):
        ratings, latencies = [], []
        leakage = 0
        for case in cases:
            generation = generations[case["collection"]]
            query = case["text"]
            started = perf_counter()
            lexical = (generation.search_bm25(query, top_k=50 if mode == "hybrid" else 10,
                                              preprocess_fn=RetrievalService.preprocess_query)
                       if mode != "dense" else None)
            dense = generation.search_dense(query, top_k=50 if mode == "hybrid" else 10) if mode != "bm25" else None
            if mode == "hybrid":
                response = reciprocal_rank_fusion([lexical.results, dense.results], k=60, top_k=10, query=query)
            else:
                response = lexical or dense
            latencies.append((perf_counter() - started) * 1000)
            leakage += sum(r.document_id not in generation.documents for r in response.results)
            if case["answerable"]:
                ratings.append(ranking_metrics(response.results, case["labels"]))
        per_mode[mode] = {
            "recall": {k: statistics.mean(row["recall"][k] for row in ratings) for k in CUTOFFS},
            "precision": {k: statistics.mean(row["precision"][k] for row in ratings) for k in CUTOFFS},
            "mrr10": statistics.mean(row["mrr10"] for row in ratings),
            "ndcg10": statistics.mean(row["ndcg10"] for row in ratings),
            "p50_ms": statistics.median(latencies),
            "p95_ms": sorted(latencies)[math.ceil(0.95 * len(latencies)) - 1],
            "cross_collection_results": leakage,
        }
    return per_mode


def evaluate_mock_api(cases, review_rows=None):
    from fastapi.testclient import TestClient
    from app.core.rate_limiter import get_query_rate_limiter
    from app.main import app
    from app.synthesis.mock_provider import MockSynthesisProvider
    from app.synthesis.prompt_builder import build_user_prompt
    from app.synthesis.service import SynthesisService, get_synthesis_service

    class MeasuredMock(MockSynthesisProvider):
        def __init__(self):
            super().__init__()
            self.prompt_bytes = []
            self.synthesis_ms = []

        def synthesize(self, payload):
            self.prompt_bytes.append(len(build_user_prompt(payload).encode("utf-8")))
            started = perf_counter()
            result = super().synthesize(payload)
            self.synthesis_ms.append((perf_counter() - started) * 1000)
            return result

    provider = MeasuredMock()
    service = SynthesisService(provider=provider)
    app.dependency_overrides[get_synthesis_service] = lambda: service
    counts = dict(tp=0, fp=0, fn=0, tn=0, label_hits=0, citations=0, valid_citations=0, rejected=0,
                  answers_with_citations=0, answers_with_label_hits=0, provider_failures=0,
                  fact_labeled_questions=0, all_fact_phrases_found=0, fact_phrases=0, fact_phrases_found=0)
    latency = []
    with TestClient(app) as client:
        for case in cases:
            get_query_rate_limiter().reset()
            started = perf_counter()
            response = client.post("/api/v1/query", json={"collection_id": case["collection"], "query": case["text"]})
            response.raise_for_status()
            latency.append((perf_counter() - started) * 1000)
            data = response.json()
            if review_rows is not None:
                review_rows.append({"case_id": case["id"], "question": case["text"], "answerable": case["answerable"],
                                    "expected_facts": case["key_facts"], "status": data["synthesis_status"],
                                    "answer": data["answer_text"], "claims": data["claim_citations"],
                                    "excerpts": data["verified_excerpts"]})
            answered = data["synthesis_status"] in {"FULLY_ANSWERED", "PARTIALLY_ANSWERED"}
            if data["synthesis_status"] == "PROVIDER_FAILED":
                counts["provider_failures"] += 1
                continue
            actual_abstention = not answered
            expected_abstention = not case["answerable"]
            counts[{(True, True): "tp", (True, False): "fp", (False, True): "fn", (False, False): "tn"}
                   [actual_abstention, expected_abstention]] += 1
            counts["rejected"] += data["synthesis_status"] == "UNSUPPORTED_CLAIMS_REJECTED"
            facts = case["key_facts"]
            if case["answerable"] and facts:
                answer = " ".join((data["answer_text"] or "").casefold().split()) if answered else ""
                found = sum(" ".join(fact.casefold().split()) in answer for fact in facts)
                counts["fact_labeled_questions"] += 1
                counts["fact_phrases"] += len(facts)
                counts["fact_phrases_found"] += found
                counts["all_fact_phrases_found"] += found == len(facts)
            authorized = {exc["source_chunk_id"]: exc for exc in data["verified_excerpts"]}
            all_citations = [citation for claim in data["claim_citations"] for citation in claim["citations"]]
            counts["answers_with_citations"] += bool(all_citations)
            any_hit = False
            for citation in all_citations:
                counts["citations"] += 1
                origin = authorized.get(citation["source_chunk_id"])
                counts["valid_citations"] += bool(origin and all(origin[k] == citation[k] for k in (
                    "document_id", "page_start", "page_end", "collection_id")))
                hit = bool(evidence_hits(SimpleNamespace(chunk_id=citation["source_chunk_id"], **citation), case["labels"]))
                counts["label_hits"] += hit
                any_hit |= hit
            counts["answers_with_label_hits"] += any_hit
    precision_den = counts["tp"] + counts["fp"]
    recall_den = counts["tp"] + counts["fn"]
    return {**counts, "abstention_precision": counts["tp"] / precision_den if precision_den else None,
            "abstention_recall": counts["tp"] / recall_den if recall_den else None,
            "mock_provider_calls": len(provider.prompt_bytes),
            "median_prompt_utf8_bytes": statistics.median(provider.prompt_bytes) if provider.prompt_bytes else 0,
            "max_prompt_utf8_bytes": max(provider.prompt_bytes, default=0),
            "mock_synthesis_p50_ms": statistics.median(provider.synthesis_ms) if provider.synthesis_ms else None,
            "api_p50_ms": statistics.median(latency), "api_p95_ms": sorted(latency)[math.ceil(.95 * len(latency)) - 1]}


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("--suite", choices=("canonical", "generalization"), default="canonical")
    parser.add_argument("--split", choices=("development", "heldout", "all"), default="all")
    parser.add_argument("--structured", action="store_true")
    parser.add_argument("--no-metadata-ranking", action="store_true")
    parser.add_argument("--mock-api", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if (os.getenv("APP_ENV"), os.getenv("STORAGE_PROVIDER"), os.getenv("SYNTHESIS_PROVIDER"),
            os.getenv("HF_HUB_OFFLINE")) != ("test", "local", "mock", "1") or any(
                os.getenv(key) for key in ("DATABASE_URL", "DIRECT_DATABASE_URL", "WORKER_DATABASE_URL", "MIGRATION_DATABASE_URL")):
        parser.error("Use APP_ENV=test, STORAGE_PROVIDER=local, SYNTHESIS_PROVIDER=mock and HF_HUB_OFFLINE=1 with no database URLs")
    if args.mock_api and (args.suite != "canonical" or os.getenv("RETRIEVAL_MODE") != "lexical_only"):
        parser.error("The mock API benchmark requires canonical fixtures and RETRIEVAL_MODE=lexical_only")
    if args.structured and args.suite != "generalization":
        parser.error("Structured reindexing requires the generalization fixtures")
    logging.basicConfig(level=logging.ERROR)
    generations, cases, metadata = (canonical_cases() if args.suite == "canonical" else
                                   synthetic_cases(args.split, {"structure_aware": True} if args.structured else {}))
    if args.no_metadata_ranking:
        for generation in generations.values():
            generation.bm25_index.metadata_ranking = False
    report = {"metadata": metadata, "questions": len(cases), "answerable": sum(case["answerable"] for case in cases),
              "documents": sum(len(g.documents) for g in generations.values()),
              "chunks": sum(len(g.chunks) for g in generations.values()), "retrieval": evaluate_retrieval(generations, cases)}
    if args.mock_api:
        report["mock_lexical_api"] = evaluate_mock_api(cases)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
