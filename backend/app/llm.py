"""Grounded answering with Claude.

Retrieved chunks are passed as ``search_result`` content blocks with citations
enabled. Claude then returns text blocks whose ``citations`` point back at the
exact search result (and therefore document + page/section) each claim came
from. That is sturdier than asking the model to type "[3]" markers itself: the
API guarantees every citation refers to a block we actually sent.
"""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

import anthropic

from .config import get_settings
from .retrieval import Hit

NO_ANSWER = "I couldn't find an answer to that in the provided documents."

SYSTEM_PROMPT = f"""You are a document assistant. Answer the user's question using only \
the search results in their message. Each search result is an excerpt from a document \
in the user's library; its title names the document and the page or section.

- Base every statement on the search results and cite them. Do not add facts from \
outside knowledge, even ones you are confident about.
- If the search results do not contain the answer, reply with exactly this sentence: \
"{NO_ANSWER}" You may follow it with one sentence naming what related topics the \
results do cover.
- If the results answer only part of the question, answer that part and say plainly \
what the documents don't cover.
- Be concise: a short paragraph or a few bullet points. Plain Markdown, no headings.
- Earlier turns of the conversation, if any, only tell you what the user is referring \
to. Facts must come from the search results in the latest message, not from earlier \
answers."""

REWRITE_PROMPT = """You turn a follow-up question into a standalone search query.

You get a short conversation and the user's latest question. Rewrite the latest question \
so it can be understood without the conversation: resolve words like "it", "that", \
"those" and "what about ..." using the earlier turns, and keep the user's own terms. If \
the question already stands on its own, or starts a new topic, return it unchanged.

Reply with the rewritten question only: one line, no quotes, no explanation."""

MAX_HISTORY_TURNS = 4
MAX_HISTORY_ANSWER_CHARS = 2000


@lru_cache
def get_client() -> anthropic.Anthropic:
    # Resolves ANTHROPIC_API_KEY (or an `ant auth login` profile) from the environment.
    return anthropic.Anthropic()


def build_user_content(question: str, hits: list[Hit]) -> list[dict]:
    blocks: list[dict] = []
    for h in hits:
        anchor = f"page={h.page_start}" if h.page_start is not None else (h.section or "")
        blocks.append(
            {
                "type": "search_result",
                "source": f"{h.document}#{anchor}",
                "title": h.citation_label,
                "content": [{"type": "text", "text": h.content}],
                "citations": {"enabled": True},
            }
        )
    blocks.append({"type": "text", "text": question})
    return blocks


def recent_history(history: list[dict] | None) -> list[dict]:
    """The last few turns ({"question", "answer"}), answers trimmed, empty ones dropped."""
    turns = [t for t in (history or []) if t.get("question") and t.get("answer")]
    return [
        {"question": t["question"], "answer": t["answer"][:MAX_HISTORY_ANSWER_CHARS]}
        for t in turns[-MAX_HISTORY_TURNS:]
    ]


def history_messages(history: list[dict] | None) -> list[dict]:
    messages: list[dict] = []
    for t in recent_history(history):
        messages.append({"role": "user", "content": t["question"]})
        messages.append({"role": "assistant", "content": t["answer"]})
    return messages


def _fallback_params(s) -> dict:
    if not s.claude_fallbacks:
        return {}
    # If a safety classifier declines, the API retries server-side on
    # Anthropic's recommended fallback model instead of returning a refusal.
    return {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}


def rewrite_question(question: str, history: list[dict]) -> dict:
    """Make a follow-up question standalone, for retrieval.

    Returns {"query", "model", "input_tokens", "output_tokens"}. If Claude
    declines or returns nothing, the query falls back to the previous question
    plus this one, which still gives search the missing topic."""
    s = get_settings()
    turns = recent_history(history)
    transcript = "\n\n".join(f"User: {t['question']}\nAssistant: {t['answer']}" for t in turns)
    response = get_client().beta.messages.create(
        model=s.claude_model,
        max_tokens=4000,
        system=REWRITE_PROMPT,
        messages=[{"role": "user", "content":
                   f"<conversation>\n{transcript}\n</conversation>\n\n"
                   f"<latest_question>{question}</latest_question>"}],
        output_config={"effort": "low"},
        **_fallback_params(s),
    )
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    query = text.splitlines()[0].strip().strip('"') if text else ""
    if response.stop_reason == "refusal" or not query:
        query = f"{turns[-1]['question']} {question}" if turns else question
    return {
        "query": query,
        "model": response.model,
        "input_tokens": response.usage.input_tokens,
        "output_tokens": response.usage.output_tokens,
    }


def stream_answer(question: str, hits: list[Hit], history: list[dict] | None = None) -> Iterator[dict]:
    """Stream Claude's answer as simple dict events:

    {"type": "block"}                         a new text block starts
    {"type": "delta", "text": str}            answer text
    {"type": "citation", "source": int, "cited_text": str}
                                              the current block cites hits[source]
    {"type": "notice", "message": str}        e.g. served by a fallback model
    {"type": "final", ...}                    usage + stop reason (always last)
    """
    s = get_settings()
    params: dict = {
        "model": s.claude_model,
        "max_tokens": s.claude_max_tokens,
        "system": SYSTEM_PROMPT,
        "messages": [
            *history_messages(history),
            {"role": "user", "content": build_user_content(question, hits)},
        ],
        "output_config": {"effort": s.claude_effort},
        **_fallback_params(s),
    }

    answer_parts: list[str] = []
    with get_client().beta.messages.stream(**params) as stream:
        for event in stream:
            if event.type == "content_block_start":
                block_type = event.content_block.type
                if block_type == "text":
                    yield {"type": "block"}
                elif block_type == "fallback":
                    yield {"type": "notice", "message": "Answer continued on a fallback model."}
            elif event.type == "content_block_delta":
                delta = event.delta
                if delta.type == "text_delta":
                    answer_parts.append(delta.text)
                    yield {"type": "delta", "text": delta.text}
                elif delta.type == "citations_delta":
                    c = delta.citation
                    if c.type == "search_result_location":
                        yield {
                            "type": "citation",
                            "source": c.search_result_index,
                            "cited_text": c.cited_text,
                        }
        final = stream.get_final_message()

    u = final.usage
    yield {
        "type": "final",
        "answer": "".join(answer_parts),
        "model": final.model,  # may differ from the request if a fallback served it
        "stop_reason": final.stop_reason,
        "input_tokens": u.input_tokens,
        "output_tokens": u.output_tokens,
        "cache_read_tokens": u.cache_read_input_tokens or 0,
        "cache_write_tokens": u.cache_creation_input_tokens or 0,
    }
