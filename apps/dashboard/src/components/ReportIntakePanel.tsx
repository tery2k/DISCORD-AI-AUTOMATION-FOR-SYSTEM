import { useCallback, useEffect, useState } from "react";
import { AlertCircle, Clock3, ExternalLink, LoaderCircle, RefreshCw } from "lucide-react";
import "../styles/report-intake.css";
import {
  activityDetailLines,
  activityLabel,
  activityTone,
  attachmentHref,
  attachmentStateLabel,
  formatBytes,
  plural,
  type IntakeAttachment,
  type ReportDetail,
} from "./reportIntake";

type Props = {
  reportId: number;
  apiBase: string;
  headers: () => HeadersInit;
  pollMs?: number;
};

function formatDate(value?: string | null) {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function AttachmentChips({ items, apiBase }: { items: IntakeAttachment[]; apiBase: string }) {
  if (!items.length) return null;
  return (
    <ul className="rip-files">
      {items.map((file) => {
        const href = attachmentHref(file, apiBase);
        const size = formatBytes(file.size);
        const label = file.filename || `Attachment ${file.id}`;
        return (
          <li key={file.id} className={file.status === "removed" ? "rip-file removed" : "rip-file"}>
            {href ? (
              <a href={href} target="_blank" rel="noreferrer">
                {label}
              </a>
            ) : (
              <span>{label}</span>
            )}
            <small>
              {[size, attachmentStateLabel(file)].filter(Boolean).join(" · ")}
            </small>
          </li>
        );
      })}
    </ul>
  );
}

/** Replies, attachments and activity history of one report, read from GET /api/bugs/{id}. */
export default function ReportIntakePanel({ reportId, apiBase, headers, pollMs = 15000 }: Props) {
  const [detail, setDetail] = useState<ReportDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(
    async (quiet: boolean, signal?: AbortSignal) => {
      if (quiet) setRefreshing(true);
      try {
        const response = await fetch(`${apiBase}/api/bugs/${reportId}`, { headers: headers(), signal });
        if (!response.ok) throw new Error(`Bug API returned HTTP ${response.status}`);
        const data = (await response.json()) as ReportDetail;
        if (!Array.isArray(data.replies) || !Array.isArray(data.activities)) {
          throw new Error("This backend does not provide replies or activity history yet.");
        }
        setDetail(data);
        setError("");
      } catch (err) {
        if (signal?.aborted) return;
        setError(err instanceof Error ? err.message : "Could not load report activity.");
      } finally {
        if (!signal?.aborted) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [apiBase, headers, reportId],
  );

  useEffect(() => {
    const controller = new AbortController();
    void load(false, controller.signal);
    const timer = window.setInterval(() => {
      if (!document.hidden) void load(true, controller.signal);
    }, pollMs);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [load, pollMs]);

  return (
    <div className="rip">
      <div className="rip-head">
        <strong>Discord thread</strong>
        <span>
          {detail
            ? `${plural(detail.reply_count, "reply", "replies")} · ${plural(detail.attachment_count, "attachment")}`
            : ""}
        </span>
        <button type="button" onClick={() => void load(true)} disabled={refreshing} aria-label="Refresh thread activity">
          <RefreshCw size={13} className={refreshing ? "rip-spin" : undefined} />
        </button>
      </div>

      {loading && (
        <p className="rip-muted">
          <LoaderCircle size={14} className="rip-spin" /> Loading thread...
        </p>
      )}
      {error && (
        <p className="rip-error">
          <AlertCircle size={14} /> {error}
        </p>
      )}

      {detail && (
        <>
          {detail.is_deleted && (
            <p className="rip-banner">This report was deleted on Discord. Its history is kept here.</p>
          )}

          <h4>REPLIES</h4>
          {detail.replies.length === 0 ? (
            <p className="rip-muted">No replies yet.</p>
          ) : (
            <ol className="rip-replies">
              {detail.replies.map((reply) => (
                <li key={reply.id} className={reply.is_deleted ? "rip-reply deleted" : "rip-reply"}>
                  <div className="rip-reply-head">
                    <strong>{reply.author_name || reply.author_id || "Unknown"}</strong>
                    {reply.author_is_bot && <span className="rip-tag">BOT</span>}
                    <small>{formatDate(reply.created_at)}</small>
                    {reply.edited_at && !reply.is_deleted && <span className="rip-tag">edited</span>}
                    {reply.is_deleted && <span className="rip-tag danger">deleted on Discord</span>}
                    {reply.message_url && (
                      <a href={reply.message_url} target="_blank" rel="noreferrer" aria-label="Open reply in Discord">
                        <ExternalLink size={12} />
                      </a>
                    )}
                  </div>
                  {reply.content ? (
                    <p>{reply.content}</p>
                  ) : (
                    !reply.attachments.length && <p className="rip-muted">(no text)</p>
                  )}
                  <AttachmentChips items={reply.attachments} apiBase={apiBase} />
                </li>
              ))}
            </ol>
          )}

          {detail.removed_attachments.length > 0 && (
            <>
              <h4>REMOVED FROM THE ORIGINAL POST</h4>
              <AttachmentChips items={detail.removed_attachments} apiBase={apiBase} />
            </>
          )}

          <h4>ACTIVITY HISTORY</h4>
          {detail.activities.length === 0 ? (
            <p className="rip-muted">No activity recorded.</p>
          ) : (
            <ol className="rip-timeline">
              {detail.activities.map((activity) => {
                const lines = activityDetailLines(activity);
                return (
                  <li key={activity.id} className={`rip-activity ${activityTone(activity.type)}`}>
                    <Clock3 size={12} />
                    <div>
                      <strong>{activityLabel(activity.type)}</strong>
                      <span>{activity.summary}</span>
                      <small>{formatDate(activity.occurred_at)}</small>
                      {lines.length > 0 && (
                        <details>
                          <summary>Details</summary>
                          {lines.map((line, index) => (
                            <p key={index}>{line}</p>
                          ))}
                        </details>
                      )}
                    </div>
                  </li>
                );
              })}
            </ol>
          )}
        </>
      )}
    </div>
  );
}
