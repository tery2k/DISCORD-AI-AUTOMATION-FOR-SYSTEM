// Shared types + fetch helpers for the Debugger AI employee (read-only code investigation).

export type DebugEvidence = { path: string; line?: number; snippet?: string; why?: string };

export type DebugResearch = {
  status: "exists" | "partial" | "missing" | "unclear";
  summary: string;
  evidence: DebugEvidence[];
  searched_terms: string[];
  files_read: string[];
  not_checked: string[];
  notes: string[];
  steps: number;
  max_steps: number;
  backend: string;
  model: string;
};

export type DebugUnderstanding = {
  summary?: string;
  report_type?: string;
  expected_behavior?: string;
  actual_behavior?: string;
  hypotheses?: Array<{ idea: string; how_to_check?: string }>;
  next_step?: string;
  clarifying_questions?: string[];
} | null;

export type DebugRun = {
  id: number;
  report_id: number | null;
  question: string;
  status: "running" | "completed" | "failed";
  verdict: string;
  verdict_label: string;
  summary: string;
  error: string;
  created_at: string;
  finished_at: string | null;
  result: { understanding: DebugUnderstanding; research: DebugResearch; files_read: string[] } | null;
};

export type DebuggerStatus = {
  ready: boolean;
  problems: string[];
  backend: "local" | "github" | "none";
  repository: string;
  branch: string;
  llm_configured: boolean;
  model: string;
  max_steps: number;
  auto_run?: boolean;
  active_runs: number;
  runs: number;
};

export type RepoCheck = { ok: boolean; backend: string; files: number; error: string };

const API_BASE = (import.meta.env.VITE_BUG_API_URL || "http://127.0.0.1:8765").replace(/\/$/, "");
const API_TOKEN = import.meta.env.VITE_BUG_API_TOKEN || "";

export async function debuggerRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (API_TOKEN) headers.Authorization = `Bearer ${API_TOKEN}`;
  if (init.body) headers["Content-Type"] = "application/json";
  const response = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (!response.ok) {
    let detail = `Request failed (HTTP ${response.status})`;
    try {
      const body = await response.json();
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* keep the HTTP status */
    }
    // FastAPI answers a missing route with exactly "Not Found": the running backend predates the Debugger.
    if (response.status === 404 && detail === "Not Found" && path.startsWith("/api/debugger")) {
      detail =
        "The backend is running an old version without the Debugger. Stop it and start it again from the updated services/api folder (python bot.py).";
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export const startDebuggerRun = (body: { report_id?: number; question?: string }) =>
  debuggerRequest<DebugRun>("/api/debugger/runs", { method: "POST", body: JSON.stringify(body) });

export const verdictTone = (run: Pick<DebugRun, "status" | "verdict">) => {
  if (run.status === "running") return "info";
  if (run.status === "failed") return "danger";
  if (run.verdict === "exists") return "success";
  if (run.verdict === "partial") return "warning";
  return "neutral";
};

export function formatWhen(value?: string | null) {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}
