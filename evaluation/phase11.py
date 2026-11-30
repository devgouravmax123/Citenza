"""Offline ranking and source integrity comparisons for Phase 11."""
from argparse import ArgumentParser
from collections import defaultdict
from hashlib import sha256
import json
from math import ceil, log2
from pathlib import Path
from statistics import mean, median
import sys
from time import monotonic, perf_counter
import tracemalloc
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from app.research.engine import execute_research
from app.research.evidence import EvidenceLedger, ResearchDocument
from app.research.experimental import ExperimentalResearch
from app.research.planning import terms
from app.retrieval.bm25 import BM25Index
from app.retrieval.service import RetrievalService
from app.schemas.document import ChunkRecord
from app.schemas.research import ResearchBudget, ResearchRequest, ResearchSource
from app.synthesis.verifier import requests_instruction_override
from evaluation.phase6_benchmark import peak_rss_mib


SCOPE = "phase11_fixture"
WORKSPACE = UUID(int=11)
STRATEGIES = ("stable_bm25", "lexical", "graph", "hierarchy", "structured", "fusion", "routed")


def build_documents(corpus):
    docs = []
    for doc_id, payload in corpus["documents"].items():
        chunks = []
        for number, data in enumerate(payload["passages"], 1):
            kind = data.get("kind", "paragraph")
            ref = data.get("ref")
            label = f"Page {number}" + (f" · {kind.title()} {ref}" if ref else "")
            locator = {"format": "pdf", "page": number, "label": label,
                       "method": "caption" if kind == "figure" else "ocr" if data.get("ocr") else "native"}
            metadata = {"element_type": kind, "section_heading": data["section"], "source_locator": locator}
            if kind == "figure":
                metadata["figure_bbox"] = (25, 45, 215, 160)
            chunks.append(ChunkRecord(chunk_id=data["id"], document_id=doc_id, collection_id=SCOPE, text=data["text"],
                                      page_start=number, page_end=number, metadata=metadata, is_ocr=bool(data.get("ocr"))))
        docs.append(ResearchDocument(ResearchSource(document_id=doc_id, version_id=doc_id + "_v1", title=payload["title"],
                                                    is_latest=True, version_number=1), tuple(chunks)))
    return docs


def score(ids, gold):
    first = next((1 / ix for ix, key in enumerate(ids, 1) if key in gold), 0.0)
    ideal = sum(1 / log2(ix + 2) for ix in range(min(len(gold), 4)))
    dcg = sum(1 / log2(ix + 2) for ix, key in enumerate(ids[:4]) if key in gold)
    values = {f"recall_at_{k}": len(set(ids[:k]) & gold) / len(gold) for k in (1, 3, 4)}
    return {**values, "mrr": first, "ndcg_at_4": dcg / ideal}


def evaluate(corpus):
    docs = build_documents(corpus)
    chunks = {chunk.chunk_id: chunk for doc in docs for chunk in doc.chunks}
    doc_by_chunk = {chunk.chunk_id: doc for doc in docs for chunk in doc.chunks}
    cases = corpus["cases"]
    assert all(set(case["gold"]) <= chunks.keys() for case in cases)
    index = BM25Index().build_from_chunks(list(chunks.values()))
    metrics, details = {}, {}
    for strategy in STRATEGIES:
        observations, durations = [], []
        for case in cases:
            if "calculation" in case:
                continue
            question, gold = case["query"], set(case["gold"])
            begin = perf_counter()
            ledger = EvidenceLedger(f"{WORKSPACE}/{SCOPE}", ResearchBudget(), monotonic())
            if requests_instruction_override(question):
                selected = []
            elif strategy == "stable_bm25":
                lexical = index.search(RetrievalService.preprocess_query(question), top_k=4).results
                selected = [part for row in lexical
                            if (part := next(ledger.spans(doc_by_chunk[row.chunk_id], [chunks[row.chunk_id]], whole_figures=True), None))]
            else:
                selected = ExperimentalResearch(ledger, docs, SCOPE).retrieve(question, strategy)
            durations.append((perf_counter() - begin) * 1000)
            ids = list(dict.fromkeys(item.chunk.chunk_id for item in selected))
            observations.append({"id": case["id"], "category": case["kind"], "selected": ids,
                                 "gold": sorted(gold), "scores": score(ids, gold) if gold else None})
        positives = [x["scores"] for x in observations if x["scores"]]
        negatives = [x for x in observations if not x["gold"]]
        categories = defaultdict(list)
        for row in observations:
            if row["scores"]:
                categories[row["category"]].append(row["scores"]["recall_at_3"])
        metrics[strategy] = {key: mean(row[key] for row in positives) for key in positives[0]}
        metrics[strategy].update(positive_cases=len(positives), negative_cases=len(negatives),
                                 negatives_without_candidates=sum(not row["selected"] for row in negatives),
                                 by_category_recall_at_3={name: mean(values) for name, values in categories.items()},
                                 p50_ms=median(durations), p95_ms=sorted(durations)[ceil(.95 * len(durations)) - 1])
        details[strategy] = observations

    tracemalloc.start()
    index_started = perf_counter()
    experimental = ExperimentalResearch(EvidenceLedger(f"{WORKSPACE}/{SCOPE}", ResearchBudget(), monotonic()), docs, SCOPE)
    experimental.build()
    build_ms = (perf_counter() - index_started) * 1000
    _, allocation = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    inverse = {key: name for name, key in experimental.graph.names.items()}
    expected = {tuple(edge) for edge in corpus["edges"]}
    actual = {(inverse[edge.left], edge.relation, inverse[edge.right]) for edge in experimental.graph.edges.values()}
    nodes = set(inverse.values())
    expected_nodes = {name for left, _, right in expected for name in (left, right)}
    traversals = []
    for case in cases:
        if case["kind"] != "graph":
            continue
        seeds = experimental.graph.seeds(case["query"])
        begin = perf_counter()
        passages = experimental.graph.discover(seeds, experimental.ledger.check_time)
        traversal_ms = (perf_counter() - begin) * 1000
        actual_ids = {part.chunk.chunk_id for part in passages}
        traversals.append({"id": case["id"], "returned": len(actual_ids), "gold": len(case["gold"]),
                           "matched": len(actual_ids.intersection(case["gold"])), "traversal_ms": traversal_ms})

    span_matches = spans = well_scoped = positive_empty = negative_abstentions = 0
    calculations = []
    pass_counts = []
    for case in cases:
        request = ResearchRequest(workspace_id=WORKSPACE, collection_id=SCOPE, objective=case["query"], mode="experimental",
                                  sources=[{"document_id": doc.source.document_id, "version_id": doc.source.version_id} for doc in docs])
        result = execute_research(request, docs)
        assert result.usage.provider_requests == result.usage.provider_tokens == 0
        pass_counts.append(result.usage.retrieval_passes)
        if "calculation" in case:
            value = next((row.value for row in result.findings if row.status == "calculated"), "")
            calculations.append({"id": case["id"], "correct": value == case["calculation"] and not result.evidence})
        elif case["gold"]:
            positive_empty += not result.evidence
        else:
            negative_abstentions += result.status == "insufficient"
        for evidence in result.evidence:
            spans += 1
            chunk = chunks[evidence.chunk_id]
            span_matches += (chunk.text[evidence.start_char:evidence.end_char] == evidence.excerpt and
                             chunk.metadata["source_locator"]["label"] == evidence.locator.label)
            well_scoped += evidence.version_id == doc_by_chunk[chunk.chunk_id].source.version_id

    return {"strategies": metrics, "cases": details, "graph": {"schema": "source_graph_v1", "edges": len(actual),
            "gold_edges": len(expected), "matched_edges": len(actual & expected), "nodes": len(nodes),
            "gold_nodes": len(expected_nodes), "matched_nodes": len(nodes & expected_nodes), "build_ms_traced": build_ms,
            "peak_index_python_allocation_bytes": allocation, "durable_artifact_bytes": 0, "traversals": traversals},
            "pipeline": {"matches": span_matches, "evidence_spans": spans, "well_scoped": well_scoped,
                         "answerable_without_evidence": positive_empty, "negative_abstentions": negative_abstentions,
                         "calculations": calculations, "retrieval_passes_median": median(pass_counts),
                         "retrieval_passes_max": max(pass_counts)}}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    fixture = ROOT / "evaluation/data/phase11_benchmark_v1.json"
    data = fixture.read_bytes()
    inputs = json.loads(data)
    document_ids = [set(inputs[split]["documents"]) for split in ("development", "held_out")]
    assert not document_ids[0] & document_ids[1]
    report = {split: evaluate(inputs[split]) for split in ("development", "held_out")}
    report.update(dataset_sha256=sha256(data).hexdigest(), schema=inputs["schema"],
                  provider_calls=0, provider_tokens=0, peak_process_rss_mib=peak_rss_mib())
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
    for split in ("development", "held_out"):
        row = report[split]["pipeline"]
        assert row["matches"] == row["evidence_spans"] == row["well_scoped"]
        assert all(item["correct"] for item in row["calculations"])
        print(split, "verified source spans", row["matches"], "calculations", len(row["calculations"]))


if __name__ == "__main__":
    main()
