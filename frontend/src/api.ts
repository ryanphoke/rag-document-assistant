// Thin client for the FastAPI backend.

export interface Source {
  n: number;
  chunk_id: number;
  document: string;
  title: string;
  source_type: "pdf" | "markdown";
  page_start: number | null;
  page_end: number | null;
  section: string | null;
  location: string;
  label: string;
  content: string;
  similarity: number;
}

export interface DoneEvent {
  type: "done";
  status: "answered" | "no_answer" | "not_found" | "refused";
  model?: string;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  retrieval_ms: number;
  first_token_ms?: number | null;
  total_ms: number;
  effort?: string;
}

export type AskEvent =
  | { type: "sources"; retrieval_ms: number; sources: Source[] }
  | { type: "block" }
  | { type: "delta"; text: string }
  | { type: "citation"; source: number; cited_text: string }
  | { type: "notice"; message: string }
  | { type: "error"; message: string }
  | DoneEvent;

/** POST /api/ask and yield Server-Sent Events as they arrive. */
export async function* ask(question: string, signal?: AbortSignal): AsyncGenerator<AskEvent> {
  const res = await fetch("/api/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
    signal,
  });
  if (!res.ok || !res.body) {
    throw new Error(`Request failed (${res.status})`);
  }
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let sep: number;
    while ((sep = buffer.indexOf("\n\n")) !== -1) {
      const frame = buffer.slice(0, sep);
      buffer = buffer.slice(sep + 2);
      const data = frame
        .split("\n")
        .filter((l) => l.startsWith("data: "))
        .map((l) => l.slice(6))
        .join("\n");
      if (data) yield JSON.parse(data) as AskEvent;
    }
  }
}

export interface DocumentInfo {
  id: number;
  name: string;
  title: string;
  source_type: string;
  pages: number | null;
  chunk_count: number;
  created_at: string;
}

export async function listDocuments(): Promise<DocumentInfo[]> {
  const res = await fetch("/api/documents");
  if (!res.ok) throw new Error(`Could not load documents (${res.status})`);
  return res.json();
}

export async function uploadDocuments(files: FileList | File[]): Promise<void> {
  const form = new FormData();
  for (const f of Array.from(files)) form.append("files", f);
  const res = await fetch("/api/documents", { method: "POST", body: form });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail ?? `Upload failed (${res.status})`);
  }
}

export interface StatsSummary {
  questions: number;
  answered: number;
  declined: number;
  errors: number;
  total_cost_usd: number;
  avg_cost_usd: number;
  input_tokens: number;
  output_tokens: number;
  p50_ms: number | null;
  p95_ms: number | null;
  avg_first_token_ms: number | null;
  avg_retrieval_ms: number | null;
}

export interface QueryLogRow {
  id: number;
  created_at: string;
  question: string;
  status: string;
  model: string | null;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  retrieval_ms: number | null;
  first_token_ms: number | null;
  total_ms: number | null;
  top_similarity: number | null;
  chunks_used: number;
  citations: { n: number; document: string; title?: string; location: string }[];
}

export async function getStats(): Promise<{ summary: StatsSummary; recent: QueryLogRow[] }> {
  const res = await fetch("/api/stats");
  if (!res.ok) throw new Error(`Could not load stats (${res.status})`);
  return res.json();
}
