import { useCallback, useEffect, useMemo, useState } from "react";
import AiAnalysisView, { type AiAnalysis } from "./AiAnalysisView";
import "../styles/patch-operations.css";

type Report = {
  id: number;
  report_code?: string;
  title: string;
  description: string;
  reporter_name: string;
  severity: string;
  created_at: string;
  ai_status?: string;
  ai_error?: string;
  ai_analyzed_at?: string | null;
  ai_analysis?: AiAnalysis | null;
  attachments?: { filename: string }[];
};
type Task = { id: number; title: string; status: string; error: string; updated_at: string };

const API_BASE = (import.meta.env.VITE_BUG_API_URL || "http://127.0.0.1:8765").replace(/\/$/, "");
const TOKEN = import.meta.env.VITE_BUG_API_TOKEN || "";
const headers = (): Record<string, string> => ({
  Accept: "application/json",
  ...(TOKEN ? { Authorization: `Bearer ${TOKEN}` } : {}),
});

async function call<T>(path: string, method = "GET"): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, { method, headers: headers() });
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch { /* keep statusText */ }
    throw new Error(String(detail));
  }
  return res.json() as Promise<T>;
}

const STATUSES = ["Pending", "Analyzing", "Completed", "Failed", "Not started"] as const;
const busy = (s?: string) => s === "Pending" || s === "Analyzing";

export default function PatchOperations() {
  const [reports, setReports] = useState<Report[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [selected, setSelected] = useState<Report | null>(null);
  const [filter, setFilter] = useState<string>("All");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");

  const refresh = useCallback(async () => {
    try {
      const [b, t] = await Promise.all([
        call<{ items: Report[] }>("/api/bugs?limit=200&include_deleted=false"),
        call<{ items: Task[] }>("/api/agency/tasks?employee=Patch&limit=8"),
      ]);
      setReports(b.items);
      setTasks(t.items);
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Cannot reach the Bug API.");
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(refresh, 3000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  const selectedStatus = reports.find((r) => r.id === selectedId)?.ai_status;

  useEffect(() => {
    if (selectedId === null) { setSelected(null); return; }
    call<Report>(`/api/bugs/${selectedId}`).then(setSelected).catch(() => setSelected(null));
  }, [selectedId, selectedStatus]);

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    reports.forEach((r) => { const s = r.ai_status || "Not started"; c[s] = (c[s] || 0) + 1; });
    return c;
  }, [reports]);

  const visible = reports.filter((r) => filter === "All" || (r.ai_status || "Not started") === filter);

  const analyze = async (id: number) => {
    setNote("");
    try { await call(`/api/bugs/${id}/reanalyze`, "POST"); await refresh(); }
    catch (e) { setNote(e instanceof Error ? e.message : "Could not start Patch."); }
  };
  const testLlm = async () => {
    setNote("Testing LLM connection...");
    try {
      const r = await call<{ ok: boolean; error?: string }>("/api/ai/test", "POST");
      setNote(r.ok ? "LLM connection OK." : r.error || "LLM connection failed.");
    } catch (e) { setNote(e instanceof Error ? e.message : "Test failed."); }
  };

  return (
    <section className="patchops">
      <div className="patchops-stats">
        {STATUSES.map((s) => (
          <button key={s} type="button" className={`patchops-stat ${filter === s ? "on" : ""}`}
            onClick={() => setFilter(filter === s ? "All" : s)}>
            <strong>{counts[s] || 0}</strong><small>{s}</small>
          </button>
        ))}
        <button type="button" onClick={testLlm}>Test LLM</button>
      </div>
      {(error || note) && <p className="patchops-note" role="status">{error || note}</p>}

      <div className="patchops-body">
        <ul className="patchops-queue">
          {visible.length === 0 && <li className="patchops-empty">No reports.</li>}
          {visible.map((r) => (
            <li key={r.id}>
              <button type="button" className={selectedId === r.id ? "on" : ""} onClick={() => setSelectedId(r.id)}>
                <span>{r.report_code || `#${r.id}`} · {r.title}</span>
                <em className={`st st-${(r.ai_status || "Not started").replace(" ", "-")}`}>{r.ai_status || "Not started"}</em>
              </button>
            </li>
          ))}
        </ul>

        <div className="patchops-detail">
          {!selected && <p className="patchops-empty">Select a report to see Patch&apos;s diagnosis.</p>}
          {selected && (
            <>
              <h3>{selected.title}</h3>
              <small>{selected.reporter_name} · {selected.severity} · {selected.attachments?.length ?? 0} attachment(s)</small>
              <p className="patchops-desc">{selected.description || "No description."}</p>
              <button type="button" disabled={busy(selected.ai_status)} onClick={() => analyze(selected.id)}>
                {busy(selected.ai_status) ? "Patch is working..." : selected.ai_status === "Completed" ? "Re-run Patch" : "Run Patch"}
              </button>
              {selected.ai_status === "Failed" && <p className="patchops-error" role="alert">{selected.ai_error}</p>}
              {selected.ai_analysis && <AiAnalysisView analysis={selected.ai_analysis} reportId={selected.id} />}
            </>
          )}
        </div>
      </div>

      <h4>Patch tasks</h4>
      <ul className="patchops-tasks">
        {tasks.length === 0 && <li className="patchops-empty">No tasks yet.</li>}
        {tasks.map((t) => (
          <li key={t.id}><span>{t.title}</span><em>{t.status}</em></li>
        ))}
      </ul>
    </section>
  );
}
