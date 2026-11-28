import { useState } from "react";
import { Check, Copy } from "lucide-react";
import "../styles/ai-analysis.css";

export type AiAnalysis = {
  category?: string;
  severity?: string;
  root_cause?: string;
  affected_component?: string;
  investigation_steps?: string[];
  suggested_fix?: string;
  code_example?: string;
  confidence?: number;
  confidence_explanation?: string;
  evidence?: string[];
  missing_information?: string[];
  repository_files_inspected?: string[];
  repository_context_available?: boolean;
};

// The model sometimes answers "No applicable code example - ..." in prose instead of code.
const NO_CODE = /^(no\b|not\b|none\b|n\/a|cannot|can't|unable|insufficient|code context)/i;

function isRealCode(text: string) {
  if (!text || NO_CODE.test(text)) return false;
  return /\n/.test(text) || /[{};=<>]/.test(text);
}

function List({ items, ordered = false }: { items?: string[]; ordered?: boolean }) {
  if (!items || items.length === 0) return <p className="ai-muted">None listed.</p>;
  const Tag = ordered ? "ol" : "ul";
  return (
    <Tag className="ai-list">
      {items.map((item, index) => (
        <li key={index}>{item}</li>
      ))}
    </Tag>
  );
}

function Section({
  title,
  count,
  open = false,
  children,
}: {
  title: string;
  count?: number;
  open?: boolean;
  children: React.ReactNode;
}) {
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

export default function AiAnalysisView({ analysis }: { analysis: AiAnalysis }) {
  const [copied, setCopied] = useState(false);
  const confidence = Math.max(0, Math.min(100, Number(analysis.confidence ?? 0)));
  const severity = (analysis.severity || "Low").toLowerCase();
  const code = (analysis.code_example || "").trim();
  const hasCode = isRealCode(code);
  const files = analysis.repository_files_inspected || [];

  const copyCode = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard blocked: user can still select the text */
    }
  };

  return (
    <div className="ai-report">
      <div className="ai-summary">
        <div>
          <small>Category</small>
          <strong>{analysis.category || "Other"}</strong>
        </div>
        <div>
          <small>AI suggested severity</small>
          <strong className={`ai-sev ai-sev-${severity}`}>{analysis.severity || "Low"}</strong>
        </div>
        <div>
          <small>Confidence</small>
          <strong>{confidence}%</strong>
          <span className="ai-meter" aria-hidden="true">
            <span style={{ width: `${confidence}%` }} />
          </span>
        </div>
      </div>
      {analysis.confidence_explanation && (
        <p className="ai-confidence-note">{analysis.confidence_explanation}</p>
      )}

      <Section title="Likely cause" open>
        <p className="ai-text">{analysis.root_cause || "Not confirmed."}</p>
        <p className="ai-component">
          <small>Affected component</small>
          {analysis.affected_component || "Unknown"}
        </p>
      </Section>

      <Section title="Suggested fix" open>
        <p className="ai-text">{analysis.suggested_fix || "No fix suggested yet."}</p>
      </Section>

      <Section title="What to check, in order" count={analysis.investigation_steps?.length} open>
        <List items={analysis.investigation_steps} ordered />
      </Section>

      <Section title="Code example" count={hasCode ? 1 : 0} open={hasCode}>
        {hasCode ? (
          <div className="ai-code">
            <div className="ai-code-bar">
              <span>Suggested snippet</span>
              <button type="button" onClick={() => void copyCode()}>
                {copied ? <Check size={13} /> : <Copy size={13} />} {copied ? "Copied" : "Copy"}
              </button>
            </div>
            <pre>
              <code>{code}</code>
            </pre>
          </div>
        ) : (
          <p className="ai-text ai-muted-text">
            {code || "No code example. The AI needs the relevant source code first."}
          </p>
        )}
      </Section>

      <Section title="Evidence from the report" count={analysis.evidence?.length}>
        <List items={analysis.evidence} />
      </Section>

      <Section title="Missing information" count={analysis.missing_information?.length}>
        <List items={analysis.missing_information} />
      </Section>

      <Section title="Repository files read" count={files.length}>
        {files.length ? (
          <div className="ai-files">
            {files.map((file) => (
              <code key={file}>{file}</code>
            ))}
          </div>
        ) : (
          <p className="ai-muted">No repository files were read. Set GITHUB_REPOSITORY and GITHUB_TOKEN to give the AI source context.</p>
        )}
      </Section>
    </div>
  );
}
