import { useCallback, useEffect, useState } from "react";
import IsometricWorld from "./components/world/IsometricWorld";
import BugOperations from "./components/BugOperations";
import SparkOperations from "./components/SparkOperations";
import DiscordReports, { type AgencyReporting } from "./components/DiscordReports";
import {
  Activity,
  Bug,
  Lightbulb,
  Rocket,
  MessageCircle,
  Settings,
  Bot,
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
} from "lucide-react";
import "./App.css";
import "./styles/isometric-world.css";
import "./styles/employee-profiles.css";
import "./styles/command-center-live.css";

type DepartmentId = "command" | "bugs" | "ideas" | "launch" | "community";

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
  patch_active: boolean;
  spark_active?: boolean;
  configured_agents: number;
  total_agent_slots: number;
  llm_configured: boolean;
  github_configured: boolean;
  active_analyses: number;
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

const API_BASE = (import.meta.env.VITE_BUG_API_URL || "http://127.0.0.1:8765").replace(/\/$/, "");
const API_TOKEN = import.meta.env.VITE_BUG_API_TOKEN || "";

function apiHeaders() {
  return API_TOKEN
    ? { Accept: "application/json", Authorization: `Bearer ${API_TOKEN}` }
    : { Accept: "application/json" };
}

function agentOnline(name: string, overview: AgencyOverview | null) {
  if (name === "Patch") return Boolean(overview?.patch_active);
  if (name === "Spark") return Boolean(overview?.spark_active);
  return false;
}

function formatActivityDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Date unavailable" : date.toLocaleString();
}

function App() {
  const [active, setActive] = useState("command");
  const [selectedEmployee, setSelectedEmployee] = useState<EmployeeProfile | null>(null);
  const [overview, setOverview] = useState<AgencyOverview | null>(null);
  const [overviewError, setOverviewError] = useState("");
  const [overviewLoading, setOverviewLoading] = useState(true);
  const [lastOverviewUpdate, setLastOverviewUpdate] = useState<Date | null>(null);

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
      status: agentOnline(employee.name, overview) ? "ONLINE" : employee.status,
    });
  };

  const Icon = selected.icon;
  const isBugOperationsView = active === "bugs" || active === "storage";
  const isSparkView = active === "ideas";

  return (
    <main className="agency">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-icon">PX</div>
          <div>
            <strong>PIXEL AGENCY</strong>
            <span>COMMUNITY OPERATIONS</span>
          </div>
        </div>

        <div className="sidebar-label">HEADQUARTERS</div>

        <nav className="navigation">
          {departments.map((department) => {
            const DepartmentIcon = department.icon;
            return (
              <button
                key={department.id}
                className={`nav-item ${active === department.id ? "active" : ""}`}
                onClick={() => selectDepartment(department.id)}
              >
                <DepartmentIcon size={18} />
                <span>{department.name}</span>
                <ChevronRight size={15} className="nav-arrow" />
              </button>
            );
          })}

          <button
            className={`nav-item ${active === "storage" ? "active" : ""}`}
            onClick={() => selectDepartment("storage")}
          >
            <Database size={18} />
            <span>Database / Storage</span>
            <ChevronRight size={15} className="nav-arrow" />
          </button>
        </nav>

        <div className="sidebar-bottom">
          <div className="connection">
            <span className="online-dot" />
            LOCAL ENVIRONMENT
          </div>
          <span className="version">PIXEL AGENCY v0.1.0</span>
        </div>
      </aside>

      <section className="main-content">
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
            <BugOperations view={active === "bugs" ? "bugs" : "storage"} />
          </>
        ) : isSparkView ? (
          <>
            <header className="topbar">
              <div>
                <span className="eyebrow">AGENCY MANAGEMENT / INNOVATION</span>
                <h1>Innovation Lab.</h1>
              </div>
              <div className="topbar-status">
                <span className="online-dot" />
                LOCAL API
              </div>
            </header>
            <SparkOperations />
          </>
        ) : (
          <>
            <header className="topbar">
              <div>
                <span className="eyebrow">AGENCY MANAGEMENT / OVERVIEW</span>
                <h1>Welcome to Headquarters.</h1>
              </div>
              <div className="topbar-status">
                <span className={overview ? "online-dot" : "command-offline-dot"} />
                {overview ? "LIVE API CONNECTED" : "API NOT CONNECTED"}
              </div>
            </header>

            <section className="command-live-header">
              <div>
                <span className="eyebrow">LIVE OPERATIONS / AUTO-REFRESH 5 SEC</span>
                <p>{overviewError ? `API unavailable: ${overviewError}` : overviewLoading ? "Connecting to Pixel Bug Agent..." : `Last synchronized ${lastOverviewUpdate?.toLocaleTimeString() ?? "just now"}`}</p>
              </div>
              <div className={`command-api-state ${overview ? "is-online" : "is-offline"}`}>
                {overview ? <Wifi size={15} /> : <WifiOff size={15} />}
                {overview ? "AGENCY API CONNECTED" : "AGENCY API OFFLINE"}
              </div>
            </section>

            <section className="stats">
              <article className="stat-card">
                <Activity />
                <span>ACTIVE AGENTS</span>
                <strong>{overview ? `${overview.configured_agents} / ${overview.total_agent_slots}` : "-- / 4"}</strong>
                <small>{overview?.patch_active ? "Patch connected through Discord" : "Waiting for agent connection"}</small>
              </article>
              <article className="stat-card">
                <Bug />
                <span>BUG REPORTS</span>
                <strong>{overview ? overview.reports.total : "--"}</strong>
                <small>{overview ? `${overview.reports.new} new · ${overview.reports.resolved} resolved` : "Live database count unavailable"}</small>
              </article>
              <article className="stat-card">
                <Lightbulb />
                <span>AI ANALYSES RUNNING</span>
                <strong>{overview ? overview.active_analyses : "--"}</strong>
                <small>{overview?.llm_configured ? "LLM credentials configured" : "LLM not configured"}</small>
              </article>
              <article className="stat-card">
                <Users />
                <span>SYSTEM INTEGRATIONS</span>
                <strong>{overview ? `${Number(overview.discord_connected) + Number(overview.llm_configured) + Number(overview.github_configured)} / 3` : "-- / 3"}</strong>
                <small>{overview ? `Discord ${overview.discord_connected ? "ready" : "offline"} · GitHub ${overview.github_configured ? "configured" : "not configured"}` : "Connection status unavailable"}</small>
              </article>
            </section>

            <section className="command-agent-strip">
              <div className="command-agent-card">
                <span className={`command-agent-indicator ${overview?.patch_active ? "online" : "offline"}`} />
                <div><strong>Patch</strong><small>{overview?.patch_active ? "DISCORD BOT CONNECTED" : "NOT CONNECTED"}</small></div>
                <span className={`command-agent-label ${overview?.patch_active ? "online" : "offline"}`}>{overview?.patch_active ? "ONLINE" : "OFFLINE"}</span>
              </div>
              {["Spark", "Orbit", "Echo"].map((name) => {
                const online = agentOnline(name, overview);
                return (
                  <div className="command-agent-card" key={name}>
                    <span className={`command-agent-indicator ${online ? "online" : "inactive"}`} />
                    <div><strong>{name}</strong><small>{online ? "DISCORD BOT CONNECTED" : "NOT CONFIGURED"}</small></div>
                    <span className={`command-agent-label ${online ? "online" : "inactive"}`}>{online ? "ONLINE" : "STANDBY"}</span>
                  </div>
                );
              })}
            </section>

            <DiscordReports
              reporting={overview?.reporting}
              online={Boolean(overview)}
              onChanged={loadOverview}
              onOpen={selectDepartment}
            />

            <section className="hq-section">
              <div className="section-heading">
                <div>
                  <span className="eyebrow">YOUR DIGITAL WORKSPACE</span>
                  <h2>Agency Headquarters</h2>
                </div>
                <span className="map-tag">ISOMETRIC OFFICE / PIXIJS</span>
              </div>

              <div className="world world-pixi">
                <IsometricWorld
                  activeDepartment={active}
                  onSelect={selectDepartment}
                  onEmployeeSelect={openEmployee}
                />
                <div className="world-caption">
                  <Zap size={14} />
                  SELECT A DESK OR EMPLOYEE
                </div>
              </div>
            </section>

            <section className="department-panel">
              <div className="department-info">
                <div className={`department-icon ${selected.color}`}>
                  <Icon size={24} />
                </div>
                <div>
                  <span className="eyebrow">{selected.role}</span>
                  <h2>{selected.name}</h2>
                  <p>{selected.description}</p>
                </div>
              </div>
              <div className="department-status">
                <span className="eyebrow">DEPARTMENT STATUS</span>
                <strong>{selected.status}</strong>
              </div>
            </section>

            <section className="bottom-grid">
              <article className="panel">
                <div className="panel-heading">
                  <h3><Bot size={17} /> AI Employees</h3>
                  <span>4 DEPARTMENTS</span>
                </div>
                {employees.slice(1).map((employee) => (
                  <button
                    className="employee-row"
                    key={employee.id}
                    onClick={() => openEmployee(employee.id)}
                  >
                    <span className={`employee-dot ${employee.color}`} />
                    <span>{employee.title}</span>
                    <small>{agentOnline(employee.name, overview) ? "ONLINE" : employee.name === "Patch" ? "NOT CONNECTED" : "NOT CONFIGURED"}</small>
                  </button>
                ))}
              </article>

              <article className="panel">
                <div className="panel-heading">
                  <h3><Terminal size={17} /> Activity Log</h3>
                  <span>RECENT BUG REPORTS</span>
                </div>
                <div className="logs">
                  {overview?.recent_reports?.length ? overview.recent_reports.map((report) => (
                    <div className="command-activity-row" key={report.id}>
                      <span className="command-activity-mark">›</span>
                      <div>
                        <strong>Bug #{report.id}: {report.title}</strong>
                        <small>{report.status} · {report.severity} · AI {report.ai_status}</small>
                        <small>{formatActivityDate(report.created_at)}</small>
                      </div>
                    </div>
                  )) : (
                    <div className="command-empty-activity">
                      {overviewError ? "Connect the Bug Agent API to load real agency activity." : "No bug-report activity has been recorded yet."}
                    </div>
                  )}
                </div>
              </article>
            </section>
          </>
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
