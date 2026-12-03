"""Hybrid lexical and optional local semantic retrieval over policy documents."""

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from threading import RLock

from registrar_agent.knowledge.loader import Chunk, load_chunks

STOPWORDS = frozenset("""
a about am an and any are as at be been but by can could do does for from get got
have how i if in is it its me my of on or our please should so than that the their
them then there these they this to tell us was we what when where which who why
will with would you your know need want explain
""".split())

SYNONYMS = {
    "gpa": ["grade", "point"],
    "drop": ["withdrawal"],
    "withdraw": ["withdrawal"],
    "privacy": ["ferpa"],
    "parent": ["consent", "ferpa"],
    "overload": ["credit", "load"],
    "honor": ["latin"],
    "deadline": ["calendar"],
    "graduate": ["graduation"],
}


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+(?:/[a-z]+)?", text.lower())
    return [_stem(word) for word in words if word not in STOPWORDS]


@dataclass(frozen=True)
class SearchHit:
    chunk: Chunk
    score: float
    method: str = "bm25"


class KnowledgeBase:
    """An in-memory BM25 index over knowledge-base chunks."""

    def __init__(self, chunks: list[Chunk], k1: float = 1.4, b: float = 0.75, embedder=None) -> None:
        self.chunks = chunks
        self.embedder = embedder
        self._root = None
        self._source_version = None
        self._refresh_lock = RLock()
        self.k1, self.b = k1, b
        # Title and section headings are repeated so they weigh more than body text.
        self._docs = [
            Counter(tokenize(f"{c.title} {c.section} {c.section} {c.text}")) for c in chunks
        ]
        self._lengths = [sum(doc.values()) for doc in self._docs]
        self._avg_length = sum(self._lengths) / max(1, len(self._lengths))
        document_frequency: Counter[str] = Counter()
        for doc in self._docs:
            document_frequency.update(doc.keys())
        n = len(chunks)
        self._idf = {
            term: math.log(1 + (n - df + 0.5) / (df + 0.5))
            for term, df in document_frequency.items()
        }

    @classmethod
    def from_directory(cls, root: str | Path, embedder=None) -> "KnowledgeBase":
        kb = cls(load_chunks(root), embedder=embedder)
        kb._root = Path(root)
        kb._source_version = kb._current_source_version()
        return kb

    def _current_source_version(self):
        if self._root is None:
            return None
        entries = []
        for path in sorted(self._root.rglob("*.md")):
            if "archive" in path.relative_to(self._root).parts:
                continue
            try:
                stat = path.stat()
                entries.append((str(path.relative_to(self._root)), stat.st_mtime_ns, stat.st_size))
            except OSError:
                continue
        return tuple(entries)

    def _refresh(self):
        version = self._current_source_version()
        if self._root is None or version == self._source_version:
            return
        updated = KnowledgeBase(load_chunks(self._root), self.k1, self.b, self.embedder)
        self.chunks, self._docs, self._lengths = updated.chunks, updated._docs, updated._lengths
        self._avg_length, self._idf = updated._avg_length, updated._idf
        self._source_version = version

    def covers(self, query: str, min_score: float = 2.5) -> bool:
        """True when some section matches the question on its words (BM25 only).

        Off-topic questions ("tell me a joke", "the weather") score below the
        same threshold the search uses, so this separates them reliably.
        """
        saved = self.embedder
        with self._refresh_lock:
            self._refresh()
            try:
                self.embedder = None
                return bool(self._search(query, 1, min_score))
            finally:
                self.embedder = saved

    def search(self, query: str, limit: int = 3, min_score: float = 2.5) -> list[SearchHit]:
        with self._refresh_lock:
            self._refresh()
            return self._search(query, limit, min_score)

    def _search(self, query: str, limit: int = 3, min_score: float = 2.5) -> list[SearchHit]:
        """Return the best matches, or nothing when no section is a good enough match."""
        terms = tokenize(query)
        terms += [_stem(s) for t in terms for s in SYNONYMS.get(t, [])]
        normalized = set(terms)
        if normalized.intersection({"record", "academic"}) and normalized.intersection({"send", "sent", "deliver", "university"}):
            terms.extend(["transcript", "transcript"])
        hits = []
        for chunk, doc, length in zip(self.chunks, self._docs, self._lengths):
            score = 0.0
            for term in set(terms):
                frequency = doc.get(term, 0)
                if not frequency:
                    continue
                norm = self.k1 * (1 - self.b + self.b * length / self._avg_length)
                score += self._idf[term] * frequency * (self.k1 + 1) / (frequency + norm)
            if score >= min_score:
                hits.append(SearchHit(chunk, round(score, 2)))
        hits.sort(key=lambda hit: hit.score, reverse=True)
        # Fuse semantic and lexical rankings without mixing incomparable raw scores.
        # If embeddings are unavailable, preserve the original BM25 behavior.
        if not self.embedder or not terms or not self.chunks:
            return hits[:limit]
        similarities = self.embedder.similarities(query, self.chunks)
        if similarities is None or len(similarities) != len(self.chunks):
            return hits[:limit]
        lexical = {id(hit.chunk): rank for rank, hit in enumerate(hits, 1)}
        dense = sorted(range(len(similarities)), key=lambda i: similarities[i], reverse=True)
        # Restrict semantic-only results to strong similarities; no fabricated sources.
        dense = [i for i in dense if similarities[i] >= 0.65]
        dense_rank = {i: rank for rank, i in enumerate(dense, 1)}
        combined = []
        for i, chunk in enumerate(self.chunks):
            lr, dr = lexical.get(id(chunk)), dense_rank.get(i)
            if lr is None and dr is None:
                continue
            score = (1 / (60 + lr) if lr else 0) + (1 / (60 + dr) if dr else 0)
            combined.append(SearchHit(chunk, round(score, 6), "hybrid"))
        combined.sort(key=lambda hit: hit.score, reverse=True)
        return combined[:limit]
