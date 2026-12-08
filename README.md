# AI Document Assistant (RAG) with Citations: FastAPI, pgvector, Claude

Chat with a library of documents and get answers that cite their sources down to the page or section. If the documents don't cover a question, the assistant says so instead of guessing.

![Answer with citations](docs/screenshots/chat-answer.png)

[See the full answer with every source](docs/screenshots/answer-with-citations.png)

**Stack:** FastAPI · PostgreSQL + pgvector · Claude API (streaming, citations) · local embeddings (sentence-transformers) or Voyage AI · React (Vite) · Docker Compose

**Demo corpus:** seven public documents on small-business cybersecurity: three NIST publications (PDF, public domain) and four OWASP Cheat Sheets (Markdown, CC BY-SA 4.0). See [data/docs/SOURCES.md](data/docs/SOURCES.md).

---

## Features

- **Ingestion.** Upload or bulk-load PDFs and Markdown. Text is split into overlapping chunks (about 1,200 characters with 200 of overlap), embedded, and stored in PostgreSQL with pgvector behind an HNSW index. Each chunk keeps its page range (PDF) or heading path (Markdown), so citations can point somewhere specific.
- **Grounded answers.** The question is embedded and the top 6 chunks are retrieved by cosine similarity. They go to Claude as `search_result` blocks with citations enabled, plus instructions to answer only from those sources. Claude's built-in citations tie each claim to the exact passage it came from.
- **No guessing.** There are two safeguards:
  1. A **relevance gate.** If no chunk scores at least 0.60 cosine similarity, the API answers "not found" without calling Claude. This costs nothing.
  2. A **grounding instruction.** Some retrieved chunks are on-topic but don't answer the question (for example, "What does GDPR require?"). For those, Claude replies with a fixed "I couldn't find an answer to that in the provided documents." The reply is logged as `no_answer`.
- **Streaming UI.** Tokens stream into a React chat over Server-Sent Events. Numbered citation chips link to a source list with the document title, page or section, similarity score, and the quoted text.
- **Cost and latency log.** Every question is stored with input and output tokens, estimated cost, retrieval time, time to first token, total time, status, and which sources were cited. The `/stats` page summarizes the log.
- **Retrieval eval.** 20 questions with expected sources, plus a script that reports how often the right source was retrieved.

## Architecture

![Architecture](docs/architecture.png)

```mermaid
flowchart LR
  subgraph Ingestion
    D[PDF / Markdown] --> C[Chunker<br/>overlap, page/section] --> E[Embeddings<br/>bge-small or Voyage] --> PG[(Postgres + pgvector)]
  end
  subgraph Question
    UI[React chat] -- POST /api/ask --> API[FastAPI]
    API -- embed + top-k --> PG
    API -- gate: similarity ≥ 0.60 --> G{relevant?}
    G -- no --> NF[“not found”, no LLM call]
    G -- yes --> CL[Claude API<br/>search_result blocks + citations]
    CL -- stream --> API -- SSE: text, citations, cost --> UI
    API -- tokens, cost, latency --> LOG[(query_log)] --> ST[/stats/]
  end
```

## Results

### Retrieval eval: correct source retrieved 19/20

From [eval/run_eval.py](eval/run_eval.py) over [eval/questions.json](eval/questions.json). Full report: [docs/eval_results.md](docs/eval_results.md).

| Metric | Result |
|---|---|
| Correct document in top 6 (or, for out-of-scope questions, nothing retrieved) | **19/20** |
| Correct document **and** correct page/section | 19/20 |
| Correct document ranked #1 (18 in-scope questions) | 17/18 |
| Mean reciprocal rank | 0.944 |
| Out-of-scope questions correctly refused | 2/2 |

The miss is instructive. *"Attackers keep spamming our users with login approval prompts until someone taps accept"* describes MFA fatigue without using the term. The embedding search matched the general Authentication cheat sheet instead of the MFA-fatigue section of the MFA cheat sheet. Hybrid search (BM25 + vectors) or a cross-encoder reranker are the usual fixes; see [Next steps](#next-steps).

Most questions are deliberately phrased the way a user would ask them, not in the documents' own words ("Our office keeps losing power during storms…" rather than "surge protectors and UPS").

### Cost log

![Stats page](docs/screenshots/stats.png)

Measured on the demo corpus with `claude-opus-5-5` at effort `low` and 6 retrieved chunks: each question sent to Claude used about 3.4–3.7K input tokens and 300–1,000 output tokens, **about 2–3.5 cents per question** (average $0.026 over 5 questions) at list prices ($4 / $20 per million input/output tokens). The median response took 5.3 s, with the first words on screen after about 1.5 s. Questions stopped by the relevance gate cost $0. Questions that pass the gate but aren't answered by the documents, like the GDPR example below, still cost about 2 cents, because Claude reads the retrieved passages before it declines.

### "Not in the documents"

![Declines instead of guessing](docs/screenshots/not-in-documents.png)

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

### Run the eval

The eval runs retrieval only. It makes no Claude calls, so it's free and deterministic. It uses only the Python standard library:

```bash
python eval/run_eval.py --out docs/eval_results.md
```

### Capture the screenshots

```bash
cd frontend && npm install && npm run screenshots   # uses your installed Chrome/Edge
```

This asks two questions through the real UI and writes `docs/screenshots/*.png`. Set `VIDEO=1` to also record a `.webm` walkthrough. To make a GIF from it: `ffmpeg -i demo.webm -vf "fps=12,scale=960:-1" demo.gif`.

## How it works

| Step | Where | Notes |
|---|---|---|
| Parse | [backend/app/chunking.py](backend/app/chunking.py) | `pypdf` text per page. Markdown is split by headings, ignoring `#` inside code fences. |
| Chunk | same | Sliding window that prefers paragraph, then sentence, then word boundaries. PDF windows may cross pages and record `page_start`–`page_end`. |
| Embed | [backend/app/embeddings.py](backend/app/embeddings.py) | `BAAI/bge-small-en-v1.5` (384-dim, normalized). Queries get BGE's retrieval instruction prefix. Chunks are embedded with a "title – section" header for context. |
| Store | [backend/app/db.py](backend/app/db.py) | `vector(384)` column, HNSW `vector_cosine_ops` index. The configured embedding model is recorded so switching models can't silently corrupt search. |
| Retrieve | [backend/app/retrieval.py](backend/app/retrieval.py) | `ORDER BY embedding <=> query LIMIT k`, similarity = `1 - distance`. |
| Answer | [backend/app/llm.py](backend/app/llm.py) | Streams from Claude with chunks as `search_result` content blocks (`citations: enabled`). Citation events carry `search_result_index`, which maps straight back to a chunk. Server-side refusal fallback is enabled. |
| Serve | [backend/app/main.py](backend/app/main.py) | `POST /api/ask` (SSE), `GET /api/search`, `GET/POST/DELETE /api/documents`, `GET /api/stats`, `GET /api/health`. |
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
| `MIN_SIMILARITY` | `0.60` | Relevance gate. On this corpus, off-topic questions score 0.41–0.55 and on-topic ones 0.65–0.85. |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | `1200` / `200` | Characters |

Changing the embedding provider changes the vector size, so rebuild the index:
`docker compose exec backend python -m app.ingest --reset`

## Project layout

```
backend/            FastAPI app, ingestion CLI, tests (pytest)
  app/              config, chunking, embeddings, db, ingest, retrieval, llm, pricing, main
  tests/            chunking + streaming/citation parsing against the real SDK (HTTP mocked)
frontend/           React + Vite chat UI, nginx config, screenshot/diagram scripts
eval/               questions.json (20 questions with expected sources) + run_eval.py
data/docs/          the demo corpus + SOURCES.md (licenses)
docs/               architecture diagram, eval report, screenshots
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

- **Hybrid retrieval.** Combine Postgres full-text search (BM25-style) with vector search using reciprocal rank fusion. This targets the one eval miss: a paraphrase with no shared keywords.
- **Reranking.** Retrieve 20 candidates, then rerank with a cross-encoder or Voyage rerank before taking the top 6.
- **Answer-quality eval.** Grade a sample of real answers for faithfulness to the cited text, in addition to the retrieval metrics.
- **Prompt caching** for multi-turn conversations over the same retrieved context.

## License and sources

Code: MIT. Documents: NIST publications are U.S. government works (public domain in the U.S.). OWASP Cheat Sheets are CC BY-SA 4.0. Details in [data/docs/SOURCES.md](data/docs/SOURCES.md).
