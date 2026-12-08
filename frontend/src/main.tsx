import { StrictMode, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import Chat from "./Chat";
import Stats from "./Stats";
import { listDocuments, uploadDocuments, type DocumentInfo } from "./api";
import "./styles.css";

function usePath(): [string, (p: string) => void] {
  const [path, setPath] = useState(window.location.pathname);
  useEffect(() => {
    const onPop = () => setPath(window.location.pathname);
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);
  return [
    path,
    (p) => {
      window.history.pushState(null, "", p);
      setPath(p);
    },
  ];
}

function Sidebar() {
  const [docs, setDocs] = useState<DocumentInfo[]>([]);
  const [status, setStatus] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const refresh = () => listDocuments().then(setDocs).catch((e) => setStatus(e.message));
  useEffect(() => {
    refresh();
  }, []);

  async function onFiles(files: FileList | null) {
    if (!files?.length) return;
    setStatus(`Indexing ${files.length} file(s)…`);
    try {
      await uploadDocuments(files);
      setStatus("Indexed ✓");
      refresh();
    } catch (e) {
      setStatus((e as Error).message);
    } finally {
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  return (
    <aside className="sidebar">
      <div className="side-head">
        <h3>Documents</h3>
        <span className="muted">{docs.reduce((n, d) => n + d.chunk_count, 0)} chunks</span>
      </div>
      <ul className="docs">
        {docs.map((d) => (
          <li key={d.id} title={d.name}>
            <span className={`badge ${d.source_type}`}>{d.source_type === "pdf" ? "PDF" : "MD"}</span>
            <div>
              <div className="doc-title">{d.title}</div>
              <div className="muted small">
                {d.pages ? `${d.pages} pages · ` : ""}
                {d.chunk_count} chunks
              </div>
            </div>
          </li>
        ))}
      </ul>
      <input
        ref={fileInput}
        type="file"
        accept=".pdf,.md,.markdown,.txt"
        multiple
        hidden
        onChange={(e) => onFiles(e.target.files)}
      />
      <button className="upload" onClick={() => fileInput.current?.click()}>
        + Upload PDF or Markdown
      </button>
      {status && <div className="muted small upload-status">{status}</div>}
    </aside>
  );
}

function App() {
  const [path, go] = usePath();
  const onStats = path.startsWith("/stats");
  return (
    <div className="app">
      <header>
        <div className="brand">
          <span className="logo">◆</span> AI Document Assistant
          <span className="tag">RAG · pgvector · Claude</span>
        </div>
        <nav>
          <a href="/" className={!onStats ? "on" : ""} onClick={(e) => { e.preventDefault(); go("/"); }}>
            Chat
          </a>
          <a href="/stats" className={onStats ? "on" : ""} onClick={(e) => { e.preventDefault(); go("/stats"); }}>
            Stats
          </a>
        </nav>
      </header>
      {onStats ? (
        <Stats />
      ) : (
        <main className="layout">
          <Sidebar />
          <Chat />
        </main>
      )}
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
