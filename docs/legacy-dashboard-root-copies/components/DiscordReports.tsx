import { useState } from "react";
import {
  AlertCircle,
  Bug,
  CheckCircle2,
  ExternalLink,
  Lightbulb,
  LoaderCircle,
  Send,
  Sparkles,
} from "lucide-react";
import "../styles/discord-reports.css";

type PatchReporting = {
  channel_configured: boolean;
  auto_notify: boolean;
  total_reports: number;
  reported_to_discord: number;
  ready_to_send: number;
  waiting_for_analysis: number;
  unsent_duplicates: number;
};

type SparkReporting = {
  channel_configured: boolean;
  auto_notify: boolean;
  min_score: number;
  running: boolean;
  pending_suggestions: number;
  ready_to_send: number;
  below_min_score: number;
  skipped: number;
  sent: number;
};

export type AgencyReporting = {
  patch?: PatchReporting;
  spark?: SparkReporting;
};

type Props = {
  reporting: AgencyReporting | undefined;
  online: boolean;
  onChanged: () => Promise<void> | void;
  onOpen: (department: "bugs" | "ideas") => void;
};

type Notice = { kind: "success" | "danger"; text: string };
type BusyKey = "patch-send" | "spark-run" | "spark-send" | null;

const API_BASE = (
  import.meta.env.VITE_BUG_API_URL || "http://127.0.0.1:8765"
).replace(/\/$/, "");
const API_TOKEN = import.meta.env.VITE_BUG_API_TOKEN || "";

async function post<T>(path: string): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: API_TOKEN
      ? { Accept: "application/json", Authorization: `Bearer ${API_TOKEN}` }
      : { Accept: "application/json" },
  });
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const body = await response.json();
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* keep HTTP status */
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

const plural = (count: number, one: string, many = `${one}s`) =>
  `${count} ${count === 1 ? one : many}`;

export default function DiscordReports({
  reporting,
  online,
  onChanged,
  onOpen,
}: Props) {
  const [busy, setBusy] = useState<BusyKey>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const patch = reporting?.patch;
  const spark = reporting?.spark;

  const run = async (
    key: Exclude<BusyKey, null>,
    action: () => Promise<Notice>,
  ) => {
    setBusy(key);
    setNotice(null);
    try {
      setNotice(await action());
    } catch (err) {
      setNotice({
        kind: "danger",
        text: err instanceof Error ? err.message : "Request failed.",
      });
    } finally {
      setBusy(null);
      await onChanged();
    }
  };

  const sendBugs = () =>
    run("patch-send", async () => {
      const result = await post<{
        sent: number;
        errors: string[];
        remaining: number;
      }>("/api/bugs/send-pending");
      const text = [
        `${plural(result.sent, "bug report")} sent to Discord.`,
        ...result.errors,
      ].join(" ");
      return { kind: result.errors.length ? "danger" : "success", text };
    });

  const runEvaluation = () =>
    run("spark-run", async () => {
      const result = await post<{
        status: string;
        evaluated: number;
        failed: number;
        error: string;
      }>("/api/spark/evaluate");
      const parts = [`${plural(result.evaluated, "new idea")} evaluated`];
      if (result.failed) parts.push(`${result.failed} failed`);
      return {
        kind: result.error ? "danger" : "success",
        text: `Evaluation ${result.status.toLowerCase()}: ${parts.join(", ")}.${result.error ? ` ${result.error}` : ""}`,
      };
    });

  const sendIdeas = () =>
    run("spark-send", async () => {
      const result = await post<{
        sent: number;
        errors: string[];
        remaining: number;
      }>("/api/spark/ideas/send-pending");
      const text = [
        `${plural(result.sent, "idea")} sent to Discord.`,
        ...result.errors,
      ].join(" ");
      return { kind: result.errors.length ? "danger" : "success", text };
    });

  const anyBusy = busy !== null;
  const patchReady = patch?.ready_to_send ?? 0;
  const sparkReady = spark?.ready_to_send ?? 0;
  const sparkPending = spark?.pending_suggestions ?? 0;
  const sparkRunning = Boolean(spark?.running) || busy === "spark-run";

  return (
    <section className="discord-reports" aria-label="Discord reports">
      <div className="section-heading">
        <div>
          <span className="eyebrow">DISCORD REPORTS</span>
          <h2>Send reports to Discord</h2>
        </div>
        <span className="map-tag">MANUAL APPROVAL</span>
      </div>

      {notice && (
        <div className={`sparkops-notice ${notice.kind}`}>
          {notice.kind === "success" ? (
            <CheckCircle2 size={15} />
          ) : (
            <AlertCircle size={15} />
          )}
          {notice.text}
        </div>
      )}

      <div className="discord-reports-grid">
        <article className="discord-report-card coral">
          <header>
            <Bug size={17} />
            <div>
              <strong>Patch</strong>
              <small>Bug Laboratory</small>
            </div>
            <span
              className={`discord-report-mode ${patch?.auto_notify ? "auto" : ""}`}
            >
              {patch?.auto_notify ? "AUTO-SEND ON" : "AUTO-SEND OFF"}
            </span>
          </header>
          <dl>
            <div>
              <dt>READY TO SEND</dt>
              <dd>{online && patch ? patchReady : "--"}</dd>
            </div>
            <div>
              <dt>WAITING FOR AI</dt>
              <dd>{online && patch ? patch.waiting_for_analysis : "--"}</dd>
            </div>
            <div>
              <dt>DUPLICATES</dt>
              <dd>{online && patch ? patch.unsent_duplicates : "--"}</dd>
            </div>
            <div>
              <dt>SENT</dt>
              <dd>{online && patch ? patch.reported_to_discord : "--"}</dd>
            </div>
          </dl>
          <div className="discord-report-actions">
            <button
              type="button"
              className="discord-report-primary"
              onClick={() => void sendBugs()}
              disabled={
                !online ||
                !patch?.channel_configured ||
                patchReady === 0 ||
                anyBusy
              }
            >
              {busy === "patch-send" ? (
                <LoaderCircle size={14} className="bugops-spin" />
              ) : (
                <Send size={14} />
              )}
              {busy === "patch-send"
                ? "Sending..."
                : `Send ${plural(patchReady, "bug report")} to Discord`}
            </button>
            <button
              type="button"
              className="discord-report-secondary"
              onClick={() => onOpen("bugs")}
            >
              <ExternalLink size={13} /> Review reports
            </button>
          </div>
          <p className="discord-report-note">
            {!online ? (
              "Agency API is offline."
            ) : !patch?.channel_configured ? (
              <>
                Set <code>BUG_REPORT_CHANNEL_ID</code> in the backend .env to
                enable sending.
              </>
            ) : (
              "Duplicates and reports still being analyzed are skipped. Send those one by one from Bug Laboratory."
            )}
          </p>
        </article>

        <article className="discord-report-card purple">
          <header>
            <Lightbulb size={17} />
            <div>
              <strong>Spark</strong>
              <small>Innovation Lab</small>
            </div>
            <span
              className={`discord-report-mode ${spark?.auto_notify ? "auto" : ""}`}
            >
              {spark?.auto_notify ? "AUTO-SEND ON" : "AUTO-SEND OFF"}
            </span>
          </header>
          <dl>
            <div>
              <dt>NEW SUGGESTIONS</dt>
              <dd>{online && spark ? sparkPending : "--"}</dd>
            </div>
            <div>
              <dt>READY TO SEND</dt>
              <dd>{online && spark ? sparkReady : "--"}</dd>
            </div>
            <div>
              <dt>BELOW SCORE {spark ? spark.min_score : ""}</dt>
              <dd>{online && spark ? spark.below_min_score : "--"}</dd>
            </div>
            <div>
              <dt>SENT</dt>
              <dd>{online && spark ? spark.sent : "--"}</dd>
            </div>
          </dl>
          <div className="discord-report-actions">
            <button
              type="button"
              className="discord-report-secondary strong"
              onClick={() => void runEvaluation()}
              disabled={
                !online || sparkPending === 0 || anyBusy || sparkRunning
              }
            >
              {sparkRunning ? (
                <LoaderCircle size={14} className="bugops-spin" />
              ) : (
                <Sparkles size={14} />
              )}
              {sparkRunning
                ? "Evaluating..."
                : `Run evaluation${sparkPending ? ` (${sparkPending})` : ""}`}
            </button>
            <button
              type="button"
              className="discord-report-primary"
              onClick={() => void sendIdeas()}
              disabled={
                !online ||
                !spark?.channel_configured ||
                sparkReady === 0 ||
                anyBusy
              }
            >
              {busy === "spark-send" ? (
                <LoaderCircle size={14} className="bugops-spin" />
              ) : (
                <Send size={14} />
              )}
              {busy === "spark-send"
                ? "Sending..."
                : `Send ${plural(sparkReady, "idea")} to Discord`}
            </button>
            <button
              type="button"
              className="discord-report-secondary"
              onClick={() => onOpen("ideas")}
            >
              <ExternalLink size={13} /> Review ideas
            </button>
          </div>
          <p className="discord-report-note">
            {!online ? (
              "Agency API is offline."
            ) : !spark?.channel_configured ? (
              <>
                Set <code>SPARK_REPORT_CHANNEL_ID</code> in the backend .env to
                enable sending.
              </>
            ) : (
              `Only ideas scoring ${spark.min_score}+ are sent from here. Lower scores and skipped ideas stay in Innovation Lab for your review.`
            )}
          </p>
        </article>
      </div>
    </section>
  );
}
