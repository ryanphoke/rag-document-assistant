"""Retrieval evaluation: how often does search return the right source?

Runs every question in questions.json through the API's /api/search endpoint
(retrieval only - no Claude calls, so it's free and deterministic) and checks
the results against the expected document and page/section.

A question counts as correct when:
  * in scope:     the expected document is among the top-k results that clear
                  the similarity threshold (the chunks Claude would actually see)
  * out of scope: no result clears the threshold (the app says "not found"
                  instead of guessing)

Stricter "location" accuracy also requires the right page (PDF) or section
(Markdown). Standard library only:

    python eval/run_eval.py                     # API on http://localhost:8000
    python eval/run_eval.py --k 3 --out docs/eval_results.md
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

HERE = Path(__file__).parent


def search(api: str, q: str, k: int) -> dict:
    url = f"{api.rstrip('/')}/api/search?{urllib.parse.urlencode({'q': q, 'k': k})}"
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.load(r)


def location_match(hit: dict, expected: dict) -> bool:
    if hit["document"] != expected["document"]:
        return False
    if "pages" in expected and hit["page_start"] is not None:
        span = range(hit["page_start"], (hit["page_end"] or hit["page_start"]) + 1)
        return any(p in span for p in expected["pages"])
    if "sections" in expected:
        section = (hit.get("section") or "").lower()
        return any(s.lower() in section for s in expected["sections"])
    return True


def evaluate(api: str, k: int, questions: list[dict]) -> tuple[list[dict], dict]:
    rows = []
    for q in questions:
        res = search(api, q["question"], k)
        threshold = res["min_similarity"]
        hits = [h for h in res["hits"] if h["similarity"] >= threshold]
        exp = q["expected"]
        top = res["hits"][0] if res["hits"] else None
        row = {
            "id": q["id"],
            "question": q["question"],
            "expected": exp["document"] if exp else "(none - out of scope)",
            "top_hit": f"{top['document']} ({top['location']})" if top else "-",
            "top_similarity": top["similarity"] if top else None,
            "returned": len(hits),
        }
        if exp is None:
            row.update(correct=not hits, location_correct=not hits, rank=None)
        else:
            ranks = [i for i, h in enumerate(hits, 1) if h["document"] == exp["document"]]
            row.update(
                correct=bool(ranks),
                location_correct=any(location_match(h, exp) for h in hits),
                rank=ranks[0] if ranks else None,
            )
        rows.append(row)

    in_scope = [r for r in rows if not r["expected"].startswith("(")]
    summary = {
        "k": k,
        "threshold": threshold,
        "total": len(rows),
        "correct": sum(r["correct"] for r in rows),
        "location_correct": sum(r["location_correct"] for r in rows),
        "hit_at_1": sum(r["rank"] == 1 for r in in_scope),
        "in_scope": len(in_scope),
        "mrr": round(sum(1 / r["rank"] for r in in_scope if r["rank"]) / max(len(in_scope), 1), 3),
        "out_of_scope_correct": sum(r["correct"] for r in rows if r["expected"].startswith("(")),
        "out_of_scope": len(rows) - len(in_scope),
    }
    return rows, summary


def to_markdown(rows: list[dict], s: dict) -> str:
    lines = [
        "# Retrieval evaluation",
        "",
        f"_Run {date.today().isoformat()} - top-k = {s['k']}, similarity threshold = {s['threshold']}_",
        "",
        f"**Correct source retrieved: {s['correct']}/{s['total']}**",
        "",
        "| Metric | Result |",
        "|---|---|",
        f"| Correct document in top-{s['k']} (or correctly nothing, for out-of-scope) | {s['correct']}/{s['total']} |",
        f"| Correct document **and** page/section | {s['location_correct']}/{s['total']} |",
        f"| Correct document ranked #1 (in-scope questions) | {s['hit_at_1']}/{s['in_scope']} |",
        f"| Mean reciprocal rank (in-scope) | {s['mrr']} |",
        f"| Out-of-scope questions correctly refused | {s['out_of_scope_correct']}/{s['out_of_scope']} |",
        "",
        "| # | Question | Expected source | Top hit (similarity) | Rank | Doc | Page/section |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        sim = f"{r['top_similarity']:.2f}" if r["top_similarity"] is not None else "-"
        lines.append(
            f"| {r['id']} | {r['question']} | {r['expected']} | {r['top_hit']} ({sim}) "
            f"| {r['rank'] or '-'} | {'✅' if r['correct'] else '❌'} "
            f"| {'✅' if r['location_correct'] else '❌'} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--api", default="http://localhost:8000")
    p.add_argument("--k", type=int, default=6, help="results per question (default 6, the app's TOP_K)")
    p.add_argument("--questions", default=str(HERE / "questions.json"))
    p.add_argument("--out", help="write a Markdown report here")
    args = p.parse_args()

    questions = json.loads(Path(args.questions).read_text(encoding="utf-8"))
    rows, s = evaluate(args.api, args.k, questions)

    for r in rows:
        mark = "PASS" if r["correct"] else "FAIL"
        print(f"[{mark}] #{r['id']:>2} rank={r['rank'] or '-':<2} {r['question'][:70]}")
        if not r["correct"]:
            print(f"         expected {r['expected']}, top hit {r['top_hit']}")
    print()
    print(f"Correct source retrieved: {s['correct']}/{s['total']}")
    print(f"Correct document and page/section: {s['location_correct']}/{s['total']}")
    print(f"Hit@1 (in scope): {s['hit_at_1']}/{s['in_scope']}   MRR: {s['mrr']}")
    print(f"Out-of-scope correctly refused: {s['out_of_scope_correct']}/{s['out_of_scope']}")

    if args.out:
        Path(args.out).write_text(to_markdown(rows, s), encoding="utf-8")
        print(f"\nReport written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
