# AI Document Assistant (RAG) with Citations: FastAPI, pgvector, Claude

[![CI](https://github.com/ryanphoke/rag-document-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/ryanphoke/rag-document-assistant/actions/workflows/ci.yml)

Chat with a library of documents and get answers that cite their sources down to the page or section. If the documents don't cover a question, the assistant says so instead of guessing.

![A question answered with streaming text and numbered citations](docs/demo.gif)

| Retrieval eval | Answer-quality eval | Cost per answer |
|---|---|---|
| **20/20** correct source retrieved (hybrid search; 19/20 with vectors alone) | **99%** of claims supported by the retrieved passages (141/143), graded by Claude | **about 2.5 cents** with `claude-opus-5-5`, median response 4.5 s |

**Stack:** FastAPI · PostgreSQL + pgvector + full-text search · Claude API (streaming, citations) · local embeddings (sentence-transformers) or Voyage AI · React (Vite) · Docker Compose · GitHub Actions

**Demo corpus:** seven public documents on small-business cybersecurity: three NIST publications (PDF, public domain) and four OWASP Cheat Sheets (Markdown, CC BY-SA 4.0). See [data/docs/SOURCES.md](data/docs/SOURCES.md).

**In Slack:** [Slack AI Assistant for Company Docs](https://github.com/ryanphoke/slack-ai-assistant) puts this backend behind a Slack bot, with threaded replies, linked citations, follow-up questions and 👍/👎 feedback.

---

## Features

- **Ingestion.** Upload or bulk-load PDFs and Markdown. Text is split into overlapping chunks (about 1,200 characters with 200 of overlap), embedded, and stored in PostgreSQL with pgvector behind an HNSW index, plus a full-text index. Each chunk keeps its page range (PDF) or heading path (Markdown), so citations can point somewhere specific. Short Markdown sub-sections are kept together with their parent heading, so a topic's description and its list of mitigations land in the same chunk.
- **Hybrid retrieval.** Each question runs two searches in Postgres: vector similarity (meaning) and BM25 keyword ranking (exact terms). Their rankings are merged with reciprocal rank fusion, and the top 6 chunks are used.
- **Grounded answers.** The chunks go to Claude as `search_result` blocks with citations enabled, plus instructions to answer only from those sources. Claude's built-in citations tie each claim to the exact passage it came from.
- **No guessing.** There are two safeguards:
  1. A **relevance gate.** If no chunk scores at least 0.60 cosine similarity, the API answers "not found" without calling Claude. This costs nothing.
  2. A **grounding instruction.** Some retrieved chunks are on-topic but don't answer the question (for example, "What does GDPR require?"). For those, Claude replies with a fixed "I couldn't find an answer to that in the provided documents." The reply is logged as `no_answer`.
- **Follow-up questions (API).** `/api/ask` takes an optional `history` of earlier questions and answers. Claude first rewrites a follow-up such as "what about contractors?" into a standalone question for retrieval, then answers with the earlier turns as context; facts must still come from the retrieved passages. The rewrite is sent to the client as a `rewrite` event, and its cost is included in the log. Requests without history work exactly as before.
- **Streaming UI.** Tokens stream into a React chat over Server-Sent Events. Numbered citation chips link to a source list with the document title, page or section, similarity score, and the quoted text.
- **Cost and latency log.** Every question is stored with input and output tokens, estimated cost, retrieval time, time to first token, total time, status, and which sources were cited. The `/stats` page summarizes the log.
- **Two evals.** A free retrieval eval (20 questions with expected sources) and a paid answer-quality eval in which Claude grades every claim in every answer against the passages it cites.
- **CI.** GitHub Actions runs the unit tests, builds the frontend, starts the stack, indexes the documents and fails the build if retrieval drops below 20/20.

## Architecture

![Architecture](docs/architecture.png)

```mermaid
flowchart LR
  subgraph Ingestion
    D[PDF / Markdown] --> C[Chunker<br/>overlap, page/section] --> E[Embeddings<br/>bge-small or Voyage] --> PG[(Postgres + pgvector)]
  end
  subgraph Question
    UI[React chat] -- POST /api/ask --> API[FastAPI]
    API -- vector + BM25 search, fused --> PG
    API -- gate: similarity ≥ 0.60 --> G{relevant?}
    G -- no --> NF[“not found”, no LLM call]
    G -- yes --> CL[Claude API<br/>search_result blocks + citations]
    CL -- stream --> API -- SSE: text, citations, cost --> UI
    API -- tokens, cost, latency --> LOG[(query_log)] --> ST[/stats/]
  end
```

## Results

### Retrieval eval: correct source retrieved 20/20

From [eval/run_eval.py](eval/run_eval.py) over [eval/questions.json](eval/questions.json). Most questions are deliberately phrased the way a user would ask them, not in the documents' own words ("Our office keeps losing power during storms…" rather than "surge protectors and UPS"). Full report: [docs/eval_results.md](docs/eval_results.md).

| Metric | Vector only | Hybrid (default) |
|---|---|---|
| Correct document in top 6 (or, for out-of-scope questions, nothing retrieved) | 19/20 | **20/20** |
| Correct document **and** correct page/section | 19/20 | 20/20 |
| Correct document ranked #1 (18 in-scope questions) | 17/18 | 18/18 |
| Mean reciprocal rank | 0.944 | 1.000 |
| Out-of-scope questions correctly refused | 2/2 | 2/2 |

**How the last miss was fixed.** *"Attackers keep spamming our users with login approval prompts until someone taps accept"* describes MFA fatigue without using the term, and vector search returned the general Authentication cheat sheet instead. Two changes fixed it, and both apply to every question rather than to this one:

1. **Chunking.** The MFA Fatigue section had been split at every heading into a two-line description and a separate "Mitigations" list, and neither fragment matched the question well. Keeping short sub-sections with their parent heading put them in one chunk and moved it from about 15th place to 7th.
2. **Hybrid search.** Adding keyword search moved it into the top 6. The first version used Postgres's built-in ranking, which has no notion of how rare a word is. It found the passage but pushed the Argon2id and scrypt settings out of a password-hashing answer, because "password" and "hash" appear everywhere in this corpus. Ranking keywords with BM25 fixed that. The answer-quality eval below is what caught it: the retrieval eval still passed, because the right document was found.

The fusion uses the standard unweighted settings. A slightly different keyword weight scored a little better on these 20 questions, but tuning to the test set would make the result look better than it would on new questions.

### Answer-quality eval: 99% of claims supported

[eval/answer_eval.py](eval/answer_eval.py) asks every question through the real pipeline. A separate Claude call then acts as a judge. It sees the question, every passage the answering model saw, and the answer with its citation markers, splits the answer into claims, and checks each one. Full report: [docs/answer_eval.md](docs/answer_eval.md).

| Metric | Result |
|---|---|
| Claims supported by the retrieved passages (faithfulness) | **141/143 (99%)** |
| Cited claims supported by the passage they cite (citation accuracy) | 136/137 (99%) |
| In-scope questions answered fully / partially / not at all | 18 / 0 / 0 |
| Out-of-scope questions correctly declined | 2/2 |
| Cost of a run (20 answers + 18 judgements) | $0.44 + $0.46 |

Both unsupported claims are small inferences the answering model added. The judge's sharpest catch: an answer said a 64-character password "fits within bcrypt's limit", but that limit is 72 *bytes*, and non-ASCII characters take several bytes each. An LLM judge is a strong reviewer but not ground truth, so read the flagged claims rather than trusting the percentage alone.

### Cost log

![Stats page](docs/screenshots/stats.png)

Measured with `claude-opus-5-5` at effort `low` and 6 retrieved chunks over 30 logged questions (27 of them sent to Claude): each used about 2–4K input tokens and 200–1,000 output tokens, **about 2.5 cents per question on average** ($0.012–0.034) at list prices ($4 / $20 per million input/output tokens). The median response took 4.5 s, with the first words on screen after about 1 s. Questions stopped by the relevance gate cost $0. Questions that pass the gate but aren't answered by the documents, like the GDPR example below, still cost 1–2 cents, because Claude reads the retrieved passages before it declines.

### "Not in the documents"

![Declines instead of guessing](docs/screenshots/not-in-documents.png)

### A full answer

![Full answer with every source](docs/screenshots/answer-with-citations.png)

---

## Quick start

Requirements: Docker and a Claude API key.

```bash
cp .env.example .env          # then set ANTHROPIC_API_KEY
docker compose up --build
```

- App: http://localhost:8080 (stats at http://localhost:8080/stats)
- API docs: http://localhost:8000/docs

On first start the backend indexes everything in `data/docs/`, which takes about a minute on CPU. Check progress with `curl localhost:8000/api/health`. The embedding model is baked into the image, so no download happens at runtime.

### Run the evals

The retrieval eval makes no Claude calls, so it's free and deterministic. It uses only the Python standard library and compares vector-only with hybrid search:

```bash
python eval/run_eval.py --out docs/eval_results.md
```

The answer-quality eval calls Claude for every answer and every judgement, about $0.90 per run of 20 questions:

```bash
pip install anthropic pydantic
python eval/answer_eval.py --out docs/answer_eval.md   # reads ANTHROPIC_API_KEY from .env
```

### Capture the screenshots and GIF

```bash
cd frontend && npm install
npm run screenshots   # two questions through the real UI -> docs/screenshots/*.png
npm run gif           # one question, recorded while it streams -> docs/demo.gif
```

Both use your installed Chrome or Edge and need the app running with an API key. The GIF is assembled from screenshots in Node, so no ffmpeg is needed.

## How it works

| Step | Where | Notes |
|---|---|---|
| Parse | [backend/app/chunking.py](backend/app/chunking.py) | `pypdf` text per page. Markdown is split by headings, ignoring `#` inside code fences. |
| Chunk | same | Sliding window that prefers paragraph, then sentence, then word boundaries. PDF windows may cross pages and record `page_start`–`page_end`. A Markdown heading and its sub-sections become one chunk when they fit, so a topic isn't split into fragments. |
| Embed | [backend/app/embeddings.py](backend/app/embeddings.py) | `BAAI/bge-small-en-v1.5` (384-dim, normalized). Queries get BGE's retrieval instruction prefix. Chunks are embedded with a "title – section" header for context. |
| Store | [backend/app/db.py](backend/app/db.py) | `vector(384)` column, HNSW `vector_cosine_ops` index. The configured embedding model is recorded so switching models can't silently corrupt search. |
| Retrieve | [backend/app/retrieval.py](backend/app/retrieval.py) | 30 candidates from vector search (`ORDER BY embedding <=> query`) and 30 from BM25 keyword search, computed in SQL from a generated `tsvector` column. Merged with reciprocal rank fusion, top 6 kept. Every hit carries its cosine similarity for the relevance gate. |
| Answer | [backend/app/llm.py](backend/app/llm.py) | Streams from Claude with chunks as `search_result` content blocks (`citations: enabled`). Citation events carry `search_result_index`, which maps straight back to a chunk. Server-side refusal fallback is enabled. |
| Serve | [backend/app/main.py](backend/app/main.py) | `POST /api/ask` (SSE; body `{"question", "history"?}`), `GET /api/search`, `GET/POST/DELETE /api/documents`, `GET /api/stats`, `GET /api/health`. |
| UI | [frontend/src](frontend/src) | Chat with streaming Markdown, citation chips, and a source panel; a document sidebar with upload; the stats page. |

**Why `search_result` blocks instead of "cite [n] in your answer"?** Prompted citations are text the model writes, so they can be wrong or invented. With API citations, every citation is a structured pointer to a block that was actually sent, plus the exact quoted text. The UI shows that quote under each source.

### Configuration

All settings come from environment variables; see [.env.example](.env.example).

| Variable | Default | |
|---|---|---|
| `CLAUDE_MODEL` | `claude-opus-5-5` | Model that writes the answers |
| `CLAUDE_EFFORT` | `low` | `low`…`max`. Grounded Q&A over short context doesn't need deep reasoning. |
| `EMBEDDING_PROVIDER` | `local` | `voyage` uses Voyage AI (`VOYAGE_API_KEY`; add `voyageai` to requirements) |
| `TOP_K` | `6` | Chunks retrieved per question |
| `RETRIEVAL_MODE` | `hybrid` | `vector` turns off keyword search |
| `MIN_SIMILARITY` | `0.60` | Relevance gate. On the eval questions, off-topic ones score at most 0.55 and on-topic ones 0.62–0.87, so the margin is narrow; re-check it on a new corpus. |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | `1200` / `200` | Characters |

Changing the embedding provider changes the vector size, so rebuild the index:
`docker compose exec backend python -m app.ingest --reset`

## Project layout

```
backend/            FastAPI app, ingestion CLI, tests (pytest)
  app/              config, chunking, embeddings, db, ingest, retrieval, llm, pricing, main
  tests/            chunking, rank fusion, streaming/citation parsing against the real SDK (HTTP mocked)
frontend/           React + Vite chat UI, nginx config, screenshot/diagram scripts
eval/               questions.json (20 questions with expected sources), run_eval.py (retrieval),
                    answer_eval.py (answer quality, Claude as judge)
data/docs/          the demo corpus + SOURCES.md (licenses)
docs/               architecture diagram, eval reports, screenshots, demo GIF
.github/workflows/  CI: tests, frontend build, retrieval eval
docker-compose.yml  db (pgvector/pg17) · backend · frontend
```

## Local development

```bash
docker compose up -d db                                    # Postgres on localhost:5433
cd backend && python -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
export DATABASE_URL=postgresql://rag:rag@localhost:5433/rag DOCS_DIR=../data/docs
.venv/bin/uvicorn app.main:app --reload                    # API on :8000
.venv/bin/pytest -q                                        # tests
cd ../frontend && npm install && npm run dev               # UI on :5173 (proxies /api)
```

## Next steps

- **A bigger eval set.** 20 questions is enough to catch regressions, not to compare close configurations. A few hundred questions, ideally drawn from real user logs, would show whether changes generalise.
- **Reranking.** Rerank the 30 fused candidates with a cross-encoder or Voyage rerank before taking the top 6.
- **Follow-ups in the web chat.** The API already handles follow-up questions (the [Slack assistant](https://github.com/ryanphoke/slack-ai-assistant) uses it), but the React chat still sends each question on its own. Sending the visible conversation as `history` would add it, and prompt caching would keep the shared context cheap.

## Production notes

This is a demo. Before running it for a client, I would change:

- **Authentication.** There is none: anyone who can reach the app can upload and delete documents and read the question log. Put it behind the client's login (OIDC/SSO) and give documents an owner or team.
- **Limits.** nginx caps uploads at 50 MB and questions are capped at 2,000 characters, but the API itself (port 8000) has no upload cap and there's no rate limiting. Expose only the nginx port, add per-user rate limits, and set a monthly spending cap on the Claude API key.
- **Background ingestion.** Uploads are parsed and embedded inside the request, which is fine for a few documents. Large batches belong in a job queue with progress reporting. Scanned PDFs have no text layer and would need OCR.
- **Secrets and database.** The Compose file uses a default database password and publishes the database port for local development. Use managed Postgres (pgvector is widely available), real credentials and backups.
- **Data handling.** Questions and answers are stored in `query_log`. Decide on retention, and check the client's data-processing requirements for sending document text to the Claude API.

## License and sources

Code: MIT. Documents: NIST publications are U.S. government works (public domain in the U.S.). OWASP Cheat Sheets are CC BY-SA 4.0. Details in [data/docs/SOURCES.md](data/docs/SOURCES.md).
