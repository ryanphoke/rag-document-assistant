"""FastAPI app: ingestion, retrieval, streamed grounded answers, and stats."""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Iterator
from contextlib import asynccontextmanager
from typing import Literal

import anthropic
from fastapi import FastAPI, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from .config import get_settings
from .db import get_pool
from .ingest import SUPPORTED, ensure_schema, ingest_bytes, ingest_dir
from .llm import NO_ANSWER, recent_history, rewrite_question, stream_answer
from .pricing import estimate_cost
from .retrieval import relevant, search

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("rag")

NOT_FOUND_MESSAGE = (
    "I couldn't find anything relevant to that question in the indexed documents, "
    "so I won't guess. Try rephrasing, or upload a document that covers it."
)

state = {"ingest": "idle", "ingest_error": None}


def _auto_ingest() -> None:
    s = get_settings()
    try:
        with get_pool().connection() as conn:
            count = conn.execute("SELECT count(*) AS n FROM documents").fetchone()["n"]
        if count == 0:
            state["ingest"] = "running"
            log.info("Empty index: ingesting %s", s.docs_dir)
            for r in ingest_dir(s.docs_dir):
                log.info("  %s %s (%s chunks)", r["status"], r["name"], r.get("chunks"))
        state["ingest"] = "done"
    except Exception as e:  # noqa: BLE001 - surface in /api/health
        log.exception("Auto-ingest failed")
        state["ingest"], state["ingest_error"] = "failed", str(e)


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_schema()  # also loads the embedding model, so first requests are fast
    if get_settings().auto_ingest:
        threading.Thread(target=_auto_ingest, daemon=True).start()
    yield


app = FastAPI(title="Chat with your docs", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in get_settings().cors_origins.split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Health and documents
# ---------------------------------------------------------------------------


@app.get("/api/health")
def health() -> dict:
    with get_pool().connection() as conn:
        n = conn.execute("SELECT count(*) AS n FROM chunks").fetchone()["n"]
    return {"status": "ok", "chunks": n, **state}


@app.get("/api/documents")
def list_documents() -> list[dict]:
    with get_pool().connection() as conn:
        return conn.execute(
            """SELECT id, name, title, source_type, pages, chunk_count, created_at
               FROM documents ORDER BY title"""
        ).fetchall()


@app.post("/api/documents")
async def upload_documents(files: list[UploadFile]) -> list[dict]:
    results = []
    for f in files:
        name = (f.filename or "").rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
        if not any(name.lower().endswith(ext) for ext in SUPPORTED):
            raise HTTPException(400, f"{name}: only PDF and Markdown files are supported")
        data = await f.read()
        try:
            results.append(ingest_bytes(name, data))
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
    return results


@app.delete("/api/documents/{doc_id}")
def delete_document(doc_id: int) -> dict:
    with get_pool().connection() as conn:
        row = conn.execute("DELETE FROM documents WHERE id = %s RETURNING name", (doc_id,)).fetchone()
    if not row:
        raise HTTPException(404, "document not found")
    return {"deleted": row["name"]}


# ---------------------------------------------------------------------------
# Retrieval only (used by the eval script, handy for debugging)
# ---------------------------------------------------------------------------


@app.get("/api/search")
def search_endpoint(
    q: str = Query(min_length=1),
    k: int = Query(6, ge=1, le=50),
    mode: Literal["hybrid", "vector", "keyword"] | None = None,
) -> dict:
    mode = mode or get_settings().retrieval_mode
    hits, ms = search(q, top_k=k, mode=mode)
    return {
        "mode": mode,
        "retrieval_ms": ms,
        "min_similarity": get_settings().min_similarity,
        "hits": [h.to_dict() for h in hits],
    }


# ---------------------------------------------------------------------------
# Ask: retrieve -> Claude -> stream (Server-Sent Events)
# ---------------------------------------------------------------------------


class Turn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    answer: str = Field(min_length=1, max_length=20000)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    # Earlier turns of the same conversation (oldest first), for follow-up
    # questions such as "what about contractors?". Optional.
    history: list[Turn] = Field(default_factory=list, max_length=20)


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, default=str)}\n\n"


def _log_query(**row) -> None:
    row.setdefault("citations", [])
    row["citations"] = Jsonb(row["citations"])
    cols = ", ".join(row)
    vals = ", ".join(f"%({k})s" for k in row)
    with get_pool().connection() as conn:
        conn.execute(f"INSERT INTO query_log ({cols}) VALUES ({vals})", row)


def _rewrite(question: str, history: list[dict]) -> dict:
    """Standalone search query for a follow-up question (see llm.rewrite_question).
    Never fails the request: on an API error, search with the last question added."""
    try:
        r = rewrite_question(question, history)
        r["cost_usd"] = estimate_cost(r["model"], r["input_tokens"], r["output_tokens"])
        return r
    except anthropic.APIError as e:
        log.warning("Question rewrite failed, using a simple join: %s", e)
        return {"query": f"{history[-1]['question']} {question}", "model": None,
                "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}


def _ask_stream(question: str, history: list[dict] | None = None) -> Iterator[str]:
    s = get_settings()
    t0 = time.perf_counter()

    def elapsed() -> int:
        return int((time.perf_counter() - t0) * 1000)

    history = recent_history(history)
    rewrite = {"query": question, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}
    if history:
        rewrite = _rewrite(question, history)
        yield _sse({"type": "rewrite", "query": rewrite["query"]})

    hits, retrieval_ms = search(rewrite["query"])
    top = hits[0].similarity if hits else None
    sources = relevant(hits)
    yield _sse(
        {
            "type": "sources",
            "retrieval_ms": retrieval_ms,
            "sources": [{"n": i + 1, **h.to_dict()} for i, h in enumerate(sources)],
        }
    )

    # Nothing cleared the similarity bar: say so without calling Claude.
    if not sources:
        yield _sse({"type": "block"})
        yield _sse({"type": "delta", "text": NOT_FOUND_MESSAGE})
        total = elapsed()
        _log_query(
            question=question, answer=NOT_FOUND_MESSAGE, status="not_found",
            input_tokens=rewrite["input_tokens"], output_tokens=rewrite["output_tokens"],
            cost_usd=rewrite["cost_usd"],
            retrieval_ms=retrieval_ms, total_ms=total, top_similarity=top, chunks_used=0,
        )
        yield _sse({"type": "done", "status": "not_found", "cost_usd": rewrite["cost_usd"],
                    "total_ms": total, "retrieval_ms": retrieval_ms,
                    "input_tokens": rewrite["input_tokens"],
                    "output_tokens": rewrite["output_tokens"]})
        return

    first_token_ms = None
    final: dict | None = None
    cited: set[int] = set()
    try:
        for ev in stream_answer(question, sources, history):
            if ev["type"] == "delta" and first_token_ms is None:
                first_token_ms = elapsed()
            if ev["type"] == "citation":
                cited.add(ev["source"])
            if ev["type"] == "final":
                final = ev
                break
            yield _sse(ev)
    except anthropic.AuthenticationError:
        msg = "Claude API authentication failed. Set ANTHROPIC_API_KEY in .env and restart."
        yield from _fail(question, msg, retrieval_ms, elapsed(), top, len(sources))
        return
    except anthropic.APIError as e:
        msg = f"Claude API error: {getattr(e, 'message', str(e))}"
        log.warning(msg)
        yield from _fail(question, msg, retrieval_ms, elapsed(), top, len(sources))
        return
    except Exception as e:  # noqa: BLE001 - always end the stream with a readable error
        log.exception("Answer stream failed")
        msg = (
            "No Claude credentials found. Set ANTHROPIC_API_KEY in .env and restart."
            if "authentication method" in str(e)
            else f"Unexpected error: {e}"
        )
        yield from _fail(question, msg, retrieval_ms, elapsed(), top, len(sources))
        return

    if final is None:  # stream closed without a final message
        yield from _fail(question, "Claude stream ended unexpectedly", retrieval_ms,
                         elapsed(), top, len(sources))
        return
    total = elapsed()
    answer = final["answer"].strip()
    if final["stop_reason"] == "refusal":
        status = "refused"
    elif answer.replace("’", "'").startswith(NO_ANSWER):
        status = "no_answer"
    else:
        status = "answered"
    cost = round(estimate_cost(
        final["model"], final["input_tokens"], final["output_tokens"],
        final["cache_write_tokens"], final["cache_read_tokens"],
    ) + rewrite["cost_usd"], 6)
    # Token counts include the follow-up rewrite call, if there was one.
    final["input_tokens"] += rewrite["input_tokens"]
    final["output_tokens"] += rewrite["output_tokens"]
    citations = [
        {"n": i + 1, "document": sources[i].document, "title": sources[i].title,
         "location": sources[i].location}
        for i in sorted(cited)
    ]
    _log_query(
        question=question, answer=answer, status=status, model=final["model"],
        input_tokens=final["input_tokens"], output_tokens=final["output_tokens"],
        cache_read_tokens=final["cache_read_tokens"], cache_write_tokens=final["cache_write_tokens"],
        cost_usd=cost, retrieval_ms=retrieval_ms, first_token_ms=first_token_ms, total_ms=total,
        top_similarity=top, chunks_used=len(sources), citations=citations,
    )
    yield _sse(
        {
            "type": "done",
            "status": status,
            "model": final["model"],
            "input_tokens": final["input_tokens"],
            "output_tokens": final["output_tokens"],
            "cost_usd": cost,
            "retrieval_ms": retrieval_ms,
            "first_token_ms": first_token_ms,
            "total_ms": total,
            "effort": s.claude_effort,
        }
    )


def _fail(question: str, msg: str, retrieval_ms: int, total: int, top, n: int) -> Iterator[str]:
    _log_query(
        question=question, status="error", error=msg, retrieval_ms=retrieval_ms,
        total_ms=total, top_similarity=top, chunks_used=n,
    )
    yield _sse({"type": "error", "message": msg})


@app.post("/api/ask")
def ask(req: AskRequest) -> StreamingResponse:
    return StreamingResponse(
        _ask_stream(req.question.strip(), [t.model_dump() for t in req.history]),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------


@app.get("/api/stats")
def stats(limit: int = Query(50, ge=1, le=500)) -> dict:
    with get_pool().connection() as conn:
        summary = conn.execute(
            """SELECT count(*)                                              AS questions,
                      count(*) FILTER (WHERE status = 'answered')           AS answered,
                      count(*) FILTER (WHERE status IN ('no_answer','not_found')) AS declined,
                      count(*) FILTER (WHERE status IN ('error','refused')) AS errors,
                      coalesce(sum(cost_usd), 0)::float                    AS total_cost_usd,
                      coalesce(avg(cost_usd) FILTER (WHERE input_tokens > 0), 0)::float
                                                                            AS avg_cost_usd,
                      coalesce(sum(input_tokens), 0)                        AS input_tokens,
                      coalesce(sum(output_tokens), 0)                       AS output_tokens,
                      percentile_cont(0.5) WITHIN GROUP (ORDER BY total_ms)  AS p50_ms,
                      percentile_cont(0.95) WITHIN GROUP (ORDER BY total_ms) AS p95_ms,
                      avg(first_token_ms)::float                            AS avg_first_token_ms,
                      avg(retrieval_ms)::float                              AS avg_retrieval_ms
               FROM query_log"""
        ).fetchone()
        recent = conn.execute(
            """SELECT id, created_at, question, status, model, input_tokens, output_tokens,
                      cost_usd::float AS cost_usd, retrieval_ms, first_token_ms, total_ms,
                      top_similarity, chunks_used, citations
               FROM query_log ORDER BY created_at DESC LIMIT %s""",
            (limit,),
        ).fetchall()
    return {"summary": summary, "recent": recent}
