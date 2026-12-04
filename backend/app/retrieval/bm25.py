"""
Deterministic, zero-dependency BM25 (Okapi) lexical search engine.
"""
import math
import heapq
import re
from typing import List, Dict, Tuple, Optional, Any, Set
from collections import Counter

from app.schemas.document import ChunkRecord, DocumentRecord
from app.schemas.retrieval import RetrievalResult, RetrievalResponse, RetrievalFilter
from app.retrieval.document_intent import definition_setting, definition_statement, document_focus, evidence_priority
from app.retrieval.tokenizer import tokenize_text


def _matches_filter(
    chunk: ChunkRecord,
    doc_meta: Optional[DocumentRecord],
    filters: Optional[RetrievalFilter],
) -> bool:
    """
    Evaluates whether a chunk and its parent document satisfy the optional retrieval filter.
    Returns True if no filter or all active filter clauses match; False otherwise.
    """
    if filters is None:
        return True

    # 0. Excluded document IDs filter (immediate durable deletion filter)
    if filters.excluded_document_ids and chunk.document_id in filters.excluded_document_ids:
        return False

    # 1. Document ID filter
    if filters.document_id and chunk.document_id != filters.document_id:
        return False
    if filters.document_ids and chunk.document_id not in filters.document_ids:
        return False

    if doc_meta is not None:
        # 2. Regulator filter
        if filters.regulator:
            doc_reg = (getattr(doc_meta, "regulator", None) or "").upper()
            if doc_reg != filters.regulator.upper():
                return False

        # 3. Domain filter
        if filters.domain:
            doc_dom = (getattr(doc_meta, "domain", None) or "").upper()
            if doc_dom != filters.domain.upper():
                return False

        # 4. Date range filters (issue_date: YYYY-MM-DD)
        if filters.start_date:
            if not doc_meta.issue_date or doc_meta.issue_date < filters.start_date:
                return False
        if filters.end_date:
            if not doc_meta.issue_date or doc_meta.issue_date > filters.end_date:
                return False
    else:
        # If no document metadata available, reject if domain/regulator/date filters are active
        if filters.regulator or filters.domain or filters.start_date or filters.end_date:
            return False

    return True


class BM25Index:
    """
    In-memory, deterministic BM25 (Okapi) lexical retrieval index.

    Parameters:
    - k1: Term frequency saturation parameter (default: 1.5)
    - b: Document length normalization parameter (default: 0.75)
    - epsilon: Floor parameter for negative/zero IDF terms (default: 0.25)
    """

    def __init__(self, k1: float = 1.5, b: float = 0.75, epsilon: float = 0.25, *, metadata_ranking: bool = True):
        self.k1 = k1
        self.b = b
        self.epsilon = epsilon
        self.metadata_ranking = metadata_ranking

        # Indexed documents / chunks
        self.chunks: List[ChunkRecord] = []
        self.doc_metadata: Dict[str, DocumentRecord] = {}

        # Corpus statistics
        self.corpus_size: int = 0
        self.avg_doc_len: float = 0.0
        self.doc_lengths: List[int] = []

        # Term frequencies per chunk and inverted document frequencies
        self.term_freqs: List[Counter] = []
        self.inverted_index: Dict[str, List[int]] = {}  # term -> list of chunk indices
        self.idf: Dict[str, float] = {}
        self.titles: Dict[str, Set[str]] = {}
        self.identifier_postings: Dict[str, List[int]] = {}

    def build_from_chunks(
        self,
        chunks: List[ChunkRecord],
        documents: Optional[Dict[str, DocumentRecord]] = None,
    ) -> "BM25Index":
        """
        Build the BM25 index from a list of ChunkRecord objects and optional DocumentRecord metadata.
        """
        self.chunks = list(chunks)
        self.doc_metadata = documents if documents is not None else {}
        self.corpus_size = len(self.chunks)
        self.titles = {doc_id: set(tokenize_text(doc.title)) for doc_id, doc in self.doc_metadata.items()}
        self.identifier_postings = {}

        if self.corpus_size == 0:
            self.avg_doc_len = 0.0
            self.doc_lengths = []
            self.term_freqs = []
            self.inverted_index = {}
            self.idf = {}
            return self

        total_len = 0
        self.doc_lengths = []
        self.term_freqs = []
        self.inverted_index = {}

        # Tokenize each chunk and calculate term frequencies
        references = {doc_id: set(tokenize_text(doc.circular_number)) for doc_id, doc in self.doc_metadata.items()
                      if doc.circular_number}
        for idx, chunk in enumerate(self.chunks):
            tokens = tokenize_text(chunk.text)
            if chunk.metadata.get("extraction_schema") == "structure_v1":
                heading = chunk.metadata.get("section_heading") or ""
                locator = chunk.metadata.get("source_locator") or {}
                label = locator.get("label", "") if chunk.metadata.get("element_type") in {"equation", "figure", "table"} else ""
                tokens.extend(tokenize_text(f"{heading} {label}"))
            doc_len = len(tokens)
            self.doc_lengths.append(doc_len)
            total_len += doc_len

            tf = Counter(tokens)
            self.term_freqs.append(tf)
            for reference in references.get(chunk.document_id, ()):
                if any(c.isdigit() for c in reference) and (len(reference) >= 5 or any(c in reference for c in "-/.")):
                    self.identifier_postings.setdefault(reference, []).append(idx)

            for term in tf.keys():
                if term not in self.inverted_index:
                    self.inverted_index[term] = []
                self.inverted_index[term].append(idx)

        self.avg_doc_len = total_len / self.corpus_size if self.corpus_size > 0 else 0.0

        # Calculate standard Okapi BM25 IDF:
        # IDF(q) = ln( (N - n(q) + 0.5) / (n(q) + 0.5) + 1.0 )
        self.idf = {}
        for term, doc_indices in self.inverted_index.items():
            n_q = len(doc_indices)
            idf_val = math.log((self.corpus_size - n_q + 0.5) / (n_q + 0.5) + 1.0)
            # Ensure non-negative IDF via epsilon smoothing
            self.idf[term] = max(idf_val, self.epsilon)

        return self

    def overview(self, query: str, top_k: int, filters: Optional[RetrievalFilter]) -> RetrievalResponse:
        """Rank section evidence within the authorized scope, preserving document coverage."""
        focus = document_focus(query) or "overview"
        ranked = []
        for chunk in self.chunks:
            doc = self.doc_metadata.get(chunk.document_id)
            if (doc and _matches_filter(chunk, doc, filters) and len(chunk.text.split()) >= 5
                    and chunk.metadata.get("element_type") not in {"equation", "table", "figure", "heading"}):
                priority = evidence_priority(focus, chunk.text, chunk.metadata.get("section_heading") or "")
                if priority:
                    # The title helps distinguish opening prose from unlabelled front matter.
                    title_match = (focus in {"plain", "overview"} and chunk.page_start == 1
                                   and bool(self.titles.get(doc.document_id, set()) & set(tokenize_text(chunk.text))))
                    ranked.append((2 * priority + int(title_match), chunk))
        ranked.sort(key=lambda row: (-row[0], row[1].page_start, row[1].metadata.get("chunk_index") or 0,
                                     row[1].chunk_id))
        eligible = [chunk for _, chunk in ranked]
        first = {}
        remaining = []
        for chunk in eligible:
            if chunk.document_id in first:
                remaining.append(chunk)
            else:
                first[chunk.document_id] = chunk
        chosen = [*first.values(), *remaining][:top_k]
        results = [self._result(chunk, rank, 0.0) for rank, chunk in enumerate(chosen, start=1)]
        return RetrievalResponse(query=query, total_results=len(results), results=results)

    def definition(
        self, query: str, topic: tuple[str, ...], top_k: int, filters: Optional[RetrievalFilter],
    ) -> RetrievalResponse:
        """Find body passages on a page explicitly headed as the requested definition."""
        headings = {topic + ("definition",), ("definition", "of") + topic,
                    topic + ("statement",), ("statement", "of") + topic}
        if topic[-1] in {"lemma", "theorem", "corollary", "proposition"}:
            headings.add(topic)
        rarest = min(topic, key=lambda term: len(self.inverted_index.get(term, ())))
        sections = {}
        for index in self.inverted_index.get(rarest, ()):
            chunk = self.chunks[index]
            meta = chunk.metadata
            if (meta.get("extraction_schema") != "structure_v1"
                    or not isinstance(meta.get("section_index"), int)
                    or tuple(tokenize_text(meta.get("section_heading"))) not in headings
                    or not _matches_filter(chunk, self.doc_metadata.get(chunk.document_id), filters)
                    or chunk.page_start != chunk.page_end
                    or len(re.findall(r"\b[^\W\d_]{2,}\b", chunk.text)) < 3
                    or meta.get("element_type") in {"heading", "figure", "table"}):
                continue
            statement = definition_statement(chunk.text, topic)
            setting = meta.get("element_type") == "list" or definition_setting(chunk.text)
            # Prefer readable statements and their setup to short labels or dangling equation glyphs.
            priority = 4 if statement and chunk.text.rstrip().endswith((".", "!", "?")) else (
                3 if setting else 2 if statement else 1
            )
            section = (chunk.document_id, chunk.page_start, meta["section_index"])
            sections.setdefault(section, []).append((priority, index))

        sections = {key: passages for key, passages in sections.items()
                    if any(priority in (2, 4) for priority, _ in passages)}
        if not sections:
            return RetrievalResponse(query=query, total_results=0, results=[])
        # Keep a single section together so hypotheses cannot migrate between sources.
        key = min(sections, key=lambda section: (-max(priority for priority, _ in sections[section]), section[1], section))
        matches = sorted(sections[key], key=lambda row: (-row[0], row[1]))[:top_k]
        results = [self._result(self.chunks[index], rank, float(priority))
                   for rank, (priority, index) in enumerate(matches, start=1)]
        return RetrievalResponse(query=query, total_results=len(results), results=results)

    def _result(self, chunk: ChunkRecord, rank: int, score: float) -> RetrievalResult:
        doc = self.doc_metadata.get(chunk.document_id)
        return RetrievalResult(
            chunk_id=chunk.chunk_id,
            document_id=chunk.document_id,
            title=doc.title if doc else None,
            circular_number=doc.circular_number if doc else None,
            issue_date=doc.issue_date if doc else None,
            effective_date=doc.effective_date if doc else None,
            regulator=getattr(doc, "regulator", None) if doc else None,
            domain=getattr(doc, "domain", None) if doc else None,
            collection_id=getattr(doc, "collection_id", None) or chunk.collection_id,
            sha256=doc.sha256 if doc else None,
            page_start=chunk.page_start,
            page_end=chunk.page_end,
            text=chunk.text,
            score=round(score, 6),
            rank=rank,
            is_ocr=chunk.is_ocr,
            metadata=chunk.metadata,
        )

    def search(
        self,
        query: str,
        top_k: int = 5,
        filters: Optional[RetrievalFilter] = None,
        raw_query: Optional[str] = None,
    ) -> RetrievalResponse:
        """
        Execute BM25 lexical search over indexed chunks with optional pre-fusion metadata filtering.

        Features:
        - Deterministic scoring.
        - Pre-fusion filtering: discards candidates outside filter criteria before ranking.
        - Stable tie-breaker: sort primarily by score descending, secondarily by chunk_id ascending.
        - Safe validation: empty queries return empty results; invalid top_k is handled safely.
        """
        if top_k <= 0 or self.corpus_size == 0:
            return RetrievalResponse(query=query, total_results=0, results=[])

        query_tokens = list(dict.fromkeys(tokenize_text(query)))
        if not query_tokens:
            return RetrievalResponse(query=query, total_results=0, results=[])

        # Candidate chunks that contain at least one query term
        candidate_indices: Set[int] = set()
        exact_candidates = set()
        active_terms = {}
        for token in query_tokens:
            if self.metadata_ranking:
                exact_candidates.update(self.identifier_postings.get(token, ()))
            if token in self.inverted_index:
                active_terms[token] = 1.0
            elif self.metadata_ranking and token.isalpha() and len(token) > 4:
                variants = [token[:-1]] if token.endswith("s") else [token + "s"]
                if token.endswith("ies"):
                    variants.append(token[:-3] + "y")
                for variant in variants:
                    if variant in self.inverted_index:
                        active_terms[variant] = max(0.6, active_terms.get(variant, 0.0))
        for token in active_terms:
            candidate_indices.update(self.inverted_index[token])
        candidate_indices.update(exact_candidates)

        if not candidate_indices:
            return RetrievalResponse(query=query, total_results=0, results=[])

        # Score candidate chunks
        scores: List[Tuple[float, str, int]] = []  # (score, chunk_id, idx)
        query_terms = set(query_tokens)
        phrases = [" ".join(tokenize_text(value)) for value in re.findall(r'"([^"\n]{1,120})"', raw_query or query)]
        phrases = [phrase for phrase in phrases if phrase and " " in phrase][:3]

        for idx in candidate_indices:
            chunk = self.chunks[idx]
            doc_meta = self.doc_metadata.get(chunk.document_id)

            # Apply pre-ranking metadata filter
            if not _matches_filter(chunk, doc_meta, filters):
                continue

            score = 0.0
            doc_len = self.doc_lengths[idx]
            tf_map = self.term_freqs[idx]
            len_norm = 1.0 - self.b + self.b * (doc_len / self.avg_doc_len if self.avg_doc_len > 0 else 1.0)

            for token, weight in active_terms.items():
                if token in tf_map:
                    tf = tf_map[token]
                    idf = self.idf[token]
                    # Okapi BM25 formula: IDF * (TF * (k1 + 1)) / (TF + k1 * (1 - b + b * (doc_len / avg_len)))
                    num = tf * (self.k1 + 1.0)
                    denom = tf + self.k1 * len_norm
                    score += weight * idf * (num / denom)

            if self.metadata_ranking:
                title_matches = query_terms.intersection(self.titles.get(chunk.document_id, ()))
                heading = chunk.metadata.get("section_heading")
                heading_matches = query_terms.intersection(tokenize_text(heading)) if isinstance(heading, str) else set()
                score += 0.35 * len(title_matches) + 0.20 * len(heading_matches)
                if phrases:
                    text_terms = " " + " ".join(tokenize_text(chunk.text)) + " "
                    score += sum(1.0 for phrase in phrases if f" {phrase} " in text_terms)
                if idx in exact_candidates:
                    score += 1.0

            if score > 0.0 or idx in exact_candidates:
                scores.append((score, chunk.chunk_id, idx))

        # Stable sort: score DESC, chunk_id ASC
        top_scores = heapq.nsmallest(top_k, scores, key=lambda x: (x[2] not in exact_candidates, -x[0], x[1]))

        results: List[RetrievalResult] = []
        for rank, (score, _, idx) in enumerate(top_scores, start=1):
            chunk = self.chunks[idx]
            results.append(self._result(chunk, rank, score))

        return RetrievalResponse(
            query=query,
            total_results=len(results),
            results=results,
        )
