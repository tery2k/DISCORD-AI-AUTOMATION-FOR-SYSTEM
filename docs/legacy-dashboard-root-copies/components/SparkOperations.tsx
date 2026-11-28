import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Database,
  LoaderCircle,
  Layers,
  Lightbulb,
  MessageSquare,
  RefreshCw,
  Search,
  Send,
  Server,
  Sparkles,
  ArrowUpRight,
} from "lucide-react";
import "../styles/bug-operations.css";
import "../styles/spark-operations.css";

type SparkStatus = {
  configured: boolean;
  suggestion_channels: string[];
  report_channel_configured: boolean;
  interval_hours: number;
  top_n: number;
  min_score: number;
  auto_notify: boolean;
  running: boolean;
  suggestions: number;
  idea_groups: number;
  evaluated_groups: number;
  notified_groups: number;
  pending_groups?: number;
  dismissed_groups?: number;
};

type SparkResult = {
  feature_name: string;
  problem: string;
  functionality: string;
  benefits: string[];
  feasibility_notes: string;
  reason: string;
  scores: {
    user_value: number;
    usefulness: number;
    feasibility: number;
    impact: number;
    complexity: number;
  };
};

type SparkIdea = {
  evaluation_id: number;
  group_id: number;
  score: number;
  result: SparkResult;
  suggestion_count: number;
  supporter_count: number;
  evaluated_at: string;
  notified_at: string | null;
  dismissed_at?: string | null;
};

type SparkSuggestion = {
  id: number;
  group_id: number;
  author_name: string;
  title: string;
  content: string;
  message_url: string;
  duplicate_of: number | null;
  created_at: string;
  pending?: boolean;
};

type SparkRun = {
  id: number;
  trigger: string;
  status: string;
  evaluated: number;
  failed: number;
  notified: number;
  error: string;
  started_at: string;
  finished_at: string | null;
};

const API_BASE = (
  import.meta.env.VITE_BUG_API_URL || "http://127.0.0.1:8765"
).replace(/\/$/, "");
const API_TOKEN = import.meta.env.VITE_BUG_API_TOKEN || "";

function apiHeaders(): Record<string, string> {
  return API_TOKEN
    ? { Accept: "application/json", Authorization: `Bearer ${API_TOKEN}` }
    : { Accept: "application/json" };
}

function formatDate(value?: string | null) {
  if (!value) return "Not available";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function level(value: number) {
  return value >= 7 ? "High" : value >= 4 ? "Medium" : "Low";
}

function scoreClass(score: number) {
  return score >= 75 ? "success" : score >= 60 ? "warning" : "neutral";
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: apiHeaders(),
  });
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const body = await response.json();
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* keep HTTP status */
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export default function SparkOperations() {
  const [status, setStatus] = useState<SparkStatus | null>(null);
  const [ideas, setIdeas] = useState<SparkIdea[]>([]);
  const [suggestions, setSuggestions] = useState<SparkSuggestion[]>([]);
  const [runs, setRuns] = useState<SparkRun[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [selected, setSelected] = useState<SparkIdea | null>(null);
  const [evaluating, setEvaluating] = useState(false);
  const [sendingId, setSendingId] = useState<number | null>(null);
  const [actionError, setActionError] = useState("");
  const [actionMessage, setActionMessage] = useState("");
  // Flow: suggestions (pending queue) -> Run evaluation -> evaluated ideas -> you choose what to send.
  const [tab, setTab] = useState<"ideas" | "suggestions">("suggestions");
  const [suggestionView, setSuggestionView] = useState<"pending" | "all">(
    "pending",
  );
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [query, setQuery] = useState("");

  const load = useCallback(async (quiet = false) => {
    if (quiet) setRefreshing(true);
    else setLoading(true);
    setError("");
    try {
      const [nextStatus, nextIdeas, nextSuggestions, nextRuns] =
        await Promise.all([
          requestJson<SparkStatus>("/api/spark/status"),
          requestJson<{ items: SparkIdea[] }>("/api/spark/ideas"),
          requestJson<{ items: SparkSuggestion[] }>(
            "/api/spark/suggestions?limit=200",
          ),
          requestJson<{ items: SparkRun[] }>("/api/spark/runs?limit=5"),
        ]);
      if (
        !Array.isArray(nextIdeas.items) ||
        !Array.isArray(nextSuggestions.items) ||
        !Array.isArray(nextRuns.items)
      ) {
        throw new Error("Unexpected API response from SPARK.");
      }
      setStatus(nextStatus);
      setIdeas(nextIdeas.items);
      setSuggestions(nextSuggestions.items);
      setRuns(nextRuns.items);
      setLastUpdated(new Date());
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Could not connect to the SPARK API.",
      );
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const runEvaluation = async () => {
    setEvaluating(true);
    setActionError("");
    setActionMessage("");
    try {
      const run = await requestJson<SparkRun>("/api/spark/evaluate", {
        method: "POST",
      });
      const parts = [
        `${run.evaluated} new ${run.evaluated === 1 ? "idea" : "ideas"} evaluated`,
      ];
      if (run.failed) parts.push(`${run.failed} failed`);
      setActionMessage(`Run ${run.status.toLowerCase()}: ${parts.join(", ")}.`);
      if (run.error) setActionError(run.error);
      await load(true);
      if (run.evaluated > 0) setTab("ideas");
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Could not start the evaluation.",
      );
    } finally {
      setEvaluating(false);
    }
  };

  const sendIdea = async (idea: SparkIdea) => {
    setSendingId(idea.group_id);
    setActionError("");
    setActionMessage("");
    try {
      const updated = await requestJson<SparkIdea>(
        `/api/spark/ideas/${idea.group_id}/send`,
        { method: "POST" },
      );
      setActionMessage(`"${updated.result.feature_name}" was sent to Discord.`);
      setSelected((current) =>
        current && current.group_id === updated.group_id ? updated : current,
      );
      setSelectedIds((ids) => ids.filter((id) => id !== updated.group_id));
      await load(true);
    } catch (err) {
      setActionError(
        err instanceof Error
          ? err.message
          : "Could not send the idea to Discord.",
      );
    } finally {
      setSendingId(null);
    }
  };

  const skipIdea = async (idea: SparkIdea, restore = false) => {
    setSendingId(idea.group_id);
    setActionError("");
    setActionMessage("");
    try {
      const updated = await requestJson<SparkIdea>(
        `/api/spark/ideas/${idea.group_id}/${restore ? "restore" : "dismiss"}`,
        { method: "POST" },
      );
      setActionMessage(
        `"${updated.result.feature_name}" was ${restore ? "restored" : "skipped. It will not be sent to Discord"}.`,
      );
      setSelected((current) =>
        current && current.group_id === updated.group_id ? updated : current,
      );
      setSelectedIds((ids) => ids.filter((id) => id !== updated.group_id));
      await load(true);
    } catch (err) {
      setActionError(
        err instanceof Error
          ? err.message
          : `Could not ${restore ? "restore" : "skip"} the idea.`,
      );
    } finally {
      setSendingId(null);
    }
  };

  const sendSelected = async () => {
    const targets = ideas.filter(
      (idea) => selectedIds.includes(idea.group_id) && !idea.notified_at,
    );
    if (!targets.length) return;
    setSendingId(-1);
    setActionError("");
    setActionMessage("");
    let sent = 0;
    const failures: string[] = [];
    for (const idea of targets) {
      try {
        await requestJson<SparkIdea>(`/api/spark/ideas/${idea.group_id}/send`, {
          method: "POST",
        });
        sent += 1;
      } catch (err) {
        failures.push(
          `${idea.result.feature_name}: ${err instanceof Error ? err.message : "failed"}`,
        );
      }
    }
    if (sent)
      setActionMessage(
        `${sent} ${sent === 1 ? "idea was" : "ideas were"} sent to Discord.`,
      );
    if (failures.length) setActionError(failures.join(" | "));
    setSelectedIds([]);
    setSendingId(null);
    await load(true);
  };

  const toggleSelected = (groupId: number) =>
    setSelectedIds((ids) =>
      ids.includes(groupId)
        ? ids.filter((id) => id !== groupId)
        : [...ids, groupId],
    );

  const selectedSuggestions = useMemo(
    () =>
      selected
        ? suggestions.filter((item) => item.group_id === selected.group_id)
        : [],
    [selected, suggestions],
  );

  const ideaByGroup = useMemo(
    () => new Map(ideas.map((idea) => [idea.group_id, idea])),
    [ideas],
  );
  const pendingSuggestions = useMemo(
    () =>
      suggestions.filter(
        (item) => item.pending ?? !ideaByGroup.has(item.group_id),
      ),
    [suggestions, ideaByGroup],
  );
  const filteredSuggestions = useMemo(() => {
    const base =
      suggestionView === "pending" ? pendingSuggestions : suggestions;
    const term = query.trim().toLowerCase();
    if (!term) return base;
    return base.filter((item) =>
      `${item.author_name} ${item.title} ${item.content}`
        .toLowerCase()
        .includes(term),
    );
  }, [suggestions, pendingSuggestions, suggestionView, query]);
  const unsentIdeas = useMemo(
    () => ideas.filter((idea) => !idea.notified_at && !idea.dismissed_at),
    [ideas],
  );
  const selectedUnsent = unsentIdeas.filter((idea) =>
    selectedIds.includes(idea.group_id),
  );

  const pendingCount = status
    ? Math.max(0, status.idea_groups - status.evaluated_groups)
    : 0;
  const lastRun = runs[0];
  const missingSetup = status
    ? ([
        !status.suggestion_channels.length && "SPARK_SUGGESTION_CHANNEL_IDS",
        !status.report_channel_configured && "SPARK_REPORT_CHANNEL_ID",
        !status.configured && "LLM_API_KEY",
      ].filter(Boolean) as string[])
    : [];
  const busy = evaluating || Boolean(status?.running);

  return (
    <section className="bugops sparkops">
      <div className="bugops-heading">
        <div>
          <span className="bugops-eyebrow">SPARK / INNOVATION ANALYST</span>
          <h2>Innovation Lab</h2>
          <p>
            Feature suggestions collected from Discord, evaluated, ranked, and
            sent back as recommendations.
          </p>
        </div>
        <button
          className="bugops-refresh"
          onClick={() => void load(true)}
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
              : "LOCAL SPARK API"}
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
            <strong>Could not load SPARK data</strong>
            <p>{error}</p>
            <small>
              Make sure the Python bot/API is running with the SPARK update
              installed.
            </small>
          </div>
        </div>
      )}

      {missingSetup.length > 0 && (
        <div className="bugops-error sparkops-setup">
          <AlertCircle size={17} />
          <div>
            <strong>SPARK setup is incomplete</strong>
            <p>
              Add these to the backend <code>.env</code> and restart:{" "}
              {missingSetup.join(", ")}.
            </p>
          </div>
        </div>
      )}

      <div className="bugops-metrics">
        <article>
          <MessageSquare size={18} />
          <span>SUGGESTIONS</span>
          <strong>{status?.suggestions ?? "--"}</strong>
          <small>Collected from Discord</small>
        </article>
        <article>
          <Layers size={18} />
          <span>IDEA GROUPS</span>
          <strong>{status?.idea_groups ?? "--"}</strong>
          <small>
            {status
              ? `${pendingCount} awaiting evaluation`
              : "Related ideas merged"}
          </small>
        </article>
        <article>
          <Sparkles size={18} />
          <span>EVALUATED</span>
          <strong>{status?.evaluated_groups ?? "--"}</strong>
          <small>Scored by SPARK AI</small>
        </article>
        <article>
          <Send size={18} />
          <span>SENT TO DISCORD</span>
          <strong>{status?.notified_groups ?? "--"}</strong>
          <small>Ideas you approved</small>
        </article>
      </div>

      <div className="sparkops-actions">
        <button
          className="bugops-refresh"
          onClick={() => void runEvaluation()}
          disabled={busy || loading || Boolean(error)}
          type="button"
        >
          {busy ? (
            <LoaderCircle size={15} className="bugops-spin" />
          ) : (
            <Lightbulb size={15} />
          )}{" "}
          {busy
            ? "Evaluating..."
            : pendingSuggestions.length
              ? `Run evaluation (${pendingSuggestions.length})`
              : "Run evaluation"}
        </button>
        <span className="sparkops-hint">
          {pendingSuggestions.length > 0
            ? `${pendingSuggestions.length} new ${pendingSuggestions.length === 1 ? "suggestion is" : "suggestions are"} waiting. Run evaluation to score them, then choose which ones to send to Discord.`
            : "No new suggestions waiting. Evaluated ideas stay in the Evaluated ideas tab; send the ones you approve to Discord."}
        </span>
        <small>
          {status && status.interval_hours > 0
            ? `Scheduled every ${status.interval_hours} h`
            : "Manual only"}
          {status
            ? ` · Auto-send ${status.auto_notify ? `on (score ≥ ${status.min_score})` : "off"}`
            : ""}
          {lastRun
            ? ` · Last run ${lastRun.status.toLowerCase()} (${formatDate(lastRun.finished_at || lastRun.started_at)})`
            : ""}
        </small>
      </div>

      {actionMessage && (
        <div className="sparkops-notice success">
          <CheckCircle2 size={15} />
          {actionMessage}
        </div>
      )}
      {actionError && (
        <div className="sparkops-notice danger">
          <AlertCircle size={15} />
          {actionError}
        </div>
      )}

      <div className="sparkops-tabs" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "suggestions"}
          className={tab === "suggestions" ? "active" : ""}
          onClick={() => setTab("suggestions")}
        >
          <MessageSquare size={13} /> User suggestions{" "}
          <span>{pendingSuggestions.length}</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "ideas"}
          className={tab === "ideas" ? "active" : ""}
          onClick={() => setTab("ideas")}
        >
          <Sparkles size={13} /> Evaluated ideas <span>{ideas.length}</span>
        </button>
      </div>

      {tab === "ideas" && (
        <>
          {unsentIdeas.length > 0 && (
            <div className="sparkops-bulk">
              <label>
                <input
                  type="checkbox"
                  checked={selectedUnsent.length === unsentIdeas.length}
                  onChange={(event) =>
                    setSelectedIds(
                      event.target.checked
                        ? unsentIdeas.map((idea) => idea.group_id)
                        : [],
                    )
                  }
                />
                Select all not yet sent ({unsentIdeas.length})
              </label>
              <button
                className="sparkops-send"
                type="button"
                onClick={() => void sendSelected()}
                disabled={
                  sendingId !== null ||
                  selectedUnsent.length === 0 ||
                  !status?.report_channel_configured
                }
              >
                {sendingId === -1 ? (
                  <LoaderCircle size={12} className="bugops-spin" />
                ) : (
                  <Send size={12} />
                )}{" "}
                Send selected ({selectedUnsent.length})
              </button>
            </div>
          )}
          <div className="bugops-table-wrap">
            <table className="bugops-table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>FEATURE</th>
                  <th>SCORE</th>
                  <th>FEASIBILITY</th>
                  <th>COMPLEXITY</th>
                  <th>SUPPORT</th>
                  <th>DISCORD</th>
                </tr>
              </thead>
              <tbody>
                {loading && !ideas.length ? (
                  <tr>
                    <td colSpan={7} className="bugops-empty">
                      <LoaderCircle size={20} className="bugops-spin" />
                      <strong>Loading ideas...</strong>
                    </td>
                  </tr>
                ) : ideas.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="bugops-empty">
                      <Lightbulb size={22} />
                      <strong>No evaluated ideas yet</strong>
                      <span>
                        {status?.suggestions
                          ? "Run an evaluation to score the collected suggestions."
                          : "Suggestions posted in the monitored Discord channel will appear here."}
                      </span>
                    </td>
                  </tr>
                ) : (
                  ideas.map((idea, index) => (
                    <tr key={idea.group_id}>
                      <td>
                        {idea.notified_at || idea.dismissed_at ? (
                          index + 1
                        ) : (
                          <label className="sparkops-check">
                            <input
                              type="checkbox"
                              checked={selectedIds.includes(idea.group_id)}
                              onChange={() => toggleSelected(idea.group_id)}
                              aria-label={`Select ${idea.result.feature_name}`}
                            />
                            {index + 1}
                          </label>
                        )}
                      </td>
                      <td>
                        <button
                          className="bugops-report-title"
                          type="button"
                          onClick={() => setSelected(idea)}
                        >
                          <strong>{idea.result.feature_name}</strong>
                          <span>{idea.result.problem}</span>
                          <small>
                            Evaluated {formatDate(idea.evaluated_at)}
                          </small>
                        </button>
                      </td>
                      <td>
                        <span
                          className={`bugops-pill ${scoreClass(idea.score)}`}
                        >
                          {idea.score}/100
                        </span>
                      </td>
                      <td>{level(idea.result.scores.feasibility)}</td>
                      <td>{level(idea.result.scores.complexity)}</td>
                      <td>
                        {idea.supporter_count}{" "}
                        {idea.supporter_count === 1 ? "person" : "people"}
                      </td>
                      <td>
                        {idea.notified_at ? (
                          <span className="bugops-pill success">SENT</span>
                        ) : idea.dismissed_at ? (
                          <span className="sparkops-rowactions">
                            <span className="bugops-pill neutral">SKIPPED</span>
                            <button
                              className="sparkops-link"
                              type="button"
                              onClick={() => void skipIdea(idea, true)}
                              disabled={sendingId !== null}
                            >
                              Restore
                            </button>
                          </span>
                        ) : (
                          <span className="sparkops-rowactions">
                            <button
                              className="sparkops-send"
                              type="button"
                              onClick={() => void sendIdea(idea)}
                              disabled={
                                sendingId !== null ||
                                !status?.report_channel_configured
                              }
                            >
                              {sendingId === idea.group_id ? (
                                <LoaderCircle
                                  size={12}
                                  className="bugops-spin"
                                />
                              ) : (
                                <Send size={12} />
                              )}{" "}
                              Send to Discord
                            </button>
                            <button
                              className="sparkops-link"
                              type="button"
                              onClick={() => void skipIdea(idea)}
                              disabled={sendingId !== null}
                            >
                              Skip
                            </button>
                          </span>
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
              {ideas.length} evaluated {ideas.length === 1 ? "idea" : "ideas"} ·
              ranked by score
            </span>
            <span>
              <Database size={13} /> Stored in the local SPARK database
            </span>
          </div>
        </>
      )}

      {tab === "suggestions" && (
        <>
          <div className="bugops-toolbar">
            <label className="bugops-search">
              <Search size={16} />
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Search by user or suggestion text..."
              />
            </label>
            <div
              className="sparkops-seg"
              role="group"
              aria-label="Suggestion filter"
            >
              <button
                type="button"
                className={suggestionView === "pending" ? "active" : ""}
                onClick={() => setSuggestionView("pending")}
              >
                Pending ({pendingSuggestions.length})
              </button>
              <button
                type="button"
                className={suggestionView === "all" ? "active" : ""}
                onClick={() => setSuggestionView("all")}
              >
                All ({suggestions.length})
              </button>
            </div>
          </div>
          <div className="bugops-table-wrap">
            <table className="bugops-table sparkops-suggestion-table">
              <thead>
                <tr>
                  <th>USER</th>
                  <th>SUGGESTION</th>
                  <th>SUBMITTED</th>
                  <th>STATUS</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {loading && !suggestions.length ? (
                  <tr>
                    <td colSpan={5} className="bugops-empty">
                      <LoaderCircle size={20} className="bugops-spin" />
                      <strong>Loading suggestions...</strong>
                    </td>
                  </tr>
                ) : filteredSuggestions.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="bugops-empty">
                      <MessageSquare size={22} />
                      <strong>
                        {suggestions.length === 0
                          ? "No suggestions collected yet"
                          : suggestionView === "pending" && !query.trim()
                            ? "No pending suggestions"
                            : "No matching suggestions"}
                      </strong>
                      <span>
                        {suggestions.length === 0
                          ? "Messages posted in the monitored Discord channel will appear here."
                          : suggestionView === "pending" && !query.trim()
                            ? "Everything has been evaluated. Check the Evaluated ideas tab, or switch to All."
                            : "Try a different search."}
                      </span>
                    </td>
                  </tr>
                ) : (
                  filteredSuggestions.map((item) => {
                    const idea = ideaByGroup.get(item.group_id);
                    return (
                      <tr key={item.id}>
                        <td>
                          <strong className="sparkops-user">
                            {item.author_name || "Unknown"}
                          </strong>
                        </td>
                        <td className="sparkops-suggestion-text">
                          {item.title && <strong>{item.title}</strong>}
                          <p>{item.content}</p>
                        </td>
                        <td className="bugops-date">
                          {formatDate(item.created_at)}
                        </td>
                        <td>
                          {item.duplicate_of !== null && (
                            <span className="bugops-pill neutral">REPEAT</span>
                          )}{" "}
                          {(item.pending ?? !idea) ? (
                            <span className="bugops-pill warning">
                              AWAITING EVALUATION
                            </span>
                          ) : idea ? (
                            <button
                              className="sparkops-link"
                              type="button"
                              onClick={() => setSelected(idea)}
                            >
                              {idea.result.feature_name}
                            </button>
                          ) : null}
                        </td>
                        <td>
                          {item.message_url && (
                            <a
                              className="bugops-open"
                              href={item.message_url}
                              target="_blank"
                              rel="noreferrer"
                              aria-label="Open in Discord"
                            >
                              <ArrowUpRight size={15} />
                            </a>
                          )}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
          <div className="bugops-footer">
            <span>
              {filteredSuggestions.length} of {suggestions.length} suggestions ·{" "}
              {suggestionView === "pending" ? "pending only" : "all"} · newest
              first
            </span>
            <span>
              <Database size={13} /> Stored in the local SPARK database
            </span>
          </div>
        </>
      )}

      {selected && (
        <div
          className="bugops-modal-backdrop"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setSelected(null);
          }}
        >
          <section
            className="bugops-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="spark-idea-title"
          >
            <div className="bugops-modal-head">
              <div>
                <span className="bugops-eyebrow">
                  IDEA GROUP #{selected.group_id}
                </span>
                <h3 id="spark-idea-title">{selected.result.feature_name}</h3>
              </div>
              <button
                type="button"
                aria-label="Close idea"
                onClick={() => setSelected(null)}
              >
                ×
              </button>
            </div>

            <div className="bugops-detail-grid">
              <div>
                <small>SCORE</small>
                <strong>{selected.score} / 100</strong>
              </div>
              <div>
                <small>SUPPORT</small>
                <strong>
                  {selected.supporter_count} people ·{" "}
                  {selected.suggestion_count} suggestions
                </strong>
              </div>
              <div>
                <small>FEASIBILITY</small>
                <strong>
                  {level(selected.result.scores.feasibility)} (
                  {selected.result.scores.feasibility}/10)
                </strong>
              </div>
              <div>
                <small>COMPLEXITY</small>
                <strong>
                  {level(selected.result.scores.complexity)} (
                  {selected.result.scores.complexity}/10)
                </strong>
              </div>
              <div>
                <small>USER VALUE · USEFULNESS</small>
                <strong>
                  {selected.result.scores.user_value}/10 ·{" "}
                  {selected.result.scores.usefulness}/10
                </strong>
              </div>
              <div>
                <small>IMPACT</small>
                <strong>{selected.result.scores.impact}/10</strong>
              </div>
            </div>

            <div className="bugops-detail-block">
              <small>PROBLEM IT SOLVES</small>
              <p>{selected.result.problem}</p>
            </div>
            <div className="bugops-detail-block">
              <small>PROPOSED FUNCTIONALITY</small>
              <p>{selected.result.functionality}</p>
            </div>
            <div className="bugops-detail-block">
              <small>EXPECTED BENEFITS</small>
              <ul>
                {selected.result.benefits.map((benefit) => (
                  <li key={benefit}>{benefit}</li>
                ))}
              </ul>
            </div>
            <div className="bugops-detail-block">
              <small>FEASIBILITY NOTES</small>
              <p>{selected.result.feasibility_notes}</p>
            </div>
            <div className="bugops-detail-block">
              <small>REASON FOR SELECTION</small>
              <p>{selected.result.reason}</p>
            </div>

            <div className="bugops-detail-block">
              <small>ORIGINAL SUGGESTIONS ({selectedSuggestions.length})</small>
              <ul className="sparkops-suggestions">
                {selectedSuggestions.map((item) => (
                  <li key={item.id}>
                    <strong>{item.author_name || "Unknown"}</strong>
                    {item.duplicate_of !== null && (
                      <span className="bugops-pill neutral">REPEAT</span>
                    )}
                    <p>
                      {item.title ? `${item.title} — ` : ""}
                      {item.content}
                    </p>
                    {item.message_url && (
                      <a
                        href={item.message_url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        Open in Discord <ArrowUpRight size={12} />
                      </a>
                    )}
                  </li>
                ))}
              </ul>
            </div>

            <p className="bugops-duplicate">
              {selected.notified_at
                ? `Sent to Discord ${formatDate(selected.notified_at)}.`
                : selected.dismissed_at
                  ? `Skipped ${formatDate(selected.dismissed_at)}. It will not be sent unless you restore it.`
                  : "Not sent to Discord yet."}{" "}
              SPARK only recommends; it never changes app code.
            </p>
            {!selected.notified_at && (
              <div className="sparkops-rowactions">
                {selected.dismissed_at ? (
                  <button
                    className="bugops-refresh"
                    type="button"
                    onClick={() => void skipIdea(selected, true)}
                    disabled={sendingId !== null}
                  >
                    Restore idea
                  </button>
                ) : (
                  <>
                    <button
                      className="bugops-refresh"
                      type="button"
                      onClick={() => void sendIdea(selected)}
                      disabled={
                        sendingId !== null || !status?.report_channel_configured
                      }
                    >
                      {sendingId === selected.group_id ? (
                        <LoaderCircle size={15} className="bugops-spin" />
                      ) : (
                        <Send size={15} />
                      )}{" "}
                      Send to Discord
                    </button>
                    <button
                      className="bugops-refresh"
                      type="button"
                      onClick={() => void skipIdea(selected)}
                      disabled={sendingId !== null}
                    >
                      Skip this idea
                    </button>
                  </>
                )}
              </div>
            )}
          </section>
        </div>
      )}
    </section>
  );
}
