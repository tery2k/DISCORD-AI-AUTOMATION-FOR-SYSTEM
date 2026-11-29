import { useCallback, useEffect, useState } from "react";
import { Activity, Bot, CheckCircle2, CircleAlert, Clock3, RefreshCw, Wifi, WifiOff, XCircle } from "lucide-react";
import "../styles/activity-monitor.css";

const API_BASE = (import.meta.env.VITE_BUG_API_URL || "http://127.0.0.1:8765").replace(/\/$/, "");
const API_TOKEN = import.meta.env.VITE_BUG_API_TOKEN || "";
const headers = () => ({ Accept: "application/json", ...(API_TOKEN ? { Authorization: `Bearer ${API_TOKEN}` } : {}) });
type ActivityItem = { id: number; task_id: number | null; employee: string; activity_type: string; summary: string; created_at: string; details_json?: string };
type Snapshot = { items: ActivityItem[]; task_counts: { total: number; queued: number; running: number; completed: number; failed: number }; integrations: { discord_connected: boolean; llm_configured: boolean; github_configured: boolean }; generated_at: string };

function prettyTime(value: string) { const date = new Date(value); return Number.isNaN(date.getTime()) ? value : date.toLocaleString(); }
function statusLabel(value: boolean) { return value ? "CONNECTED / CONFIGURED" : "NOT CONNECTED / NOT CONFIGURED"; }

export default function ActivityMonitor() {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try {
      const response = await fetch(`${API_BASE}/api/agency/activity?limit=100`, { headers: headers() });
      if (!response.ok) throw new Error(`Agency API returned HTTP ${response.status}`);
      setSnapshot(await response.json()); setError("");
    } catch (e) { setError(e instanceof Error ? e.message : "Could not load agency activity."); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void load(); const timer = window.setInterval(() => void load(), 8000); return () => window.clearInterval(timer); }, [load]);
  const counts = snapshot?.task_counts;
  return <section className="activity-monitor">
    <header className="am-header"><div><span className="am-eyebrow">AGENCY MANAGEMENT / LIVE OPERATIONS</span><h1>Activity Monitor</h1><p>Track recorded agency events, task execution, and integration configuration from the API.</p></div><button className="am-refresh" onClick={() => void load()}><RefreshCw size={15}/> Refresh</button></header>
    {error && <div className="am-error" role="alert"><CircleAlert size={16}/>{error}</div>}
    <div className="am-stats">
      <article><span>Total tasks</span><strong>{counts?.total ?? "—"}</strong><small>Persisted assignments</small></article>
      <article><span>Queued</span><strong>{counts?.queued ?? "—"}</strong><small>Waiting for an operator</small></article>
      <article><span>Running</span><strong>{counts?.running ?? "—"}</strong><small>Current execution state</small></article>
      <article><span>Completed</span><strong>{counts?.completed ?? "—"}</strong><small>Saved AI outputs</small></article>
      <article><span>Failed</span><strong>{counts?.failed ?? "—"}</strong><small>Needs review</small></article>
    </div>
    <div className="am-columns">
      <section className="am-panel"><div className="am-panel-head"><div><span className="am-eyebrow">SYSTEM CONNECTIONS</span><h2>Integration status</h2></div><span className="am-live"><Activity size={13}/> API SNAPSHOT</span></div>
        <div className="am-integrations">
          <div><span className="am-integration-icon"><Bot size={17}/></span><span><strong>Discord Bot</strong><small>Runtime connection</small></span><em className={snapshot?.integrations.discord_connected ? "good" : "muted"}>{snapshot ? statusLabel(snapshot.integrations.discord_connected) : "UNKNOWN"}</em>{snapshot?.integrations.discord_connected ? <Wifi size={15}/> : <WifiOff size={15}/>}</div>
          <div><span className="am-integration-icon"><Activity size={17}/></span><span><strong>FreeLLM API</strong><small>Environment configuration only</small></span><em className={snapshot?.integrations.llm_configured ? "good" : "muted"}>{snapshot ? statusLabel(snapshot.integrations.llm_configured) : "UNKNOWN"}</em><span className="am-status-mark">●</span></div>
          <div><span className="am-integration-icon"><CheckCircle2 size={17}/></span><span><strong>GitHub</strong><small>Repository credentials configured</small></span><em className={snapshot?.integrations.github_configured ? "good" : "muted"}>{snapshot ? statusLabel(snapshot.integrations.github_configured) : "UNKNOWN"}</em><span className="am-status-mark">●</span></div>
        </div>
        <p className="am-note">“Configured” confirms environment values exist; it does not prove a remote service is reachable or an agent worker is running.</p>
      </section>
      <section className="am-panel am-feed"><div className="am-panel-head"><div><span className="am-eyebrow">AUDIT TRAIL</span><h2>Recent activity</h2></div><span className="am-count">{snapshot?.items.length ?? 0} EVENTS</span></div>
        {loading && !snapshot ? <p className="am-empty">Loading activity…</p> : snapshot?.items.length ? <div className="am-timeline">{snapshot.items.map((item) => <article key={item.id}><span className={`am-event-icon ${item.activity_type.includes("failed") ? "failed" : item.activity_type.includes("completed") ? "done" : ""}`}>{item.activity_type.includes("failed") ? <XCircle size={15}/> : item.activity_type.includes("completed") ? <CheckCircle2 size={15}/> : item.activity_type.includes("started") ? <Clock3 size={15}/> : <Activity size={15}/>}</span><div><div className="am-event-top"><strong>{item.employee}</strong><small>{prettyTime(item.created_at)}</small></div><p>{item.summary}</p><small className="am-event-type">{item.activity_type.replaceAll("_", " ").toUpperCase()}{item.task_id ? ` · TASK #${item.task_id}` : ""}</small></div></article>)}</div> : <p className="am-empty">No agency events recorded yet. Create and run a task to generate the first activity entries.</p>}
        {snapshot?.generated_at && <small className="am-updated">Last API snapshot: {prettyTime(snapshot.generated_at)}</small>}
      </section>
    </div>
  </section>;
}
