import { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, ArrowUpRight, Code, LoaderCircle } from "lucide-react";
import { debuggerRequest, startDebuggerRun, type DebugRun } from "./debuggerApi";
import "../styles/debugger.css";

type Props = { reportId: number; aiStatus?: string; onOpenDebugger?: () => void };

/** "Code Investigation" card inside a bug report: starts the Debugger bot for this report (read-only). */
export default function CodeInvestigationCard({ reportId, aiStatus, onOpenDebugger }: Props) {
  const [run, setRun] = useState<DebugRun | null>(null);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");
  const timer = useRef<number | undefined>(undefined);

  const load = useCallback(async () => {
    try {
      const data = await debuggerRequest<{ items: DebugRun[] }>(`/api/debugger/runs?report_id=${reportId}&limit=1`);
      setRun(data.items[0] ?? null);
    } catch {
      /* the card still works without history */
    }
  }, [reportId]);

  useEffect(() => {
    setRun(null);
    setError("");
    void load();
  }, [load]);

  // Patch just finished analysing: the Debugger starts by itself, so pick its run up right away.
  useEffect(() => {
    if (aiStatus === "Completed") void load();
  }, [aiStatus, load]);

  useEffect(() => {
    window.clearInterval(timer.current);
    if (run?.status !== "running") return;
    timer.current = window.setInterval(() => void load(), 2500);
    return () => window.clearInterval(timer.current);
  }, [run?.status, load]);

  const start = async () => {
    setStarting(true);
    setError("");
    try {
      setRun(await startDebuggerRun({ report_id: reportId }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start the Debugger.");
    } finally {
      setStarting(false);
    }
  };

  const running = starting || run?.status === "running";
  const badge = running ? "Investigating" : run?.status === "failed" ? "Failed" : run ? "Done" : "Not started";
  const tone = running ? "info" : run?.status === "failed" ? "danger" : run ? "success" : "neutral";
  const problem = error || (run?.status === "failed" ? run.error : "");

  return (
    <div className="dbg-card">
      <div className="dbg-card-head">
        <strong>
          <Code size={15} /> Code Investigation
        </strong>
        <span className={`dbg-pill dbg-${tone}`}>{badge}</span>
      </div>
      <p className="dbg-card-text">
        Read-only review of the connected GitHub repository. Nothing is changed, committed or pushed. Starts
        automatically after the AI diagnosis finishes.
      </p>
      {problem && (
        <p className="dbg-card-error">
          <AlertCircle size={14} /> {problem}
        </p>
      )}
      {run?.status === "completed" && (
        <p className="dbg-card-result">
          <span className={`dbg-pill dbg-${run.verdict === "exists" ? "success" : run.verdict === "partial" ? "warning" : "neutral"}`}>
            {run.verdict_label}
          </span>{" "}
          {run.summary}
        </p>
      )}
      <div className="dbg-card-actions">
        <button type="button" className="dbg-primary" onClick={() => void start()} disabled={running}>
          {running ? <LoaderCircle size={15} className="dbg-spin" /> : <Code size={15} />}{" "}
          {running ? "Investigating..." : run ? "Investigate again" : "Investigate code"}
        </button>
        {onOpenDebugger && (
          <button type="button" className="dbg-link" onClick={onOpenDebugger}>
            Open Debugger tab <ArrowUpRight size={13} />
          </button>
        )}
      </div>
    </div>
  );
}
