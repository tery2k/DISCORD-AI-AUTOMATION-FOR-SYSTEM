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
  Save,
  Link2,
  Send,
  Sparkles,
} from "lucide-react";
import "../styles/bug-operations.css";
import "../styles/bug-management.css";

type BugAttachment = {
  id?: string;
  filename?: string;
  url?: string;
  content_type?: string;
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
  ai_analysis?: {
    category?: string;
    severity?: string;
    confidence?: number;
  } | null;
  attachments: BugAttachment[];
  tags: string[];
};

type BugApiResponse = { items: BugReport[] };
type Props = { view: "bugs" | "storage" };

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

export default function BugOperations({ view }: Props) {
  const [reports, setReports] = useState<BugReport[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [severityFilter, setSeverityFilter] = useState("ALL");
  const [selected, setSelected] = useState<BugReport | null>(null);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [editStatus, setEditStatus] = useState("New");
  const [editSeverity, setEditSeverity] = useState("Untriaged");
  const [editNotes, setEditNotes] = useState("");
  const [duplicateTarget, setDuplicateTarget] = useState("");
  const [saving, setSaving] = useState(false);
  const [linking, setLinking] = useState(false);
  const [actionError, setActionError] = useState("");
  const [actionMessage, setActionMessage] = useState("");
  const [fixOpen, setFixOpen] = useState(false);
  const [fixNote, setFixNote] = useState("");
  const [fixing, setFixing] = useState(false);
  const [fixError, setFixError] = useState("");
  const [aiStarting, setAiStarting] = useState(false);
  const [aiTestResult, setAiTestResult] = useState("");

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
    if (!selected) return;
    setEditStatus(selected.status || "New");
    setEditSeverity(selected.severity || "Untriaged");
    setEditNotes(selected.investigation_notes || "");
    setDuplicateTarget("");
    setActionError("");
    setActionMessage("");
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
      setEditStatus("Resolved");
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

  const saveChanges = async () => {
    if (!selected) return;
    setSaving(true);
    setActionError("");
    setActionMessage("");
    try {
      const response = await fetch(`${API_BASE}/api/bugs/${selected.id}`, {
        method: "PATCH",
        headers: apiHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          status: editStatus,
          severity: editSeverity,
          investigation_notes: editNotes,
        }),
      });
      if (!response.ok) throw new Error(await responseError(response));
      updateSelected((await response.json()) as BugReport);
      setActionMessage("Changes saved to the local database.");
      await loadReports(true);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Could not save changes.",
      );
    } finally {
      setSaving(false);
    }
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
        if (fresh.ai_status === "Completed")
          setEditNotes(fresh.investigation_notes || "");
      } catch {
        /* keep polling */
      }
    }, 2000);
    return () => window.clearInterval(timer);
  }, [selected?.id, selected?.ai_status]);

  const linkDuplicate = async () => {
    if (!selected || !duplicateTarget) return;
    setLinking(true);
    setActionError("");
    setActionMessage("");
    try {
      const response = await fetch(
        `${API_BASE}/api/bugs/${selected.id}/duplicate`,
        {
          method: "POST",
          headers: apiHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ duplicate_of: Number(duplicateTarget) }),
        },
      );
      if (!response.ok) throw new Error(await responseError(response));
      updateSelected((await response.json()) as BugReport);
      setActionMessage("Duplicate relationship saved.");
      setDuplicateTarget("");
      await loadReports(true);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Could not link duplicate.",
      );
    } finally {
      setLinking(false);
    }
  };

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
      return matchesQuery && matchesStatus && matchesSeverity;
    });
  }, [reports, query, statusFilter, severityFilter]);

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
                        #{report.id} · {report.title}
                      </strong>
                      <span>{report.description}</span>
                      <small>
                        {(report.tags || []).map((tag) => `#${tag}`).join("  ")}
                        {report.duplicate_of !== null
                          ? ` · Duplicate of #${report.duplicate_of}`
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
            <div className="bugops-detail-grid">
              <div>
                <small>REPORTER</small>
                <strong>{selected.reporter_name || "Unknown"}</strong>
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

            <div className="bugops-ai-panel">
              <div className="bugops-management-title">
                <strong>
                  <Sparkles size={15} /> AI Diagnosis
                </strong>
                <span
                  className={`bugops-ai-badge bugops-ai-${(selected.ai_status || "Not started").toLowerCase().replace(/\s+/g, "-")}`}
                >
                  {selected.ai_status || "Not started"}
                </span>
              </div>
              {selected.ai_status === "Failed" && (
                <p className="bugops-ai-error">
                  {selected.ai_error || "AI diagnosis failed. Check the backend logs."}
                </p>
              )}
              {selected.ai_status === "Completed" && selected.ai_analysis && (
                <p className="bugops-ai-summary">
                  Category: {selected.ai_analysis.category || "—"} · Suggested
                  severity: {selected.ai_analysis.severity || "—"} · Confidence:{" "}
                  {selected.ai_analysis.confidence ?? "—"}%. Full diagnosis is in
                  Internal Investigation Notes below.
                </p>
              )}
              <div className="bugops-ai-actions">
                <button
                  type="button"
                  className="bugops-save-button"
                  onClick={() => void runDiagnosis()}
                  disabled={
                    aiStarting ||
                    selected.ai_status === "Pending" ||
                    selected.ai_status === "Analyzing"
                  }
                >
                  {aiStarting ||
                  selected.ai_status === "Pending" ||
                  selected.ai_status === "Analyzing" ? (
                    <LoaderCircle size={15} className="bugops-spin" />
                  ) : (
                    <Sparkles size={15} />
                  )}{" "}
                  {selected.ai_status === "Completed" ||
                  selected.ai_status === "Failed"
                    ? "Run AI Diagnosis again"
                    : "Run AI Diagnosis"}
                </button>
                <button
                  type="button"
                  className="bugops-save-button"
                  onClick={() => void testAiConnection()}
                >
                  <Server size={15} /> Test LLM connection
                </button>
              </div>
              {aiTestResult && <p className="bugops-ai-test">{aiTestResult}</p>}
            </div>

            <div className="bugops-fix-panel">
              {isFixed(selected) ? (
                <div className="bugops-fix-done">
                  <strong>
                    <CheckCircle2 size={16} /> Fixed and announced in Discord
                  </strong>
                  <span>{formatDate(selected.fix_notified_at)}</span>
                  {selected.fix_note && <p>{selected.fix_note}</p>}
                </div>
              ) : !fixOpen ? (
                <button
                  className="bugops-fix-open"
                  type="button"
                  onClick={() => setFixOpen(true)}
                >
                  <CheckCircle2 size={15} /> Mark as Fixed
                </button>
              ) : (
                <div className="bugops-fix-confirm">
                  <strong>Announce this fix in Discord?</strong>
                  <p>
                    This marks the report Resolved and posts a message in the
                    reporter's thread. A Discord message can't be unsent from
                    here.
                  </p>
                  <label>
                    <span>What was fixed (optional)</span>
                    <textarea
                      value={fixNote}
                      onChange={(event) => setFixNote(event.target.value)}
                      rows={3}
                      maxLength={1000}
                      placeholder="Example: Login now works on Android. Please update to the latest build."
                    />
                  </label>
                  <div className="bugops-fix-actions">
                    <button
                      className="bugops-save-button"
                      type="button"
                      onClick={() => void markFixed()}
                      disabled={fixing}
                    >
                      {fixing ? (
                        <LoaderCircle size={15} className="bugops-spin" />
                      ) : (
                        <Send size={15} />
                      )}{" "}
                      {fixing
                        ? "Sending..."
                        : "Send to Discord & mark Resolved"}
                    </button>
                    <button
                      className="bugops-fix-cancel"
                      type="button"
                      onClick={() => setFixOpen(false)}
                      disabled={fixing}
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              )}
              {fixError && (
                <p className="bugops-action-error">
                  <AlertCircle size={14} /> {fixError}
                </p>
              )}
            </div>

            <div className="bugops-management-panel">
              <div className="bugops-management-title">
                <strong>Patch Management</strong>
                <span>Changes save to SQLite</span>
              </div>
              <div className="bugops-management-fields">
                <label>
                  <span>Status</span>
                  <select
                    value={editStatus}
                    onChange={(event) => setEditStatus(event.target.value)}
                  >
                    {STATUSES.map((item) => (
                      <option key={item}>{item}</option>
                    ))}
                  </select>
                </label>
                <label>
                  <span>Severity</span>
                  <select
                    value={editSeverity}
                    onChange={(event) => setEditSeverity(event.target.value)}
                  >
                    {SEVERITIES.map((item) => (
                      <option key={item}>{item}</option>
                    ))}
                  </select>
                </label>
              </div>
              <label className="bugops-notes-field">
                <span>Internal Investigation Notes</span>
                <textarea
                  value={editNotes}
                  onChange={(event) => setEditNotes(event.target.value)}
                  rows={4}
                  maxLength={20000}
                  placeholder="Add internal findings, reproduction steps, suspected cause, or planned fix..."
                />
              </label>
              <button
                className="bugops-save-button"
                type="button"
                onClick={() => void saveChanges()}
                disabled={saving}
              >
                {saving ? (
                  <LoaderCircle size={15} className="bugops-spin" />
                ) : (
                  <Save size={15} />
                )}{" "}
                {saving ? "Saving..." : "Save Changes"}
              </button>
              <div className="bugops-management-title bugops-duplicate-title">
                <strong>
                  <Link2 size={15} /> Duplicate Linking
                </strong>
              </div>
              {selected.duplicate_of !== null && (
                <p className="bugops-duplicate">
                  Currently linked as a duplicate of report #
                  {selected.duplicate_of}
                </p>
              )}
              <div className="bugops-duplicate-row">
                <select
                  value={duplicateTarget}
                  onChange={(event) => setDuplicateTarget(event.target.value)}
                >
                  <option value="">Select original report...</option>
                  {reports
                    .filter((item) => item.id !== selected.id)
                    .map((item) => (
                      <option key={item.id} value={item.id}>
                        #{item.id} · {item.title}
                      </option>
                    ))}
                </select>
                <button
                  type="button"
                  onClick={() => void linkDuplicate()}
                  disabled={!duplicateTarget || linking}
                >
                  {linking ? "Linking..." : "Link Duplicate"}
                </button>
              </div>
              {actionError && (
                <p className="bugops-action-error">
                  <AlertCircle size={14} /> {actionError}
                </p>
              )}
              {actionMessage && (
                <p className="bugops-action-success">
                  <CheckCircle2 size={14} /> {actionMessage}
                </p>
              )}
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
                        <a href={file.url} target="_blank" rel="noreferrer">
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
