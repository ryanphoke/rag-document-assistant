"""PostgreSQL + pgvector: connection pool and schema."""

from __future__ import annotations

import atexit
from functools import lru_cache

from pgvector.psycopg import register_vector
from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import get_settings


def _configure(conn: Connection) -> None:
    # The extension must exist before pgvector's type adapter can register.
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    register_vector(conn)


@lru_cache
def get_pool() -> ConnectionPool:
    pool = ConnectionPool(
        get_settings().database_url,
        min_size=1,
        max_size=10,
        kwargs={"row_factory": dict_row, "autocommit": True},
        configure=_configure,
        open=False,
    )
    pool.open(wait=True, timeout=60)
    atexit.register(pool.close)
    return pool


SCHEMA = """
CREATE TABLE IF NOT EXISTS app_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    id          SERIAL PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,      -- file name, e.g. NIST.SP.1300.pdf
    title       TEXT NOT NULL,             -- human-friendly title for citations
    source_type TEXT NOT NULL,             -- pdf | markdown
    sha256      TEXT NOT NULL,
    pages       INT,
    chunk_count INT NOT NULL DEFAULT 0,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS chunks (
    id          BIGSERIAL PRIMARY KEY,
    document_id INT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    chunk_index INT NOT NULL,
    content     TEXT NOT NULL,
    page_start  INT,
    page_end    INT,
    section     TEXT,
    embedding   vector({dim}) NOT NULL
);

CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw
    ON chunks USING hnsw (embedding vector_cosine_ops);

-- Keyword side of hybrid search: Postgres full-text search over the section
-- heading and text, kept up to date by Postgres itself.
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS fts tsvector
    GENERATED ALWAYS AS (to_tsvector('english', coalesce(section, '') || ' ' || content)) STORED;

CREATE INDEX IF NOT EXISTS chunks_fts_gin ON chunks USING gin (fts);

CREATE TABLE IF NOT EXISTS query_log (
    id                 BIGSERIAL PRIMARY KEY,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    question           TEXT NOT NULL,
    answer             TEXT,
    status             TEXT NOT NULL,      -- answered | no_answer | not_found | error
    model              TEXT,
    input_tokens       INT NOT NULL DEFAULT 0,
    output_tokens      INT NOT NULL DEFAULT 0,
    cache_read_tokens  INT NOT NULL DEFAULT 0,
    cache_write_tokens INT NOT NULL DEFAULT 0,
    cost_usd           NUMERIC(12, 6) NOT NULL DEFAULT 0,
    retrieval_ms       INT,
    first_token_ms     INT,
    total_ms           INT,
    top_similarity     REAL,
    chunks_used        INT NOT NULL DEFAULT 0,
    citations          JSONB NOT NULL DEFAULT '[]'::jsonb,
    error              TEXT
);

CREATE INDEX IF NOT EXISTS query_log_created_at ON query_log (created_at DESC);
"""


class EmbeddingMismatch(RuntimeError):
    pass


def init_schema(embedding_name: str, dim: int) -> None:
    """Create tables (idempotent) and guard against switching embedding models
    over an existing index, which would silently break retrieval."""
    with get_pool().connection() as conn:
        conn.execute(SCHEMA.format(dim=int(dim)))
        row = conn.execute("SELECT value FROM app_meta WHERE key = 'embedding_model'").fetchone()
        current = f"{embedding_name}:{dim}"
        if row is None:
            conn.execute(
                "INSERT INTO app_meta (key, value) VALUES ('embedding_model', %s)", (current,)
            )
        elif row["value"] != current:
            raise EmbeddingMismatch(
                f"Database was indexed with {row['value']} but the app is configured for "
                f"{current}. Run `python -m app.ingest --reset` to rebuild the index."
            )


def reset_schema() -> None:
    with get_pool().connection() as conn:
        conn.execute("DROP TABLE IF EXISTS chunks, documents, app_meta CASCADE")
