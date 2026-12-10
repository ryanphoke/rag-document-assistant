"""Follow-up questions: history is sent to Claude, and the search query is rewritten."""

import json

import anthropic
import httpx2 as httpx

from app import llm, main
from app.retrieval import Hit
from tests.fake_claude import sse_answer

HISTORY = [{"question": "How much is the home office stipend?",
            "answer": "New employees get a one-time $1,000 stipend."}]


def _client(handler) -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key="test",
                               http_client=httpx.Client(transport=httpx.MockTransport(handler)))


def _message(text: str, stop_reason: str = "end_turn") -> dict:
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [{"type": "text", "text": text}] if text else [],
            "stop_reason": stop_reason, "stop_sequence": None,
            "usage": {"input_tokens": 150, "output_tokens": 20}}


def test_rewrite_resolves_follow_up(monkeypatch):
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.read())
        return httpx.Response(200, json=_message("Does the home office stipend apply to contractors?\n"))

    monkeypatch.setattr(llm, "get_client", lambda: _client(handler))
    r = llm.rewrite_question("what about contractors?", HISTORY)
    assert r["query"] == "Does the home office stipend apply to contractors?"
    assert (r["input_tokens"], r["output_tokens"]) == (150, 20)
    prompt = seen["body"]["messages"][0]["content"]
    assert "home office stipend" in prompt and "what about contractors?" in prompt
    assert seen["body"]["output_config"] == {"effort": "low"}


def test_rewrite_falls_back_to_join_on_refusal_or_empty(monkeypatch):
    for msg in (_message("", "refusal"), _message("")):
        monkeypatch.setattr(llm, "get_client",
                            lambda m=msg: _client(lambda req: httpx.Response(200, json=m)))
        r = llm.rewrite_question("what about contractors?", HISTORY)
        assert r["query"] == "How much is the home office stipend? what about contractors?"


def test_recent_history_keeps_last_turns_and_trims():
    turns = [{"question": f"q{i}", "answer": "a" * 5000} for i in range(10)] + [{"question": "x", "answer": ""}]
    kept = llm.recent_history(turns)
    assert [t["question"] for t in kept] == ["q6", "q7", "q8", "q9"]
    assert all(len(t["answer"]) == llm.MAX_HISTORY_ANSWER_CHARS for t in kept)


def test_stream_answer_sends_history_before_search_results(monkeypatch):
    seen = {}
    body = sse_answer([("Contractors are not covered.", [0])], [("e.md#x", "Handbook")])

    def handler(request):
        seen["body"] = json.loads(request.read())
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    monkeypatch.setattr(llm, "get_client", lambda: _client(handler))
    hit = Hit(1, "e.md", "Handbook", "markdown", None, None, "Stipend", "text", 0.8)
    list(llm.stream_answer("what about contractors?", [hit], HISTORY))
    roles = [m["role"] for m in seen["body"]["messages"]]
    assert roles == ["user", "assistant", "user"]
    assert seen["body"]["messages"][1]["content"] == HISTORY[0]["answer"]
    assert seen["body"]["messages"][2]["content"][0]["type"] == "search_result"


# -- Endpoint flow (search, Claude and the query log stubbed) ----------------

def _events(gen) -> list[dict]:
    return [json.loads(chunk[len("data: "):]) for chunk in gen]


def _stub(monkeypatch, rewrite):
    calls = {}
    monkeypatch.setattr(main, "rewrite_question", rewrite)
    monkeypatch.setattr(main, "search", lambda q: (calls.setdefault("query", q), ([], 5))[1])
    monkeypatch.setattr(main, "_log_query", lambda **row: calls.setdefault("log", row))
    return calls


def test_follow_up_searches_with_rewritten_query_and_counts_its_cost(monkeypatch):
    calls = _stub(monkeypatch, lambda q, h: {"query": "stipend for contractors", "model": "claude-opus-5-5",
                                            "input_tokens": 1000, "output_tokens": 50})
    events = _events(main._ask_stream("what about contractors?", HISTORY))
    assert events[0] == {"type": "rewrite", "query": "stipend for contractors"}
    assert calls["query"] == "stipend for contractors"
    done = events[-1]
    assert done["status"] == "not_found" and done["cost_usd"] == round((1000 * 4 + 50 * 20) / 1e6, 6)
    assert calls["log"]["question"] == "what about contractors?"


def test_rewrite_api_error_does_not_fail_the_request(monkeypatch):
    def broken(q, h):
        raise anthropic.APIConnectionError(request=httpx.Request("POST", "https://x"))

    calls = _stub(monkeypatch, broken)
    events = _events(main._ask_stream("what about contractors?", HISTORY))
    assert calls["query"] == "How much is the home office stipend? what about contractors?"
    assert events[-1]["type"] == "done"


def test_no_history_means_no_rewrite(monkeypatch):
    def never(q, h):
        raise AssertionError("rewrite should not run without history")

    calls = _stub(monkeypatch, never)
    events = _events(main._ask_stream("How much is the stipend?"))
    assert calls["query"] == "How much is the stipend?"
    assert all(e["type"] != "rewrite" for e in events)
