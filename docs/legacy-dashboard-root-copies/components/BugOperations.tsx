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
} from "lucide-react";
import "../styles/bug-operations.css";
import "../styles/bug-management.css";
import "../styles/spark-operations.css"; // shared Send button / notice / hint styles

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
  attachments: BugAttachment[];
  tags: string[];
  ai_status?: string;
  reported_at?: string | null;
};

type PatchStatus = {
  report_channel_configured: boolean;
  auto_notify: boolean;
  total_reports: number;
  reported_to_discord: number;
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
  const [patchStatus, setPatchStatus] = useState<PatchStatus | null>(null);
  const [sendingId, setSendingId] = useState<number | null>(null);
  const [discordFilter, setDiscordFilter] = useState("ALL");
  const [listNotice, setListNotice] = useState<{
    kind: "success" | "danger";
    text: string;
  } | null>(null);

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
      try {
        const statusResponse = await fetch(`${API_BASE}/api/patch/status`, {
          headers: apiHeaders(),
        });
        if (statusResponse.ok)
          setPatchStatus((await statusResponse.json()) as PatchStatus);
      } catch {
        /* status is optional; the report list still works without it */
      }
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
  }, [selected?.id]);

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

  const sendReport = async (report: BugReport) => {
    setSendingId(report.id);
    setListNotice(null);
    setActionError("");
    setActionMessage("");
    try {
      const response = await fetch(`${API_BASE}/api/bugs/${report.id}/send`, {
        method: "POST",
        headers: apiHeaders(),
      });
      if (!response.ok) throw new Error(await responseError(response));
      const updated = (await response.json()) as BugReport;
      setReports((current) =>
        current.map((item) => (item.id === updated.id ? updated : item)),
      );
      setSelected((current) =>
        current && current.id === updated.id ? updated : current,
      );
      setListNotice({
        kind: "success",
        text: `Bug #${updated.id} was sent to Discord.`,
      });
      setActionMessage("Sent to Discord.");
      await loadReports(true);
    } catch (err) {
      const text =
        err instanceof Error
          ? err.message
          : "Could not send the report to Discord.";
      setListNotice({ kind: "danger", text });
      setActionError(text);
    } finally {
      setSendingId(null);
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
      const matchesDiscord =
        discordFilter === "ALL" ||
        (discordFilter === "SENT"
          ? Boolean(report.reported_at)
          : !report.reported_at);
      return matchesQuery && matchesStatus && matchesSeverity && matchesDiscord;
    });
  }, [reports, query, statusFilter, severityFilter, discordFilter]);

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
  const canSend = Boolean(patchStatus?.report_channel_configured);
  const unsentCount = reports.filter((item) => !item.reported_at).length;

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

      {!isStorage && patchStatus && !patchStatus.report_channel_configured && (
        <div className="bugops-error">
          <AlertCircle size={17} />
          <div>
            <strong>Discord reporting is not set up</strong>
            <p>
              Add <code>BUG_REPORT_CHANNEL_ID</code> to the backend{" "}
              <code>.env</code> and restart to enable "Send to Discord".
            </p>
          </div>
        </div>
      )}
      {!isStorage && patchStatus?.report_channel_configured && (
        <p className="sparkops-hint">
          {patchStatus.auto_notify
            ? "Auto-send is on: reports are posted to Discord as soon as their AI analysis finishes."
            : `Auto-send is off. Review a report, then send it to Discord yourself. ${unsentCount} not sent yet.`}
        </p>
      )}
      {listNotice && (
        <div className={`sparkops-notice ${listNotice.kind}`}>
          {listNotice.kind === "success" ? (
            <CheckCircle2 size={15} />
          ) : (
            <AlertCircle size={15} />
          )}
          {listNotice.text}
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
        <label className="bugops-filter">
          <select
            value={discordFilter}
            onChange={(event) => setDiscordFilter(event.target.value)}
            aria-label="Discord filter"
          >
            <option value="ALL">All reports</option>
            <option value="UNSENT">Not sent to Discord</option>
            <option value="SENT">Sent to Discord</option>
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
              <th>DISCORD</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr>
                <td colSpan={7} className="bugops-empty">
                  <LoaderCircle className="bugops-spin" size={19} /> Loading
                  stored reports...
                </td>
              </tr>
            ) : filteredReports.length === 0 ? (
              <tr>
                <td colSpan={7} className="bugops-empty">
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
                      onClick={() => setSelected(report)}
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
                  <td>
                    {report.reported_at ? (
                      <span className="bugops-pill success">SENT</span>
                    ) : (
                      <button
                        className="sparkops-send"
                        type="button"
                        onClick={() => void sendReport(report)}
                        disabled={sendingId !== null || !canSend}
                      >
                        {sendingId === report.id ? (
                          <LoaderCircle size={12} className="bugops-spin" />
                        ) : (
                          <Send size={12} />
                        )}{" "}
                        Send to Discord
                      </button>
                    )}
                  </td>
                  <td>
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
            if (event.target === event.currentTarget) setSelected(null);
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
                onClick={() => setSelected(null)}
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
              <small>DISCORD REPORT</small>
              {selected.reported_at ? (
                <p>
                  Sent to the report channel {formatDate(selected.reported_at)}.
                </p>
              ) : (
                <>
                  <p>
                    {selected.ai_status && selected.ai_status !== "Completed"
                      ? `AI analysis is ${selected.ai_status.toLowerCase()}. You can wait for it to finish or send the basic report now.`
                      : "Not sent to Discord yet."}
                  </p>
                  <button
                    className="bugops-refresh"
                    type="button"
                    onClick={() => void sendReport(selected)}
                    disabled={sendingId !== null || !canSend}
                  >
                    {sendingId === selected.id ? (
                      <LoaderCircle size={15} className="bugops-spin" />
                    ) : (
                      <Send size={15} />
                    )}{" "}
                    Send to Discord
                  </button>
                </>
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
