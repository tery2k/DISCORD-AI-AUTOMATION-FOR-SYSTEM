// Types + pure helpers for the Discord intake panel (replies, attachments, activity history).
// Kept free of React so they can be unit-tested with `node --test`.

export type IntakeAttachment = {
  id: number;
  filename: string;
  url: string;
  content_type: string;
  size: number | null;
  status: "available" | "missing" | "removed" | string;
  download_status: "pending" | "stored" | "failed" | "skipped" | string;
  local_url: string | null;
  reply_id: number | null;
  removed_at?: string | null;
};

export type IntakeReply = {
  id: number;
  discord_message_id: string;
  author_id: string;
  author_name: string;
  author_is_bot: boolean;
  content: string;
  message_url: string;
  created_at: string;
  edited_at: string | null;
  is_deleted: boolean;
  deleted_at: string | null;
  attachments: IntakeAttachment[];
};

export type IntakeActivity = {
  id: number;
  type: string;
  actor_name: string;
  summary: string;
  details: Record<string, unknown>;
  occurred_at: string;
};

export type ReportDetail = {
  id: number;
  report_code?: string;
  is_deleted: boolean;
  reply_count: number;
  attachment_count: number;
  attachments: IntakeAttachment[];
  removed_attachments: IntakeAttachment[];
  replies: IntakeReply[];
  activities: IntakeActivity[];
};

const ACTIVITY_LABELS: Record<string, string> = {
  report_created: "Report created",
  report_edited: "Report edited",
  report_deleted: "Report deleted",
  reply_added: "Reply added",
  reply_edited: "Reply edited",
  reply_deleted: "Reply deleted",
  attachment_added: "Attachment added",
  attachment_removed: "Attachment removed",
};

export function activityLabel(type: string): string {
  if (ACTIVITY_LABELS[type]) return ACTIVITY_LABELS[type];
  const text = type.replace(/_/g, " ").trim();
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : "Activity";
}

/** "danger" for deletions/removals, "success" for creations, "info" for everything else. */
export function activityTone(type: string): "danger" | "success" | "info" {
  if (type.endsWith("_deleted") || type.endsWith("_removed")) return "danger";
  if (type.endsWith("_created") || type.endsWith("_added")) return "success";
  return "info";
}

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes == null || !Number.isFinite(bytes) || bytes < 0) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export type AttachmentLike = { url?: string; local_url?: string | null; status?: string };

/** Prefer our stored copy (Discord links expire); fall back to the Discord URL; undefined = nothing to open. */
export function attachmentHref(att: AttachmentLike, apiBase: string): string | undefined {
  if (att.status === "removed") return undefined;
  if (att.local_url) return `${apiBase.replace(/\/$/, "")}${att.local_url}`;
  return att.url || undefined;
}

export function attachmentState(att: AttachmentLike & { download_status?: string }): "stored" | "discord_link" | "missing" | "removed" {
  if (att.status === "removed") return "removed";
  if (att.local_url) return "stored";
  if (att.status === "missing" || !att.url) return "missing";
  return "discord_link";
}

const ATTACHMENT_STATE_LABEL = {
  stored: "Saved copy",
  discord_link: "Discord link",
  missing: "Unavailable",
  removed: "Removed on Discord",
} as const;

export function attachmentStateLabel(att: AttachmentLike & { download_status?: string }): string {
  return ATTACHMENT_STATE_LABEL[attachmentState(att)];
}

const clip = (value: unknown, max = 220): string => {
  const text = typeof value === "string" ? value : "";
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
};

/** Short extra lines shown under an activity (what changed). */
export function activityDetailLines(activity: Pick<IntakeActivity, "type" | "details">): string[] {
  const d = activity.details ?? {};
  switch (activity.type) {
    case "reply_edited":
      return [`Before: ${clip(d.before)}`, `After: ${clip(d.after)}`];
    case "reply_added":
    case "reply_deleted":
      return d.preview ? [clip(d.preview)] : [];
    case "report_edited": {
      if (d.field === "title") return [`Title: ${clip(d.before)} → ${clip(d.after)}`];
      const before = (d.before ?? {}) as Record<string, unknown>;
      const after = (d.after ?? {}) as Record<string, unknown>;
      const lines: string[] = [];
      if (before.title !== after.title && after.title !== undefined) lines.push(`Title: ${clip(before.title)} → ${clip(after.title)}`);
      if (before.description !== after.description && after.description !== undefined) {
        lines.push(`Before: ${clip(before.description)}`, `After: ${clip(after.description)}`);
      }
      return lines;
    }
    case "attachment_added":
    case "attachment_removed":
      return d.filename ? [clip(d.filename)] : [];
    case "report_created": {
      const count = typeof d.attachment_count === "number" ? d.attachment_count : 0;
      return count > 0 ? [`${count} attachment${count === 1 ? "" : "s"}`] : [];
    }
    default:
      return [];
  }
}

export function plural(count: number, one: string, many = `${one}s`): string {
  return `${count} ${count === 1 ? one : many}`;
}
