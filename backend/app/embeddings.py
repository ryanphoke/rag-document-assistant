"""Embedding providers.

Anthropic doesn't offer an embeddings model, so this supports two options:

* ``local``  - sentence-transformers (BAAI/bge-small-en-v1.5, 384 dims) on CPU.
               Free, offline, and baked into the Docker image.
* ``voyage`` - Voyage AI, the provider Anthropic recommends. Needs VOYAGE_API_KEY.

Both return L2-normalised vectors, so cosine similarity = dot product.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Protocol

from .config import get_settings


class Embedder(Protocol):
    name: str
    dim: int

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


class LocalEmbedder:
    # BGE models are trained with this instruction prefix on queries (not on
    # passages); it measurably improves retrieval.
    QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer

        self.name = model_name
        self.model = SentenceTransformer(model_name, device="cpu")
        self.dim = self.model.get_embedding_dimension()
        self._prefix = self.QUERY_PREFIX if "bge" in model_name.lower() else ""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vecs = self.model.encode(texts, batch_size=32, normalize_embeddings=True)
        return [v.tolist() for v in vecs]

    def embed_query(self, text: str) -> list[float]:
        return self.model.encode(self._prefix + text, normalize_embeddings=True).tolist()


class VoyageEmbedder:
    DIMS = {"voyage-3.5": 1024, "voyage-3.5-lite": 1024, "voyage-3-large": 1024}

    def __init__(self, model_name: str, api_key: str | None):
        import voyageai  # optional dependency: pip install voyageai

        self.name = model_name
        self.client = voyageai.Client(api_key=api_key)
        self.dim = self.DIMS.get(model_name, 1024)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), 128):
            res = self.client.embed(texts[i : i + 128], model=self.name, input_type="document")
            out.extend(res.embeddings)
        return out

    def embed_query(self, text: str) -> list[float]:
        return self.client.embed([text], model=self.name, input_type="query").embeddings[0]


@lru_cache
def get_embedder() -> Embedder:
    s = get_settings()
    if s.embedding_provider == "voyage":
        return VoyageEmbedder(s.voyage_model, s.voyage_api_key)
    if s.embedding_provider == "local":
        return LocalEmbedder(s.local_embedding_model)
    raise ValueError(f"Unknown EMBEDDING_PROVIDER: {s.embedding_provider!r}")
