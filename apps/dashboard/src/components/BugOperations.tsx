import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  ArrowUpRight,
  Bug,
  CheckCircle2,
  Clock3,
  Database,
  Filter,
  LoaderCircle,
  RefreshCw,
  Search,
  Server,
  ShieldAlert,
  Tags,
} from "lucide-react";
import "../styles/bug-operations.css";
import "../styles/bug-management.css";
import ReportIntakePanel from "./ReportIntakePanel";
import AiAnalysisView, { type AiAnalysis } from "./AiAnalysisView";
import { attachmentHref, plural } from "./reportIntake";

type BugAttachment = {
  id?: string | number;
  filename?: string;
  url?: string;
  content_type?: string;
  status?: string;
  local_url?: string | null;
  [key: string]: unknown;
};

type BugReport = {
  id: number;
  discord_message_id: string;
  discord_thread_id: string;
  discord_channel_id: string;
  guild_id: string;
  reporter_id: string;
  reporter_name: string;
  title: string;
  description: string;
  message_url: string;
  severity: string;
  status: string;
  duplicate_of: number | null;
  created_at: string;
  updated_at?: string | null;
  investigation_notes?: string;
  fixed_at?: string | null;
  fix_note?: string;
  fix_notified_at?: string | null;
  ai_status?: string;
  ai_error?: string;
  ai_analyzed_at?: string | null;
  ai_analysis?: AiAnalysis | null;
  attachments: BugAttachment[];
  tags: string[];
  // Discord intake (Phase 1) — optional so older backends keep working.
  report_code?: string;
  reply_count?: number;
  attachment_count?: number;
  is_deleted?: boolean;
  last_activity_at?: string | null;
};

type BugApiResponse = { items: BugReport[] };
type Props = { view: "bugs" | "storage"; onOpenDebugger?: () => void };

const API_BASE = (
  import.meta.env.VITE_BUG_API_URL || "http://127.0.0.1:8765"
).replace(/\/$/, "");
const API_TOKEN = import.meta.env.VITE_BUG_API_TOKEN || "";
function apiHeaders(extra: Record<string, string> = {}) {
  return {
    Accept: "application/json",
    ...(API_TOKEN ? { Authorization: `Bearer ${API_TOKEN}` } : {}),
    ...extra,
  };
}
const STATUSES = ["New", "Reviewing", "In Progress", "Resolved"];
const SEVERITIES = ["Untriaged", "Low", "Medium", "High", "Critical"];

function isFixed(report: BugReport) {
  return Boolean(report.fix_notified_at) && report.status === "Resolved";
}

function formatDate(value?: string | null) {
  if (!value) return "Not available";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function severityClass(value: string) {
  const normalized = value.toLowerCase();
  if (normalized === "high" || normalized === "critical") return "danger";
  if (normalized === "medium") return "warning";
  if (normalized === "low") return "success";
  return "neutral";
}

async function responseError(response: Response) {
  try {
    const data = await response.json();
    return data.detail || `Request failed (HTTP ${response.status})`;
  } catch {
    return `Request failed (HTTP ${response.status})`;
  }
}

export default function BugOperations({ view, onOpenDebugger }: Props) {
  const [reports, setReports] = useState<BugReport[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [severityFilter, setSeverityFilter] = useState("ALL");
  const [platformFilter, setPlatformFilter] = useState("ALL");
  const [selected, setSelected] = useState<BugReport | null>(null);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [actionError, setActionError] = useState("");
  const [fixOpen, setFixOpen] = useState(false);
  const [fixNote, setFixNote] = useState("");
  const [fixing, setFixing] = useState(false);
  const [fixError, setFixError] = useState("");
  const [aiStarting, setAiStarting] = useState(false);
  const [aiTestResult, setAiTestResult] = useState("");
  const [similarReports, setSimilarReports] = useState<Array<{id:number; report_code:string; title:string; status:string; severity:string; score:number; message_url?:string}>>([]);
  const [similarLoading, setSimilarLoading] = useState(false);

  const loadReports = useCallback(async (quiet = false) => {
    if (quiet) setRefreshing(true);
    else setLoading(true);
    setError("");
    try {
      const response = await fetch(`${API_BASE}/api/bugs`, {
        headers: apiHeaders(),
      });
      if (!response.ok)
        throw new Error(`Bug API returned HTTP ${response.status}`);
      const data = (await response.json()) as BugApiResponse;
      if (!data || !Array.isArray(data.items))
        throw new Error("Unexpected API response. Expected an items array.");
      setReports(data.items);
      setLastUpdated(new Date());
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Could not connect to the Bug API.",
      );
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void loadReports();
  }, [loadReports]);

  useEffect(() => {
    if (!selected) { setSimilarReports([]); return; }
    const controller = new AbortController();
    setSimilarLoading(true);
    fetch(`${API_BASE}/api/bugs/${selected.id}/similar`, { headers: apiHeaders(), signal: controller.signal })
      .then(async (response) => { if (!response.ok) throw new Error("Similar report lookup failed"); return response.json(); })
      .then((data: {items?: Array<{id:number; report_code:string; title:string; status:string; severity:string; score:number; message_url?:string}>}) => setSimilarReports(Array.isArray(data.items) ? data.items : []))
      .catch((error: unknown) => { if (!(error instanceof DOMException && error.name === "AbortError")) setSimilarReports([]); })
      .finally(() => { if (!controller.signal.aborted) setSimilarLoading(false); });
    return () => controller.abort();
  }, [selected?.id]);

  useEffect(() => {
    if (!selected) return;
    setActionError("");
    setFixNote("");
    setFixError("");
  }, [selected?.id]);

  const openReport = (report: BugReport, withFix = false) => {
    setFixOpen(withFix);
    setSelected(report);
  };
  const closeReport = () => {
    setSelected(null);
    setFixOpen(false);
  };

  const markFixed = async () => {
    if (!selected) return;
    setFixing(true);
    setFixError("");
    try {
      const response = await fetch(
        `${API_BASE}/api/bugs/${selected.id}/fixed`,
        {
          method: "POST",
          headers: apiHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ note: fixNote }),
        },
      );
      if (!response.ok) throw new Error(await responseError(response));
      updateSelected((await response.json()) as BugReport);
      setFixOpen(false);
      setFixNote("");
      await loadReports(true);
    } catch (err) {
      setFixError(
        err instanceof Error
          ? err.message
          : "Could not send the fix to Discord.",
      );
    } finally {
      setFixing(false);
    }
  };

  const updateSelected = (updated: BugReport) => {
    setSelected(updated);
    setReports((current) =>
      current.map((item) => (item.id === updated.id ? updated : item)),
    );
    setActionError("");
  };

  const runDiagnosis = async () => {
    if (!selected) return;
    setAiStarting(true);
    setActionError("");
    setAiTestResult("");
    try {
      const response = await fetch(
        `${API_BASE}/api/bugs/${selected.id}/reanalyze`,
        { method: "POST", headers: apiHeaders() },
      );
      if (!response.ok) throw new Error(await responseError(response));
      const data = (await response.json()) as { report: BugReport };
      updateSelected(data.report);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Could not start AI diagnosis.",
      );
    } finally {
      setAiStarting(false);
    }
  };

  const testAiConnection = async () => {
    setAiTestResult("Testing LLM connection...");
    try {
      const response = await fetch(`${API_BASE}/api/ai/test`, {
        method: "POST",
        headers: apiHeaders(),
      });
      if (!response.ok) throw new Error(await responseError(response));
      const data = (await response.json()) as { ok: boolean; error?: string };
      setAiTestResult(
        data.ok
          ? "LLM connection OK. Click Run AI Diagnosis."
          : data.error || "LLM connection failed.",
      );
    } catch (err) {
      setAiTestResult(
        err instanceof Error ? err.message : "Could not reach the Bug API.",
      );
    }
  };

  // While the backend is working on a diagnosis, poll that one report until it finishes.
  useEffect(() => {
    const id = selected?.id;
    const status = selected?.ai_status;
    if (!id || (status !== "Pending" && status !== "Analyzing")) return;
    const timer = window.setInterval(async () => {
      try {
        const response = await fetch(`${API_BASE}/api/bugs/${id}`, {
          headers: apiHeaders(),
        });
        if (!response.ok) return;
        const fresh = (await response.json()) as BugReport;
        if (fresh.ai_status === "Pending" || fresh.ai_status === "Analyzing")
          return;
        setSelected((current) => (current?.id === id ? fresh : current));
        setReports((current) =>
          current.map((item) => (item.id === id ? fresh : item)),
        );
      } catch {
        /* keep polling */
      }
    }, 2000);
    return () => window.clearInterval(timer);
  }, [selected?.id, selected?.ai_status]);

  const filteredReports = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    return reports.filter((report) => {
      const matchesQuery =
        !normalizedQuery ||
        [
          report.title,
          report.description,
          report.reporter_name,
          String(report.id),
          ...(report.tags || []),
        ]
          .join(" ")
          .toLowerCase()
          .includes(normalizedQuery);
      const matchesStatus =
        statusFilter === "ALL" || report.status.toUpperCase() === statusFilter;
      const matchesSeverity =
        severityFilter === "ALL" ||
        report.severity.toUpperCase() === severityFilter;
      const matchesPlatform =
        platformFilter === "ALL" ||
        (report.tags || []).some((tag) => tag.toLowerCase() === platformFilter.toLowerCase());
      return matchesQuery && matchesStatus && matchesSeverity && matchesPlatform;
    });
  }, [reports, query, statusFilter, severityFilter, platformFilter]);

  const highCount = reports.filter((item) =>
    ["HIGH", "CRITICAL"].includes(item.severity.toUpperCase()),
  ).length;
  const newCount = reports.filter(
    (item) => item.status.toUpperCase() === "NEW",
  ).length;
  const duplicateCount = reports.filter(
    (item) => item.duplicate_of !== null,
  ).length;
  const isStorage = view === "storage";

  return (
    <section className="bugops">
      <div className="bugops-heading">
        <div>
          <span className="bugops-eyebrow">
            {isStorage
              ? "DATABASE / SQLITE STORAGE"
              : "PATCH / BUG INTELLIGENCE"}
          </span>
          <h2>{isStorage ? "Stored Bug Reports" : "Bug Laboratory"}</h2>
          <p>
            {isStorage
              ? "Bug reports and investigation updates permanently stored in your local database."
              : "Live reports collected from your Discord #report-a-bug forum."}
          </p>
        </div>
        <button
          className="bugops-refresh"
          onClick={() => void loadReports(true)}
          disabled={loading || refreshing}
          type="button"
        >
          {refreshing ? (
            <LoaderCircle size={15} className="bugops-spin" />
          ) : (
            <RefreshCw size={15} />
          )}{" "}
          Refresh
        </button>
      </div>

      <div className="bugops-connection">
        <span
          className={`bugops-connection-dot ${error ? "offline" : loading ? "checking" : "online"}`}
        />
        <Server size={14} />
        <span>
          {error
            ? "API DISCONNECTED"
            : loading
              ? "CONNECTING TO API"
              : "LOCAL BUG API"}
        </span>
        <code>{API_BASE}</code>
        {lastUpdated && !error && (
          <small>Updated {lastUpdated.toLocaleTimeString()}</small>
        )}
      </div>

      {error && (
        <div className="bugops-error">
          <AlertCircle size={17} />
          <div>
            <strong>Could not load bug reports</strong>
            <p>{error}</p>
            <small>
              Make sure the Python bot/API is running and CORS allows the
              dashboard origin.
            </small>
          </div>
        </div>
      )}

      <div className="bugops-metrics">
        <article>
          <Database size={18} />
          <span>TOTAL STORED</span>
          <strong>{reports.length}</strong>
          <small>Records returned by API</small>
        </article>
        <article>
          <Clock3 size={18} />
          <span>NEW REPORTS</span>
          <strong>{newCount}</strong>
          <small>Awaiting triage</small>
        </article>
        <article>
          <ShieldAlert size={18} />
          <span>HIGH / CRITICAL</span>
          <strong>{highCount}</strong>
          <small>Severity labels</small>
        </article>
        <article>
          <Tags size={18} />
          <span>POSSIBLE DUPLICATES</span>
          <strong>{duplicateCount}</strong>
          <small>Linked duplicate records</small>
        </article>
      </div>

      <div className="bugops-toolbar">
        <label className="bugops-search">
          <Search size={16} />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search title, description, reporter, tag, or ID..."
          />
        </label>
        <label className="bugops-filter">
          <Filter size={14} />
          <select
            value={statusFilter}
            onChange={(event) => setStatusFilter(event.target.value)}
          >
            <option value="ALL">All statuses</option>
            {STATUSES.map((status) => (
              <option key={status} value={status.toUpperCase()}>
                {status}
              </option>
            ))}
          </select>
        </label>
        <label className="bugops-filter">
          <select value={platformFilter} onChange={(event) => setPlatformFilter(event.target.value)}>
            <option value="ALL">All platforms</option>
            <option value="iOS">iOS</option>
            <option value="Android">Android</option>
            <option value="Web">Web</option>
          </select>
        </label>
        <label className="bugops-filter">
          <select
            value={severityFilter}
            onChange={(event) => setSeverityFilter(event.target.value)}
          >
            <option value="ALL">All severity</option>
            {SEVERITIES.map((severity) => (
              <option key={severity} value={severity.toUpperCase()}>
                {severity}
              </option>
            ))}
          </select>
        </label>
      </div>

      <div className="bugops-table-wrap">
        <table className="bugops-table">
          <thead>
            <tr>
              <th>REPORT</th>
              <th>REPORTER</th>
              <th>SEVERITY</th>
              <th>STATUS</th>
              <th>SUBMITTED</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr>
                <td colSpan={6} className="bugops-empty">
                  <LoaderCircle className="bugops-spin" size={19} /> Loading
                  stored reports...
                </td>
              </tr>
            ) : filteredReports.length === 0 ? (
              <tr>
                <td colSpan={6} className="bugops-empty">
                  <Bug size={22} />
                  <strong>
                    {reports.length === 0
                      ? "No reports stored yet"
                      : "No matching reports"}
                  </strong>
                  <span>
                    {reports.length === 0
                      ? "New forum posts in the monitored Discord channel will appear here."
                      : "Try changing your search or filters."}
                  </span>
                </td>
              </tr>
            ) : (
              filteredReports.map((report) => (
                <tr key={report.id}>
                  <td>
                    <button
                      className="bugops-report-title"
                      onClick={() => openReport(report)}
                      type="button"
                    >
                      <strong>
                        {report.report_code || `#${report.id}`} · {report.title}
                      </strong>
                      <span>{report.description}</span>
                      <small>
                        {(report.tags || []).map((tag) => `#${tag}`).join("  ")}
                        {report.duplicate_of !== null
                          ? ` · Duplicate of #${report.duplicate_of}`
                          : ""}
                        {report.is_deleted ? " · Deleted on Discord" : ""}
                        {report.reply_count
                          ? ` · ${plural(report.reply_count, "reply", "replies")}`
                          : ""}
                        {report.attachment_count
                          ? ` · ${plural(report.attachment_count, "attachment")}`
                          : ""}
                      </small>
                    </button>
                  </td>
                  <td>{report.reporter_name || "Unknown"}</td>
                  <td>
                    <span
                      className={`bugops-pill ${severityClass(report.severity)}`}
                    >
                      {report.severity}
                    </span>
                  </td>
                  <td>
                    <span className="bugops-status">{report.status}</span>
                  </td>
                  <td className="bugops-date">
                    {formatDate(report.created_at)}
                  </td>
                  <td className="bugops-actions">
                    {isFixed(report) ? (
                      <span className="bugops-fixed-badge">
                        <CheckCircle2 size={13} /> Fixed
                      </span>
                    ) : (
                      <button
                        className="bugops-fixed-btn"
                        type="button"
                        onClick={() => openReport(report, true)}
                      >
                        <CheckCircle2 size={13} /> Fixed
                      </button>
                    )}
                    {report.message_url && (
                      <a
                        className="bugops-open"
                        href={report.message_url}
                        target="_blank"
                        rel="noreferrer"
                        aria-label="Open Discord report"
                      >
                        <ArrowUpRight size={15} />
                      </a>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      <div className="bugops-footer">
        <span>
          {filteredReports.length} of {reports.length} records shown
        </span>
        <span>
          <CheckCircle2 size={13} /> Editable management · SQLite persistence
          enabled
        </span>
      </div>

      {selected && (
        <div
          className="bugops-modal-backdrop"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) closeReport();
          }}
        >
          <section
            className="bugops-modal bugops-manage-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="bugops-modal-title"
          >
            <div className="bugops-modal-head">
              <div>
                <span className="bugops-eyebrow">
                  BUG REPORT / #{selected.id}
                </span>
                <h3 id="bugops-modal-title">{selected.title}</h3>
              </div>
              <button
                type="button"
                onClick={closeReport}
                aria-label="Close report details"
              >
                ×
              </button>
            </div>
            <p className="bugops-description">
              {selected.description || "No description provided."}
            </p>
            <div className="bugops-ai">
              <button type="button" onClick={runDiagnosis}
                disabled={aiStarting || selected.ai_status === "Pending" || selected.ai_status === "Analyzing"}>
                {selected.ai_status === "Completed" ? "Run AI Diagnosis again" : "Run AI Diagnosis"}
              </button>{" "}
              <button type="button" onClick={testAiConnection}>Test LLM connection</button>
              <small> AI: {selected.ai_status || "Not started"}</small>
              {aiTestResult && <p>{aiTestResult}</p>}
              {selected.ai_status === "Failed" && selected.ai_error && <p role="alert">{selected.ai_error}</p>}
              {selected.ai_analysis && <AiAnalysisView analysis={selected.ai_analysis} reportId={selected.id} />}
            </div>
            <div className="bugops-detail-grid">
              <div>
                <small>REPORTER</small>
                <strong>{selected.reporter_name || "Unknown"}</strong>
              </div>
              <div>
                <small>BUG ID</small>
                <strong>{selected.report_code || `BUG-${String(selected.id).padStart(6, "0")}`}</strong>
              </div>
              <div>
                <small>SUBMITTED</small>
                <strong>{formatDate(selected.created_at)}</strong>
              </div>
              <div>
                <small>UPDATED</small>
                <strong>{formatDate(selected.updated_at)}</strong>
              </div>
              <div>
                <small>DISCORD THREAD ID</small>
                <strong>{selected.discord_thread_id}</strong>
              </div>
              <div>
                <small>MESSAGE ID</small>
                <strong>{selected.discord_message_id}</strong>
              </div>
            </div>

            <div className="bugops-detail-block">
              <small>TAGS</small>
              <p>
                {(selected.tags || []).length
                  ? selected.tags.join(", ")
                  : "No tags"}
              </p>
            </div>
            <div className="bugops-detail-block">
              <small>ATTACHMENTS</small>
              {selected.attachments?.length ? (
                <ul>
                  {selected.attachments.map((file, index) => (
                    <li key={file.id || file.url || index}>
                      {file.url ? (
                        <a href={attachmentHref(file, API_BASE) || file.url} target="_blank" rel="noreferrer">
                          {file.filename || `Attachment ${index + 1}`}
                        </a>
                      ) : (
                        file.filename || JSON.stringify(file)
                      )}
                    </li>
                  ))}
                </ul>
              ) : (
                <p>No attachments</p>
              )}
            </div>
            <div className="bugops-detail-block">
              <small>POSSIBLE DUPLICATES · ADVISORY ONLY</small>
              {similarLoading ? <p>Checking similar reports…</p> : similarReports.length ? (
                <ul>{similarReports.map((item) => <li key={item.id}>
                  <strong>{item.report_code}</strong> · {item.title} — {Math.round(item.score * 100)}% match ({item.status || "New"})
                  {item.message_url ? <> · <a href={item.message_url} target="_blank" rel="noreferrer">Open source</a></> : null}
                </li>)}</ul>
              ) : <p>No likely duplicates found.</p>}
              <p>Suggestions only. No reports are merged or suppressed automatically.</p>
            </div>
            <ReportIntakePanel
              key={selected.id}
              reportId={selected.id}
              apiBase={API_BASE}
              headers={apiHeaders}
            />
            {selected.message_url && (
              <a
                className="bugops-discord-link"
                href={selected.message_url}
                target="_blank"
                rel="noreferrer"
              >
                Open original Discord report <ArrowUpRight size={15} />
              </a>
            )}
          </section>
        </div>
      )}
    </section>
  );
}
