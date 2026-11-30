"""Small source-backed adjacency index built only from authorized research passages."""
from collections import defaultdict, deque
from dataclasses import dataclass
from hashlib import sha256
import re

from app.research.evidence import Passage
from app.research.statements import fact_context_safe


GRAPH_SCHEMA = "source_graph_v1"
MAX_NODES = 192
MAX_EDGES = 192
_NAME = r"[a-z][a-z\d]*(?:[ -][a-z\d]+){0,4}"
_RELATION = re.compile(
    rf"(?P<left>{_NAME}) (?P<verb>depends on|is defined as|means|is part of|uses|references|reports|supersedes|is derived from) "
    rf"(?P<right>{_NAME})[.]?", re.ASCII | re.I,
)
_QUALIFIED = re.compile(r"\b(?:not|never|proposed|example|assumed|if|unless|may|might|can|could|only|at least|at most|under|during|without)\b", re.I)
_VERBS = {"depends on": "depends_on", "is defined as": "defines", "means": "defines", "is part of": "part_of",
          "uses": "uses", "references": "references", "reports": "reports", "supersedes": "supersedes",
          "is derived from": "derived_from"}


def _identifier(*parts: str) -> str:
    return sha256("\0".join((GRAPH_SCHEMA, *parts)).encode()).hexdigest()[:24]


@dataclass(frozen=True, slots=True)
class Edge:
    id: str
    left: str
    right: str
    relation: str
    source: Passage


class SourceGraph:
    def __init__(self, scope: str):
        self.scope = scope
        self.names: dict[str, str] = {}
        self.adjacency: dict[str, list[Edge]] = defaultdict(list)
        self.edges: dict[str, Edge] = {}
        self.clipped = False

    def add(self, passage: Passage):
        chunk = passage.chunk
        if chunk.is_ocr or chunk.metadata.get("research_clipped"):
            return
        match = _RELATION.fullmatch(passage.text)
        if not match or _QUALIFIED.search(passage.text):
            return
        # Guard qualifications in the adjacent spans of the same document.
        parts = passage.document.chunks
        position = parts.index(chunk)
        previous = parts[position - 1].text[-240:] + "\n" if position and not chunk.text[:passage.start].strip() else ""
        end = passage.start + len(passage.text)
        following = "\n" + parts[position + 1].text[:240] if position + 1 < len(parts) and not chunk.text[end:].strip() else ""
        if not fact_context_safe(previous + chunk.text + following, len(previous) + passage.start, passage.text):
            return
        names = [" ".join(match[key].lower().split()) for key in ("left", "right")]
        if names[0] == names[1] or any(len(name) < 3 for name in names):
            return
        if len(self.names) + sum(name not in self.names for name in names) > MAX_NODES or len(self.edges) >= MAX_EDGES:
            self.clipped = True
            return
        left, right = (self.names.setdefault(name, _identifier(self.scope, name)) for name in names)
        relation = _VERBS[match["verb"].lower()]
        key = _identifier(self.scope, passage.document.source.version_id, chunk.chunk_id, str(passage.start), relation)
        if key in self.edges:
            return
        edge = Edge(key, left, right, relation, passage)
        self.edges[key] = edge
        self.adjacency[left].append(edge)
        self.adjacency[right].append(edge)

    def seeds(self, query: str) -> list[str]:
        words = " " + " ".join(re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", query.lower())) + " "
        return [self.names[name] for name in sorted(self.names, key=lambda item: (-len(item), item))
                if f" {name} " in words][:4]

    def discover(self, seeds: list[str], check_time) -> list[Passage]:
        pending = deque((node, 0) for node in seeds if node in self.adjacency)
        visited = set(seeds)
        found = set()
        results = []
        scanned = 0
        while pending and len(visited) <= 24:
            check_time()
            node, depth = pending.popleft()
            for edge in self.adjacency[node]:
                scanned += 1
                if scanned > 32 or len(results) == 8:
                    return results
                if edge.id in found:
                    continue
                found.add(edge.id)
                results.append(edge.source)
                neighbor = edge.right if edge.left == node else edge.left
                if depth == 0 and neighbor not in visited and len(visited) < 24:
                    visited.add(neighbor)
                    pending.append((neighbor, 1))
        return results
