import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  FlaskConical,
  LoaderCircle,
  Play,
  RefreshCw,
  ShieldCheck,
  Wrench,
} from "lucide-react";
import "../styles/bug-operations.css";
import "../styles/debugger.css";
import type { AiAnalysis } from "./AiAnalysisView";
import { debuggerRequest, formatWhen } from "./debuggerApi";

export type PipelineStage = "ai-fixing" | "testing" | "verification";

type PipelineBug = {
  id: number;
  title: string;
  status: string;
  ai_status?: string;
  ai_error?: string;
  ai_analysis?: AiAnalysis | null;
  fix_notified_at?: string | null;
  fix_note?: string;
};

type PatchStatus = { enabled: boolean; ready: boolean; problems: string[]; sandbox: string; max_rounds: number };

const COPY: Record<PipelineStage, { eyebrow: string; title: string; text: string }> = {
  "ai-fixing": {
    eyebrow: "DEBUG LABORATORY / AI FIXING",
    title: "AI Fixing",
    text: "Proposed code patches, written against the real repository files. Nothing is applied here.",
  },
  testing: {
    eyebrow: "DEBUG LABORATORY / TESTING",
    title: "Testing",
    text: "Each patch is applied in a throw-away copy of your repo and your test command is run. If tests fail, the AI repairs the patch and retries.",
  },
  verification: {
    eyebrow: "DEBUG LABORATORY / VERIFICATION",
    title: "Verification",
    text: "Patches whose tests passed. Review the final diff, then mark the bug fixed and announce it in Discord.",
  },
};

async function download(path: string, name: string) {
  const text = await fetch(
    `${(import.meta.env.VITE_BUG_API_URL || "http://127.0.0.1:8765").replace(/\/$/, "")}${path}`,
    import.meta.env.VITE_BUG_API_TOKEN
      ? { headers: { Authorization: `Bearer ${import.meta.env.VITE_BUG_API_TOKEN}` } }
      : undefined,
  ).then((response) => {
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.text();
  });
  const url = URL.createObjectURL(new Blob([text], { type: "text/x-diff" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

const hasPatch = (bug: PipelineBug) => (bug.ai_analysis?.patches?.length ?? 0) > 0;
const vStatus = (bug: PipelineBug) => bug.ai_analysis?.verification?.status ?? "";

function tone(status: string) {
  if (status === "verified") return "success";
  if (status === "failed") return "danger";
  if (status === "running") return "info";
  if (status === "skipped") return "warning";
  return "neutral";
}

export default function DebugPipeline({ stage }: { stage: PipelineStage }) {
  const [bugs, setBugs] = useState<PipelineBug[]>([]);
  const [patchStatus, setPatchStatus] = useState<PatchStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState<number | null>(null);
  const [notice, setNotice] = useState("");
  const [notes, setNotes] = useState<Record<number, string>>({});

  const load = useCallback(async () => {
    try {
      const [list, status] = await Promise.all([
        debuggerRequest<{ items: PipelineBug[] }>("/api/bugs?limit=200"),
        debuggerRequest<{ patch_verification: PatchStatus }>("/api/ai/status"),
      ]);
      setBugs(list.items);
      setPatchStatus(status.patch_verification);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not reach the agency API.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setLoading(true);
    setNotice("");
    void load();
  }, [load, stage]);

  const busyServer = bugs.some(
    (bug) => vStatus(bug) === "running" || bug.ai_status === "Analyzing" || bug.ai_status === "Pending",
  );
  useEffect(() => {
    const timer = window.setInterval(() => void load(), busyServer ? 3000 : 10000);
    return () => window.clearInterval(timer);
  }, [busyServer, load]);

  const act = async (id: number, path: string, init: RequestInit, ok: string) => {
    setBusyId(id);
    setNotice("");
    try {
      await debuggerRequest(path, init);
      setNotice(ok);
      await load();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "That action failed.");
    } finally {
      setBusyId(null);
    }
  };

  const analysed = useMemo(() => bugs.filter((bug) => bug.status !== "Resolved" && bug.ai_status && bug.ai_status !== "Not started"), [bugs]);
  const withPatch = useMemo(() => analysed.filter(hasPatch), [analysed]);
  const verified = useMemo(() => bugs.filter((bug) => vStatus(bug) === "verified"), [bugs]);
  const copy = COPY[stage];

  return (
    <div className="bugops dbg-page">
      <div className="bugops-heading">
        <div>
          <span className="bugops-eyebrow">{copy.eyebrow}</span>
          <h2>{copy.title}</h2>
          <p>{copy.text}</p>
        </div>
        <button className="bugops-refresh" type="button" onClick={() => void load()}>
          <RefreshCw size={15} /> Refresh
        </button>
      </div>

      {error && (
        <div className="bugops-error">
          <AlertCircle size={17} />
          <div>
            <strong>Could not load</strong>
            <p>{error}</p>
          </div>
        </div>
      )}
      {notice && (
        <p className="dbg-check info">
          <AlertCircle size={14} /> {notice}
        </p>
      )}

      {stage === "testing" && patchStatus && !patchStatus.ready && (
        <div className="bugops-error">
          <AlertCircle size={17} />
          <div>
            <strong>{patchStatus.enabled ? "Testing is not ready" : "Testing is turned off"}</strong>
            {!patchStatus.enabled && <p>Set PATCH_VERIFY_ENABLED=true in services/api/.env, then restart the backend.</p>}
            {patchStatus.problems.map((problem) => (
              <p key={problem}>{problem}</p>
            ))}
          </div>
        </div>
      )}

      {loading ? (
        <p className="dbg-empty">
          <LoaderCircle size={18} className="dbg-spin" /> Loading...
        </p>
      ) : (
        <>
          {stage === "ai-fixing" && (
            <>
              {analysed.length === 0 && <p className="dbg-empty">No analysed reports yet. Patch writes fixes after its diagnosis.</p>}
              {analysed.map((bug) => {
                const patches = bug.ai_analysis?.patches ?? [];
                const todos = bug.ai_analysis?.todo_list ?? [];
                const working = bug.ai_status === "Analyzing" || bug.ai_status === "Pending";
                return (
                  <section className="dbg-panel" key={bug.id}>
                    <div className="dbg-panel-head">
                      <strong>
                        <Wrench size={15} /> #{bug.id} · {bug.title}
                      </strong>
                      <span className={`dbg-pill dbg-${working ? "info" : bug.ai_status === "Failed" ? "danger" : patches.length ? "success" : "neutral"}`}>
                        {working ? "AI working" : bug.ai_status === "Failed" ? "Failed" : patches.length ? `${patches.length} patch${patches.length === 1 ? "" : "es"}` : "No patch"}
                      </span>
                    </div>
                    {bug.ai_status === "Failed" && <p className="dbg-check bad"><AlertCircle size={14} /> {bug.ai_error || "AI analysis failed."}</p>}
                    {!patches.length && !working && bug.ai_status !== "Failed" && (
                      <p className="dbg-muted dbg-line">
                        The AI could not build a patch that matches the repository files. Run the Debugger in Root Cause, then run AI fixing again.
                      </p>
                    )}
                    {patches.map((patch, index) => (
                      <details className="dbg-evidence" key={`${patch.path}-${index}`} open={index === 0}>
                        <summary><code className="dbg-path">{patch.path}</code></summary>
                        {patch.explanation && <p>{patch.explanation}</p>}
                        <pre>{patch.diff || ""}</pre>
                      </details>
                    ))}
                    {todos.length > 0 && (
                      <details className="dbg-evidence">
                        <summary>To-do list ({todos.length})</summary>
                        <ol>
                          {todos.map((todo, index) => (
                            <li key={index}>{todo.priority ? `[${todo.priority}] ` : ""}{todo.title}</li>
                          ))}
                        </ol>
                      </details>
                    )}
                    <div className="dbg-card-actions">
                      <button className="dbg-primary" type="button" disabled={working || busyId === bug.id}
                        onClick={() => void act(bug.id, `/api/bugs/${bug.id}/reanalyze`, { method: "POST" }, `AI fixing restarted for #${bug.id}.`)}>
                        {working || busyId === bug.id ? <LoaderCircle size={15} className="dbg-spin" /> : <Wrench size={15} />} {patches.length ? "Run AI fixing again" : "Run AI fixing"}
                      </button>
                      {patches.length > 0 && (
                        <button className="dbg-ghost" type="button" onClick={() => void download(`/api/bugs/${bug.id}/patch`, `bug-${bug.id}.patch`).catch((e) => setNotice(String(e)))}>
                          <Download size={13} /> Download .patch
                        </button>
                      )}
                    </div>
                  </section>
                );
              })}
            </>
          )}

          {stage === "testing" && (
            <>
              {withPatch.length === 0 && <p className="dbg-empty">No patches to test yet. They appear after AI Fixing.</p>}
              {withPatch.map((bug) => {
                const v = bug.ai_analysis?.verification;
                const status = v?.status ?? "";
                const running = status === "running" || busyId === bug.id;
                return (
                  <section className="dbg-panel" key={bug.id}>
                    <div className="dbg-panel-head">
                      <strong>
                        <FlaskConical size={15} /> #{bug.id} · {bug.title}
                      </strong>
                      <span className={`dbg-pill dbg-${tone(status)}`}>
                        {running ? "Testing" : status === "verified" ? "Tests passed" : status === "failed" ? "Tests failed" : status === "skipped" ? "Skipped" : "Not tested"}
                      </span>
                    </div>
                    {v?.reason && <p className={`dbg-check ${status === "verified" ? "ok" : status === "running" ? "info" : "bad"}`}>{v.reason}</p>}
                    {v?.command && <p className="dbg-muted dbg-line">Command: <code>{v.command}</code> · {v.rounds?.length ?? 0}/{patchStatus?.max_rounds ?? "?"} rounds{v.baseline ? ` · before the patch: ${v.baseline.exit_code === 0 ? "tests passed" : "tests failing"}` : ""}</p>}
                    {(v?.rounds ?? []).map((round) => (
                      <details className="dbg-evidence" key={round.round}>
                        <summary>
                          Round {round.round} ({round.source === "repair" ? "AI repair" : "first patch"}) ·{" "}
                          {round.exit_code === 0 ? "passed" : round.timed_out ? "timed out" : round.exit_code === null ? "could not apply" : `exit ${round.exit_code}`}
                        </summary>
                        <pre>{round.output_tail || "(no output)"}</pre>
                      </details>
                    ))}
                    <div className="dbg-card-actions">
                      <button className="dbg-primary" type="button" disabled={running || !patchStatus?.ready}
                        onClick={() => void act(bug.id, `/api/bugs/${bug.id}/verify`, { method: "POST" }, `Testing started for #${bug.id}.`)}>
                        {running ? <LoaderCircle size={15} className="dbg-spin" /> : <Play size={15} />} {v ? "Run tests again" : "Run tests"}
                      </button>
                    </div>
                  </section>
                );
              })}
              {analysed.length > withPatch.length && (
                <p className="dbg-muted dbg-line">{analysed.length - withPatch.length} analysed report(s) have no patch, so there is nothing to test.</p>
              )}
            </>
          )}

          {stage === "verification" && (
            <>
              {verified.length === 0 && <p className="dbg-empty">Nothing verified yet. A patch lands here once its tests pass.</p>}
              {verified.map((bug) => {
                const v = bug.ai_analysis!.verification!;
                const announced = Boolean(bug.fix_notified_at) && bug.status === "Resolved";
                return (
                  <section className="dbg-panel" key={bug.id}>
                    <div className="dbg-panel-head">
                      <strong>
                        <ShieldCheck size={15} /> #{bug.id} · {bug.title}
                      </strong>
                      <span className={`dbg-pill dbg-${announced ? "success" : "warning"}`}>{announced ? "Fixed & announced" : "Ready to ship"}</span>
                    </div>
                    <p className="dbg-check ok"><CheckCircle2 size={14} /> {v.reason || "Tests passed."}</p>
                    <p className="dbg-muted dbg-line">
                      {v.fix_demonstrated ? "Fix demonstrated: tests failed before the patch and pass now." : "No regression: tests pass, but they did not fail before the patch."}
                      {v.branch ? <> Local branch <code>{v.branch}</code>{v.commit ? <> @ <code>{v.commit.slice(0, 8)}</code></> : null}.</> : null}
                      {v.ran_at ? ` Verified ${formatWhen(v.ran_at)}.` : ""}
                    </p>
                    {(v.files_changed ?? []).length > 0 && (
                      <div className="dbg-chips">{v.files_changed!.map((file) => <code key={file}>{file}</code>)}</div>
                    )}
                    {v.diff && (
                      <details className="dbg-evidence">
                        <summary>Final tested diff</summary>
                        <pre>{v.diff}</pre>
                      </details>
                    )}
                    <div className="dbg-card-actions">
                      <button className="dbg-ghost" type="button" onClick={() => void download(`/api/bugs/${bug.id}/patch`, `bug-${bug.id}.patch`).catch((e) => setNotice(String(e)))}>
                        <Download size={13} /> Download .patch
                      </button>
                      {!announced && (
                        <>
                          <input className="dbg-note" placeholder="Optional note for the reporter" maxLength={1000}
                            value={notes[bug.id] ?? ""} onChange={(event) => setNotes((cur) => ({ ...cur, [bug.id]: event.target.value }))} />
                          <button className="dbg-primary" type="button" disabled={busyId === bug.id}
                            onClick={() => void act(bug.id, `/api/bugs/${bug.id}/fixed`, { method: "POST", body: JSON.stringify({ note: notes[bug.id] ?? "" }) }, `#${bug.id} marked fixed and announced in Discord.`)}>
                            {busyId === bug.id ? <LoaderCircle size={15} className="dbg-spin" /> : <CheckCircle2 size={15} />} Mark fixed & announce
                          </button>
                        </>
                      )}
                    </div>
                  </section>
                );
              })}
              {bugs.some((bug) => vStatus(bug) === "failed") && (
                <p className="dbg-muted dbg-line">
                  {bugs.filter((bug) => vStatus(bug) === "failed").length} patch(es) failed their tests. See Testing for the output.
                </p>
              )}
            </>
          )}
        </>
      )}
    </div>
  );
}
