import { useEffect, useState } from "react";
import { getStats, type QueryLogRow, type StatsSummary } from "./api";

const usd = (v: number, digits = 4) => `$${v.toFixed(digits)}`;
const ms = (v: number | null | undefined) =>
  v == null ? "–" : v < 1000 ? `${Math.round(v)} ms` : `${(v / 1000).toFixed(1)} s`;
const compact = (v: number) =>
  Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 }).format(v);

// Status always pairs an icon and a label with its color: never color alone.
const STATUS: Record<string, { icon: string; label: string; cls: string }> = {
  answered: { icon: "✓", label: "Answered", cls: "good" },
  no_answer: { icon: "∅", label: "Not in docs", cls: "warning" },
  not_found: { icon: "∅", label: "No match", cls: "warning" },
  refused: { icon: "!", label: "Refused", cls: "serious" },
  error: { icon: "✕", label: "Error", cls: "critical" },
};

export default function Stats() {
  const [data, setData] = useState<{ summary: StatsSummary; recent: QueryLogRow[] } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getStats().then(setData).catch((e) => setError(e.message));
  }, []);

  if (error) return <div className="page error">⚠ {error}</div>;
  if (!data) return <div className="page muted">Loading…</div>;
  const s = data.summary;

  const tiles: [string, string, string?][] = [
    ["Questions asked", compact(s.questions), `${s.answered} answered · ${s.declined} declined · ${s.errors} failed`],
    ["Total cost", usd(s.total_cost_usd, 4), "estimated from token usage"],
    ["Avg cost per Claude call", usd(s.avg_cost_usd, 4)],
    ["Median response time", ms(s.p50_ms), `p95 ${ms(s.p95_ms)}`],
    ["Avg time to first token", ms(s.avg_first_token_ms), `retrieval avg ${ms(s.avg_retrieval_ms)}`],
    ["Tokens", `${compact(s.input_tokens)} in`, `${compact(s.output_tokens)} out`],
  ];

  return (
    <div className="page stats">
      <h2>Usage &amp; cost log</h2>
      <p className="muted">Every question is logged with token usage, estimated cost and timings.</p>
      <div className="tiles">
        {tiles.map(([label, value, sub]) => (
          <div className="tile" key={label}>
            <div className="tile-label">{label}</div>
            <div className="tile-value">{value}</div>
            {sub && <div className="tile-sub">{sub}</div>}
          </div>
        ))}
      </div>

      <h3>Recent questions</h3>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Time</th>
              <th>Question</th>
              <th>Status</th>
              <th className="num">Tokens in</th>
              <th className="num">Tokens out</th>
              <th className="num">Cost</th>
              <th className="num">First token</th>
              <th className="num">Total</th>
              <th>Sources cited</th>
            </tr>
          </thead>
          <tbody>
            {data.recent.map((r) => {
              const st = STATUS[r.status] ?? { icon: "?", label: r.status, cls: "" };
              return (
                <tr key={r.id}>
                  <td className="nowrap muted">{new Date(r.created_at).toLocaleString()}</td>
                  <td className="q">{r.question}</td>
                  <td className="nowrap">
                    <span className={`status ${st.cls}`}>
                      <span aria-hidden>{st.icon}</span> {st.label}
                    </span>
                  </td>
                  <td className="num">{r.input_tokens.toLocaleString()}</td>
                  <td className="num">{r.output_tokens.toLocaleString()}</td>
                  <td className="num">{usd(r.cost_usd)}</td>
                  <td className="num">{ms(r.first_token_ms)}</td>
                  <td className="num">{ms(r.total_ms)}</td>
                  <td className="cites">
                    {r.citations.length
                      ? r.citations.map((c) => `${c.title ?? shortName(c.document)}, ${c.location}`).join("; ")
                      : "–"}
                  </td>
                </tr>
              );
            })}
            {data.recent.length === 0 && (
              <tr>
                <td colSpan={9} className="muted">No questions yet – ask one in the chat.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function shortName(doc: string) {
  return doc.replace(/\.(pdf|md|markdown)$/i, "").replace(/_/g, " ").slice(0, 40);
}
