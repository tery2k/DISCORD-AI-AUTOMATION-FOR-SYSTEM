// Types and pure helpers for the Code Investigation (Debugger) panel.
// No React and no network here, so the logic can be unit-tested with `node --test`.

export type InvestigationLocation = {
  path: string;
  start_line: number;
  end_line: number;
  symbol?: string;
  snippet?: string;
  why?: string;
  verified?: boolean;
  occurrences?: number;
};

export type InvestigationCause = {
  title: string;
  explanation: string;
  certainty: "probable" | "hypothesis" | string;
  locations: InvestigationLocation[];
  unverified_paths?: string[];
};

export type InvestigationOutcome = "findings" | "no_findings" | "insufficient_report" | string;

export type InvestigationResult = {
  outcome: InvestigationOutcome;
  summary: string;
  confidence: number;
  confidence_level?: "low" | "medium" | "high" | string;
  confidence_explanation?: string;
  causes: InvestigationCause[];
  files_inspected?: string[];
  searched_terms?: string[];
  uncertainty?: string[];
  missing_information?: string[];
  limitations?: string[];
  steps?: number;
  max_steps?: number;
  repository?: string;
  branch?: string;
  model?: string;
  generated_at?: string;
  read_only?: boolean;
};

export type InvestigationReadiness = {
  ready: boolean;
  problems: string[];
  auto_on_select: boolean;
  repository?: string;
  branch?: string;
};

export type InvestigationPhase =
  | "not_started"
  | "running"
  | "failed"
  | "insufficient"
  | "no_findings"
  | "findings";

export function getPhase(status: string | undefined, result: InvestigationResult | null | undefined): InvestigationPhase {
  if (status === "Running") return "running";
  if (status === "Failed") return "failed";
  if (status === "Completed" && result) {
    if (result.outcome === "insufficient_report") return "insufficient";
    if (result.outcome === "findings" && result.causes?.length) return "findings";
    return "no_findings";
  }
  return "not_started";
}

/** "src/auth.py:5-6", or "src/auth.py:5" for a single line. */
export function formatLocation(loc: Pick<InvestigationLocation, "path" | "start_line" | "end_line">): string {
  if (!loc.start_line) return loc.path;
  return loc.end_line && loc.end_line !== loc.start_line
    ? `${loc.path}:${loc.start_line}-${loc.end_line}`
    : `${loc.path}:${loc.start_line}`;
}

export function confidenceLevel(value: number): "low" | "medium" | "high" {
  const n = Number.isFinite(value) ? value : 0;
  return n >= 70 ? "high" : n >= 35 ? "medium" : "low";
}

export function clampConfidence(value: unknown): number {
  const n = Number(value);
  return Number.isFinite(n) ? Math.max(0, Math.min(100, Math.round(n))) : 0;
}

/** A cause counts as backed by code only when at least one quoted location was verified by the backend. */
export function isCodeBacked(cause: InvestigationCause): boolean {
  return cause.certainty === "probable" && (cause.locations || []).some((l) => l.verified !== false);
}

export function causeLabel(cause: InvestigationCause): string {
  return isCodeBacked(cause) ? "Likely cause: code verified" : "Hypothesis: not verified in code";
}

export function phaseLabel(phase: InvestigationPhase): string {
  return {
    not_started: "Not started",
    running: "Investigating",
    failed: "Failed",
    insufficient: "Needs more info",
    no_findings: "No findings",
    findings: "Completed",
  }[phase];
}

/**
 * Auto-start only for a report that was never investigated, only when the backend says it can run
 * and auto-start is on, and only once per report per page session (a failure never retries by itself).
 */
export function shouldAutoStart(input: {
  status?: string;
  readiness: InvestigationReadiness | null;
  alreadyTried: boolean;
}): boolean {
  const { status, readiness, alreadyTried } = input;
  return !alreadyTried && (status || "Not started") === "Not started" && !!readiness?.ready && !!readiness.auto_on_select;
}
