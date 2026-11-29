import { useCallback, useEffect, useMemo, useState } from "react";
import IsometricWorld, { type WorldCamera } from "./components/world/IsometricWorld";
import { STATIONS, gridToScreen } from "./components/world/officeScene";
import BugOperations from "./components/BugOperations";
import SparkOperations from "./components/SparkOperations";
import DebuggerOperations from "./components/DebuggerOperations";
import PatchOperations from "./components/PatchOperations";
import DiscordReports, { type AgencyReporting } from "./components/DiscordReports";
import EmployeeTasks from "./components/EmployeeTasks";
import ActivityMonitor from "./components/ActivityMonitor";
import {
  Activity,
  Bug,
  Lightbulb,
  Rocket,
  MessageCircle,
  Settings,
  Bot,
  Code,
  Users,
  Terminal,
  ChevronRight,
  Zap,
  X,
  UserRound,
  ShieldCheck,
  ClipboardList,
  Database,
  Wifi,
  WifiOff,
  Eye,
  EyeOff,
  Send,
  ListChecks,
} from "lucide-react";
import "./App.css";
import "./styles/isometric-world.css";
import "./styles/employee-profiles.css";
import "./styles/command-center-live.css";
import "./styles/hq-stage.css";

type DepartmentId = "command" | "bugs" | "patch" | "debugger" | "ideas" | "launch" | "community";

type EmployeeProfile = {
  id: DepartmentId;
  name: string;
  title: string;
  department: string;
  code: string;
  status: string;
  color: string;
  description: string;
  responsibilities: string[];
};

const employees: EmployeeProfile[] = [
  {
    id: "command",
    name: "Pixel",
    title: "Agency Director",
    department: "Command Center",
    code: "PX-00",
    status: "NOT CONFIGURED",
    color: "gold",
    description: "Coordinates agency operations and provides a central overview of department activity.",
    responsibilities: [
      "Monitor department activity",
      "Coordinate internal workflows",
      "Surface important agency updates",
    ],
  },
  {
    id: "bugs",
    name: "Patch",
    title: "Bug Intelligence Analyst",
    department: "Bug Laboratory",
    code: "PX-01",
    status: "NOT CONFIGURED",
    color: "coral",
    description: "Will organize incoming bug reports and help the development team understand recurring issues.",
    responsibilities: [
      "Collect and categorize bug reports",
      "Identify duplicate or related reports",
      "Summarize severity and affected users",
    ],
  },
  {
    id: "debugger",
    name: "Debugger",
    title: "Code Investigator",
    department: "Debug Lab",
    code: "PX-05",
    status: "NOT CONFIGURED",
    color: "teal",
    description: "Searches and reads the connected repository to show where a bug or feature lives. Read-only: it never edits, commits or pushes code.",
    responsibilities: [
      "Answer questions about where things live in the code",
      "Investigate bug reports against the real source files",
      "Show verified code excerpts as evidence",
      "Explain repository connection problems in plain language",
    ],
  },
  {
    id: "ideas",
    name: "Spark",
    title: "Idea Researcher",
    department: "Innovation Lab",
    code: "PX-02",
    status: "NOT CONFIGURED",
    color: "purple",
    description: "Collects feature suggestions from Discord, evaluates and ranks them, and recommends the strongest ideas.",
    responsibilities: [
      "Collect product suggestions",
      "Group similar ideas",
      "Score value, feasibility, impact, and complexity",
      "Send ranked recommendations to Discord",
    ],
  },
  {
    id: "launch",
    name: "Orbit",
    title: "Release Manager",
    department: "Launch Center",
    code: "PX-03",
    status: "NOT CONFIGURED",
    color: "blue",
    description: "Will help prepare release information and draft community announcements for review.",
    responsibilities: [
      "Prepare release-note drafts",
      "Draft Discord announcements",
      "Request approval before sensitive announcements",
    ],
  },
  {
    id: "community",
    name: "Echo",
    title: "Community Manager",
    department: "Community Lounge",
    code: "PX-04",
    status: "NOT CONFIGURED",
    color: "mint",
    description: "Will help answer common community questions using approved project information and escalate uncertain cases.",
    responsibilities: [
      "Answer frequently asked questions",
      "Use approved documentation and known issues",
      "Escalate questions it cannot confidently answer",
    ],
  },
];

const departments = [
  {
    id: "command",
    name: "Command Center",
    role: "Agency Headquarters",
    icon: Settings,
    status: "ONLINE",
    color: "gold",
    description: "Your agency overview and central operations.",
  },
  {
    id: "bugs",
    name: "Bug Laboratory",
    role: "Bug Intelligence",
    icon: Bug,
    status: "STANDBY",
    color: "coral",
    description: "Collect, classify, and investigate community bug reports.",
  },
  {
    id: "patch",
    name: "Patch Analyzer",
    role: "Initial Diagnosis",
    icon: Bot,
    status: "STANDBY",
    color: "coral",
    description: "Patch auto-diagnoses every new bug report: category, severity, root cause, missing info.",
  },
  {
    id: "debugger",
    name: "Debug Lab",
    role: "Code Investigation",
    icon: Code,
    status: "STANDBY",
    color: "teal",
    description: "Ask the Debugger AI where things live in the code and investigate bugs. Read-only.",
  },
  {
    id: "ideas",
    name: "Innovation Lab",
    role: "Idea Intelligence",
    icon: Lightbulb,
    status: "STANDBY",
    color: "purple",
    description: "Organize suggestions and discover popular ideas.",
  },
  {
    id: "launch",
    name: "Launch Center",
    role: "Release Manager",
    icon: Rocket,
    status: "STANDBY",
    color: "blue",
    description: "Prepare release notes and community announcements.",
  },
  {
    id: "community",
    name: "Community Lounge",
    role: "Community Agent",
    icon: MessageCircle,
    status: "STANDBY",
    color: "mint",
    description: "Support members and escalate unresolved questions.",
  },
];

type AgencyOverview = {
  service: string;
  discord_connected: boolean;
  patch_active: boolean | null;
  spark_active?: boolean | null;
  debugger_active?: boolean | null;
  configured_agents: number | null;
  total_agent_slots: number;
  llm_configured: boolean | null;
  github_configured: boolean | null;
  active_analyses: number | null;
  reports: {
    total: number;
    new: number;
    in_progress: number;
    resolved: number;
    high_or_critical: number;
  };
  reporting?: AgencyReporting;
  recent_reports: Array<{
    id: number;
    title: string;
    status: string;
    severity: string;
    created_at: string;
    ai_status: string;
    message_url?: string;
  }>;
  generated_at: string;
};

/** Height (grid units) above a desk where its live badge floats. Tweak to taste. */
const BADGE_Z = 112;

const API_BASE = (import.meta.env.VITE_BUG_API_URL || "http://127.0.0.1:8765").replace(/\/$/, "");
const API_TOKEN = import.meta.env.VITE_BUG_API_TOKEN || "";

function apiHeaders() {
  return API_TOKEN
    ? { Accept: "application/json", Authorization: `Bearer ${API_TOKEN}` }
    : { Accept: "application/json" };
}

function agentOnline(name: string, overview: AgencyOverview | null): boolean | null {
  if (!overview) return null;
  if (name === "Patch") return overview.patch_active;
  if (name === "Spark") return overview.spark_active ?? null;
  if (name === "Debugger") return overview.debugger_active ?? null;
  return null;
}

function App() {
  const [active, setActive] = useState("command");
  const [selectedEmployee, setSelectedEmployee] = useState<EmployeeProfile | null>(null);
  const [overview, setOverview] = useState<AgencyOverview | null>(null);
  const [overviewError, setOverviewError] = useState("");
  const [overviewLoading, setOverviewLoading] = useState(true);
  const [lastOverviewUpdate, setLastOverviewUpdate] = useState<Date | null>(null);
  const [compact, setCompact] = useState(() => window.matchMedia("(max-width: 900px)").matches);
  const [hudOn, setHudOn] = useState(() => !window.matchMedia("(max-width: 900px)").matches);
  const [reportsOpen, setReportsOpen] = useState(false);
  const [camera, setCamera] = useState<WorldCamera | null>(null);

  const loadOverview = useCallback(async () => {
    try {
      const response = await fetch(`${API_BASE}/api/agency/overview`, { headers: apiHeaders() });
      if (!response.ok) throw new Error(`Agency API returned HTTP ${response.status}`);
      const data = (await response.json()) as AgencyOverview;
      setOverview(data);
      setOverviewError("");
      setLastOverviewUpdate(new Date());
    } catch (error) {
      setOverviewError(error instanceof Error ? error.message : "Could not connect to the agency API.");
    } finally {
      setOverviewLoading(false);
    }
  }, []);

  useEffect(() => {
    let mounted = true;
    const tick = () => { if (mounted) void loadOverview(); };
    tick();
    const timer = window.setInterval(tick, 5000);
    return () => {
      mounted = false;
      window.clearInterval(timer);
    };
  }, [loadOverview]);

  const selected =
    departments.find((item) => item.id === active) ?? departments[0];

  const selectDepartment = (id: string) => {
    setActive(id);
  };

  const openEmployee = (id: string) => {
    const employee = employees.find((item) => item.id === id);
    if (!employee) return;

    setActive(id);
    setSelectedEmployee({
      ...employee,
      status: agentOnline(employee.name, overview) === true ? "ONLINE"
        : agentOnline(employee.name, overview) === null ? "UNKNOWN" : employee.status,
    });
  };

  const Icon = selected.icon;
  const isBugOperationsView = active === "bugs" || active === "storage";
  const isSparkView = active === "ideas";
  const isDebuggerView = active === "debugger";
  const isPatchView = active === "patch";
  const isTasksView = active === "tasks";
  const isActivityView = active === "activity";
  const isHq = !isBugOperationsView && !isSparkView && !isDebuggerView && !isPatchView && !isTasksView && !isActivityView;

  // Keep the office clear of the slim toolbar (and of the HUD dock when it is on).
  const insets = useMemo(
    () => (compact ? { top: 8, right: 0, bottom: 8, left: 0 } : { top: 56, right: 0, bottom: hudOn ? 44 : 12, left: 0 }),
    [compact, hudOn],
  );

  useEffect(() => {
    const query = window.matchMedia("(max-width: 900px)");
    const update = () => setCompact(query.matches);
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    if (!isHq) return;
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName)) return;
      if (event.key === "Escape") setReportsOpen(false);
      if (event.key.toLowerCase() === "h" && !event.metaKey && !event.ctrlKey) setHudOn((v) => !v);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [isHq]);

  const readyToSend =
    (overview?.reporting?.patch?.ready_to_send ?? 0) + (overview?.reporting?.spark?.ready_to_send ?? 0);

  const deskBadge = (id: string): { text: string; tone: string } => {
    if (id === "command")
      return overview
        ? { text: `${overview.configured_agents ?? "?"}/${overview.total_agent_slots} CONFIGURED`, tone: "gold" }
        : { text: "API OFFLINE", tone: "off" };
    if (id === "bugs")
      return overview
        ? { text: `${overview.reports.new} NEW BUGS`, tone: overview.reports.new > 0 ? "coral" : "idle" }
        : { text: "-- BUGS", tone: "off" };
    if (id === "ideas") {
      const pending = overview?.reporting?.spark?.pending_suggestions;
      return overview
        ? { text: `${pending ?? 0} IDEAS`, tone: (pending ?? 0) > 0 ? "purple" : "idle" }
        : { text: "-- IDEAS", tone: "off" };
    }
    return { text: "STANDBY", tone: "off" };
  };

  return (
    <main className="agency">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-icon">TM</div>
          <div>
            <strong>TASKMATE STUDIO</strong>
            <span>COMMUNITY OPERATIONS</span>
          </div>
        </div>

        <div className="sidebar-label">HEADQUARTERS</div>

        <nav className="navigation">
          <button
            className={`nav-item ${active === "command" ? "active" : ""}`}
            onClick={() => selectDepartment("command")}
          >
            <Settings size={18} />
            <span>Command Center</span>
            <ChevronRight size={15} className="nav-arrow" />
          </button>
          <button className={`nav-item ${active === "activity" ? "active" : ""}`} onClick={() => selectDepartment("activity")}>
            <Activity size={18} /><span>Activity Monitor</span><ChevronRight size={15} className="nav-arrow" />
          </button>
          <button className={`nav-item ${active === "tasks" ? "active" : ""}`} onClick={() => selectDepartment("tasks")}>
            <ListChecks size={18} /><span>Agent Tasks</span><ChevronRight size={15} className="nav-arrow" />
          </button>
          <div className="sidebar-label">AI AGENTS</div>
          <button className={`nav-item ${active === "patch" ? "active" : ""}`} onClick={() => selectDepartment("patch")}>
            <Bot size={18} /><span>Patch Analyzer</span><ChevronRight size={15} className="nav-arrow" />
          </button>
        </nav>

        <div className="sidebar-bottom">
          <div className="connection">
            <span className="online-dot" />
            LOCAL ENVIRONMENT
          </div>
          <span className="version">TASKMATE STUDIO v0.1.0</span>
        </div>
      </aside>

      <section className={`main-content ${isHq ? "hq-mode" : ""}`}>
        {isBugOperationsView ? (
          <>
            <header className="topbar">
              <div>
                <span className="eyebrow">
                  AGENCY MANAGEMENT / {active === "bugs" ? "BUG INTELLIGENCE" : "DATABASE"}
                </span>
                <h1>{active === "bugs" ? "Bug Laboratory." : "Database / Storage."}</h1>
              </div>
              <div className="topbar-status">
                <span className="online-dot" />
                LOCAL API
              </div>
            </header>
            <BugOperations view={active === "bugs" ? "bugs" : "storage"} onOpenDebugger={() => selectDepartment("debugger")} />
          </>
        ) : isPatchView ? (
          <>
            <header className="topbar">
              <div><span className="eyebrow">AGENCY MANAGEMENT / INITIAL DIAGNOSIS</span><h1>Patch Analyzer.</h1></div>
              <div className="topbar-status"><span className="online-dot" /> LOCAL API</div>
            </header>
            <PatchOperations />
          </>
        ) : isDebuggerView ? (
          <>
            <header className="topbar">
              <div>
                <span className="eyebrow">AGENCY MANAGEMENT / CODE INVESTIGATION</span>
                <h1>Debug Lab.</h1>
              </div>
              <div className="topbar-status">
                <span className="online-dot" />
                LOCAL API
              </div>
            </header>
            <DebuggerOperations />
          </>
        ) : isSparkView ? (
          <>
            <header className="topbar">
              <div><span className="eyebrow">AGENCY MANAGEMENT / INNOVATION</span><h1>Innovation Lab.</h1></div>
              <div className="topbar-status"><span className="online-dot" /> LOCAL API</div>
            </header>
            <SparkOperations />
          </>
        ) : isTasksView ? (
          <><header className="topbar"><div><span className="eyebrow">AGENCY MANAGEMENT / ORCHESTRATION</span><h1>Agent Tasks.</h1></div><div className="topbar-status"><span className="online-dot" /> TASK API</div></header><EmployeeTasks /></>
        ) : isActivityView ? (
          <><header className="topbar"><div><span className="eyebrow">AGENCY MANAGEMENT / AUDIT TRAIL</span><h1>Activity Monitor.</h1></div><div className="topbar-status"><span className="online-dot" /> LIVE SNAPSHOT</div></header><ActivityMonitor /></>
        ) : (
          <div className={`hq-stage ${hudOn ? "hud-on" : "hud-off"}`}>
            {/* ---- the office: fills the whole stage ---- */}
            <div className="world world-pixi hq-world">
              <IsometricWorld
                activeDepartment={active}
                onSelect={selectDepartment}
                onEmployeeSelect={openEmployee}
                insets={insets}
                onCamera={setCamera}
              />

              {/* live badges pinned to every desk (always on, even with the HUD hidden) */}
              {camera && (
                <div className="hq-badges" aria-hidden="true">
                  {STATIONS.map((station) => {
                    const point = gridToScreen(station.x0 + station.wx / 2, station.y0 + station.wy / 2, BADGE_Z);
                    const badge = deskBadge(station.id);
                    return (
                      <span
                        key={station.id}
                        className={`hq-badge tone-${badge.tone}`}
                        style={{ left: camera.x + point.x * camera.scale, top: camera.y + point.y * camera.scale }}
                      >
                        {badge.text}
                      </span>
                    );
                  })}
                </div>
              )}
            </div>

            {/* ---- slim toolbar ---- */}
            <header className="hq-top">
              <div className="hq-title">
                <span className="eyebrow">AGENCY MANAGEMENT / OVERVIEW</span>
                <h1>Welcome to Headquarters.</h1>
              </div>
              <div className="hq-top-actions">
                <span className={`hq-live ${overview ? "is-online" : "is-offline"}`} title={overviewError || undefined}>
                  {overview ? <Wifi size={13} /> : <WifiOff size={13} />}
                  {overview ? "LIVE" : overviewLoading ? "CONNECTING" : "OFFLINE"}
                  <small>{lastOverviewUpdate ? lastOverviewUpdate.toLocaleTimeString() : "--:--"}</small>
                </span>
                <button type="button" className="hq-btn" onClick={() => setReportsOpen(true)}>
                  <Send size={13} /> REPORTS
                  {readyToSend > 0 && <b className="hq-btn-count">{readyToSend}</b>}
                </button>
                <button
                  type="button"
                  className="hq-btn"
                  onClick={() => setHudOn((v) => !v)}
                  aria-pressed={hudOn}
                  title="Toggle overview panels (H)"
                >
                  {hudOn ? <EyeOff size={13} /> : <Eye size={13} />} {hudOn ? "HIDE HUD" : "SHOW HUD"}
                </button>
              </div>
            </header>

            {/* ---- overview HUD: small, readable, tucked into the empty corners ---- */}
            {hudOn && (
              <div className="hq-hud">
                <aside className="hq-panel hq-stats" aria-label="Agency stats">
                  <article className="hq-stat">
                    <Activity size={15} />
                    <strong>{overview ? `${overview.configured_agents ?? "?"}/${overview.total_agent_slots}` : "--/3"}</strong>
                    <span>AGENTS</span>
                  </article>
                  <article className="hq-stat">
                    <Bug size={15} />
                    <strong>{overview ? overview.reports.total : "--"}</strong>
                    <span>{overview ? `${overview.reports.new} NEW · ${overview.reports.resolved} DONE` : "BUG REPORTS"}</span>
                  </article>
                  <article className="hq-stat">
                    <Lightbulb size={15} />
                    <strong>{overview ? overview.active_analyses : "--"}</strong>
                    <span>{overview?.llm_configured === true ? "LLM CONFIGURED" : overview?.llm_configured === false ? "LLM NOT CONFIGURED" : "LLM UNKNOWN"}</span>
                  </article>
                  <article className="hq-stat">
                    <Users size={15} />
                    <strong>
                      {overview
                        ? `${Number(overview.discord_connected) + Number(overview.llm_configured === true) + Number(overview.github_configured === true)}/3`
                        : "--/3"}
                    </strong>
                    <span>{overview ? `DISCORD ${overview.discord_connected ? "OK" : "OFF"}` : "LINKS"}</span>
                  </article>
                </aside>

                <aside className="hq-panel hq-log" aria-label="Activity log">
                  <div className="hq-panel-head">
                    <h3><Terminal size={13} /> Activity</h3>
                    <span>RECENT BUGS</span>
                  </div>
                  <div className="hq-log-list">
                    {overview?.recent_reports?.length ? (
                      overview.recent_reports.map((report) => (
                        <div className="hq-log-row" key={report.id}>
                          <span className="hq-log-mark">›</span>
                          <div>
                            <strong>#{report.id} {report.title}</strong>
                            <small>{report.status} · {report.severity} · AI {report.ai_status}</small>
                          </div>
                        </div>
                      ))
                    ) : (
                      <p className="hq-empty">
                        {overviewError ? "Connect the Bug Agent API to see activity." : "No bug-report activity yet."}
                      </p>
                    )}
                  </div>
                </aside>

                <aside className="hq-panel hq-agents" aria-label="AI employees">
                  <div className="hq-panel-head">
                    <h3><Bot size={13} /> AI Employees</h3>
                    <span>CLICK TO OPEN</span>
                  </div>
                  {employees.slice(1).map((employee) => {
                    const online = agentOnline(employee.name, overview);
                    const agentStatus = online === true ? "ONLINE" : online === false ? "OFFLINE" : "UNKNOWN";
                    return (
                      <button className="hq-agent" key={employee.id} onClick={() => openEmployee(employee.id)}>
                        <span className={`hq-dot ${online === true ? "online" : online === false ? "inactive" : "unknown"}`} />
                        <span className="hq-agent-name">
                          <strong>{employee.name}</strong>
                          <small>{employee.title}</small>
                        </span>
                        <em className={online === true ? "online" : online === false ? "inactive" : "unknown"}>{agentStatus}</em>
                      </button>
                    );
                  })}
                </aside>

                <aside className="hq-panel hq-dept" aria-label="Selected department">
                  <div className={`hq-dept-icon ${selected.color}`}>
                    <Icon size={20} />
                  </div>
                  <div className="hq-dept-text">
                    <span className="eyebrow">{selected.role}</span>
                    <h2>{selected.name}</h2>
                    <p>{selected.description}</p>
                  </div>
                  <strong className="hq-dept-status">{selected.status}</strong>
                </aside>
              </div>
            )}

            <div className="hq-hint">
              <Zap size={12} /> SELECT A DESK OR EMPLOYEE · PRESS H TO {hudOn ? "HIDE" : "SHOW"} PANELS
            </div>

            {/* ---- reports drawer (was the big always-open section) ---- */}
            {reportsOpen && (
              <div
                className="hq-drawer-backdrop"
                role="presentation"
                onMouseDown={(event) => {
                  if (event.target === event.currentTarget) setReportsOpen(false);
                }}
              >
                <aside className="hq-drawer" role="dialog" aria-modal="true" aria-label="Discord reports">
                  <button className="hq-drawer-close" aria-label="Close reports" onClick={() => setReportsOpen(false)}>
                    <X size={16} />
                  </button>
                  <DiscordReports
                    reporting={overview?.reporting}
                    online={Boolean(overview)}
                    onChanged={loadOverview}
                    onOpen={(id) => {
                      setReportsOpen(false);
                      selectDepartment(id);
                    }}
                  />
                </aside>
              </div>
            )}
          </div>
        )}
      </section>

      {selectedEmployee && (
        <div
          className="employee-modal-backdrop"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setSelectedEmployee(null);
          }}
        >
          <section
            className="employee-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="employee-profile-title"
          >
            <div className="employee-modal-header">
              <div>
                <span className="eyebrow">EMPLOYEE PROFILE / {selectedEmployee.code}</span>
                <h2 id="employee-profile-title">{selectedEmployee.name}</h2>
              </div>
              <button
                className="employee-modal-close"
                aria-label="Close employee profile"
                onClick={() => setSelectedEmployee(null)}
              >
                <X size={19} />
              </button>
            </div>

            <div className={`employee-profile-identity ${selectedEmployee.color}`}>
              <div className="employee-profile-avatar">
                <UserRound size={30} />
              </div>
              <div>
                <strong>{selectedEmployee.title}</strong>
                <span>{selectedEmployee.department}</span>
              </div>
              <span className="employee-profile-status">{selectedEmployee.status}</span>
            </div>

            <p className="employee-profile-description">
              {selectedEmployee.description}
            </p>

            <div className="employee-profile-section">
              <h3><ClipboardList size={16} /> ASSIGNED RESPONSIBILITIES</h3>
              <ul>
                {selectedEmployee.responsibilities.map((responsibility) => (
                  <li key={responsibility}>{responsibility}</li>
                ))}
              </ul>
            </div>

            <div className="employee-profile-footer">
              <ShieldCheck size={16} />
              <span>{selectedEmployee.status === "ONLINE" ? "Agent is connected and running." : "Agent is not connected yet. Configuration will be available in a later setup step."}</span>
            </div>
          </section>
        </div>
      )}
    </main>
  );
}

export default App;
