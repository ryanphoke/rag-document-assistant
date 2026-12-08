"""Vector search over chunks with pgvector (cosine distance, HNSW index)."""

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


def search(question: str, top_k: int | None = None) -> tuple[list[Hit], int]:
    """Return the top_k most similar chunks (unfiltered) and retrieval time in ms."""
    top_k = top_k or get_settings().top_k
    t0 = time.perf_counter()
    qvec = np.array(get_embedder().embed_query(question), dtype=np.float32)
    with get_pool().connection() as conn:
        # Widen the HNSW candidate list so top_k results are exact in practice.
        conn.execute("SET hnsw.ef_search = 100")
        rows = conn.execute(
            """SELECT c.id, d.name, d.title, d.source_type, c.page_start, c.page_end,
                      c.section, c.content, 1 - (c.embedding <=> %s) AS similarity
               FROM chunks c JOIN documents d ON d.id = c.document_id
               ORDER BY c.embedding <=> %s
               LIMIT %s""",
            (qvec, qvec, top_k),
        ).fetchall()
    ms = int((time.perf_counter() - t0) * 1000)
    hits = [
        Hit(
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
        for r in rows
    ]
    return hits, ms


def relevant(hits: list[Hit], min_similarity: float | None = None) -> list[Hit]:
    threshold = get_settings().min_similarity if min_similarity is None else min_similarity
    return [h for h in hits if h.similarity >= threshold]
