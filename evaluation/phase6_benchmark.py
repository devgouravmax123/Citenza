"""Offline comparison against immutable historical evidence labels and separate synthetic splits."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
from statistics import mean
import sys
from time import perf_counter

os.environ.update(APP_ENV="test", PYTHON_DOTENV_DISABLED="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                  STORAGE_PROVIDER="local", SYNTHESIS_PROVIDER="mock")
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from app.grounding.relevance import filter_relevant_candidates
from app.ingestion.chunker import TextChunker
from app.retrieval.adaptive import search_generation
from app.retrieval.bm25 import BM25Index
from app.retrieval.query_plan import plan_query
from app.retrieval.service import RetrievalService, SnapshotGeneration
from app.schemas.document import ChunkRecord, DocumentRecord, PageContent
from app.schemas.retrieval import RetrievalFilter
from evaluation.legacy_regulatory_pin import verify_pin
from evaluation.stage_d_benchmark import StageDBenchmarkRunner

K = (1, 3, 5, 10)


@dataclass(frozen=True)
class Case:
    id: str
    question: str
    kind: str
    gold: frozenset
    document: str | None = None


def generation(cid, chunks, docs):
    index = BM25Index().build_from_chunks(chunks, docs)
    return SnapshotGeneration(cid, "offline", index, None, chunks, docs)


def historical():
    runner = StageDBenchmarkRunner(retrieval_mode="lexical_only")
    runner.initialize_retrievers()
    _, sebi_cases, docs, chunks = verify_pin()
    sebi = generation("sebi_cscrf", [ChunkRecord(**{**row, 'collection_id': 'sebi_cscrf'}) for row in chunks],
                      {key: DocumentRecord(**{**row, 'collection_id': 'sebi_cscrf'}) for key, row in docs.items()})
    for cid, gen in {**runner._generations, "sebi_cscrf": sebi}.items():
        records = {'sebi_cscrf': lambda: sebi_cases, 'cisa_playbooks': runner.adapter.load_cisa,
                   'general_synthetic': runner.adapter.load_general}[cid]()
        cases = []
        for case in records:
            gold = case.expected_chunk_ids
            if cid == 'cisa_playbooks':
                gold = [(doc, page) for doc in case.expected_document_ids for page in case.expected_pages]
            cases.append(Case(case.query_id, case.query_text, case.category,
                              frozenset(gold) if case.normalized_outcome.value == 'ANSWERABLE' else frozenset()))
        yield cid, gen, cases


def synthetic(split, fixture, *, structure_version=2):
    cid = 'phase6_' + split
    chunks = []
    docs = {}
    chunker = TextChunker(structure_aware=structure_version > 0, structure_version=structure_version)
    for key, pages in fixture['documents'].items():
        docs[key] = DocumentRecord(document_id=key, title=pages[0].splitlines()[0], source_url='https://example.test',
                                   sha256='a' * 64, pdf_path=key+'.pdf', collection_id=cid)
        chunks.extend(chunk.model_copy(update={'collection_id': cid}) for chunk in chunker.chunk_document(key, [
            PageContent(page_number=index, text=page) for index, page in enumerate(pages, 1)
        ]))
    return generation(cid, chunks, docs), [Case(row['id'], row['question'], row['kind'],
                                               frozenset(map(tuple, row['gold'])), row.get('document'))
                                           for row in fixture['cases']]


def relevance(item, labels):
    return set(label for label in labels if (
        label == item.chunk_id if isinstance(label, str) else
        label[0] == item.document_id and item.page_start <= label[1] <= item.page_end
    ))


def score(results, case, gen):
    hits = [relevance(item, case.gold) for item in results]
    gold_documents = {label[0] if not isinstance(label, str) else chunk.document_id
                      for chunk in gen.chunks for label in relevance(chunk, case.gold)}
    relevant_count = sum(bool(relevance(chunk, case.gold)) for chunk in gen.chunks)
    metrics = {}
    for k in K:
        covered = set().union(*hits[:k])
        metrics[f'recall@{k}'] = len(covered) / len(case.gold)
        metrics[f'hit@{k}'] = float(bool(covered))
        metrics[f'precision@{k}'] = sum(map(bool, hits[:k])) / k
        ideal = sum(1 / math.log2(rank + 2) for rank in range(min(relevant_count, k)))
        actual = sum(bool(unit) / math.log2(rank + 2) for rank, unit in enumerate(hits[:k]))
        metrics[f'ndcg@{k}'] = actual / ideal if ideal else 0
        doc_hits = gold_documents.intersection(item.document_id for item in results[:k])
        metrics[f'document_recall@{k}'] = len(doc_hits) / len(gold_documents) if gold_documents else 0
    metrics['mrr'] = next((1 / rank for rank, hit in enumerate(hits, 1) if hit), 0)
    return metrics


def retrieve(gen, case, variant):
    plan = plan_query(case.question)
    filters = RetrievalFilter(document_id=case.document) if case.document else None
    advanced = variant.startswith('adaptive')
    if plan.intent == 'summary':
        preview = gen.bm25_index.overview(case.question, 10, filters)
        if advanced and plan.singular_summary and len({r.document_id for r in preview.results}) > 1:
            return [], 'clarification'
        return preview.results, 'summary'
    if variant == 'baseline':
        return gen.search_bm25(case.question, 10, filters, RetrievalService.preprocess_query).results, 'ordinary'
    mode = 'dense_only' if variant == 'compact_dense' else 'hybrid' if 'compact' in variant or variant == 'bge' else 'lexical_only'
    return search_generation(gen, plan, RetrievalService.preprocess_query, mode=mode,
                             dense_backend='bge' if variant == 'bge' else 'compact', top_k=10,
                             filters=filters, expand=advanced or variant == 'expanded_lexical',
                             rerank=advanced or variant == 'ranked_lexical',
                             neighbors=advanced or variant == 'neighbors_only').results, 'ordinary'


def percentile(values, p):
    return sorted(values)[min(len(values) - 1, math.ceil(len(values) * p) - 1)] if values else 0


def evaluate(gen, cases, variant, repeats):
    timings = []
    observations = []
    for iteration in range(repeats):
        for case in cases:
            start = perf_counter()
            results, lane = retrieve(gen, case, variant)
            timings.append((perf_counter() - start) * 1000)
            if iteration:
                continue
            policy = 'sebi_cscrf_strict' if gen.collection_id == 'sebi_cscrf' else 'general_static'
            # Proxy only: this does not run synthesis, the scope evaluator or the full safety gate.
            retained = results if lane == 'summary' else filter_relevant_candidates(case.question, results, policy)[0]
            observations.append({'id': case.id, 'kind': case.kind, 'answerable': bool(case.gold),
                                 'rank': score(results, case, gen) if case.gold else None,
                                 'relevance_filter_empty': not retained,
                                 'clarification': lane == 'clarification',
                                 'scope_violation': any(item.document_id not in gen.documents or
                                                        item.collection_id not in (None, gen.collection_id) or
                                                        (case.document and item.document_id != case.document) for item in results)})
    return observations, timings


def peak_rss_mib():
    if os.name == 'nt':
        import ctypes as c
        from ctypes import wintypes as w
        class Counters(c.Structure):
            _fields_ = [('size', w.DWORD), ('faults', w.DWORD), ('peak', c.c_size_t),
                        ('other', c.c_size_t * 7)]
        info = Counters()
        c.windll.kernel32.GetCurrentProcess.restype = w.HANDLE
        c.windll.psapi.GetProcessMemoryInfo.argtypes = [w.HANDLE, c.POINTER(Counters), w.DWORD]
        info.size = c.sizeof(info)
        if not c.windll.psapi.GetProcessMemoryInfo(c.windll.kernel32.GetCurrentProcess(), c.byref(info), info.size):
            raise OSError('Cannot measure process peak working set')
        return info.peak / 2**20
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (2**20 if sys.platform == 'darwin' else 1024)


def summarize(rows, latency):
    answerable = [x for x in rows if x['answerable']]
    negative = [x for x in rows if not x['answerable']]
    return {'cases': len(rows), 'answerable': len(answerable),
            'metrics': {key: mean(x['rank'][key] for x in answerable) for key in answerable[0]['rank']} if answerable else {},
            'relevance_empty_on_answerable': sum(x['relevance_filter_empty'] for x in answerable),
            'relevance_empty_on_unanswerable': sum(x['relevance_filter_empty'] for x in negative),
            'unanswerable': len(negative), 'clarifications': sum(x['clarification'] for x in rows),
            'scope_violations': sum(x['scope_violation'] for x in rows),
            'latency_ms': {'median': percentile(latency, .5), 'p95': percentile(latency, .95), 'max': max(latency)}}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--variant', choices=('baseline', 'expanded_lexical', 'ranked_lexical', 'adaptive_lexical',
                                               'compact_hybrid', 'compact_dense', 'adaptive_compact', 'bge'), default='baseline')
    parser.add_argument('--repeats', type=int, default=4, choices=range(1, 21))
    parser.add_argument('--synthetic-only', action='store_true', help='Run without historical fixtures and Git history')
    parser.add_argument('--stress', action='store_true', help='Also measure a generation near the compact lane limit')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    started = perf_counter()
    report = {'configuration': args.variant, 'suite': {}, 'provider_requests': 0, 'provider_tokens': 0}
    data = json.loads((ROOT / 'evaluation/data/phase6_synthetic.json').read_text(encoding='utf-8'))
    suites = [] if args.synthetic_only else list(historical())
    for split, fixture in data.items():
        gen, cases = synthetic(split, fixture)
        suites.append((split, gen, cases))
    report['load_ms'] = (perf_counter() - started) * 1000
    if args.variant == 'bge':
        from app.retrieval.dense import DenseIndex
        from app.retrieval.dense_embedder import DenseEmbedder
        embedder = DenseEmbedder()
        embedding_started = perf_counter()
        for _, gen, _ in suites:
            # Build against the same pinned text, without modifying any historical artifact.
            gen.dense_index = DenseIndex(embedder=embedder)
            gen.dense_index.build_from_chunks(gen.chunks, gen.documents)
        report['offline_bge_indexing_ms'] = (perf_counter() - embedding_started) * 1000
    history_rows, history_latency = [], []
    for key, gen, cases in suites:
        rows, latency = evaluate(gen, cases, args.variant, args.repeats)
        report['suite'][key] = {**summarize(rows, latency), 'runs': rows}
        if key not in data:
            history_rows.extend(rows)
            history_latency.extend(latency)
    if history_rows:
        report['suite']['historical'] = summarize(history_rows, history_latency)
    gen, cases = synthetic('held_out', data['held_out'])
    if args.variant == 'bge':
        gen.dense_index = next(g.dense_index for key, g, _ in suites if key == 'held_out')
    work = cases[:10] * 4
    start = perf_counter()
    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(lambda case: retrieve(gen, case, args.variant), work))
    report['concurrent'] = {'queries': len(work), 'clients': 4, 'elapsed_ms': (perf_counter() - start) * 1000}
    if args.stress:
        from app.retrieval.compact import MAX_CHUNKS
        source = gen.chunks[0]
        start = perf_counter()
        chunks = [source.model_copy(update={
            'chunk_id': f'load_{i}', 'page_start': i + 1, 'page_end': i + 1,
            'text': (source.text + ' ') * 16 + ' '.join(f'channel{j}' for j in range(i, i + 80)),
        }) for i in range(MAX_CHUNKS)]
        stress = generation(gen.collection_id, chunks, gen.documents)
        build_ms = (perf_counter() - start) * 1000
        start = perf_counter()
        retrieve(stress, cases[0], args.variant)
        report['stress'] = {'chunks': len(chunks), 'lexical_build_ms': build_ms,
                            'first_query_ms': (perf_counter() - start) * 1000,
                            'vector_matrix_ready': stress.compact_index._matrix is not None,
                            'vector_matrix_bytes': (stress.compact_index._matrix.nbytes
                                                    if stress.compact_index._matrix is not None else 0),
                            'source_text_bytes': sum(len(chunk.text.encode()) for chunk in chunks)}
    report['peak_rss_mib'] = peak_rss_mib()
    with args.output.open('x', encoding='utf-8') as output:
        json.dump(report, output, indent=2)
    print(json.dumps({key: value for key, value in report.items() if key != 'suite'}))


if __name__ == '__main__':
    main()
