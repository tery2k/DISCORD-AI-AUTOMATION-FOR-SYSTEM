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
  const [tab, setTab] = useState<"ideas" | "suggestions">("ideas");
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
  const filteredSuggestions = useMemo(() => {
    const term = query.trim().toLowerCase();
    if (!term) return suggestions;
    return suggestions.filter((item) =>
      `${item.author_name} ${item.title} ${item.content}`
        .toLowerCase()
        .includes(term),
    );
  }, [suggestions, query]);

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
          {busy ? "Evaluating..." : "Run evaluation"}
        </button>
        <span className="sparkops-hint">
          Evaluated ideas are listed below. Review them, then send the ones you
          approve to Discord.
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
          aria-selected={tab === "ideas"}
          className={tab === "ideas" ? "active" : ""}
          onClick={() => setTab("ideas")}
        >
          <Sparkles size={13} /> Evaluated ideas <span>{ideas.length}</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "suggestions"}
          className={tab === "suggestions" ? "active" : ""}
          onClick={() => setTab("suggestions")}
        >
          <MessageSquare size={13} /> User suggestions{" "}
          <span>{suggestions.length}</span>
        </button>
      </div>

      {tab === "ideas" && (
        <>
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
                      <td>{index + 1}</td>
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
                        ) : (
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
                              <LoaderCircle size={12} className="bugops-spin" />
                            ) : (
                              <Send size={12} />
                            )}{" "}
                            Send
                          </button>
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
                          : "No matching suggestions"}
                      </strong>
                      <span>
                        {suggestions.length === 0
                          ? "Messages posted in the monitored Discord channel will appear here."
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
                          {idea ? (
                            <button
                              className="sparkops-link"
                              type="button"
                              onClick={() => setSelected(idea)}
                            >
                              {idea.result.feature_name}
                            </button>
                          ) : (
                            <span className="bugops-pill warning">
                              AWAITING EVALUATION
                            </span>
                          )}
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
              {filteredSuggestions.length} of {suggestions.length} suggestions ·
              newest first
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
                : "Not sent to Discord yet."}{" "}
              SPARK only recommends; it never changes app code.
            </p>
            {!selected.notified_at && (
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
            )}
          </section>
        </div>
      )}
    </section>
  );
}
