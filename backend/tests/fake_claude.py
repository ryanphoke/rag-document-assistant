"""Builds a Messages API streaming response (SSE) with search-result citations.

Used by the tests to exercise the real Anthropic SDK stream parser without
network access or an API key.
"""

from __future__ import annotations

import json


def _event(name: str, data: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(data)}\n\n"


def sse_answer(
    segments: list[tuple[str, list[int]]],
    sources: list[tuple[str, str]],
    model: str = "claude-opus-5-5",
    input_tokens: int = 1800,
    output_tokens: int = 120,
) -> bytes:
    """segments: (text, [search_result_index, ...]); sources: (source, title)."""
    out = [
        _event("message_start", {"type": "message_start", "message": {
            "id": "msg_test", "type": "message", "role": "assistant", "model": model,
            "content": [], "stop_reason": None, "stop_sequence": None,
            "usage": {"input_tokens": input_tokens, "output_tokens": 1,
                      "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}}),
    ]
    for i, (text, cites) in enumerate(segments):
        out.append(_event("content_block_start", {"type": "content_block_start", "index": i,
            "content_block": {"type": "text", "text": "", "citations": [] if cites else None}}))
        for idx in cites:
            src, title = sources[idx]
            out.append(_event("content_block_delta", {"type": "content_block_delta", "index": i,
                "delta": {"type": "citations_delta", "citation": {
                    "type": "search_result_location", "cited_text": f"quoted from {title}",
                    "search_result_index": idx, "source": src, "title": title,
                    "start_block_index": 0, "end_block_index": 1}}}))
        for j in range(0, len(text), 12):
            out.append(_event("content_block_delta", {"type": "content_block_delta", "index": i,
                "delta": {"type": "text_delta", "text": text[j:j + 12]}}))
        out.append(_event("content_block_stop", {"type": "content_block_stop", "index": i}))
    out.append(_event("message_delta", {"type": "message_delta",
        "delta": {"stop_reason": "end_turn", "stop_sequence": None},
        "usage": {"output_tokens": output_tokens}}))
    out.append(_event("message_stop", {"type": "message_stop"}))
    return "".join(out).encode()
