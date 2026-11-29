"""Bounded candidate fusion and ranking on one authorized snapshot generation."""
import re
from time import monotonic

from app.retrieval.bm25 import _matches_filter
from app.retrieval.compact import CompactIndex
from app.retrieval.query_plan import QueryPlan
from app.retrieval.rrf import reciprocal_rank_fusion
from app.retrieval.tokenizer import tokenize_text
from app.schemas.retrieval import RetrievalResponse, RetrievalResult

_STOP = frozenset('a about an and are be can did do does for from how in is of on or the to was were what when where which who with would'.split())


def _terms(text):
    return set(tokenize_text(text)) - _STOP


def _matched_phrases(phrases, text):
    return sum(f' {" ".join(tokenize_text(phrase))} ' in text for phrase in phrases)


def rank_passages(results, plan, *, top_k):
    """Promote exact identifiers, meaningful headings and coverage while retaining primary rank."""
    terms = _terms(plan.normalized)
    part_terms = [_terms(part) for part in plan.parts]
    annotated = []
    for position, item in enumerate(results):
        tokens = tokenize_text(item.text)
        body = set(tokens)
        heading = _terms(str(item.metadata.get('section_heading') or ''))
        source = _terms(f'{item.title or ""} {item.circular_number or ""}')
        words = body | heading | source
        exact = len(plan.constraints & words)
        coverage = len(terms & words) / max(len(terms), 1)
        aliases = _matched_phrases(plan.aliases, ' ' + ' '.join(tokens) + ' ')
        phrases = _matched_phrases(plan.phrases, ' ' + ' '.join(tokens) + ' ')
        priority = (1.2 / (position + 4) + 0.22 * coverage + 0.035 * min(len(terms & heading), 3)
                    + 0.07 * min(aliases, 2) + 0.13 * min(exact, 2) + 0.17 * min(phrases, 2))
        annotated.append((priority, item, words))
    annotated.sort(key=lambda row: (-row[0], row[1].chunk_id))

    chosen = []
    seen = set()

    def add(item):
        # Preserve duplicate text from different documents when comparing sources.
        key = (item.document_id, re.sub(r'\s+', ' ', item.text).strip())
        if key not in seen and len(chosen) < top_k:
            seen.add(key)
            chosen.append(item)

    if annotated and top_k:
        add(annotated[0][1])
    for need in part_terms:
        choices = [row for row in annotated if len(need & row[2]) >= min(2, len(need)) and need]
        if choices:
            _, item, _ = max(choices, key=lambda row: (len(need & row[2]), row[0]))
            add(item)
    if plan.intent == 'comparison':
        by_document = {}
        for _, item, _ in annotated:
            by_document.setdefault(item.document_id, item)
        for item in list(by_document.values())[:3]:
            add(item)
    for _, item, _ in annotated:
        add(item)
    return [item.model_copy(update={'rank': rank}) for rank, item in enumerate(chosen, 1)]


def search_generation(generation, plan: QueryPlan, preprocess, *, mode, dense_backend, top_k,
                      filters=None, expand=True, rerank=True, neighbors=True):
    """Run one primary pass and at most one lexical expansion plus three subquestions."""
    top_k = min(top_k, 50)
    if top_k <= 0 or not plan.normalized:
        return RetrievalResponse(query=plan.original, total_results=0)
    deadline = monotonic() + 2.0
    depth = max(top_k, 22 if plan.wide else 14)
    lexical = generation.search_bm25(plan.normalized, depth, filters, preprocess)
    dense = None
    if mode != 'lexical_only':
        try:
            if dense_backend == 'compact':
                dense = generation.compact_index.search(plan.normalized, depth, filters)
            else:
                dense = generation.search_dense(plan.original, depth, filters)
        except (ImportError, RuntimeError, ValueError, MemoryError):
            # The primary lexical candidates are available even if the optional accelerator is not.
            dense = None
    if dense and dense.results and mode == 'dense_only':
        ranked = dense.results
    elif dense and dense.results:
        ranked = reciprocal_rank_fusion([lexical.results, dense.results], top_k=depth, query=plan.original,
                                       neural_scores=dense_backend == 'bge').results
        if dense_backend == 'compact':
            # Compact feature scores are not calibrated for the neural safety-gate score thresholds.
            ranked = [item.model_copy(update={'metadata': {
                key: value for key, value in item.metadata.items() if key != 'retriever_1_score'
            }}) for item in ranked]
    else:
        ranked = lexical.results

    candidates: dict[str, RetrievalResult] = {item.chunk_id: item for item in ranked}
    if expand and len(lexical.results) < depth and (plan.aliases or plan.normalized != plan.original):
        rewritten = ' '.join((plan.normalized, *plan.aliases))
        if monotonic() < deadline:
            expanded = generation.search_bm25(rewritten, 8, filters, preprocess)
            for item in expanded.results:
                candidates.setdefault(item.chunk_id, item)
    if expand:
        for part in plan.parts:
            if monotonic() >= deadline:
                break
            for item in generation.search_bm25(part, 4, filters, preprocess).results:
                candidates.setdefault(item.chunk_id, item)

    if neighbors and plan.wide and monotonic() < deadline:
        for item in ranked[:3]:
            ordinal = item.metadata.get('chunk_index')
            heading = item.metadata.get('section_heading')
            section = item.metadata.get('section_index')
            if not isinstance(ordinal, int) or not isinstance(section, int) or not heading:
                continue
            for offset in (-1, 1):
                neighbor = generation.neighbor_chunks.get((item.document_id, ordinal + offset))
                if (neighbor and neighbor.metadata.get('section_index') == section
                        and neighbor.page_start == item.page_start and _matches_filter(
                            neighbor, generation.documents.get(neighbor.document_id), filters
                        )):
                    candidates.setdefault(neighbor.chunk_id, generation.bm25_index._result(neighbor, len(candidates) + 1, 0))

    selected = list(candidates.values())
    selected = rank_passages(selected, plan, top_k=top_k) if rerank else selected[:top_k]
    return RetrievalResponse(query=plan.original, total_results=len(selected), results=selected)
