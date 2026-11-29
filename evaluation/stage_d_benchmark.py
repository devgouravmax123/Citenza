"""
Phase 4 — Stage D (Phase 4.2B): Generalized Multi-Domain Benchmark Runner

Executes retrieval benchmarking across the 79 canonical queries loaded via
the Phase 4.2A unified dataset adapter:
  - sebi_cscrf (32 queries)
  - cisa_playbooks (15 queries)
  - general_synthetic (32 queries)

Enforces:
1. Strict generation-pinned snapshot isolation per collection.
2. Complete independence from mutable pointers (data/indexes/active_snapshot.json).
3. Collection-specific evidence matching (chunk-level for SEBI/General, page-range for CISA).
4. Separation of Recall@k (>= 1 hit) vs Full Evidence Coverage (all required items).
5. Offline, deterministic execution at ₹0.00 cost under ADR-020 (no external LLM calls).
"""
from __future__ import annotations

import argparse
import datetime
import json
import logging
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from pydantic import BaseModel, Field

# Ensure repo root and backend directory are in sys.path
_repo_root = Path(__file__).resolve().parent.parent
_backend_path = _repo_root / "backend"
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))
if str(_backend_path) not in sys.path:
    sys.path.insert(0, str(_backend_path))

from evaluation.stage_d_dataset import (
    StageDDatasetAdapter,
    StageDQueryRecord,
    NormalizedOutcome,
    PinnedSnapshotMapping,
    APPROVED_SNAPSHOT_MAPPINGS,
)
from app.retrieval.service import RetrievalService, SnapshotGeneration
from app.retrieval.rrf import reciprocal_rank_fusion
from app.schemas.retrieval import RetrievalResult, RetrievalResponse

logger = logging.getLogger(__name__)

# Baseline and source files that must NEVER be overwritten
PROTECTED_BASELINE_FILES = {
    "gold_evaluation_dataset.json",
    "cisa_playbooks_evaluation_dataset.json",
    "broader_general_evaluation_dataset.json",
    "general_evaluation_dataset.json",
    "active_snapshot.json",
    "manifest.json",
}


# ==============================================================================
# Per-Query & Aggregation Result Schemas
# ==============================================================================

class StageDQueryResult(BaseModel):
    """Execution and evidence evaluation result for a single Stage D benchmark query."""
    query_id: str
    collection_id: str
    normalized_outcome: NormalizedOutcome
    category: str
    pinned_snapshot_id: str
    retrieval_status: str  # "SUCCESS", "FAILED", "SKIPPED"
    error_message: Optional[str] = None
    retrieved_chunk_ids: List[str] = Field(default_factory=list)
    retrieved_document_ids: List[str] = Field(default_factory=list)
    retrieved_page_ranges: List[List[int]] = Field(default_factory=list)
    expected_document_ids: List[str] = Field(default_factory=list)
    expected_chunk_ids: List[str] = Field(default_factory=list)
    expected_pages: List[int] = Field(default_factory=list)

    # Retrieval metrics by cutoff k
    document_recall_at_k: Dict[int, float] = Field(default_factory=dict)
    chunk_recall_at_k: Dict[int, float] = Field(default_factory=dict)
    page_recall_at_k: Dict[int, float] = Field(default_factory=dict)
    primary_recall_at_k: Dict[int, float] = Field(default_factory=dict)
    full_evidence_coverage_at_k: Dict[int, bool] = Field(default_factory=dict)

    reciprocal_rank: float = 0.0
    cross_collection_leakage_count: int = 0
    candidate_scores: List[float] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class CollectionMetricSummary(BaseModel):
    """Aggregated evaluation metrics for a single collection."""
    collection_id: str
    pinned_snapshot_id: str
    total_queries: int
    answerable_count: int
    abstention_count: int
    failed_count: int
    mean_primary_recall_at_k: Dict[int, float] = Field(default_factory=dict)
    mean_full_coverage_at_k: Dict[int, float] = Field(default_factory=dict)
    mean_document_recall_at_k: Dict[int, float] = Field(default_factory=dict)
    mean_reciprocal_rank: float = 0.0
    cross_collection_leakage_rate: float = 0.0
    abstention_candidate_count_mean: float = 0.0


class StageDBenchmarkSummary(BaseModel):
    """Overall benchmark execution summary and per-query ledger."""
    benchmark_version: str = "4.2B"
    timestamp_utc: str
    total_queries: int
    total_answerable: int
    total_abstention: int
    total_failed: int
    cutoffs: List[int]
    pinned_snapshots: Dict[str, str]
    per_collection: Dict[str, CollectionMetricSummary]
    overall_mean_primary_recall_at_k: Dict[int, float]
    overall_mean_reciprocal_rank: float
    overall_cross_collection_leakage_rate: float
    per_query_results: List[StageDQueryResult]


# ==============================================================================
# Benchmark Runner Engine
# ==============================================================================

class StageDBenchmarkRunner:
    """
    Orchestrates generation-pinned retrieval execution and multi-domain
    evidence evaluation across the 79 canonical queries.
    """

    def __init__(
        self,
        repo_root: Optional[Path] = None,
        cutoffs: Optional[List[int]] = None,
        retrieval_mode: str = "hybrid",
        adapter: Optional[StageDDatasetAdapter] = None,
    ):
        self.repo_root = (repo_root or _repo_root).resolve()
        self.cutoffs = cutoffs or [1, 3, 5]
        self.retrieval_mode = retrieval_mode.strip().lower()
        self.adapter = adapter or StageDDatasetAdapter(repo_root=self.repo_root)

        # Internal registries populated during initialization
        self._retrieval_service: Optional[RetrievalService] = None
        self._generations: Dict[str, SnapshotGeneration] = {}
        self._known_doc_ids: Dict[str, Set[str]] = {}
        self._pinned_mappings: Dict[str, PinnedSnapshotMapping] = {}
        self._is_initialized: bool = False

    def get_known_doc_ids(self, collection_id: str) -> Set[str]:
        """
        Returns the set of authoritative document IDs belonging to a collection.
        Resolves from loaded generation documents or declarative manifest.
        """
        if collection_id in self._known_doc_ids and self._known_doc_ids[collection_id]:
            return self._known_doc_ids[collection_id]

        manifest_path = self.repo_root / "data" / "manifests" / f"{collection_id}.json"
        if manifest_path.exists():
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                docs = data.get("documents", [])
                doc_ids = {d["document_id"] for d in docs if "document_id" in d}
                if doc_ids:
                    self._known_doc_ids[collection_id] = doc_ids
                    return doc_ids
            except Exception as e:
                logger.warning(f"Failed reading manifest for {collection_id}: {e}")

        return self._known_doc_ids.get(collection_id, set())

    def initialize_retrievers(self, verify_snapshots: bool = True) -> None:
        """
        Initializes collection retrievers from the verified pinned snapshot generations.
        Never consults or mutates active_snapshot.json.
        """
        if verify_snapshots:
            self._pinned_mappings = self.adapter.verify_pinned_snapshots(strict=True)
        else:
            self._pinned_mappings = APPROVED_SNAPSHOT_MAPPINGS

        processed_dir = self.repo_root / "data" / "processed"
        indexes_dir = self.repo_root / "data" / "indexes"

        self._retrieval_service = RetrievalService(
            processed_dir=processed_dir,
            indexes_dir=indexes_dir,
            retrieval_mode=self.retrieval_mode,
        )
        # Prevent automatic reload attempts from disk pointers
        self._retrieval_service.reload_if_stale = lambda collection_id="sebi_cscrf": False

        for coll_id, mapping in self._pinned_mappings.items():
            snap_dir = self.repo_root / mapping.relative_snapshot_dir
            if not snap_dir.exists():
                raise FileNotFoundError(f"Snapshot directory missing for '{coll_id}': {snap_dir}")

            generation = self._retrieval_service._load_isolated_generation(
                collection_id=coll_id,
                target_snapshot_dir=snap_dir,
            )
            if generation is None:
                raise RuntimeError(f"Failed to load isolated generation for '{coll_id}' from {snap_dir}")

            self._generations[coll_id] = generation
            self._known_doc_ids[coll_id] = set(generation.documents.keys())

        self._is_initialized = True

    def register_mock_generation(
        self,
        collection_id: str,
        generation: SnapshotGeneration,
        snapshot_id: str = "mock_snap",
    ) -> None:
        """Enables isolated unit testing by injecting a mock generation directly."""
        self._generations[collection_id] = generation
        self._known_doc_ids[collection_id] = set(generation.documents.keys())
        self._pinned_mappings[collection_id] = PinnedSnapshotMapping(
            collection_id=collection_id,
            snapshot_id=snapshot_id,
            relative_snapshot_dir=f"mock/{collection_id}",
            total_documents=len(generation.documents),
            total_chunks=len(generation.chunks),
            verified=True,
        )
        self._is_initialized = True

    def execute_retrieval(
        self,
        query_text: str,
        collection_id: str,
        top_k: int = 5,
        candidate_k: int = 20,
        rrf_k: int = 60,
    ) -> RetrievalResponse:
        """
        Executes isolated retrieval strictly against the collection's pinned generation.
        Never crosses collection boundaries or touches active pointers.
        """
        if not self._is_initialized:
            self.initialize_retrievers()

        if collection_id not in self._generations:
            raise ValueError(f"Collection '{collection_id}' not loaded in benchmark runner.")

        generation = self._generations[collection_id]

        if not query_text or not query_text.strip():
            return RetrievalResponse(query=query_text, total_results=0, results=[])

        # If dense index is missing or lexical_only mode is requested, use pure BM25
        if self.retrieval_mode == "lexical_only" or generation.dense_index is None:
            return generation.search_bm25(
                query=query_text,
                top_k=top_k,
                preprocess_fn=RetrievalService.preprocess_query,
            )

        # Hybrid RRF retrieval
        cand_k = max(candidate_k, top_k * 4)
        bm25_resp = generation.search_bm25(
            query=query_text,
            top_k=cand_k,
            preprocess_fn=RetrievalService.preprocess_query,
        )
        dense_resp = generation.search_dense(
            query=query_text,
            top_k=cand_k,
        )
        return reciprocal_rank_fusion(
            ranked_lists=[bm25_resp.results, dense_resp.results],
            k=rrf_k,
            top_k=top_k,
            query=query_text,
        )

    def evaluate_query_result(
        self,
        query: StageDQueryRecord,
        retrieved_results: List[RetrievalResult],
        top_k: int = 5,
    ) -> StageDQueryResult:
        """
        Evaluates retrieved candidates against the query's ground truth evidence semantics.
        Differentiates:
        - SEBI & General: Exact chunk-level matching
        - CISA: Physical page range coverage [page_start, page_end]
        - Abstention: Candidate counts and score reporting without synthesis
        - Isolation: Zero cross-collection leakage
        """
        pinned_snap_id = (
            self._pinned_mappings[query.collection_id].snapshot_id
            if query.collection_id in self._pinned_mappings
            else "unknown"
        )

        retrieved_chunk_ids = [r.chunk_id for r in retrieved_results]
        retrieved_doc_ids = [r.document_id for r in retrieved_results]
        retrieved_page_ranges = [[r.page_start, r.page_end] for r in retrieved_results]
        candidate_scores = [r.score for r in retrieved_results]

        # Check cross-collection leakage
        allowed_docs = self.get_known_doc_ids(query.collection_id)
        leakage_count = sum(1 for d in retrieved_doc_ids if allowed_docs and d not in allowed_docs)

        # For ABSTAIN queries, retrieval metrics are not applicable; evaluate candidates and leakage only
        if query.normalized_outcome == NormalizedOutcome.ABSTAIN:
            return StageDQueryResult(
                query_id=query.query_id,
                collection_id=query.collection_id,
                normalized_outcome=query.normalized_outcome,
                category=query.category,
                pinned_snapshot_id=pinned_snap_id,
                retrieval_status="SUCCESS",
                retrieved_chunk_ids=retrieved_chunk_ids,
                retrieved_document_ids=retrieved_doc_ids,
                retrieved_page_ranges=retrieved_page_ranges,
                expected_document_ids=query.expected_document_ids,
                expected_chunk_ids=query.expected_chunk_ids,
                expected_pages=query.expected_pages,
                document_recall_at_k={k: 0.0 for k in self.cutoffs},
                chunk_recall_at_k={k: 0.0 for k in self.cutoffs},
                page_recall_at_k={k: 0.0 for k in self.cutoffs},
                primary_recall_at_k={k: 0.0 for k in self.cutoffs},
                full_evidence_coverage_at_k={k: False for k in self.cutoffs},
                reciprocal_rank=0.0,
                cross_collection_leakage_count=leakage_count,
                candidate_scores=candidate_scores,
                metadata={"abstention_eval_note": "Retrieval candidates recorded; synthesis safety gate bypassed in retrieval-only runner."},
            )

        # Answerable query evidence evaluation
        gold_docs = set(query.expected_document_ids)
        gold_chunks = set(query.expected_chunk_ids)
        gold_pages = set(query.expected_pages)

        doc_recall_k: Dict[int, float] = {}
        chunk_recall_k: Dict[int, float] = {}
        page_recall_k: Dict[int, float] = {}
        primary_recall_k: Dict[int, float] = {}
        full_coverage_k: Dict[int, bool] = {}

        for k in self.cutoffs:
            top_k_res = retrieved_results[:k]
            top_k_docs = {r.document_id for r in top_k_res}
            top_k_chunks = {r.chunk_id for r in top_k_res}

            # 1. Document Recall@k
            if gold_docs:
                doc_hits = len(top_k_docs.intersection(gold_docs))
                doc_recall_k[k] = doc_hits / len(gold_docs)
            else:
                doc_recall_k[k] = 1.0 if top_k_docs else 0.0

            # 2. Chunk Recall@k (SEBI & General)
            if gold_chunks:
                chunk_hits = len(top_k_chunks.intersection(gold_chunks))
                chunk_recall_k[k] = chunk_hits / len(gold_chunks)
            else:
                chunk_recall_k[k] = 0.0

            # 3. Page Recall@k (CISA & Page-annotated queries)
            # A gold page matches if a retrieved chunk is from an expected doc and covers that page
            covered_pages: Set[int] = set()
            for p in gold_pages:
                for r in top_k_res:
                    if (not gold_docs or r.document_id in gold_docs) and (r.page_start <= p <= r.page_end):
                        covered_pages.add(p)
                        break

            if gold_pages:
                page_recall_k[k] = len(covered_pages) / len(gold_pages)
            else:
                page_recall_k[k] = 0.0

            # 4. Primary Evidence Recall@k
            # CISA uses page-level coverage; SEBI and General use chunk-level coverage
            if query.collection_id == "cisa_playbooks":
                primary_recall_k[k] = 1.0 if len(covered_pages) > 0 else 0.0
                full_coverage_k[k] = len(covered_pages) == len(gold_pages) and len(gold_pages) > 0
            else:
                primary_recall_k[k] = 1.0 if len(top_k_chunks.intersection(gold_chunks)) > 0 else 0.0
                full_coverage_k[k] = gold_chunks.issubset(top_k_chunks) and len(gold_chunks) > 0

        # Calculate Reciprocal Rank (RR) for MRR calculation
        reciprocal_rank = 0.0
        for rank_idx, r in enumerate(retrieved_results, start=1):
            is_hit = False
            if query.collection_id == "cisa_playbooks":
                if (not gold_docs or r.document_id in gold_docs) and any(r.page_start <= p <= r.page_end for p in gold_pages):
                    is_hit = True
            else:
                if r.chunk_id in gold_chunks:
                    is_hit = True

            if is_hit:
                reciprocal_rank = 1.0 / rank_idx
                break

        return StageDQueryResult(
            query_id=query.query_id,
            collection_id=query.collection_id,
            normalized_outcome=query.normalized_outcome,
            category=query.category,
            pinned_snapshot_id=pinned_snap_id,
            retrieval_status="SUCCESS",
            retrieved_chunk_ids=retrieved_chunk_ids,
            retrieved_document_ids=retrieved_doc_ids,
            retrieved_page_ranges=retrieved_page_ranges,
            expected_document_ids=query.expected_document_ids,
            expected_chunk_ids=query.expected_chunk_ids,
            expected_pages=query.expected_pages,
            document_recall_at_k=doc_recall_k,
            chunk_recall_at_k=chunk_recall_k,
            page_recall_at_k=page_recall_k,
            primary_recall_at_k=primary_recall_k,
            full_evidence_coverage_at_k=full_coverage_k,
            reciprocal_rank=reciprocal_rank,
            cross_collection_leakage_count=leakage_count,
            candidate_scores=candidate_scores,
        )

    def run_query(self, query: StageDQueryRecord, top_k: int = 5) -> StageDQueryResult:
        """Executes retrieval and evaluates evidence for a single query."""
        try:
            resp = self.execute_retrieval(
                query_text=query.query_text,
                collection_id=query.collection_id,
                top_k=top_k,
            )
            return self.evaluate_query_result(query, resp.results, top_k=top_k)
        except Exception as e:
            logger.error(f"Error running query '{query.query_id}': {e}", exc_info=True)
            pinned_snap = (
                self._pinned_mappings[query.collection_id].snapshot_id
                if query.collection_id in self._pinned_mappings
                else "unknown"
            )
            return StageDQueryResult(
                query_id=query.query_id,
                collection_id=query.collection_id,
                normalized_outcome=query.normalized_outcome,
                category=query.category,
                pinned_snapshot_id=pinned_snap,
                retrieval_status="FAILED",
                error_message=str(e),
                expected_document_ids=query.expected_document_ids,
                expected_chunk_ids=query.expected_chunk_ids,
                expected_pages=query.expected_pages,
            )

    def run_collection(self, collection_id: str, top_k: int = 5) -> List[StageDQueryResult]:
        """Runs the benchmark across all queries belonging to a specific collection."""
        if not self._is_initialized:
            self.initialize_retrievers()

        all_queries = self.adapter.load_all()
        target_queries = [q for q in all_queries if q.collection_id == collection_id]
        if not target_queries:
            raise ValueError(f"No queries found for collection '{collection_id}' in evaluation suite.")

        results: List[StageDQueryResult] = []
        for q in target_queries:
            results.append(self.run_query(q, top_k=top_k))
        return results

    def run_all(self, top_k: int = 5) -> StageDBenchmarkSummary:
        """
        Executes the entire 79-query Stage D multi-domain benchmark and computes
        per-collection and overall summary metrics.
        """
        if not self._is_initialized:
            self.initialize_retrievers()

        all_queries = self.adapter.load_all()
        results: List[StageDQueryResult] = []
        for q in all_queries:
            results.append(self.run_query(q, top_k=top_k))

        # Group results by collection
        coll_results: Dict[str, List[StageDQueryResult]] = {
            "sebi_cscrf": [],
            "cisa_playbooks": [],
            "general_synthetic": [],
        }
        for r in results:
            if r.collection_id in coll_results:
                coll_results[r.collection_id].append(r)
            else:
                coll_results[r.collection_id] = [r]

        per_collection_summary: Dict[str, CollectionMetricSummary] = {}
        total_leakage_items = 0
        total_retrieved_items = 0

        for coll_id, recs in coll_results.items():
            total_q = len(recs)
            answerable_recs = [r for r in recs if r.normalized_outcome == NormalizedOutcome.ANSWERABLE]
            abstain_recs = [r for r in recs if r.normalized_outcome == NormalizedOutcome.ABSTAIN]
            failed_count = sum(1 for r in recs if r.retrieval_status == "FAILED")

            ans_count = len(answerable_recs)
            abs_count = len(abstain_recs)

            mean_primary_k: Dict[int, float] = {}
            mean_full_k: Dict[int, float] = {}
            mean_doc_k: Dict[int, float] = {}

            for k in self.cutoffs:
                mean_primary_k[k] = (
                    sum(r.primary_recall_at_k.get(k, 0.0) for r in answerable_recs) / ans_count
                    if ans_count > 0 else 0.0
                )
                mean_full_k[k] = (
                    sum(1.0 if r.full_evidence_coverage_at_k.get(k, False) else 0.0 for r in answerable_recs) / ans_count
                    if ans_count > 0 else 0.0
                )
                mean_doc_k[k] = (
                    sum(r.document_recall_at_k.get(k, 0.0) for r in answerable_recs) / ans_count
                    if ans_count > 0 else 0.0
                )

            mrr = (
                sum(r.reciprocal_rank for r in answerable_recs) / ans_count
                if ans_count > 0 else 0.0
            )

            coll_leakage = sum(r.cross_collection_leakage_count for r in recs)
            coll_retrieved = sum(len(r.retrieved_chunk_ids) for r in recs)
            coll_leakage_rate = coll_leakage / coll_retrieved if coll_retrieved > 0 else 0.0

            total_leakage_items += coll_leakage
            total_retrieved_items += coll_retrieved

            abs_cand_mean = (
                sum(len(r.retrieved_chunk_ids) for r in abstain_recs) / abs_count
                if abs_count > 0 else 0.0
            )

            pinned_snap = (
                self._pinned_mappings[coll_id].snapshot_id
                if coll_id in self._pinned_mappings else "unknown"
            )

            per_collection_summary[coll_id] = CollectionMetricSummary(
                collection_id=coll_id,
                pinned_snapshot_id=pinned_snap,
                total_queries=total_q,
                answerable_count=ans_count,
                abstention_count=abs_count,
                failed_count=failed_count,
                mean_primary_recall_at_k=mean_primary_k,
                mean_full_coverage_at_k=mean_full_k,
                mean_document_recall_at_k=mean_doc_k,
                mean_reciprocal_rank=mrr,
                cross_collection_leakage_rate=coll_leakage_rate,
                abstention_candidate_count_mean=abs_cand_mean,
            )

        # Overall metrics
        all_answerable = [r for r in results if r.normalized_outcome == NormalizedOutcome.ANSWERABLE]
        tot_ans = len(all_answerable)
        overall_primary_k: Dict[int, float] = {}
        for k in self.cutoffs:
            overall_primary_k[k] = (
                sum(r.primary_recall_at_k.get(k, 0.0) for r in all_answerable) / tot_ans
                if tot_ans > 0 else 0.0
            )

        overall_mrr = sum(r.reciprocal_rank for r in all_answerable) / tot_ans if tot_ans > 0 else 0.0
        overall_leakage_rate = total_leakage_items / total_retrieved_items if total_retrieved_items > 0 else 0.0

        return StageDBenchmarkSummary(
            timestamp_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
            total_queries=len(results),
            total_answerable=tot_ans,
            total_abstention=sum(1 for r in results if r.normalized_outcome == NormalizedOutcome.ABSTAIN),
            total_failed=sum(1 for r in results if r.retrieval_status == "FAILED"),
            cutoffs=self.cutoffs,
            pinned_snapshots={k: v.snapshot_id for k, v in self._pinned_mappings.items()},
            per_collection=per_collection_summary,
            overall_mean_primary_recall_at_k=overall_primary_k,
            overall_mean_reciprocal_rank=overall_mrr,
            overall_cross_collection_leakage_rate=overall_leakage_rate,
            per_query_results=results,
        )

    def save_results(
        self,
        summary: StageDBenchmarkSummary,
        output_path: Optional[Path | str] = None,
    ) -> Path:
        """
        Safely saves benchmark summary results to disk.
        Prevents overwriting source evaluation datasets, baseline files, or manifests.
        """
        if output_path:
            target = Path(output_path)
            if not target.is_absolute():
                target = (self.repo_root / target).resolve()
            else:
                target = target.resolve()
        else:
            now_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
            target = self.repo_root / "evaluation" / "data" / f"diagnostic_stage_d_benchmark_{now_str}.json"

        # Refuse to overwrite protected baselines
        if target.name.lower() in {f.lower() for f in PROTECTED_BASELINE_FILES}:
            raise ValueError(f"Refusing to overwrite protected baseline file: {target.name}")

        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8") as f:
            json.dump(summary.model_dump(), f, indent=2)

        return target


# ==============================================================================
# CLI Entrypoint
# ==============================================================================

def main():
    parser = argparse.ArgumentParser(description="Stage D Generalized Multi-Domain Benchmark Runner (Phase 4.2B)")
    parser.add_argument("--collection", type=str, default=None, help="Target collection_id (sebi_cscrf, cisa_playbooks, general_synthetic), or all if omitted.")
    parser.add_argument("--top-k", type=int, default=5, help="Retrieval cutoff top_k (default: 5).")
    parser.add_argument("--output", type=str, default=None, help="Optional destination path for JSON summary.")
    parser.add_argument("--verify-only", action="store_true", help="Only verify adapter loading and snapshot mappings without running queries.")

    args = parser.parse_args()

    runner = StageDBenchmarkRunner()
    print("============================================================")
    print("Stage D: Generalized Multi-Domain Benchmark Runner (Phase 4.2B)")
    print("============================================================\n")

    print("Verifying pinned snapshots...")
    runner.initialize_retrievers(verify_snapshots=True)
    for cid, mapping in runner._pinned_mappings.items():
        print(f"  [{cid}] -> Snapshot: {mapping.snapshot_id} (Docs: {mapping.total_documents}, Chunks: {mapping.total_chunks})")

    if args.verify_only:
        print("\nVerification successful. Exiting (--verify-only specified).")
        return

    print("\nRunning benchmark...")
    if args.collection:
        results = runner.run_collection(args.collection, top_k=args.top_k)
        print(f"Executed {len(results)} queries for '{args.collection}'.")
    else:
        summary = runner.run_all(top_k=args.top_k)
        saved_file = runner.save_results(summary, output_path=args.output)
        print(f"\nBenchmark Complete! Summary saved to: {saved_file}")
        print(f"Total Queries: {summary.total_queries} (Answerable: {summary.total_answerable}, Abstain: {summary.total_abstention}, Failed: {summary.total_failed})")
        print(f"Overall Primary Recall@5: {summary.overall_mean_primary_recall_at_k.get(5, 0.0):.4f}")
        print(f"Overall MRR: {summary.overall_mean_reciprocal_rank:.4f}")
        print(f"Overall Cross-Collection Leakage Rate: {summary.overall_cross_collection_leakage_rate:.4f}")


if __name__ == "__main__":
    main()
