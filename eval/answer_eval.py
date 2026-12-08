"""Answer-quality evaluation: are the answers grounded in their citations?

The retrieval eval (run_eval.py) checks that the right passages are found.
This script checks what Claude does with them. Every question in
questions.json is asked through the real /api/ask endpoint, then:

  * out of scope: passes if the app declines instead of answering
                  (no judge call needed)
  * in scope:     a separate Claude call acts as judge. It sees the question,
                  every passage the answering model saw, and the answer with
                  its citation markers. It splits the answer into claims and
                  decides for each one whether the passage it cites supports
                  it, and whether any passage does. It also rates whether the
                  answer addresses the question.

Metrics reported:
  * faithfulness       share of claims supported by the retrieved passages
  * citation accuracy  share of cited claims supported by the passage they cite
  * answered           in-scope questions answered fully / partially / not at all
  * correctly declined out-of-scope questions the app refused

This calls Claude for every answer and every judgement, so it costs money:
roughly $0.05-0.10 per question with the default model. Needs the API running
(docker compose up) and ANTHROPIC_API_KEY in the environment or in ../.env.

    pip install anthropic pydantic
    python eval/answer_eval.py --out docs/answer_eval.md
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from datetime import date
from pathlib import Path
from typing import Literal

import anthropic
from pydantic import BaseModel, Field

HERE = Path(__file__).parent
JUDGE_MODEL = "claude-opus-5-5"
# Judge prices (USD per million input/output tokens), for the cost line in the report.
JUDGE_PRICES = {"claude-opus-5-5": (4.00, 20.00)}


# ---------------------------------------------------------------------------
# Ask the app
# ---------------------------------------------------------------------------


def ask(api: str, question: str) -> dict:
    """Run one question through /api/ask and collect the streamed answer.

    Returns the sources Claude saw, the answer split into text blocks with the
    source numbers each block cites, the final status and cost."""
    req = urllib.request.Request(
        f"{api.rstrip('/')}/api/ask",
        data=json.dumps({"question": question}).encode(),
        headers={"Content-Type": "application/json"},
    )
    sources: list[dict] = []
    blocks: list[dict] = []
    done: dict = {}
    with urllib.request.urlopen(req, timeout=300) as resp:
        for raw in resp:
            line = raw.decode("utf-8").strip()
            if not line.startswith("data: "):
                continue
            ev = json.loads(line[6:])
            t = ev["type"]
            if t == "sources":
                sources = ev["sources"]
            elif t == "block":
                blocks.append({"text": "", "cites": []})
            elif t == "delta":
                if not blocks:
                    blocks.append({"text": "", "cites": []})
                blocks[-1]["text"] += ev["text"]
            elif t == "citation":
                n = ev["source"] + 1  # 0-based index into sources -> source number
                if blocks and n not in blocks[-1]["cites"]:
                    blocks[-1]["cites"].append(n)
            elif t in ("done", "error"):
                done = ev
    return {"sources": sources, "blocks": blocks, "done": done}


def render_answer(blocks: list[dict]) -> str:
    """The answer text with [n] markers after each cited passage of text."""
    out = []
    for b in blocks:
        out.append(b["text"])
        if b["cites"]:
            out.append("".join(f"[{n}]" for n in b["cites"]))
    return "".join(out).strip()


# ---------------------------------------------------------------------------
# Judge
# ---------------------------------------------------------------------------


class Claim(BaseModel):
    claim: str = Field(description="One factual statement from the answer, in brief")
    cited_sources: list[int] = Field(description="Source numbers the answer cites for this claim; empty if none")
    supported_by_cited: bool = Field(
        description="True if a cited source states or directly implies this claim. False if nothing is cited."
    )
    supported_by_any: bool = Field(description="True if any of the provided sources states or directly implies this claim")


class Judgement(BaseModel):
    claims: list[Claim]
    answers_question: Literal["fully", "partially", "no"] = Field(
        description="Does the answer address what was asked? Judge against the question, not the sources."
    )
    notes: str = Field(description="One or two sentences on any unsupported claim or gap; empty if none")


JUDGE_SYSTEM = """You grade answers from a document question-answering system.

The system answered a question using only the numbered sources shown to you, and \
marked which sources support each part of its answer with [n] markers. Check the \
answer strictly against those sources, not against your own knowledge: a statement \
that is true in the real world but absent from the sources is unsupported.

Split the answer into its factual claims. Skip framing sentences that carry no \
facts ("Here's what the documents say"). A statement that the documents don't \
cover something counts as a claim only if it is wrong, that is, if a source does \
cover it. For each claim, record the sources the answer cites for it and whether \
those sources, and any source at all, support it. Paraphrase and reasonable \
summarising count as supported; added specifics, numbers or advice that no source \
contains do not."""


def judge_prompt(question: str, sources: list[dict], answer: str) -> str:
    parts = [f"<question>\n{question}\n</question>", "<sources>"]
    for s in sources:
        parts.append(f'<source n="{s["n"]}" title="{s["label"]}">\n{s["content"]}\n</source>')
    parts.append("</sources>")
    parts.append(f"<answer>\n{answer}\n</answer>")
    return "\n\n".join(parts)


def judge(client: anthropic.Anthropic, question: str, sources: list[dict], answer: str) -> tuple[Judgement, dict]:
    resp = client.beta.messages.parse(
        model=JUDGE_MODEL,
        max_tokens=16000,
        system=JUDGE_SYSTEM,
        messages=[{"role": "user", "content": judge_prompt(question, sources, answer)}],
        output_format=Judgement,
        output_config={"effort": "medium"},
        # Security documents can trip a safety classifier; let the API retry on its
        # recommended fallback model instead of returning a refusal.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        raise RuntimeError(f"judge returned no verdict (stop_reason={resp.stop_reason})")
    usage = {"model": resp.model, "input": resp.usage.input_tokens, "output": resp.usage.output_tokens}
    return resp.parsed_output, usage


# ---------------------------------------------------------------------------
# Run + report
# ---------------------------------------------------------------------------


def load_dotenv_key() -> None:
    """Pick up ANTHROPIC_API_KEY from the repo's .env when it isn't exported."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return
    env = HERE.parent / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("ANTHROPIC_API_KEY=") and line.split("=", 1)[1].strip():
                os.environ["ANTHROPIC_API_KEY"] = line.split("=", 1)[1].strip()


def evaluate(api: str, questions: list[dict]) -> tuple[list[dict], dict]:
    client = anthropic.Anthropic()
    rows = []
    for q in questions:
        print(f"#{q['id']:>2} {q['question'][:70]}", flush=True)
        res = ask(api, q["question"])
        status = res["done"].get("status", "error")
        answer = render_answer(res["blocks"])
        row = {
            "id": q["id"],
            "question": q["question"],
            "in_scope": q["expected"] is not None,
            "status": status,
            "answer": answer,
            "answer_cost": float(res["done"].get("cost_usd") or 0),
            "judge_usage": None,
            "judgement": None,
        }
        if not row["in_scope"]:
            row["passed"] = status in ("not_found", "no_answer")
        elif status != "answered":
            row["passed"] = False  # declined or failed on a question the documents cover
        else:
            verdict, usage = judge(client, q["question"], res["sources"], answer)
            row["judgement"] = verdict
            row["judge_usage"] = usage
            row["passed"] = verdict.answers_question != "no" and all(c.supported_by_any for c in verdict.claims)
        rows.append(row)

    judged = [r for r in rows if r["judgement"]]
    claims = [c for r in judged for c in r["judgement"].claims]
    cited = [c for c in claims if c.cited_sources]
    in_scope = [r for r in rows if r["in_scope"]]
    out_scope = [r for r in rows if not r["in_scope"]]
    judge_cost = 0.0
    for r in judged:
        p_in, p_out = JUDGE_PRICES.get(r["judge_usage"]["model"], JUDGE_PRICES[JUDGE_MODEL])
        judge_cost += (r["judge_usage"]["input"] * p_in + r["judge_usage"]["output"] * p_out) / 1e6

    def count(level: str) -> int:
        return sum(1 for r in in_scope if r["judgement"] and r["judgement"].answers_question == level)

    summary = {
        "questions": len(rows),
        "claims": len(claims),
        "supported": sum(c.supported_by_any for c in claims),
        "cited_claims": len(cited),
        "cited_supported": sum(c.supported_by_cited for c in cited),
        "uncited_claims": len(claims) - len(cited),
        "in_scope": len(in_scope),
        "fully": count("fully"),
        "partially": count("partially"),
        "not_answered": len(in_scope) - count("fully") - count("partially"),
        "out_scope": len(out_scope),
        "declined": sum(r["passed"] for r in out_scope),
        "answer_cost": round(sum(r["answer_cost"] for r in rows), 4),
        "judge_cost": round(judge_cost, 4),
    }
    return rows, summary


def pct(a: int, b: int) -> str:
    return f"{a}/{b} ({100 * a / b:.0f}%)" if b else "-"


def to_markdown(rows: list[dict], s: dict) -> str:
    lines = [
        "# Answer-quality evaluation",
        "",
        f"_Run {date.today().isoformat()} - {s['questions']} questions through the full pipeline; "
        f"answers graded by `{JUDGE_MODEL}` against the passages the answering model saw_",
        "",
        f"**Faithfulness: {pct(s['supported'], s['claims'])} of claims supported by the retrieved passages**",
        "",
        "| Metric | Result |",
        "|---|---|",
        f"| Claims supported by the retrieved passages (faithfulness) | {pct(s['supported'], s['claims'])} |",
        f"| Cited claims supported by the passage they cite (citation accuracy) | {pct(s['cited_supported'], s['cited_claims'])} |",
        f"| Claims with no citation | {s['uncited_claims']} |",
        f"| In-scope questions answered fully / partially / not at all | {s['fully']} / {s['partially']} / {s['not_answered']} (of {s['in_scope']}) |",
        f"| Out-of-scope questions correctly declined | {s['declined']}/{s['out_scope']} |",
        f"| Cost of this run: answers + judging | ${s['answer_cost']:.2f} + ${s['judge_cost']:.2f} |",
        "",
        "| # | Question | Status | Claims supported | Cited claims supported | Answers question | Judge notes |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        j = r["judgement"]
        if j:
            cl = j.claims
            cited = [c for c in cl if c.cited_sources]
            sup = f"{sum(c.supported_by_any for c in cl)}/{len(cl)}"
            csup = f"{sum(c.supported_by_cited for c in cited)}/{len(cited)}"
            ans, notes = j.answers_question, j.notes.replace("|", "/").replace("\n", " ")
        else:
            sup = csup = "-"
            ans = "declined ✅" if r["passed"] else "no ❌"
            notes = ""
        lines.append(f"| {r['id']} | {r['question']} | {r['status']} | {sup} | {csup} | {ans} | {notes} |")

    unsupported = [(r, c) for r in rows if r["judgement"] for c in r["judgement"].claims if not c.supported_by_any]
    if unsupported:
        lines += ["", "## Unsupported claims", ""]
        lines += [f"- **#{r['id']}**: {c.claim}" for r, c in unsupported]
    miscited = [
        (r, c) for r in rows if r["judgement"] for c in r["judgement"].claims
        if c.cited_sources and c.supported_by_any and not c.supported_by_cited
    ]
    if miscited:
        lines += ["", "## Supported, but by a different passage than the one cited", ""]
        lines += [f"- **#{r['id']}**: {c.claim} (cited {c.cited_sources})" for r, c in miscited]
    return "\n".join(lines) + "\n"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--api", default="http://localhost:8000")
    p.add_argument("--questions", default=str(HERE / "questions.json"))
    p.add_argument("--only", help="comma-separated question ids to run, e.g. 11,17")
    p.add_argument("--out", help="write a Markdown report here")
    p.add_argument("--json", help="also write the raw results (answers, claims) here")
    args = p.parse_args()

    load_dotenv_key()
    questions = json.loads(Path(args.questions).read_text(encoding="utf-8"))
    if args.only:
        keep = {int(i) for i in args.only.split(",")}
        questions = [q for q in questions if q["id"] in keep]
    rows, s = evaluate(args.api, questions)

    print()
    print(f"Faithfulness: {pct(s['supported'], s['claims'])} of claims supported")
    print(f"Citation accuracy: {pct(s['cited_supported'], s['cited_claims'])} of cited claims")
    print(f"Answered fully/partially/no: {s['fully']}/{s['partially']}/{s['not_answered']} of {s['in_scope']}")
    print(f"Out-of-scope declined: {s['declined']}/{s['out_scope']}")
    print(f"Cost: answers ${s['answer_cost']:.2f}, judge ${s['judge_cost']:.2f}")
    if args.out:
        Path(args.out).write_text(to_markdown(rows, s), encoding="utf-8")
        print(f"Report written to {args.out}")
    if args.json:
        dump = [{**r, "judgement": r["judgement"].model_dump() if r["judgement"] else None} for r in rows]
        Path(args.json).write_text(json.dumps(dump, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
