import { useCallback, useEffect, useMemo, useState } from "react";
import AiAnalysisView, { type AiAnalysis } from "./AiAnalysisView";
import CodeInvestigationCard from "./CodeInvestigationCard";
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
type PatchStatus = {
  llm_configured: boolean;
  model: string;
  auto_analyze: boolean;
  discord_enabled: boolean;
  discord_connected: boolean;
  counts: Record<string, number>;
};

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

const STATUSES = ["Not started", "Pending", "Analyzing", "Completed", "Failed"] as const;
const busy = (s?: string) => s === "Pending" || s === "Analyzing";
const cls = (s?: string) => (s || "Not started").replace(" ", "-");

export default function PatchOperations() {
  const [status, setStatus] = useState<PatchStatus | null>(null);
  const [reports, setReports] = useState<Report[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [selected, setSelected] = useState<Report | null>(null);
  const [filter, setFilter] = useState("All");
  const [note, setNote] = useState("");
  const [offline, setOffline] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const [st, b, t] = await Promise.all([
        call<PatchStatus>("/api/patch/status"),
        call<{ items: Report[] }>("/api/bugs?limit=200&include_deleted=false"),
        call<{ items: Task[] }>("/api/agency/tasks?employee=Patch&limit=8"),
      ]);
      setStatus(st);
      setReports(b.items);
      setTasks(t.items);
      setOffline(false);
    } catch {
      setOffline(true);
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

  const counts = status?.counts ?? {};
  const working = (counts["Pending"] || 0) + (counts["Analyzing"] || 0);
  const total = useMemo(() => Object.values(counts).reduce((a, b) => a + b, 0), [counts]);
  const botState = offline ? "Offline" : !status?.llm_configured ? "Not configured" : working > 0 ? "Working" : "Idle";
  const visible = reports.filter((r) => filter === "All" || (r.ai_status || "Not started") === filter);

  const analyze = async (id: number) => {
    setNote("");
    try { await call(`/api/bugs/${id}/reanalyze`, "POST"); await refresh(); }
    catch (e) { setNote(e instanceof Error ? e.message : "Could not start Patch."); }
  };
  const analyzeAll = async () => {
    setNote("");
    const todo = reports.filter((r) => (r.ai_status || "Not started") === "Not started" || r.ai_status === "Failed");
    for (const r of todo) {
      try { await call(`/api/bugs/${r.id}/reanalyze`, "POST"); } catch (e) {
        setNote(e instanceof Error ? e.message : "Could not start Patch.");
        break;
      }
    }
    await refresh();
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
      <div className="patch-bot">
        <div className={`patch-avatar bot-${cls(botState)}`}>P</div>
        <div className="patch-bot-main">
          <strong>Patch</strong>
          <small>Bug Intelligence Analyst · Initial Diagnosis</small>
        </div>
        <div className="patch-chips">
          <span className={`chip bot-${cls(botState)}`}>{botState}</span>
          <span className="chip">Model: {status?.model || "-"}</span>
          <span className="chip">Auto-analyze: {status ? (status.auto_analyze ? "ON" : "OFF") : "-"}</span>
          <span className="chip">Discord: {status ? (status.discord_connected ? "connected" : status.discord_enabled ? "connecting" : "off") : "-"}</span>
        </div>
        <div className="patch-actions">
          <button type="button" onClick={testLlm}>Test LLM</button>
          <button type="button" onClick={analyzeAll} disabled={!status?.llm_configured}>Analyze pending</button>
        </div>
      </div>

      <div className="patch-pipeline">
        <div className="step"><strong>1 · Bug Intake</strong><small>{total} report(s) saved</small></div>
        <span className="arrow">→</span>
        <div className="step"><strong>2 · Initial Diagnosis</strong><small>{working} working · {counts["Completed"] || 0} done · {counts["Failed"] || 0} failed</small></div>
      </div>

      {(offline || note) && <p className="patchops-note" role="status">{offline ? "Cannot reach the Bug API (is py bot.py running?)" : note}</p>}

      <div className="patchops-stats">
        {STATUSES.map((s) => (
          <button key={s} type="button" className={`patchops-stat ${filter === s ? "on" : ""}`}
            onClick={() => setFilter(filter === s ? "All" : s)}>
            <strong>{counts[s] || 0}</strong><small>{s}</small>
          </button>
        ))}
      </div>

      <div className="patchops-body">
        <ul className="patchops-queue">
          {visible.length === 0 && <li className="patchops-empty">No reports.</li>}
          {visible.map((r) => (
            <li key={r.id}>
              <button type="button" className={selectedId === r.id ? "on" : ""} onClick={() => setSelectedId(r.id)}>
                <span>{r.report_code || `#${r.id}`} · {r.title}</span>
                <em className={`st st-${cls(r.ai_status)}`}>{r.ai_status || "Not started"}</em>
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
              <CodeInvestigationCard reportId={selected.id} aiStatus={selected.ai_status} />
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
