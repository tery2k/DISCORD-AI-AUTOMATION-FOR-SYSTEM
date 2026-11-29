import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  Bug,
  CheckCircle2,
  Code,
  FileCode2,
  GitBranch,
  History,
  LoaderCircle,
  RefreshCw,
  Search,
  Send,
  ShieldCheck,
} from "lucide-react";
import "../styles/bug-operations.css";
import "../styles/debugger.css";
import {
  debuggerRequest,
  formatWhen,
  startDebuggerRun,
  verdictTone,
  type DebugRun,
  type DebuggerStatus,
  type RepoCheck,
} from "./debuggerApi";

type BugOption = { id: number; title: string };

const EXAMPLES = [
  "Where is the login / authentication handled?",
  "Does exporting to CSV already exist?",
  "Which file sends the Discord notification when a bug is fixed?",
];

function runTitle(run: DebugRun, bugs: BugOption[]) {
  if (run.report_id) {
    const bug = bugs.find((item) => item.id === run.report_id);
    return `Bug #${run.report_id}${bug ? `: ${bug.title}` : ""}`;
  }
  return run.question;
}

export default function DebuggerOperations() {
  const [status, setStatus] = useState<DebuggerStatus | null>(null);
  const [runs, setRuns] = useState<DebugRun[]>([]);
  const [bugs, setBugs] = useState<BugOption[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [question, setQuestion] = useState("");
  const [reportId, setReportId] = useState("");
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [starting, setStarting] = useState(false);
  const [actionError, setActionError] = useState("");
  const [checking, setChecking] = useState(false);
  const [check, setCheck] = useState<RepoCheck | null>(null);

  const load = useCallback(async () => {
    try {
      const [s, r] = await Promise.all([
        debuggerRequest<DebuggerStatus>("/api/debugger/status"),
        debuggerRequest<{ items: DebugRun[] }>("/api/debugger/runs?limit=40"),
      ]);
      setStatus(s);
      setRuns(r.items);
      setLoadError("");
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : "Could not reach the agency API.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    debuggerRequest<{ items: BugOption[] }>("/api/bugs?limit=200")
      .then((data) => setBugs(data.items.map(({ id, title }) => ({ id, title }))))
      .catch(() => undefined);
  }, [load]);

  // Runs can start by themselves (right after Patch analyses a report), so keep the list fresh.
  useEffect(() => {
    const timer = window.setInterval(() => void load(), 8000);
    return () => window.clearInterval(timer);
  }, [load]);

  const anyRunning = runs.some((run) => run.status === "running");
  useEffect(() => {
    if (!anyRunning) return;
    const timer = window.setInterval(() => void load(), 2500);
    return () => window.clearInterval(timer);
  }, [anyRunning, load]);

  const selected = useMemo(
    () => runs.find((run) => run.id === selectedId) ?? runs[0] ?? null,
    [runs, selectedId],
  );

  const start = async () => {
    setStarting(true);
    setActionError("");
    try {
      const run = await startDebuggerRun(
        reportId ? { report_id: Number(reportId) } : { question: question.trim() },
      );
      setSelectedId(run.id);
      setQuestion("");
      await load();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Could not start the investigation.");
    } finally {
      setStarting(false);
    }
  };

  const runCheck = async () => {
    setChecking(true);
    setCheck(null);
    try {
      setCheck(await debuggerRequest<RepoCheck>("/api/debugger/check", { method: "POST" }));
    } catch (err) {
      setCheck({ ok: false, backend: "", files: 0, error: err instanceof Error ? err.message : "Check failed." });
    } finally {
      setChecking(false);
    }
  };

  const canStart = !starting && (reportId !== "" || question.trim().length >= 5);
  const research = selected?.result?.research;
  const understanding = selected?.result?.understanding;

  return (
    <div className="bugops dbg-page">
      {loadError && (
        <div className="bugops-error">
          <AlertCircle size={17} />
          <div>
            <strong>Debugger is offline</strong>
            <p>{loadError}</p>
          </div>
        </div>
      )}

      {status && !status.ready && (
        <div className="bugops-error">
          <AlertCircle size={17} />
          <div>
            <strong>Debugger setup is incomplete</strong>
            {status.problems.map((problem) => (
              <p key={problem}>{problem}</p>
            ))}
          </div>
        </div>
      )}

      <div className="bugops-metrics">
        <article>
          <ShieldCheck size={18} />
          <span>STATUS</span>
          <strong>{!status ? "--" : anyRunning ? "WORKING" : status.ready ? "READY" : "SETUP"}</strong>
          <small>Read-only, never edits code</small>
        </article>
        <article>
          <GitBranch size={18} />
          <span>REPOSITORY</span>
          <strong className="dbg-metric-text">{status?.repository || "--"}</strong>
          <small>
            {status ? (status.backend === "none" ? "Not connected" : `${status.backend} search${status.branch ? ` · ${status.branch}` : ""}`) : "Loading"}
          </small>
        </article>
        <article>
          <History size={18} />
          <span>INVESTIGATIONS</span>
          <strong>{status?.runs ?? "--"}</strong>
          <small>{status?.active_runs ? `${status.active_runs} running now` : "Saved in the local database"}</small>
        </article>
        <article>
          <Code size={18} />
          <span>MODEL</span>
          <strong className="dbg-metric-text">{status?.model || "--"}</strong>
          <small>{status ? `Up to ${status.max_steps} search steps` : "Loading"}</small>
        </article>
      </div>

      <section className="dbg-panel">
        <div className="dbg-panel-head">
          <strong>
            <Search size={15} /> Ask the Debugger
          </strong>
          <button type="button" className="dbg-ghost" onClick={() => void runCheck()} disabled={checking}>
            {checking ? <LoaderCircle size={13} className="dbg-spin" /> : <RefreshCw size={13} />} Check repository
          </button>
        </div>
        {check && (
          <p className={`dbg-check ${check.ok ? "ok" : "bad"}`}>
            {check.ok ? <CheckCircle2 size={14} /> : <AlertCircle size={14} />}
            {check.ok ? `Repository reachable: ${check.files} readable source files (${check.backend}).` : check.error}
          </p>
        )}
        <label className="dbg-field">
          <span>Question about the code</span>
          <textarea
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            disabled={reportId !== ""}
            placeholder="e.g. Where is the login handled? Does CSV export exist?"
            maxLength={2000}
            rows={3}
          />
        </label>
        <div className="dbg-examples">
          {EXAMPLES.map((example) => (
            <button key={example} type="button" disabled={reportId !== ""} onClick={() => setQuestion(example)}>
              {example}
            </button>
          ))}
        </div>
        <div className="dbg-row">
          <label className="dbg-field dbg-grow">
            <span>Or investigate a bug report</span>
            <select value={reportId} onChange={(event) => setReportId(event.target.value)}>
              <option value="">No bug report (use the question)</option>
              {bugs.map((bug) => (
                <option key={bug.id} value={bug.id}>
                  #{bug.id} {bug.title.slice(0, 70)}
                </option>
              ))}
            </select>
          </label>
          <button type="button" className="dbg-primary" onClick={() => void start()} disabled={!canStart}>
            {starting ? <LoaderCircle size={15} className="dbg-spin" /> : <Send size={15} />} Investigate
          </button>
        </div>
        {actionError && (
          <p className="dbg-check bad">
            <AlertCircle size={14} /> {actionError}
          </p>
        )}
      </section>

      <div className="dbg-split">
        <section className="dbg-panel dbg-history">
          <div className="dbg-panel-head">
            <strong>
              <History size={15} /> Investigations
            </strong>
            <span>{runs.length}</span>
          </div>
          {loading ? (
            <p className="dbg-empty">
              <LoaderCircle size={18} className="dbg-spin" /> Loading...
            </p>
          ) : runs.length === 0 ? (
            <p className="dbg-empty">
              <Code size={20} /> No investigations yet. Ask a question above.
            </p>
          ) : (
            <ul>
              {runs.map((run) => (
                <li key={run.id}>
                  <button
                    type="button"
                    className={selected?.id === run.id ? "active" : ""}
                    onClick={() => setSelectedId(run.id)}
                  >
                    <span className="dbg-run-title">
                      {run.report_id ? <Bug size={12} /> : <Search size={12} />} {runTitle(run, bugs)}
                    </span>
                    <span className="dbg-run-meta">
                      <span className={`dbg-pill dbg-${verdictTone(run)}`}>
                        {run.status === "running" ? "Investigating" : run.status === "failed" ? "Failed" : run.verdict_label}
                      </span>
                      <small>{formatWhen(run.created_at)}</small>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="dbg-panel dbg-detail" aria-live="polite">
          {!selected ? (
            <p className="dbg-empty">Pick an investigation to see what the Debugger found.</p>
          ) : (
            <>
              <div className="dbg-panel-head">
                <strong>{runTitle(selected, bugs)}</strong>
                <span className={`dbg-pill dbg-${verdictTone(selected)}`}>
                  {selected.status === "running" ? "Investigating" : selected.status === "failed" ? "Failed" : selected.verdict_label}
                </span>
              </div>

              {selected.status === "running" && (
                <p className="dbg-check info">
                  <LoaderCircle size={14} className="dbg-spin" /> Searching and reading the code. This usually takes under a minute.
                </p>
              )}
              {selected.status === "failed" && (
                <p className="dbg-check bad">
                  <AlertCircle size={14} /> {selected.error || "The investigation failed."}
                </p>
              )}

              {selected.status === "completed" && research && (
                <>
                  <p className="dbg-summary">{selected.summary}</p>

                  {understanding?.next_step && (
                    <div className="dbg-block">
                      <h4>Suggested next step</h4>
                      <p>{understanding.next_step}</p>
                    </div>
                  )}

                  <div className="dbg-block">
                    <h4>Evidence in the code ({research.evidence.length})</h4>
                    {research.evidence.length === 0 ? (
                      <p className="dbg-muted">No verified code snippet. The Debugger only shows excerpts it could match in a real file.</p>
                    ) : (
                      research.evidence.map((item, index) => (
                        <div className="dbg-evidence" key={`${item.path}-${index}`}>
                          <code className="dbg-path">
                            {item.path}
                            {item.line ? `:${item.line}` : ""}
                          </code>
                          {item.why && <p>{item.why}</p>}
                          {item.snippet && <pre>{item.snippet}</pre>}
                        </div>
                      ))
                    )}
                  </div>

                  {understanding?.hypotheses && understanding.hypotheses.length > 0 && (
                    <div className="dbg-block">
                      <h4>Possible causes to check</h4>
                      <ol>
                        {understanding.hypotheses.map((item) => (
                          <li key={item.idea}>
                            {item.idea}
                            {item.how_to_check && <small> — {item.how_to_check}</small>}
                          </li>
                        ))}
                      </ol>
                    </div>
                  )}

                  <div className="dbg-block">
                    <h4>
                      <FileCode2 size={13} /> Files read ({selected.result?.files_read.length ?? 0})
                    </h4>
                    <div className="dbg-chips">
                      {(selected.result?.files_read ?? []).map((file) => (
                        <code key={file}>{file}</code>
                      ))}
                    </div>
                  </div>

                  {research.searched_terms.length > 0 && (
                    <div className="dbg-block">
                      <h4>Searched for</h4>
                      <div className="dbg-chips">
                        {research.searched_terms.map((term) => (
                          <code key={term}>{term}</code>
                        ))}
                      </div>
                    </div>
                  )}

                  {[...research.not_checked, ...research.notes].length > 0 && (
                    <div className="dbg-block">
                      <h4>Not checked / notes</h4>
                      <ul>
                        {[...research.not_checked, ...research.notes].map((note) => (
                          <li key={note}>{note}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  <p className="dbg-footnote">
                    {research.steps}/{research.max_steps} steps · {research.backend} search · model {research.model} ·{" "}
                    {formatWhen(selected.finished_at)}
                  </p>
                </>
              )}
            </>
          )}
        </section>
      </div>
    </div>
  );
}
