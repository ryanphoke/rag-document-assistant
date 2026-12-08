import { useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import { ask, type DoneEvent, type Source } from "./api";

interface Segment {
  text: string;
  citations: number[]; // 0-based indexes into sources
}

interface Turn {
  id: number;
  question: string;
  segments: Segment[];
  sources: Source[];
  quotes: Record<number, string>; // source index -> text Claude cited from it
  done?: DoneEvent;
  error?: string;
  notice?: string;
  streaming: boolean;
}

const SAMPLES = [
  "Which password hashing algorithm should I use, and with what settings?",
  "What are the six Functions in the CSF 2.0 Core?",
  "How should a small business dispose of old computers?",
  "What should never be written to application logs?",
];

const fmtMs = (ms?: number | null) =>
  ms == null ? "–" : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;

/** Turn streamed segments into Markdown with citation links after each cited span. */
function toMarkdown(segments: Segment[]): string {
  return segments
    .map((seg) => {
      const nums = [...new Set(seg.citations)].sort((a, b) => a - b);
      if (!nums.length) return seg.text;
      const markers = nums.map((i) => `[${i + 1}](#src-${i + 1})`).join("");
      const m = seg.text.match(/^([\s\S]*?)(\s*)$/)!;
      return `${m[1]}${markers}${m[2]}`;
    })
    .join("");
}

export default function Chat() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth" });
  }, [turns]);

  const update = (id: number, fn: (t: Turn) => Turn) =>
    setTurns((ts) => ts.map((t) => (t.id === id ? fn(t) : t)));

  async function submit(question: string) {
    question = question.trim();
    if (!question || busy) return;
    const id = Date.now();
    setTurns((ts) => [
      ...ts,
      { id, question, segments: [], sources: [], quotes: {}, streaming: true },
    ]);
    setInput("");
    setBusy(true);
    try {
      for await (const ev of ask(question)) {
        switch (ev.type) {
          case "sources":
            update(id, (t) => ({ ...t, sources: ev.sources }));
            break;
          case "block":
            update(id, (t) => ({ ...t, segments: [...t.segments, { text: "", citations: [] }] }));
            break;
          case "delta":
            update(id, (t) => {
              const segs = t.segments.length ? [...t.segments] : [{ text: "", citations: [] }];
              const last = segs[segs.length - 1];
              segs[segs.length - 1] = { ...last, text: last.text + ev.text };
              return { ...t, segments: segs };
            });
            break;
          case "citation":
            update(id, (t) => {
              const segs = t.segments.length ? [...t.segments] : [{ text: "", citations: [] }];
              const last = segs[segs.length - 1];
              segs[segs.length - 1] = { ...last, citations: [...last.citations, ev.source] };
              return { ...t, segments: segs, quotes: { ...t.quotes, [ev.source]: ev.cited_text } };
            });
            break;
          case "notice":
            update(id, (t) => ({ ...t, notice: ev.message }));
            break;
          case "error":
            update(id, (t) => ({ ...t, error: ev.message }));
            break;
          case "done":
            update(id, (t) => ({ ...t, done: ev }));
            break;
        }
      }
    } catch (e) {
      update(id, (t) => ({ ...t, error: (e as Error).message }));
    } finally {
      update(id, (t) => ({ ...t, streaming: false }));
      setBusy(false);
    }
  }

  return (
    <div className="chat">
      <div className="thread">
        {turns.length === 0 && (
          <div className="empty">
            <h2>Ask a question about your documents</h2>
            <p>
              Answers come only from the indexed documents, with a citation for every claim.
              If the documents don't cover it, the assistant says so.
            </p>
            <div className="samples">
              {SAMPLES.map((q) => (
                <button key={q} onClick={() => submit(q)}>
                  {q}
                </button>
              ))}
            </div>
          </div>
        )}
        {turns.map((t) => (
          <TurnView key={t.id} turn={t} />
        ))}
        <div ref={bottom} />
      </div>
      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault();
          submit(input);
        }}
      >
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask about the documents…"
          aria-label="Question"
          disabled={busy}
        />
        <button type="submit" disabled={busy || !input.trim()}>
          {busy ? "Answering…" : "Ask"}
        </button>
      </form>
    </div>
  );
}

function TurnView({ turn }: { turn: Turn }) {
  const [active, setActive] = useState<number | null>(null);
  const [showAll, setShowAll] = useState(false);
  const cited = new Set(turn.segments.flatMap((s) => s.citations));
  const md = toMarkdown(turn.segments);
  const listed = showAll ? turn.sources.map((_, i) => i) : [...cited].sort((a, b) => a - b);
  const d = turn.done;

  return (
    <div className="turn">
      <div className="question">{turn.question}</div>
      <div className="answer">
        {!md && turn.streaming && !turn.error && (
          <div className="thinking">
            {turn.sources.length
              ? `Found ${turn.sources.length} relevant passages – writing answer…`
              : "Searching documents…"}
          </div>
        )}
        {md && (
          <div className={`markdown ${turn.streaming ? "streaming" : ""}`}>
            <Markdown
              components={{
                a: ({ href, children }) => {
                  const m = href?.match(/^#src-(\d+)$/);
                  if (!m) return <a href={href} target="_blank" rel="noreferrer">{children}</a>;
                  const n = Number(m[1]);
                  return (
                    <sup>
                      <button
                        className={`cite ${active === n - 1 ? "on" : ""}`}
                        title={turn.sources[n - 1]?.label}
                        onMouseEnter={() => setActive(n - 1)}
                        onMouseLeave={() => setActive(null)}
                        onClick={() =>
                          document.getElementById(`src-${turn.id}-${n}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" })
                        }
                      >
                        {n}
                      </button>
                    </sup>
                  );
                },
              }}
            >
              {md}
            </Markdown>
          </div>
        )}
        {turn.notice && <div className="notice">{turn.notice}</div>}
        {d?.status === "refused" && (
          <div className="notice">Claude declined this request, so the answer may be incomplete.</div>
        )}
        {turn.error && <div className="error">⚠ {turn.error}</div>}

        {listed.length > 0 && (
          <div className="sources">
            <div className="sources-head">
              <span>{showAll ? "Retrieved passages" : "Sources"}</span>
              {turn.sources.length > 0 && !turn.streaming && (
                <button className="link" onClick={() => setShowAll((s) => !s)}>
                  {showAll ? "Show cited only" : `Show all ${turn.sources.length} retrieved`}
                </button>
              )}
            </div>
            <ol>
              {listed.map((i) => {
                const s = turn.sources[i];
                if (!s) return null;
                return (
                  <li
                    key={i}
                    id={`src-${turn.id}-${i + 1}`}
                    className={`source ${active === i ? "on" : ""} ${cited.has(i) ? "" : "uncited"}`}
                    onMouseEnter={() => setActive(i)}
                    onMouseLeave={() => setActive(null)}
                  >
                    <span className="num">{i + 1}</span>
                    <div>
                      <div className="src-title">
                        <span className={`badge ${s.source_type}`}>{s.source_type === "pdf" ? "PDF" : "MD"}</span>
                        <strong>{s.title}</strong>
                        <span className="loc">{s.location}</span>
                        <span className="sim" title="Cosine similarity to the question">
                          sim {s.similarity.toFixed(2)}
                        </span>
                      </div>
                      <blockquote>{clip(turn.quotes[i] ?? s.content, 320)}</blockquote>
                    </div>
                  </li>
                );
              })}
            </ol>
          </div>
        )}

        {d && (
          <div className="metrics">
            {d.model && <span>{d.model}</span>}
            <span>{d.input_tokens.toLocaleString()} in / {d.output_tokens.toLocaleString()} out tokens</span>
            <span>${d.cost_usd.toFixed(4)}</span>
            <span>retrieval {fmtMs(d.retrieval_ms)}</span>
            {d.first_token_ms != null && <span>first token {fmtMs(d.first_token_ms)}</span>}
            <span>total {fmtMs(d.total_ms)}</span>
          </div>
        )}
      </div>
    </div>
  );
}

// Excerpts from Markdown sources are shown as plain text: keep link text, drop URLs and emphasis markers.
function plain(text: string) {
  return text
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1") // [text](url) -> text
    .replace(/^([^[\]]*)\]\([^)]*\)/, "$1") // a link cut in half at the start of a chunk
    .replace(/\*\*|__|`/g, "")
    .replace(/^#{1,6}\s+/gm, "");
}

function clip(text: string, max: number) {
  const t = plain(text).replace(/\s+/g, " ").trim();
  return t.length > max ? t.slice(0, max).trimEnd() + "…" : t;
}
