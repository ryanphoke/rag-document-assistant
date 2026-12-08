"""Ingestion: file -> chunks -> embeddings -> pgvector.

CLI:
    python -m app.ingest                 # ingest everything in DOCS_DIR
    python -m app.ingest path/to/a.pdf   # ingest specific files
    python -m app.ingest --reset         # drop the index and rebuild it
"""

from __future__ import annotations

import argparse
import hashlib
import io
import logging
import re
import time
from pathlib import Path

from pypdf import PdfReader

from .chunking import Chunk, chunk_markdown, chunk_pdf, markdown_title
from .config import get_settings
from .db import get_pool, init_schema, reset_schema
from .embeddings import get_embedder

log = logging.getLogger(__name__)

PDF_EXT = {".pdf"}
MD_EXT = {".md", ".markdown", ".txt"}
SUPPORTED = PDF_EXT | MD_EXT
SKIP_FILES = {"SOURCES.MD", "README.MD"}  # corpus metadata, not content


def _pretty_name(filename: str) -> str:
    stem = Path(filename).stem
    return re.sub(r"[_]+", " ", stem).strip()


def _pdf_title(data: bytes, filename: str) -> str:
    try:
        title = (PdfReader(io.BytesIO(data)).metadata or {}).get("/Title")
    except Exception:  # noqa: BLE001 - metadata is best-effort
        title = None
    title = (title or "").strip()
    return title if len(title) > 8 else _pretty_name(filename)


def _embedding_text(title: str, chunk: Chunk) -> str:
    # A short header gives the embedding model document context that the raw
    # chunk text often lacks ("it", "this framework", ...).
    header = title if not chunk.section else f"{title} - {chunk.section}"
    return f"{header}\n{chunk.content}"


def ingest_bytes(filename: str, data: bytes) -> dict:
    """Ingest one document, replacing any earlier version with the same name."""
    s = get_settings()
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED:
        raise ValueError(f"Unsupported file type {ext!r}; use PDF or Markdown")

    sha = hashlib.sha256(data).hexdigest()
    with get_pool().connection() as conn:
        row = conn.execute("SELECT sha256 FROM documents WHERE name = %s", (filename,)).fetchone()
    if row and row["sha256"] == sha:
        return {"name": filename, "status": "unchanged"}

    t0 = time.perf_counter()
    if ext in PDF_EXT:
        chunks, pages = chunk_pdf(data, s.chunk_size, s.chunk_overlap)
        title, source_type = _pdf_title(data, filename), "pdf"
    else:
        text = data.decode("utf-8", errors="replace")
        chunks, pages = chunk_markdown(text, s.chunk_size, s.chunk_overlap), None
        title, source_type = markdown_title(text, _pretty_name(filename)), "markdown"
    if not chunks:
        raise ValueError(f"No extractable text in {filename} (scanned PDF?)")

    embedder = get_embedder()
    vectors = embedder.embed_documents([_embedding_text(title, c) for c in chunks])

    with get_pool().connection() as conn, conn.transaction():
        conn.execute("DELETE FROM documents WHERE name = %s", (filename,))
        doc_id = conn.execute(
            """INSERT INTO documents (name, title, source_type, sha256, pages, chunk_count)
               VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
            (filename, title, source_type, sha, pages, len(chunks)),
        ).fetchone()["id"]
        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO chunks (document_id, chunk_index, content, page_start,
                                       page_end, section, embedding)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                [
                    (doc_id, c.index, c.content, c.page_start, c.page_end, c.section, v)
                    for c, v in zip(chunks, vectors, strict=True)
                ],
            )
    took = round(time.perf_counter() - t0, 1)
    log.info("Ingested %s: %d chunks in %.1fs", filename, len(chunks), took)
    return {
        "name": filename,
        "title": title,
        "status": "ingested",
        "chunks": len(chunks),
        "pages": pages,
        "seconds": took,
    }


def ingest_path(path: Path) -> dict:
    return ingest_bytes(path.name, path.read_bytes())


def ingest_dir(directory: str | Path) -> list[dict]:
    files = sorted(
        p
        for p in Path(directory).iterdir()
        if p.suffix.lower() in SUPPORTED and p.name.upper() not in SKIP_FILES
    )
    return [ingest_path(p) for p in files]


def ensure_schema() -> None:
    e = get_embedder()
    init_schema(e.name, e.dim)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="Ingest documents into pgvector")
    parser.add_argument("paths", nargs="*", help="files to ingest (default: DOCS_DIR)")
    parser.add_argument("--reset", action="store_true", help="drop and rebuild the index")
    args = parser.parse_args()

    if args.reset:
        reset_schema()
    ensure_schema()
    results = (
        [ingest_path(Path(p)) for p in args.paths]
        if args.paths
        else ingest_dir(get_settings().docs_dir)
    )
    for r in results:
        print(f"{r['status']:>10}  {r['name']}  {r.get('chunks', '')}")


if __name__ == "__main__":
    main()
