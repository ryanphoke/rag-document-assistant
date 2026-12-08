"""Run stream_answer against the real SDK, with HTTP mocked."""

import anthropic
import httpx2 as httpx

from app import llm
from app.retrieval import Hit
from tests.fake_claude import sse_answer


def _hit(i: int, doc: str, page: int | None = None, section: str | None = None) -> Hit:
    return Hit(chunk_id=i, document=doc, title=doc, source_type="pdf" if page else "markdown",
               page_start=page, page_end=page, section=section, content=f"chunk {i}",
               similarity=0.8)


def test_stream_answer_maps_citations_and_usage(monkeypatch):
    hits = [_hit(1, "a.pdf", page=3), _hit(2, "b.md", section="Intro")]
    body = sse_answer(
        [("Use Argon2id.", [1]), (" Also salt every password.", [0, 1])],
        [("a.pdf#page=3", "a.pdf, p. 3"), ("b.md#Intro", "b.md, Intro")],
    )
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = request.read()
        seen["beta"] = request.headers.get("anthropic-beta")
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    client = anthropic.Anthropic(api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(llm, "get_client", lambda: client)

    events = list(llm.stream_answer("How do I store passwords?", hits))
    final = events[-1]
    assert final["type"] == "final"
    assert final["answer"] == "Use Argon2id. Also salt every password."
    assert final["input_tokens"] == 1800 and final["output_tokens"] == 120
    assert [e["source"] for e in events if e["type"] == "citation"] == [1, 0, 1]
    assert sum(e["type"] == "block" for e in events) == 2

    # The request carried the retrieved chunks as citable search results.
    assert b'"search_result"' in seen["body"] and b'"citations":{"enabled":true}' in seen["body"]
    assert "server-side-fallback" in (seen["beta"] or "")


def test_cost_estimate():
    from app.pricing import estimate_cost

    assert estimate_cost("claude-opus-5-5", 1_000_000, 0) == 4.0
    assert estimate_cost("claude-opus-5-5", 2000, 300) == round((2000 * 4 + 300 * 20) / 1e6, 6)
