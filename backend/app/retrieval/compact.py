"""Small, deterministic dense feature vectors for character and term similarity."""
from collections import Counter
from functools import lru_cache
from threading import BoundedSemaphore, Lock
from time import monotonic
from zlib import crc32

from app.retrieval.bm25 import _matches_filter
from app.retrieval.tokenizer import tokenize_text
from app.schemas.retrieval import RetrievalResponse

DIMENSIONS = 1024
MAX_CHUNKS = 768
_BUILD_SLOT = BoundedSemaphore(1)
_STOP = frozenset("a an as at about and are be been by can did do does for from had has have how in is it may of on or should the their this to was were what when where which who will with would you your".split())


def _features(token):
    if not token.isalpha() or len(token) < 4:
        return (crc32(('word:' + token).encode()),), ()
    bounded = '^' + token + '$'
    return (crc32(('word:' + token).encode()),), tuple(
        crc32(bounded[i:i + 3].encode()) for i in range(len(bounded) - 2)
    )


def _encode(text, numpy, features):
    vector = numpy.zeros(DIMENSIONS, dtype=numpy.float32)
    counts = Counter(token for token in tokenize_text(text[:12_000]) if token not in _STOP and 2 <= len(token) <= 48)
    for token, count in counts.items():
        exact, grams = features(token)
        weight = min(count, 3) ** 0.5
        for key in exact:
            vector[key % DIMENSIONS] += 2 * weight * (1 if key & DIMENSIONS else -1)
        for key in grams:
            vector[key % DIMENSIONS] += weight * (1 if key & DIMENSIONS else -1) / max(1, len(grams)) ** 0.5
    norm = numpy.linalg.norm(vector)
    if norm:
        vector /= norm
    return vector


class CompactIndex:
    """Derived in memory from one published generation, with no external lookup or artifact."""

    def __init__(self, bm25):
        self._bm25 = bm25
        self._lock = Lock()
        self._matrix = None
        self._unavailable = len(bm25.chunks) > MAX_CHUNKS

    def _build(self, numpy):
        if self._matrix is not None or self._unavailable or not _BUILD_SLOT.acquire(blocking=False):
            return
        try:
            with self._lock:
                if self._matrix is not None or self._unavailable:
                    return
                cache = lru_cache(maxsize=4096)(_features)
                deadline = monotonic() + 1.5
                matrix = numpy.empty((len(self._bm25.chunks), DIMENSIONS), dtype=numpy.float32)
                for idx, chunk in enumerate(self._bm25.chunks):
                    if monotonic() >= deadline:
                        self._unavailable = True
                        return
                    heading = chunk.metadata.get('section_heading')
                    text = (heading + '\n' if isinstance(heading, str) else '') + chunk.text
                    matrix[idx] = _encode(text, numpy, cache)
                matrix.flags.writeable = False
                self._matrix = matrix
        finally:
            _BUILD_SLOT.release()

    def search(self, query, top_k, filters):
        import numpy

        self._build(numpy)
        if self._matrix is None or top_k <= 0:
            return RetrievalResponse(query=query, total_results=0)
        vector = _encode(query, numpy, _features)
        # Filter first. Chunk metadata and durable erasures use the same predicate as lexical search.
        eligible = [i for i, chunk in enumerate(self._bm25.chunks)
                    if _matches_filter(chunk, self._bm25.doc_metadata.get(chunk.document_id), filters)]
        if not eligible:
            return RetrievalResponse(query=query, total_results=0)
        scores = numpy.einsum('ij,j->i', self._matrix[eligible], vector)
        ranked = sorted(((float(score), self._bm25.chunks[idx]) for idx, score in zip(eligible, scores) if score >= .12),
                        key=lambda candidate: (-candidate[0], candidate[1].chunk_id))
        results = [self._bm25._result(chunk, rank, score) for rank, (score, chunk) in enumerate(ranked[:top_k], 1)]
        return RetrievalResponse(query=query, total_results=len(results), results=results)
