import { AlertCircle, Code, LoaderCircle } from "lucide-react";
import {
  causeLabel, clampConfidence, confidenceLevel, formatLocation, getPhase, isCodeBacked, phaseLabel,
  type InvestigationReadiness, type InvestigationResult,
} from "./investigation";
import "../styles/ai-analysis.css";
import "../styles/code-investigation.css";

type Props = {
  status?: string;
  error?: string;
  result?: InvestigationResult | null;
  readiness: InvestigationReadiness | null;
  starting: boolean;
  actionError: string;
  onRun: () => void;
};

function Details({ title, count, open = false, children }: { title: string; count?: number; open?: boolean; children: React.ReactNode }) {
  return (
    <details className="ai-section" open={open}>
      <summary>
        <span>{title}</span>
        {count !== undefined && <em>{count}</em>}
      </summary>
      <div className="ai-section-body">{children}</div>
    </details>
  );
}

function Bullets({ items }: { items?: string[] }) {
  if (!items || items.length === 0) return <p className="ai-muted">None listed.</p>;
  return (
    <ul className="ai-list">
      {items.map((item, index) => (
        <li key={index}>{item}</li>
      ))}
    </ul>
  );
}

export default function CodeInvestigation({ status, error, result, readiness, starting, actionError, onRun }: Props) {
  const phase = getPhase(status, result);
  const running = phase === "running" || starting;
  const confidence = clampConfidence(result?.confidence);
  const level = result?.confidence_level || confidenceLevel(confidence);
  const blocked = readiness && !readiness.ready && phase !== "insufficient" ? readiness.problems : [];

  return (
    <div className="bugops-ai-panel ci-panel" aria-label="Code Investigation">
      <div className="bugops-management-title">
        <strong>
          <Code size={15} /> Code Investigation
        </strong>
        <span className={`bugops-ai-badge ci-badge ci-${phase}`}>{running ? "Investigating" : phaseLabel(phase)}</span>
      </div>
      <p className="ai-muted ci-note">
        Read-only review of {readiness?.repository ? `${readiness.repository}@${readiness.branch ?? "main"}` : "the connected GitHub repository"}.
        Nothing is changed, committed or pushed.
      </p>

      {phase === "failed" && (
        <p className="bugops-ai-error">{error || "The code investigation failed. Check the backend logs, then run it again."}</p>
      )}
      {blocked.length > 0 && phase !== "running" && (
        <p className="bugops-ai-error">
          {blocked.map((problem, index) => (
            <span key={index} className="ci-block">{problem}</span>
          ))}
        </p>
      )}
      {actionError && (
        <p className="bugops-action-error">
          <AlertCircle size={14} /> {actionError}
        </p>
      )}

      <div className="bugops-ai-actions">
        <button type="button" className="bugops-save-button" onClick={onRun} disabled={running}>
          {running ? <LoaderCircle size={15} className="bugops-spin" /> : <Code size={15} />}{" "}
          {phase === "not_started" ? "Investigate code" : "Investigate again"}
        </button>
      </div>

      {running && <p className="ai-muted ci-progress">Searching and reading the repository. This can take a minute.</p>}

      {result && !running && phase !== "failed" && (
        <div className="ai-report">
          <p className="ai-text ci-summary">{result.summary}</p>

          {phase !== "insufficient" && (
            <div className="ci-confidence">
              <div>
                <small>CONFIDENCE</small>
                <strong className={`ci-level-${level}`}>
                  {confidence}% · {level}
                </strong>
                <span className="ai-meter"><span style={{ width: `${confidence}%` }} /></span>
              </div>
              <p className="ai-confidence-note">{result.confidence_explanation}</p>
            </div>
          )}

          {(result.causes || []).map((cause, index) => (
            <Details key={index} title={`${index + 1}. ${cause.title}`} open={index === 0}>
              <p className={`ci-tag ${isCodeBacked(cause) ? "ci-tag-backed" : "ci-tag-hypo"}`}>{causeLabel(cause)}</p>
              <p className="ai-text">{cause.explanation}</p>
              {(cause.locations || []).map((loc, i) => (
                <div className="ai-code" key={`${loc.path}-${loc.start_line}-${i}`}>
                  <div className="ai-code-bar">
                    <span>
                      {formatLocation(loc)}
                      {loc.symbol ? ` · ${loc.symbol}` : ""}
                    </span>
                    <span>{loc.occurrences && loc.occurrences > 1 ? `quote appears ${loc.occurrences}×, first shown` : "verified in repository"}</span>
                  </div>
                  <pre><code>{loc.snippet}</code></pre>
                  {loc.why && <p className="ai-muted">{loc.why}</p>}
                </div>
              ))}
              {(cause.unverified_paths || []).length > 0 && (
                <p className="ai-muted ci-unverified">
                  Pointed to but not verified (the quoted code was not found in the file): {(cause.unverified_paths || []).join(", ")}
                </p>
              )}
            </Details>
          ))}

          <Details title="Information needed" count={result.missing_information?.length ?? 0} open={phase === "insufficient"}>
            <Bullets items={result.missing_information} />
          </Details>
          <Details title="Uncertainty and limits" count={(result.uncertainty?.length ?? 0) + (result.limitations?.length ?? 0)}>
            <Bullets items={[...(result.uncertainty || []), ...(result.limitations || [])]} />
          </Details>
          <Details title="Files inspected" count={result.files_inspected?.length ?? 0}>
            <Bullets items={result.files_inspected} />
            {(result.searched_terms || []).length > 0 && (
              <p className="ai-muted">Searched for: {(result.searched_terms || []).join(", ")}</p>
            )}
          </Details>
          <p className="ai-muted ci-meta">
            {result.steps ?? 0} step{result.steps === 1 ? "" : "s"}
            {result.model ? ` · ${result.model}` : ""}
            {result.generated_at ? ` · ${new Date(result.generated_at).toLocaleString()}` : ""}
          </p>
        </div>
      )}
    </div>
  );
}
