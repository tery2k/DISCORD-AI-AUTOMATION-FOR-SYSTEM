import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Activity, Bot, Play, Plus, RefreshCw } from "lucide-react";
import "../styles/employee-tasks.css";

type Task = { id: number; report_id: number | null; employee: string; task_type: string; title: string; instructions: string; status: string; result?: string; error?: string; created_at?: string };
type ActivityItem = { id: number; activity_type: string; summary: string; created_at: string };
const API_BASE = (import.meta.env.VITE_BUG_API_URL || "http://127.0.0.1:8765").replace(/\/$/, "");
const API_TOKEN = import.meta.env.VITE_BUG_API_TOKEN || "";
const employees = ["Echo", "Patch", "Debugger", "Spark", "Orbit", "Pixel"];
const employeeInfo: Record<string, { role: string; initials: string; tone: string }> = {
  Echo: { role: "Intake & coordination", initials: "EC", tone: "gold" },
  Patch: { role: "Code fix proposals", initials: "PA", tone: "blue" },
  Debugger: { role: "Root-cause investigation", initials: "DB", tone: "purple" },
  Spark: { role: "Product research & ideas", initials: "SP", tone: "green" },
  Orbit: { role: "Task planning", initials: "OR", tone: "pink" },
  Pixel: { role: "Bug triage & reporting", initials: "PX", tone: "orange" },
};
const headers = () => ({ Accept: "application/json", "Content-Type": "application/json", ...(API_TOKEN ? { Authorization: `Bearer ${API_TOKEN}` } : {}) });

export default function EmployeeTasks() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [selected, setSelected] = useState<Task | null>(null);
  const [activity, setActivity] = useState<ActivityItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [employee, setEmployee] = useState("Echo");
  const [title, setTitle] = useState("");
  const [instructions, setInstructions] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const response = await fetch(`${API_BASE}/api/agency/tasks`, { headers: headers() });
      if (!response.ok) throw new Error(`API returned HTTP ${response.status}`);
      const data = await response.json();
      setTasks(data.items || []);
      setError("");
    } catch (e) { setError(e instanceof Error ? e.message : "Could not load employee tasks."); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { void load(); }, [load]);
  const openTask = async (task: Task) => {
    setSelected(task);
    try {
      const response = await fetch(`${API_BASE}/api/agency/tasks/${task.id}/activity`, { headers: headers() });
      if (response.ok) setActivity((await response.json()).items || []);
      else setActivity([]);
    } catch { setActivity([]); }
  };
  const createTask = async (event: FormEvent) => {
    event.preventDefault(); setBusy(true);
    try {
      const response = await fetch(`${API_BASE}/api/agency/tasks`, { method: "POST", headers: headers(), body: JSON.stringify({ employee, title, instructions, task_type: "analysis" }) });
      if (!response.ok) throw new Error((await response.json()).detail || `API returned HTTP ${response.status}`);
      setTitle(""); setInstructions(""); setShowForm(false); await load();
    } catch (e) { setError(e instanceof Error ? e.message : "Could not create task."); }
    finally { setBusy(false); }
  };
  const runTask = async (task: Task) => {
    setBusy(true);
    try {
      const response = await fetch(`${API_BASE}/api/agency/tasks/${task.id}/run`, { method: "POST", headers: headers() });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || `API returned HTTP ${response.status}`);
      await load();
      const refreshed = (await (await fetch(`${API_BASE}/api/agency/tasks`, { headers: headers() })).json()).items as Task[];
      const updated = refreshed.find((item) => item.id === task.id);
      if (updated) await openTask(updated);
    } catch (e) { setError(e instanceof Error ? e.message : "Task execution failed."); await load(); }
    finally { setBusy(false); }
  };

  const [employeeFilter, setEmployeeFilter] = useState("All employees");
  const queuedCount = tasks.filter((task) => task.status === "queued").length;
  const runningCount = tasks.filter((task) => task.status === "running").length;
  const completedCount = tasks.filter((task) => task.status === "completed").length;
  const visibleTasks = employeeFilter === "All employees" ? tasks : tasks.filter((task) => task.employee === employeeFilter);

  return <section className="employee-tasks">
    <header className="tasks-header"><div><span className="tasks-eyebrow">AGENCY MANAGEMENT / EMPLOYEE ORCHESTRATION</span><h1>Employee Tasks</h1><p>Assign analysis tasks to your AI team, run them through FreeLLM, and inspect saved outputs. Execution is analysis-only; it does not edit or deploy code.</p></div><div className="tasks-actions"><button className="tasks-secondary" onClick={() => void load()}><RefreshCw size={15}/> Refresh</button><button className="tasks-primary" onClick={() => setShowForm((v) => !v)}><Plus size={15}/> Assign task</button></div></header>
    {error && <div className="tasks-error" role="alert">{error}</div>}
    <div className="tasks-stats"><div><span>Total tasks</span><strong>{tasks.length}</strong><small>Saved in the agency database</small></div><div><span>Queued</span><strong>{queuedCount}</strong><small>Waiting to run</small></div><div><span>Running</span><strong>{runningCount}</strong><small>Running through the configured LLM</small></div><div><span>Completed</span><strong>{completedCount}</strong><small>Saved AI responses</small></div></div>
    <section className="employee-roster"><div className="section-heading"><div><span className="tasks-eyebrow">YOUR AI TEAM</span><h2>Employees</h2></div><span className="roster-note">Select an employee to filter their tasks</span></div><div className="employee-grid">{employees.map((name) => { const info = employeeInfo[name]; const count = tasks.filter((task) => task.employee === name).length; return <button key={name} className={`employee-card ${employeeFilter === name ? "active" : ""}`} onClick={() => setEmployeeFilter(employeeFilter === name ? "All employees" : name)}><span className={`employee-avatar ${info.tone}`}>{info.initials}</span><span className="employee-card-copy"><strong>{name}</strong><small>{info.role}</small><em>{count} {count === 1 ? "task" : "tasks"}</em></span><span className="employee-card-arrow">↗</span></button>; })}</div></section>
    {showForm && <form className="task-create" onSubmit={createTask}><div className="form-heading"><div><span className="tasks-eyebrow">DIRECT ASSIGNMENT</span><h2>Create employee task</h2></div><button type="button" className="form-close" onClick={() => setShowForm(false)} aria-label="Close">×</button></div><label>Employee<select value={employee} onChange={(e) => setEmployee(e.target.value)}>{employees.map((name) => <option key={name}>{name}</option>)}</select></label><label>Task title<input value={title} onChange={(e) => setTitle(e.target.value)} required maxLength={300} placeholder="e.g. Investigate the reported crash"/></label><label>Instructions<textarea value={instructions} onChange={(e) => setInstructions(e.target.value)} required rows={4} placeholder="Describe what the employee should analyze or produce…"/></label><div className="task-form-actions"><button type="button" className="tasks-secondary" onClick={() => setShowForm(false)}>Cancel</button><button className="tasks-primary" disabled={busy}>{busy ? "Creating…" : "Create task"}</button></div></form>}
    <div className="tasks-layout"><div className="tasks-list"><div className="tasks-list-head"><h2>Work queue <span>{visibleTasks.length}</span></h2><select className="task-filter" value={employeeFilter} onChange={(e) => setEmployeeFilter(e.target.value)}><option>All employees</option>{employees.map((name) => <option key={name}>{name}</option>)}</select></div>{!visibleTasks.length && !loading ? <div className="tasks-empty">{employeeFilter === "All employees" ? "No tasks yet. Assign your first task to an employee." : `No tasks assigned to ${employeeFilter} yet.`}</div> : visibleTasks.map((task) => <button key={task.id} className={`task-row ${selected?.id === task.id ? "selected" : ""}`} onClick={() => void openTask(task)}><span className={`task-row-icon ${employeeInfo[task.employee]?.tone || ""}`}>{employeeInfo[task.employee]?.initials || <Bot size={17}/>}</span><span className="task-row-main"><strong>{task.title}</strong><small>{task.employee} · #{task.id}{task.report_id ? ` · Bug #${task.report_id}` : " · Manual task"}</small></span><span className={`task-status status-${task.status}`}>{task.status}</span></button>)}</div>
    <div className="task-detail">{selected ? <><div className="task-detail-head"><div><span className="tasks-eyebrow">TASK #{selected.id} / {selected.employee.toUpperCase()}</span><h2>{selected.title}</h2></div>{["queued", "failed"].includes(selected.status) && <button className="tasks-primary" disabled={busy} onClick={() => void runTask(selected)}><Play size={14}/> {busy ? "Running…" : "Run task"}</button>}</div><div className="task-meta"><span className={`task-status status-${selected.status}`}>{selected.status}</span><span>{selected.task_type}</span>{selected.report_id && <span>Bug report #{selected.report_id}</span>}</div><h3>Instructions</h3><p className="task-prose">{selected.instructions}</p>{selected.result && <><h3>Employee output</h3><pre className="task-result">{selected.result}</pre></>}{selected.error && <p className="tasks-error">{selected.error}</p>}<h3><Activity size={15}/> Activity history</h3><div className="task-activity">{activity.length ? activity.map((item) => <div key={item.id}><span className="activity-dot"/><div><strong>{item.activity_type.replaceAll("_", " ")}</strong><p>{item.summary}</p><small>{item.created_at}</small></div></div>) : <p className="tasks-empty">No activity recorded yet.</p>}</div></> : <div className="task-detail-empty"><Bot size={28}/><h2>Task details</h2><p>Select a task from the work queue to view its instructions, LLM output, and activity history.</p></div>}</div></div>
  </section>;
}
