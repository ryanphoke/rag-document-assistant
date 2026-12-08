"""Runtime configuration, read from environment variables (see .env.example)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- Database ---------------------------------------------------------
    database_url: str = "postgresql://rag:rag@localhost:5432/rag"

    # --- Embeddings -------------------------------------------------------
    # "local" = sentence-transformers on CPU (free), "voyage" = Voyage AI API.
    embedding_provider: str = "local"
    local_embedding_model: str = "BAAI/bge-small-en-v1.5"
    voyage_model: str = "voyage-3.5-lite"
    voyage_api_key: str | None = None

    # --- Chunking ---------------------------------------------------------
    chunk_size: int = 1200  # characters
    chunk_overlap: int = 200  # characters shared between neighbouring chunks

    # --- Retrieval --------------------------------------------------------
    top_k: int = 6
    # "hybrid" merges vector search with Postgres full-text (keyword) search
    # using reciprocal rank fusion; "vector" uses embeddings only.
    retrieval_mode: str = "hybrid"
    hybrid_candidates: int = 30  # results taken from each search before fusing
    # Chunks scoring below this cosine similarity are discarded. If nothing is
    # left, the API answers "not found" without calling Claude at all.
    min_similarity: float = 0.60

    # --- Claude -----------------------------------------------------------
    claude_model: str = "claude-opus-5-5"
    claude_effort: str = "low"  # low | medium | high | xhigh | max
    claude_max_tokens: int = 16000
    # Server-side refusal fallback (Claude API only). Set false on platforms
    # that don't support it.
    claude_fallbacks: bool = True

    # --- Ingestion --------------------------------------------------------
    docs_dir: str = "data/docs"
    auto_ingest: bool = True  # ingest docs_dir on startup if the DB is empty

    cors_origins: str = "http://localhost:5173,http://localhost:8080"


@lru_cache
def get_settings() -> Settings:
    return Settings()
