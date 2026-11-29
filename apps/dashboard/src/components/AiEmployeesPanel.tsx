import { Bot, ChevronDown, ClipboardList, Code, ShieldCheck } from "lucide-react";
import type { ReactNode } from "react";
import { deriveEmployees, type EmployeeId, type EmployeeInput } from "./aiEmployees";
import "../styles/ai-employees.css";

const ICONS: Record<EmployeeId, ReactNode> = {
  patch: <Bot size={14} />,
  debugger: <Code size={14} />,
  sentinel: <ShieldCheck size={14} />,
  orbit: <ClipboardList size={14} />,
};

export default function AiEmployeesPanel(props: EmployeeInput) {
  const rows = deriveEmployees(props);
  return (
    <section className="aie-panel" aria-label="AI Employees">
      <div className="aie-head">
        <ChevronDown size={14} aria-hidden="true" />
        <h4>AI Employees start working</h4>
      </div>
      <ul className="aie-list">
        {rows.map((row) => (
          <li key={row.id} className="aie-row">
            <div className="aie-row-top">
              <strong>
                <span className="aie-icon">{ICONS[row.id]}</span>
                {row.name}
              </strong>
              <span className={`aie-badge aie-${row.tone}`}>{row.status}</span>
            </div>
            <p>{row.description}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}
