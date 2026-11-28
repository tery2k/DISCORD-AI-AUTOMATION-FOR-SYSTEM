import { useEffect, useState } from "react";
import { Check, Copy, Download } from "lucide-react";
import "../styles/ai-analysis.css";

export type AiTodo = {
  title: string;
  priority?: "P1" | "P2" | "P3" | string;
  kind?: string;
  file?: string;
  details?: string;
  done_when?: string;
};

export type AiPatch = {
  path: string;
  explanation?: string;
  before?: string;
  after?: string;
  diff?: string;
  verified_against_repo?: boolean;
};

export type AiRepoMatch = {
  status?: "confirmed_in_code" | "likely_in_code" | "related_code_only" | "no_match" | "not_checked" | string;
  summary?: string;
  matches?: { path: string; line?: number; snippet?: string; why?: string }[];
  keyword_hits?: { path: string; line: number; text: string }[];
  searched_terms?: string[];
  files_checked?: string[];
};

export type AiResearch = {
  status?: "exists" | "partial" | "missing" | "unclear" | string;
  summary?: string;
  evidence?: { path: string; line?: number; snippet?: string; why?: string }[];
  searched_terms?: string[];
  files_read?: string[];
  not_checked?: string[];
  notes?: string[];
  steps?: number;
  max_steps?: number;
  backend?: string;
  model?: string;
};

export type AiEvidence = { path: string; line?: number; snippet?: string; why?: string };

export type AiUnderstanding = {
  summary?: string;
  user_goal?: string;
  report_type?: "bug" | "feature_request" | "question" | "config_or_usage" | "unclear" | string;
  expected_behavior?: string;
  actual_behavior?: string;
  search_terms?: string[];
  hypotheses?: { idea: string; how_to_check?: string }[];
  next_step?: string;
  clarifying_questions?: string[];
};

export type AiVerdict = {
  classification?:
    | "confirmed_bug" | "likely_bug" | "not_a_bug" | "feature_request" | "config_or_user_error" | "needs_more_info" | string;
  is_bug?: boolean | null;
  reasoning?: string;
  expected?: string;
  actual?: string;
  code_evidence?: AiEvidence[];
  report_quote?: string;
  what_would_change_this?: string[];
  downgraded?: boolean;
  checks?: string[];
};

export type AiRootCause = {
  major_cause?: string;
  cause_type?: string;
  certainty?: "confirmed" | "probable" | "hypothesis" | string;
  causal_chain?: string[];
  contributing_factors?: string[];
  ruled_out?: { hypothesis: string; reason?: string }[];
  evidence?: AiEvidence[];
};

export type AiAnalysis = {
  understanding?: AiUnderstanding;
  verdict?: AiVerdict;
  root_cause_analysis?: AiRootCause;
  repo_match?: AiRepoMatch;
  research?: AiResearch;
  todo_list?: AiTodo[];
  patches?: AiPatch[];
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

const MATCH_LABELS: Record<string, string> = {
  confirmed_in_code: "Found in your code",
  likely_in_code: "Likely in your code",
  related_code_only: "Related code only",
  no_match: "No match found",
  not_checked: "Not checked",
};

const RESEARCH_LABELS: Record<string, string> = {
  exists: "Feature exists in the code",
  partial: "Partly in the code",
  missing: "Not found in the code",
  unclear: "Unclear",
};

const VERDICT_LABELS: Record<string, string> = {
  confirmed_bug: "Bug — confirmed in code",
  likely_bug: "Likely a bug",
  not_a_bug: "Not a bug — works as designed",
  feature_request: "Not a bug — feature request",
  config_or_user_error: "Not a bug — setup / usage issue",
  needs_more_info: "Unclear — needs more info",
};

const REPORT_TYPE_LABELS: Record<string, string> = {
  bug: "Bug report",
  feature_request: "Feature request",
  question: "Question",
  config_or_usage: "Setup / usage",
  unclear: "Unclear",
};

function Evidence({ items }: { items?: AiEvidence[] }) {
  return (
    <>
      {(items || []).map((item, index) => (
        <div className="ai-code" key={`${item.path}-${index}`}>
          <div className="ai-code-bar">
            <span>
              {item.path}
              {item.line ? `:${item.line}` : ""}
            </span>
          </div>
          <pre>
            <code>{item.snippet}</code>
          </pre>
          {item.why && <p className="ai-muted">{item.why}</p>}
        </div>
      ))}
    </>
  );
}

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

function useCopy() {
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const copy = async (key: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey((current) => (current === key ? null : current)), 1500);
    } catch {
      /* clipboard blocked: user can still select the text */
    }
  };
  return { copiedKey, copy };
}

function TodoList({ reportId, todos }: { reportId?: number; todos: AiTodo[] }) {
  const storageKey = reportId !== undefined ? `bugops-todo-${reportId}` : null;
  const [done, setDone] = useState<string[]>([]);

  // Checked state is a personal convenience, so it lives in this browser only (never sent to the AI or Discord).
  useEffect(() => {
    if (!storageKey) return;
    try {
      const raw = window.localStorage.getItem(storageKey);
      const parsed: unknown = raw ? JSON.parse(raw) : [];
      setDone(Array.isArray(parsed) ? parsed.filter((x): x is string => typeof x === "string") : []);
    } catch {
      setDone([]);
    }
  }, [storageKey]);

  const toggle = (title: string) => {
    setDone((current) => {
      const next = current.includes(title) ? current.filter((t) => t !== title) : [...current, title];
      if (storageKey) {
        try {
          window.localStorage.setItem(storageKey, JSON.stringify(next));
        } catch {
          /* storage unavailable: state still works for this session */
        }
      }
      return next;
    });
  };

  return (
    <ul className="ai-todos">
      {todos.map((todo, index) => {
        const checked = done.includes(todo.title);
        return (
          <li key={`${index}-${todo.title}`} className={checked ? "ai-todo ai-todo-done" : "ai-todo"}>
            <label>
              <input type="checkbox" checked={checked} onChange={() => toggle(todo.title)} />
              <span className="ai-todo-main">
                <span className="ai-todo-head">
                  <span className={`ai-pri ai-pri-${(todo.priority || "P2").toLowerCase()}`}>{todo.priority || "P2"}</span>
                  {todo.kind && <span className="ai-kind">{todo.kind}</span>}
                  <strong>{todo.title}</strong>
                </span>
                {todo.details && <span className="ai-todo-line">{todo.details}</span>}
                {todo.file && <code className="ai-todo-file">{todo.file}</code>}
                {todo.done_when && (
                  <span className="ai-todo-line ai-todo-done-when">
                    <em>Done when:</em> {todo.done_when}
                  </span>
                )}
              </span>
            </label>
          </li>
        );
      })}
    </ul>
  );
}

function DiffView({ diff }: { diff: string }) {
  return (
    <pre className="ai-diff">
      <code>
        {diff.split("\n").map((line, index) => {
          let cls = "";
          if (line.startsWith("+++") || line.startsWith("---")) cls = "ai-diff-file";
          else if (line.startsWith("@@")) cls = "ai-diff-hunk";
          else if (line.startsWith("+")) cls = "ai-diff-add";
          else if (line.startsWith("-")) cls = "ai-diff-del";
          return (
            <span key={index} className={`ai-diff-line ${cls}`}>
              {line || " "}
            </span>
          );
        })}
      </code>
    </pre>
  );
}

function downloadPatch(patches: AiPatch[], reportId?: number) {
  const text = patches.map((p) => p.diff || "").join("\n");
  const blob = new Blob([text], { type: "text/plain" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = reportId !== undefined ? `bug-${reportId}.patch` : "bug-fix.patch";
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export default function AiAnalysisView({ analysis, reportId }: { analysis: AiAnalysis; reportId?: number }) {
  const [copied, setCopied] = useState(false);
  const { copiedKey, copy } = useCopy();
  const todos = (analysis.todo_list || []).filter((t) => t && typeof t.title === "string");
  const patches = (analysis.patches || []).filter((p) => p && typeof p.diff === "string" && p.diff);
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

      {analysis.verdict && (
        <Section title="Is this a bug?" count={analysis.verdict.code_evidence?.length ?? 0} open>
          <p className="ai-text">
            <span className={`ai-verdict ai-verdict-${analysis.verdict.classification || "needs_more_info"}`}>
              {VERDICT_LABELS[analysis.verdict.classification || "needs_more_info"] || analysis.verdict.classification}
            </span>{" "}
            {analysis.verdict.reasoning}
          </p>
          {(analysis.verdict.expected || analysis.verdict.actual) && (
            <p className="ai-component">
              <small>Expected vs actual</small>
              {analysis.verdict.expected || "?"} → {analysis.verdict.actual || "?"}
            </p>
          )}
          <Evidence items={analysis.verdict.code_evidence} />
          {analysis.verdict.report_quote && (
            <p className="ai-muted">Report says: “{analysis.verdict.report_quote}”</p>
          )}
          {(analysis.verdict.what_would_change_this || []).length > 0 && (
            <>
              <p className="ai-muted">What would change this verdict:</p>
              <List items={analysis.verdict.what_would_change_this} />
            </>
          )}
          {analysis.verdict.downgraded && (
            <p className="ai-muted">The AI’s first call was downgraded because its evidence could not be verified in the code read.</p>
          )}
        </Section>
      )}

      {analysis.understanding && (analysis.understanding.summary || analysis.understanding.next_step) && (
        <Section title="Problem understanding" open>
          {analysis.understanding.summary && <p className="ai-text">{analysis.understanding.summary}</p>}
          <p className="ai-component">
            <small>Report type</small>
            {REPORT_TYPE_LABELS[analysis.understanding.report_type || "unclear"] || analysis.understanding.report_type}
          </p>
          {analysis.understanding.user_goal && (
            <p className="ai-component">
              <small>What the reporter wants</small>
              {analysis.understanding.user_goal}
            </p>
          )}
          {analysis.understanding.next_step && (
            <p className="ai-component">
              <small>Real next step</small>
              {analysis.understanding.next_step}
            </p>
          )}
          {(analysis.understanding.hypotheses || []).length > 0 && (
            <>
              <p className="ai-muted">Hypotheses the AI set out to check:</p>
              <List items={(analysis.understanding.hypotheses || []).map((h) => (h.how_to_check ? `${h.idea} — ${h.how_to_check}` : h.idea))} />
            </>
          )}
          {(analysis.understanding.clarifying_questions || []).length > 0 && (
            <>
              <p className="ai-muted">Ask the reporter:</p>
              <List items={analysis.understanding.clarifying_questions} />
            </>
          )}
        </Section>
      )}

      {analysis.research?.status && (
        <Section title="Does this feature exist in the app? (AI research)" count={analysis.research.evidence?.length ?? 0} open>
          <p className="ai-text">
            <span className={`ai-research ai-research-${analysis.research.status}`}>
              {RESEARCH_LABELS[analysis.research.status] || analysis.research.status}
            </span>{" "}
            {analysis.research.summary}
          </p>
          {(analysis.research.evidence || []).map((item, index) => (
            <div className="ai-code" key={`${item.path}-${index}`}>
              <div className="ai-code-bar">
                <span>
                  {item.path}
                  {item.line ? `:${item.line}` : ""}
                </span>
              </div>
              <pre>
                <code>{item.snippet}</code>
              </pre>
              {item.why && <p className="ai-muted">{item.why}</p>}
            </div>
          ))}
          {(analysis.research.searched_terms || []).length > 0 && (
            <p className="ai-muted">Searched for: {(analysis.research.searched_terms || []).join(", ")}</p>
          )}
          {(analysis.research.notes || []).map((note, index) => (
            <p className="ai-muted" key={index}>
              {note}
            </p>
          ))}
          <p className="ai-muted">
            {analysis.research.steps ?? 0}/{analysis.research.max_steps ?? "?"} research step(s), {analysis.research.backend} search
            {analysis.research.model ? `, model ${analysis.research.model}` : ""}. Snippets were verified against the code by a script.
          </p>
        </Section>
      )}

      {analysis.repo_match && (
        <Section
          title="Does this problem exist in the repo?"
          count={analysis.repo_match.matches?.length ?? 0}
          open
        >
          <p className="ai-text">
            <span className={`ai-match ai-match-${analysis.repo_match.status || "not_checked"}`}>
              {MATCH_LABELS[analysis.repo_match.status || "not_checked"] || analysis.repo_match.status}
            </span>{" "}
            {analysis.repo_match.summary}
          </p>
          {(analysis.repo_match.matches || []).map((match, index) => (
            <div className="ai-code" key={`${match.path}-${index}`}>
              <div className="ai-code-bar">
                <span>
                  {match.path}
                  {match.line ? `:${match.line}` : ""}
                </span>
              </div>
              <pre>
                <code>{match.snippet}</code>
              </pre>
              {match.why && <p className="ai-muted">{match.why}</p>}
            </div>
          ))}
          {(analysis.repo_match.matches || []).length === 0 && (analysis.repo_match.keyword_hits || []).length > 0 && (
            <>
              <p className="ai-muted">Keyword hits (script search, not AI):</p>
              <ul className="ai-list">
                {(analysis.repo_match.keyword_hits || []).slice(0, 5).map((hit, index) => (
                  <li key={`${hit.path}-${hit.line}-${index}`}>
                    <code>
                      {hit.path}:{hit.line}
                    </code>{" "}
                    {hit.text}
                  </li>
                ))}
              </ul>
            </>
          )}
          <p className="ai-muted">
            Only the {analysis.repo_match.files_checked?.length ?? 0} file(s) read were compared. “No match” does not prove the
            bug is absent elsewhere in the repository.
          </p>
        </Section>
      )}

      <Section title={analysis.root_cause_analysis?.major_cause ? "Major root cause" : "Likely cause"} open>
        <p className="ai-text">
          {analysis.root_cause_analysis?.certainty && (
            <span className={`ai-certainty ai-certainty-${analysis.root_cause_analysis.certainty}`}>
              {analysis.root_cause_analysis.certainty}
            </span>
          )}{" "}
          {analysis.root_cause || "Not confirmed."}
        </p>
        {(analysis.root_cause_analysis?.causal_chain || []).length > 0 && (
          <>
            <p className="ai-muted">Causal chain (trigger → symptom):</p>
            <List items={analysis.root_cause_analysis?.causal_chain} ordered />
          </>
        )}
        {(analysis.root_cause_analysis?.contributing_factors || []).length > 0 && (
          <>
            <p className="ai-muted">Contributing factors (not the main cause):</p>
            <List items={analysis.root_cause_analysis?.contributing_factors} />
          </>
        )}
        {(analysis.root_cause_analysis?.ruled_out || []).length > 0 && (
          <>
            <p className="ai-muted">Ruled out:</p>
            <List items={(analysis.root_cause_analysis?.ruled_out || []).map((r) => (r.reason ? `${r.hypothesis} — ${r.reason}` : r.hypothesis))} />
          </>
        )}
        <Evidence items={analysis.root_cause_analysis?.evidence} />
        <p className="ai-component">
          <small>Affected component</small>
          {analysis.affected_component || "Unknown"}
        </p>
      </Section>

      <Section title="Suggested fix" open>
        <p className="ai-text">{analysis.suggested_fix || "No fix suggested yet."}</p>
      </Section>

      <Section title="To-do list" count={todos.length} open={todos.length > 0}>
        {todos.length ? (
          <TodoList reportId={reportId} todos={todos} />
        ) : (
          <p className="ai-muted">No to-do list was generated. Run the AI Diagnosis again.</p>
        )}
      </Section>

      <Section title="Proposed code patches" count={patches.length} open={patches.length > 0}>
        {patches.length ? (
          <>
            <p className="ai-muted ai-patch-warning">
              Verified to match the repository text the AI read, but NOT compiled or tested. Review, then apply
              with <code>git apply</code>.
            </p>
            <div className="ai-patch-actions">
              <button type="button" onClick={() => void copy("all", patches.map((p) => p.diff).join("\n"))}>
                {copiedKey === "all" ? <Check size={13} /> : <Copy size={13} />} {copiedKey === "all" ? "Copied" : "Copy all"}
              </button>
              <button type="button" onClick={() => downloadPatch(patches, reportId)}>
                <Download size={13} /> Download .patch
              </button>
            </div>
            {patches.map((patch, index) => (
              <div className="ai-code ai-patch" key={`${patch.path}-${index}`}>
                <div className="ai-code-bar">
                  <span>
                    <code>{patch.path}</code> <span className="ai-verified">matches repo</span>
                  </span>
                  <button type="button" onClick={() => void copy(`p${index}`, patch.diff || "")}>
                    {copiedKey === `p${index}` ? <Check size={13} /> : <Copy size={13} />}{" "}
                    {copiedKey === `p${index}` ? "Copied" : "Copy diff"}
                  </button>
                </div>
                {patch.explanation && <p className="ai-patch-note">{patch.explanation}</p>}
                <DiffView diff={patch.diff || ""} />
              </div>
            ))}
          </>
        ) : (
          <p className="ai-muted">
            No verified patch. This happens when the relevant source files could not be read or the AI could not
            point to exact code. Check &ldquo;Missing information&rdquo; and &ldquo;Repository files read&rdquo; below.
          </p>
        )}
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
