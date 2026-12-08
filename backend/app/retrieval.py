"""Retrieval: pgvector similarity search, optionally fused with Postgres full-text search."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass

import numpy as np

from .config import get_settings
from .db import get_pool
from .embeddings import get_embedder


@dataclass
class Hit:
    chunk_id: int
    document: str  # file name
    title: str  # document title
    source_type: str
    page_start: int | None
    page_end: int | None
    section: str | None
    content: str
    similarity: float

    @property
    def location(self) -> str:
        if self.page_start is not None:
            if self.page_end and self.page_end != self.page_start:
                return f"pp. {self.page_start}-{self.page_end}"
            return f"p. {self.page_start}"
        section = self.section or ""
        # Markdown heading paths start with the document's own H1; drop it.
        if section.startswith(self.title):
            section = section[len(self.title) :].lstrip(" >")
        return section or "Introduction"

    @property
    def citation_label(self) -> str:
        return f"{self.title}, {self.location}" if self.location else self.title

    def to_dict(self) -> dict:
        return {**asdict(self), "location": self.location, "label": self.citation_label}


_COLUMNS = """c.id, d.name, d.title, d.source_type, c.page_start, c.page_end,
               c.section, c.content, 1 - (c.embedding <=> %(qvec)s) AS similarity"""

_VECTOR_SQL = f"""
    SELECT {_COLUMNS}
    FROM chunks c JOIN documents d ON d.id = c.document_id
    ORDER BY c.embedding <=> %(qvec)s
    LIMIT %(limit)s"""

# Keyword search ranked with BM25, computed from Postgres's full-text index.
#
# Postgres's own ts_rank has no inverse document frequency: in a corpus about
# passwords, "password" counts as much as "argon2id", so long chunks that repeat
# common words win. BM25 weights each term by how rare it is across the corpus
# and dampens repeats and long chunks. Natural questions rarely contain every
# keyword of the passage that answers them, so any matching term qualifies a
# chunk (OR, not AND).
#
# Document frequencies come from ts_stat over all chunks on every query, which
# is instant at demo scale (a few hundred chunks); a large corpus would keep
# them in a table updated at ingest time.
BM25_K1, BM25_B = 1.2, 0.75

_KEYWORD_SQL = f"""
    WITH terms AS (
        SELECT DISTINCT lexeme FROM unnest(to_tsvector('english', %(text)s))
    ),
    corpus AS (
        SELECT count(*)::float AS n, avg(length(content))::float AS avgdl FROM chunks
    ),
    df AS (
        SELECT word AS lexeme, ndoc::float AS ndoc
        FROM ts_stat('SELECT fts FROM chunks')
        WHERE word IN (SELECT lexeme FROM terms)
    ),
    matches AS (
        SELECT c.id, length(c.content)::float AS dl, u.lexeme,
               array_length(u.positions, 1)::float AS tf
        FROM chunks c, unnest(c.fts) u
        WHERE c.fts @@ to_tsquery('english',
                  replace(plainto_tsquery('english', %(text)s)::text, ' & ', ' | '))
          AND u.lexeme IN (SELECT lexeme FROM terms)
    ),
    scored AS (
        SELECT m.id,
               sum(ln(1 + (corpus.n - df.ndoc + 0.5) / (df.ndoc + 0.5))
                   * m.tf * {BM25_K1 + 1}
                   / (m.tf + {BM25_K1} * (1 - {BM25_B} + {BM25_B} * m.dl / corpus.avgdl))) AS bm25
        FROM matches m JOIN df USING (lexeme) CROSS JOIN corpus
        GROUP BY m.id
    )
    SELECT {_COLUMNS}
    FROM scored s JOIN chunks c ON c.id = s.id JOIN documents d ON d.id = c.document_id
    ORDER BY s.bm25 DESC
    LIMIT %(limit)s"""

RRF_K = 60  # the usual constant for reciprocal rank fusion


def _hit(r: dict) -> Hit:
    return Hit(
        chunk_id=r["id"],
        document=r["name"],
        title=r["title"],
        source_type=r["source_type"],
        page_start=r["page_start"],
        page_end=r["page_end"],
        section=r["section"],
        content=r["content"],
        similarity=round(float(r["similarity"]), 4),
    )


def fuse(*rankings: list[Hit], k: int = RRF_K) -> list[Hit]:
    """Reciprocal rank fusion: score = sum of 1 / (k + rank) over the rankings
    a chunk appears in. Rewards chunks that both searches agree on without
    having to compare cosine similarity with keyword scores directly."""
    scores: dict[int, float] = {}
    hits: dict[int, Hit] = {}
    for ranking in rankings:
        for rank, h in enumerate(ranking, 1):
            scores[h.chunk_id] = scores.get(h.chunk_id, 0.0) + 1 / (k + rank)
            hits.setdefault(h.chunk_id, h)
    return [hits[i] for i in sorted(scores, key=lambda i: scores[i], reverse=True)]


def search(question: str, top_k: int | None = None, mode: str | None = None) -> tuple[list[Hit], int]:
    """Return the top_k best chunks (unfiltered) and retrieval time in ms.

    Every hit carries its cosine similarity to the question, whichever search
    found it, so the relevance gate works the same way in both modes."""
    settings = get_settings()
    top_k = top_k or settings.top_k
    mode = mode or settings.retrieval_mode
    t0 = time.perf_counter()
    qvec = np.array(get_embedder().embed_query(question), dtype=np.float32)
    with get_pool().connection() as conn:
        # Widen the HNSW candidate list so top results are exact in practice.
        conn.execute("SET hnsw.ef_search = 100")
        if mode in ("vector", "keyword"):  # single searches, for comparison and debugging
            sql = _VECTOR_SQL if mode == "vector" else _KEYWORD_SQL
            rows = conn.execute(sql, {"qvec": qvec, "text": question, "limit": top_k}).fetchall()
            hits = [_hit(r) for r in rows]
        else:
            n = max(settings.hybrid_candidates, top_k)
            params = {"qvec": qvec, "text": question, "limit": n}
            vector = [_hit(r) for r in conn.execute(_VECTOR_SQL, params).fetchall()]
            keyword = [_hit(r) for r in conn.execute(_KEYWORD_SQL, params).fetchall()]
            hits = fuse(vector, keyword)[:top_k]
    ms = int((time.perf_counter() - t0) * 1000)
    return hits, ms


def relevant(hits: list[Hit], min_similarity: float | None = None) -> list[Hit]:
    threshold = get_settings().min_similarity if min_similarity is None else min_similarity
    return [h for h in hits if h.similarity >= threshold]
