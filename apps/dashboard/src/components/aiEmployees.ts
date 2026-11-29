// Derives the "AI Employees" panel rows from data the backend already returns for a bug report.
// Nothing here calls the API or starts any work: Debugger, Sentinel and Orbit are views of Patch's
// source investigation, the existing patch-verification result and the report's own status.

export type EmployeeTone = "green" | "blue" | "amber" | "red" | "gray";
export type EmployeeId = "patch" | "debugger" | "sentinel" | "orbit";

export type EmployeeRow = {
  id: EmployeeId;
  name: string;
  status: string;
  tone: EmployeeTone;
  description: string;
};

export type EmployeeInput = {
  aiStatus?: string;
  reportStatus?: string;
  analysis?: {
    category?: string;
    repository_files_inspected?: string[];
    verification?: { status?: string } | null;
  } | null;
};

export function deriveEmployees(input: EmployeeInput): EmployeeRow[] {
  const aiStatus = input.aiStatus || "Not started";
  const analysis = input.analysis || null;
  const category = (analysis?.category || "").trim().toLowerCase();
  const filesInspected = analysis?.repository_files_inspected?.length ?? 0;
  const verification = analysis?.verification?.status || "";

  const patchStatus: Record<string, [string, EmployeeTone]> = {
    Pending: ["Queued", "amber"],
    Analyzing: ["Analyzing", "green"],
    Completed: ["Done", "green"],
    Failed: ["Failed", "red"],
  };
  const [patchLabel, patchTone] = patchStatus[aiStatus] ?? ["Waiting", "gray"];

  let debuggerStatus: [string, EmployeeTone] = ["Waiting", "gray"];
  let debuggerText = "Examines relevant source code if repository access is available.";
  if (aiStatus === "Analyzing") {
    debuggerStatus = ["Investigating", "blue"];
  } else if (aiStatus === "Completed") {
    if (filesInspected > 0) {
      debuggerStatus = ["Done", "green"];
      debuggerText = `Examined ${filesInspected} relevant source file${filesInspected === 1 ? "" : "s"}.`;
    } else {
      debuggerStatus = ["No repo access", "gray"];
    }
  }

  const sentinelStatus: Record<string, [string, EmployeeTone]> = {
    running: ["Validating", "blue"],
    verified: ["Verified", "green"],
    failed: ["Failed", "red"],
    skipped: ["Skipped", "gray"],
  };
  const [sentinelLabel, sentinelTone] = sentinelStatus[verification] ?? ["Waiting", "gray"];

  const orbitStatus: Record<string, [string, EmployeeTone]> = {
    Reviewing: ["Tracking", "blue"],
    "In Progress": ["Tracking", "blue"],
    Resolved: ["Done", "green"],
  };
  const [orbitLabel, orbitTone] = orbitStatus[input.reportStatus || ""] ?? ["Waiting", "gray"];

  return [
    {
      id: "patch",
      name: "Patch",
      status: patchLabel,
      tone: patchTone,
      description: category
        ? `Identifies the problem as a possible ${category} issue.`
        : "Identifies the problem and drafts a preliminary diagnosis.",
    },
    { id: "debugger", name: "Debugger", status: debuggerStatus[0], tone: debuggerStatus[1], description: debuggerText },
    {
      id: "sentinel",
      name: "Sentinel",
      status: sentinelLabel,
      tone: sentinelTone,
      description: "Will validate the proposed solution after a fix is prepared.",
    },
    {
      id: "orbit",
      name: "Orbit",
      status: orbitLabel,
      tone: orbitTone,
      description: "Tracks the task and its progress.",
    },
  ];
}
