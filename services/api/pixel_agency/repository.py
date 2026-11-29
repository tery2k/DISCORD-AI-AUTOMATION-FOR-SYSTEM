"""All persistence for Phase 1. Every public write is one atomic, idempotent transaction.

Idempotency comes from UNIQUE keys (discord_message_id, discord_thread_id, activity dedupe_key)
plus comparing against stored state, so replays after a bot restart or a backfill never duplicate rows.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any, Optional

from . import events as ev
from .db import connect, transaction, utcnow
from .models import AttachmentInput, IntakeResult, ReplyInput, ReportInput


def _sha(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:12]


def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


class Repository:
    def __init__(self, db_path: str | Path):
        self.path = str(db_path)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _activity(
        c: sqlite3.Connection, report_id: int, activity_type: str, summary: str, *,
        actor_id: str = "", actor_name: str = "", message_id: Optional[str] = None,
        details: Optional[dict] = None, occurred_at: Optional[str] = None, dedupe_key: Optional[str] = None,
    ) -> bool:
        now = utcnow()
        occurred = occurred_at or now
        cur = c.execute(
            """INSERT INTO report_activities
               (report_id, activity_type, actor_id, actor_name, discord_message_id, summary,
                details_json, occurred_at, created_at, dedupe_key)
               VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(dedupe_key) DO NOTHING""",
            (report_id, activity_type, actor_id, actor_name, message_id, summary,
             json.dumps(details or {}, ensure_ascii=False), occurred, now, dedupe_key),
        )
        if cur.rowcount == 1:
            c.execute(
                "UPDATE bug_reports SET last_activity_at = MAX(last_activity_at, ?), updated_at = ? WHERE id = ?",
                (occurred, now, report_id),
            )
            return True
        return False

    def _sync_attachments(
        self, c: sqlite3.Connection, report_id: int, reply_id: Optional[int], message_id: str,
        incoming: Optional[list[AttachmentInput]], *, log: bool, actor_id: str, actor_name: str,
        occurred_at: Optional[str], res: IntakeResult,
    ) -> int:
        """Reconcile a message's attachments with what we stored. Returns how many changed.
        `incoming is None` means "unknown" (e.g. an embed-only edit) and leaves everything untouched."""
        if incoming is None:
            return 0
        now = utcnow()
        existing = {
            r["discord_attachment_id"]: r
            for r in c.execute("SELECT * FROM report_attachments WHERE discord_message_id = ?", (message_id,))
        }
        seen: set[str] = set()
        changes = 0
        for att in incoming:
            seen.add(att.discord_id)
            status = "available" if att.url else "missing"   # no URL = Discord gave us nothing to open
            row = existing.get(att.discord_id)
            if row is None:
                cur = c.execute(
                    """INSERT INTO report_attachments
                       (report_id, reply_id, discord_message_id, discord_attachment_id, filename, url, proxy_url,
                        content_type, size_bytes, width, height, status, download_status, first_seen_at, last_seen_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (report_id, reply_id, message_id, att.discord_id, att.filename, att.url, att.proxy_url,
                     att.content_type, att.size, att.width, att.height, status,
                     "pending" if att.url else "skipped", now, now),
                )
                changes += 1
                if att.url:
                    res.new_attachment_ids.append(cur.lastrowid)
                if log:
                    self._activity(
                        c, report_id, "attachment_added", f"Attachment added: {att.filename or att.discord_id}",
                        actor_id=actor_id, actor_name=actor_name, message_id=message_id,
                        details={"filename": att.filename, "content_type": att.content_type, "size": att.size,
                                 "status": status},
                        occurred_at=occurred_at, dedupe_key=f"attachment_added:{message_id}:{att.discord_id}",
                    )
                    res.events.append((ev.ATTACHMENT_ADDED, {"report_id": report_id, "message_id": message_id,
                                                              "attachment_id": cur.lastrowid}))
            else:
                revived = row["status"] == "removed"
                c.execute(
                    """UPDATE report_attachments SET url = CASE WHEN ? != '' THEN ? ELSE url END,
                       proxy_url = CASE WHEN ? != '' THEN ? ELSE proxy_url END,
                       status = ?, removed_at = NULL, last_seen_at = ? WHERE id = ?""",
                    (att.url, att.url, att.proxy_url, att.proxy_url, status, now, row["id"]),
                )
                if revived:
                    changes += 1
        for att_id, row in existing.items():
            if att_id not in seen and row["status"] != "removed":
                c.execute("UPDATE report_attachments SET status='removed', removed_at=? WHERE id=?", (now, row["id"]))
                changes += 1
                if log:
                    self._activity(
                        c, report_id, "attachment_removed", f"Attachment removed: {row['filename'] or att_id}",
                        actor_id=actor_id, actor_name=actor_name, message_id=message_id,
                        details={"filename": row["filename"]}, occurred_at=occurred_at,
                        dedupe_key=f"attachment_removed:{message_id}:{att_id}:{_sha(occurred_at or now)}",
                    )
                    res.events.append((ev.ATTACHMENT_REMOVED, {"report_id": report_id, "message_id": message_id,
                                                                 "attachment_id": row["id"]}))
        return changes

    # ------------------------------------------------------------------ reports
    def upsert_report(self, r: ReportInput) -> IntakeResult:
        now = utcnow()
        res = IntakeResult()
        with transaction(self.path) as c:
            row = c.execute("SELECT * FROM bug_reports WHERE discord_message_id = ?", (r.message_id,)).fetchone()
            if row is None and r.thread_id:
                row = c.execute("SELECT * FROM bug_reports WHERE discord_thread_id = ?", (r.thread_id,)).fetchone()

            if row is None:
                cur = c.execute(
                    """INSERT INTO bug_reports
                       (report_code, discord_message_id, discord_thread_id, discord_channel_id, guild_id, reporter_id,
                        reporter_name, title, description, message_url, source_kind, starter_complete, platform_tags,
                        discord_edited_at, created_at, ingested_at, updated_at, last_activity_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    ("pending-" + uuid.uuid4().hex, r.message_id, r.thread_id, r.channel_id, r.guild_id, r.author_id,
                     r.author_name, r.title, r.description, r.message_url, r.source_kind, int(r.starter_complete),
                     json.dumps(r.platform_tags, ensure_ascii=False), r.edited_at, r.created_at, now, now, r.created_at),
                )
                rid = cur.lastrowid
                code = f"BUG-{rid:06d}"
                c.execute("UPDATE bug_reports SET report_code = ? WHERE id = ?", (code, rid))
                res.report_id, res.created = rid, True
                n_att = len(r.attachments or [])
                self._activity(
                    c, rid, "report_created", f"Report created by {r.author_name or r.author_id or 'unknown'}",
                    actor_id=r.author_id, actor_name=r.author_name, message_id=r.message_id,
                    details={"title": r.title, "attachment_count": n_att, "source": r.source_kind},
                    occurred_at=r.created_at, dedupe_key=f"report_created:{r.message_id}",
                )
                self._sync_attachments(c, rid, None, r.message_id, r.attachments, log=False, actor_id=r.author_id,
                                       actor_name=r.author_name, occurred_at=r.created_at, res=res)
                res.events.append((ev.REPORT_CREATED, {"report_id": rid, "report_code": code,
                                                       "message_id": r.message_id, "thread_id": r.thread_id}))
                return res

            rid = row["id"]
            res.report_id = rid
            if row["is_deleted"]:
                res.skipped = "already_deleted"
                return res
            sets: dict[str, Any] = {}
            incoming_tags = json.dumps(r.platform_tags, ensure_ascii=False)
            if incoming_tags != (row["platform_tags"] or "[]"):
                sets["platform_tags"] = incoming_tags
                res.changed.append("platform_tags")
            if r.thread_id and not row["discord_thread_id"]:
                sets["discord_thread_id"] = r.thread_id
                res.changed.append("thread_linked")
            fill_in = r.starter_complete and not row["starter_complete"]
            if fill_in:
                sets.update(title=r.title, description=r.description, starter_complete=1,
                            message_url=r.message_url or row["message_url"], discord_edited_at=r.edited_at)
                if r.author_id:
                    sets.update(reporter_id=r.author_id, reporter_name=r.author_name)
                res.changed.append("starter_loaded")
            elif r.starter_complete and (r.title != row["title"] or r.description != row["description"]):
                # Edited while we were offline (seen during backfill).
                sets.update(title=r.title, description=r.description, discord_edited_at=r.edited_at)
                res.changed.append("edited")
                self._activity(
                    c, rid, "report_edited", f"Report edited by {r.author_name or row['reporter_name'] or 'reporter'}",
                    actor_id=r.author_id or row["reporter_id"], actor_name=r.author_name or row["reporter_name"],
                    message_id=r.message_id,
                    details={"before": {"title": row["title"], "description": _clip(row["description"], 1000)},
                             "after": {"title": r.title, "description": _clip(r.description, 1000)}},
                    occurred_at=r.edited_at or now,
                    dedupe_key=f"report_edited:{r.message_id}:{r.edited_at or _sha(r.title + chr(0) + r.description)}",
                )
                res.events.append((ev.REPORT_UPDATED, {"report_id": rid, "message_id": r.message_id}))
            if sets:
                assignments = ", ".join(f"{k} = ?" for k in sets)
                c.execute(f"UPDATE bug_reports SET {assignments}, updated_at = ? WHERE id = ?",
                          (*sets.values(), now, rid))
            if r.starter_complete:
                n = self._sync_attachments(
                    c, rid, None, r.message_id, r.attachments, log=not fill_in, actor_id=r.author_id,
                    actor_name=r.author_name, occurred_at=r.edited_at, res=res)
                if n:
                    res.changed.append("attachments")
            return res

    def link_thread(self, message_id: str, thread_id: str) -> IntakeResult:
        """A text-channel report got a thread started from it: remember where its replies live."""
        res = IntakeResult()
        with transaction(self.path) as c:
            row = c.execute("SELECT id, discord_thread_id FROM bug_reports WHERE discord_message_id = ?",
                            (message_id,)).fetchone()
            if row is None:
                res.skipped = "no_report"
                return res
            res.report_id = row["id"]
            if not row["discord_thread_id"]:
                c.execute("UPDATE bug_reports SET discord_thread_id = ?, updated_at = ? WHERE id = ?",
                          (thread_id, utcnow(), row["id"]))
                res.changed.append("thread_linked")
        return res

    def update_title(self, thread_id: str, new_title: str, occurred_at: Optional[str] = None) -> IntakeResult:
        res = IntakeResult()
        with transaction(self.path) as c:
            row = c.execute("SELECT * FROM bug_reports WHERE discord_thread_id = ?", (thread_id,)).fetchone()
            if row is None:
                res.skipped = "no_report"
                return res
            res.report_id = row["id"]
            if row["is_deleted"] or row["source_kind"] != "forum_post" or not new_title or new_title == row["title"]:
                return res
            c.execute("UPDATE bug_reports SET title = ?, updated_at = ? WHERE id = ?", (new_title, utcnow(), row["id"]))
            res.changed.append("title")
            self._activity(
                c, row["id"], "report_edited", "Report title changed", message_id=row["discord_message_id"],
                details={"field": "title", "before": row["title"], "after": new_title},
                occurred_at=occurred_at, dedupe_key=f"report_title:{row['id']}:{_sha(new_title)}:{occurred_at or utcnow()}",
            )
            res.events.append((ev.REPORT_UPDATED, {"report_id": row["id"], "message_id": row["discord_message_id"]}))
        return res

    # ------------------------------------------------------------------ replies
    def upsert_reply(self, p: ReplyInput) -> IntakeResult:
        now = utcnow()
        res = IntakeResult()
        with transaction(self.path) as c:
            report = c.execute("SELECT id, is_deleted, discord_message_id FROM bug_reports WHERE discord_thread_id = ?",
                               (p.thread_id,)).fetchone()
            if report is None:
                res.skipped = "no_report"
                return res
            rid = report["id"]
            res.report_id = rid
            if report["is_deleted"]:
                res.skipped = "report_deleted"
                return res
            if p.message_id == report["discord_message_id"]:
                res.skipped = "is_report_message"
                return res
            row = c.execute("SELECT * FROM report_replies WHERE discord_message_id = ?", (p.message_id,)).fetchone()
            if row is None:
                cur = c.execute(
                    """INSERT INTO report_replies
                       (report_id, discord_message_id, discord_thread_id, author_id, author_name, author_is_bot, content,
                        message_url, reply_to_message_id, created_at, edited_at, ingested_at, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (rid, p.message_id, p.thread_id, p.author_id, p.author_name, int(p.author_is_bot), p.content,
                     p.message_url, p.reply_to_message_id, p.created_at, p.edited_at, now, now),
                )
                res.reply_id, res.created = cur.lastrowid, True
                self._activity(
                    c, rid, "reply_added", f"{p.author_name or p.author_id or 'Someone'} replied",
                    actor_id=p.author_id, actor_name=p.author_name, message_id=p.message_id,
                    details={"reply_id": res.reply_id, "preview": _clip(p.content, 200),
                             "attachment_count": len(p.attachments or []), "is_bot": p.author_is_bot},
                    occurred_at=p.created_at, dedupe_key=f"reply_added:{p.message_id}",
                )
                self._sync_attachments(c, rid, res.reply_id, p.message_id, p.attachments, log=False,
                                       actor_id=p.author_id, actor_name=p.author_name, occurred_at=p.created_at, res=res)
                res.events.append((ev.REPLY_CREATED, {"report_id": rid, "reply_id": res.reply_id,
                                                      "message_id": p.message_id}))
                return res

            res.reply_id = row["id"]
            if row["is_deleted"]:
                res.skipped = "already_deleted"
                return res
            self._apply_reply_change(c, row, p.content, p.attachments, p.edited_at, res,
                                     actor_id=p.author_id, actor_name=p.author_name)
            return res

    def _apply_reply_change(self, c, row, content: Optional[str], attachments, edited_at, res: IntakeResult, *,
                            actor_id: str = "", actor_name: str = "") -> None:
        rid, mid = row["report_id"], row["discord_message_id"]
        actor_id = actor_id or row["author_id"]
        actor_name = actor_name or row["author_name"]
        if content is not None and content != row["content"]:
            c.execute("UPDATE report_replies SET content = ?, edited_at = ?, updated_at = ? WHERE id = ?",
                      (content, edited_at or utcnow(), utcnow(), row["id"]))
            res.changed.append("content")
            self._activity(
                c, rid, "reply_edited", f"{actor_name or 'Someone'} edited a reply", actor_id=actor_id,
                actor_name=actor_name, message_id=mid,
                details={"reply_id": row["id"], "before": _clip(row["content"], 1000), "after": _clip(content, 1000)},
                occurred_at=edited_at, dedupe_key=f"reply_edited:{mid}:{edited_at or _sha(content)}",
            )
            res.events.append((ev.REPLY_UPDATED, {"report_id": rid, "reply_id": row["id"], "message_id": mid}))
        if attachments is not None:
            if self._sync_attachments(c, rid, row["id"], mid, attachments, log=True, actor_id=actor_id,
                                      actor_name=actor_name, occurred_at=edited_at, res=res):
                res.changed.append("attachments")

    # ------------------------------------------------------------------ edits / deletes
    def apply_edit(self, message_id: str, content: Optional[str], attachments: Optional[list[AttachmentInput]],
                   edited_at: Optional[str]) -> IntakeResult:
        """Live edit of any tracked message. `None` content/attachments = not part of this edit."""
        res = IntakeResult()
        with transaction(self.path) as c:
            reply = c.execute("SELECT * FROM report_replies WHERE discord_message_id = ?", (message_id,)).fetchone()
            if reply is not None:
                res.report_id, res.reply_id = reply["report_id"], reply["id"]
                if reply["is_deleted"]:
                    res.skipped = "already_deleted"
                    return res
                self._apply_reply_change(c, reply, content, attachments, edited_at, res)
                return res
            report = c.execute("SELECT * FROM bug_reports WHERE discord_message_id = ?", (message_id,)).fetchone()
            if report is None:
                res.skipped = "unknown_message"
                return res
            res.report_id = report["id"]
            if report["is_deleted"]:
                res.skipped = "already_deleted"
                return res
            if content is not None and content != report["description"]:
                c.execute("UPDATE bug_reports SET description = ?, starter_complete = 1, discord_edited_at = ?, "
                          "updated_at = ? WHERE id = ?", (content, edited_at, utcnow(), report["id"]))
                res.changed.append("description")
                self._activity(
                    c, report["id"], "report_edited", f"Report edited by {report['reporter_name'] or 'reporter'}",
                    actor_id=report["reporter_id"], actor_name=report["reporter_name"], message_id=message_id,
                    details={"before": {"description": _clip(report["description"], 1000)},
                             "after": {"description": _clip(content, 1000)}},
                    occurred_at=edited_at, dedupe_key=f"report_edited:{message_id}:{edited_at or _sha(content)}",
                )
                res.events.append((ev.REPORT_UPDATED, {"report_id": report["id"], "message_id": message_id}))
            if attachments is not None:
                if self._sync_attachments(c, report["id"], None, message_id, attachments, log=True,
                                          actor_id=report["reporter_id"], actor_name=report["reporter_name"],
                                          occurred_at=edited_at, res=res):
                    res.changed.append("attachments")
            return res

    def _delete_reply_row(self, c, reply, res: IntakeResult, occurred_at: Optional[str]) -> None:
        now = utcnow()
        c.execute("UPDATE report_replies SET is_deleted = 1, deleted_at = ?, updated_at = ? WHERE id = ?",
                  (now, now, reply["id"]))
        c.execute("UPDATE report_attachments SET status='removed', removed_at=? WHERE discord_message_id=? "
                  "AND status != 'removed'", (now, reply["discord_message_id"]))
        self._activity(
            c, reply["report_id"], "reply_deleted", f"A reply by {reply['author_name'] or 'someone'} was deleted",
            actor_id=reply["author_id"], actor_name=reply["author_name"], message_id=reply["discord_message_id"],
            details={"reply_id": reply["id"], "preview": _clip(reply["content"], 200)}, occurred_at=occurred_at,
            dedupe_key=f"reply_deleted:{reply['discord_message_id']}",
        )
        res.changed.append("reply_deleted")
        res.events.append((ev.REPLY_DELETED, {"report_id": reply["report_id"], "reply_id": reply["id"],
                                              "message_id": reply["discord_message_id"]}))

    def _delete_report_row(self, c, report, res: IntakeResult, occurred_at: Optional[str]) -> None:
        now = utcnow()
        c.execute("UPDATE bug_reports SET is_deleted = 1, deleted_at = ?, updated_at = ? WHERE id = ?",
                  (now, now, report["id"]))
        self._activity(
            c, report["id"], "report_deleted", "Report deleted on Discord", message_id=report["discord_message_id"],
            details={"title": report["title"]}, occurred_at=occurred_at, dedupe_key=f"report_deleted:{report['id']}",
        )
        res.changed.append("report_deleted")
        res.events.append((ev.REPORT_DELETED, {"report_id": report["id"], "message_id": report["discord_message_id"]}))

    def mark_message_deleted(self, message_id: str, occurred_at: Optional[str] = None) -> IntakeResult:
        res = IntakeResult()
        with transaction(self.path) as c:
            reply = c.execute("SELECT * FROM report_replies WHERE discord_message_id = ?", (message_id,)).fetchone()
            if reply is not None:
                res.report_id, res.reply_id = reply["report_id"], reply["id"]
                if reply["is_deleted"]:
                    res.skipped = "already_deleted"
                else:
                    self._delete_reply_row(c, reply, res, occurred_at)
                return res
            report = c.execute("SELECT * FROM bug_reports WHERE discord_message_id = ?", (message_id,)).fetchone()
            if report is None:
                res.skipped = "unknown_message"
                return res
            res.report_id = report["id"]
            if report["is_deleted"]:
                res.skipped = "already_deleted"
            else:
                self._delete_report_row(c, report, res, occurred_at)
            return res

    def mark_thread_deleted(self, thread_id: str, occurred_at: Optional[str] = None) -> IntakeResult:
        res = IntakeResult()
        with transaction(self.path) as c:
            report = c.execute("SELECT * FROM bug_reports WHERE discord_thread_id = ?", (thread_id,)).fetchone()
            if report is None:
                res.skipped = "no_report"
                return res
            res.report_id = report["id"]
            if report["source_kind"] == "forum_post":
                if report["is_deleted"]:
                    res.skipped = "already_deleted"
                else:
                    self._delete_report_row(c, report, res, occurred_at)
            else:  # the original channel message still exists; only the thread's replies are gone
                for reply in c.execute("SELECT * FROM report_replies WHERE report_id = ? AND is_deleted = 0",
                                       (report["id"],)).fetchall():
                    self._delete_reply_row(c, reply, res, occurred_at)
            return res

    def reconcile_thread(self, thread_id: str, seen_message_ids: set[str]) -> IntakeResult:
        """Mark stored replies that no longer exist on Discord as deleted. Call only with a COMPLETE history."""
        res = IntakeResult()
        with transaction(self.path) as c:
            report = c.execute("SELECT id FROM bug_reports WHERE discord_thread_id = ?", (thread_id,)).fetchone()
            if report is None:
                res.skipped = "no_report"
                return res
            res.report_id = report["id"]
            for reply in c.execute("SELECT * FROM report_replies WHERE report_id = ? AND is_deleted = 0",
                                   (report["id"],)).fetchall():
                if reply["discord_message_id"] not in seen_message_ids:
                    self._delete_reply_row(c, reply, res, None)
            return res

    # ------------------------------------------------------------------ attachment downloads
    def get_attachment_row(self, attachment_id: int) -> Optional[dict]:
        conn = connect(self.path)
        try:
            row = conn.execute("SELECT * FROM report_attachments WHERE id = ?", (attachment_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def pending_downloads(self, max_attempts: int = 3, limit: int = 200) -> list[int]:
        conn = connect(self.path)
        try:
            rows = conn.execute(
                "SELECT id FROM report_attachments WHERE status='available' AND url != '' AND "
                "download_status IN ('pending','failed') AND download_attempts < ? ORDER BY id LIMIT ?",
                (max_attempts, limit)).fetchall()
            return [r["id"] for r in rows]
        finally:
            conn.close()

    def record_download(self, attachment_id: int, *, status: str, local_path: Optional[str] = None,
                        error: str = "") -> None:
        with transaction(self.path) as c:
            c.execute(
                "UPDATE report_attachments SET download_status = ?, local_path = ?, download_error = ?, "
                "download_attempts = download_attempts + 1 WHERE id = ?",
                (status, local_path, _clip(error, 300), attachment_id))

    # ------------------------------------------------------------------ queries (dashboard / API)
    @staticmethod
    def _attachment_dict(r: sqlite3.Row) -> dict:
        stored = r["download_status"] == "stored" and bool(r["local_path"])
        return {
            "id": r["id"], "discord_id": r["discord_attachment_id"], "reply_id": r["reply_id"],
            "message_id": r["discord_message_id"], "filename": r["filename"], "url": r["url"],
            "content_type": r["content_type"], "size": r["size_bytes"], "width": r["width"], "height": r["height"],
            "status": r["status"], "download_status": r["download_status"],
            "local_url": f"/api/attachments/{r['id']}/file" if stored else None,
            "first_seen_at": r["first_seen_at"], "removed_at": r["removed_at"],
        }

    @staticmethod
    def _report_dict(r: sqlite3.Row) -> dict:
        d = {k: r[k] for k in (
            "id", "report_code", "discord_message_id", "discord_thread_id", "discord_channel_id", "guild_id",
            "reporter_id", "reporter_name", "title", "description", "message_url", "source_kind", "severity",
            "status", "duplicate_of", "investigation_notes", "created_at", "updated_at", "last_activity_at",
            "discord_edited_at", "deleted_at")}
        d["discord_thread_id"] = d["discord_thread_id"] or ""
        d["is_deleted"] = bool(r["is_deleted"])
        keys = r.keys()
        d["ai_status"] = r["ai_status"] if "ai_status" in keys else "Not started"
        d["ai_error"] = r["ai_error"] if "ai_error" in keys else ""
        d["ai_analyzed_at"] = r["ai_analyzed_at"] if "ai_analyzed_at" in keys else None
        try:
            d["ai_analysis"] = json.loads(r["ai_analysis"]) if "ai_analysis" in keys and r["ai_analysis"] else None
        except ValueError:
            d["ai_analysis"] = None
        try:
            d["tags"] = json.loads(r["platform_tags"] or "[]")
        except (KeyError, TypeError, ValueError):
            d["tags"] = []
        return d

    def list_reports(self, limit: int = 100, status: Optional[str] = None, severity: Optional[str] = None,
                     include_deleted: bool = True) -> list[dict]:
        conn = connect(self.path)
        try:
            rows = conn.execute(
                """SELECT r.*,
                     (SELECT COUNT(*) FROM report_replies p WHERE p.report_id = r.id AND p.is_deleted = 0) AS reply_count,
                     (SELECT COUNT(*) FROM report_attachments a WHERE a.report_id = r.id AND a.status != 'removed')
                       AS attachment_count
                   FROM bug_reports r
                   WHERE (? IS NULL OR r.status = ?) AND (? IS NULL OR r.severity = ?) AND (? OR r.is_deleted = 0)
                   ORDER BY r.created_at DESC, r.id DESC LIMIT ?""",
                (status, status, severity, severity, int(include_deleted), limit)).fetchall()
            items = []
            by_id: dict[int, dict] = {}
            for r in rows:
                d = self._report_dict(r)
                d["reply_count"], d["attachment_count"], d["attachments"] = r["reply_count"], r["attachment_count"], []
                items.append(d)
                by_id[d["id"]] = d
            if by_id:
                marks = ",".join("?" * len(by_id))
                for a in conn.execute(
                        f"SELECT * FROM report_attachments WHERE report_id IN ({marks}) AND reply_id IS NULL "
                        "AND status != 'removed' ORDER BY id", tuple(by_id)):
                    by_id[a["report_id"]]["attachments"].append(self._attachment_dict(a))
            return items
        finally:
            conn.close()

    def get_report_detail(self, report_id: int, activity_limit: int = 300) -> Optional[dict]:
        conn = connect(self.path)
        try:
            r = conn.execute("SELECT * FROM bug_reports WHERE id = ?", (report_id,)).fetchone()
            if r is None:
                return None
            d = self._report_dict(r)
            atts = [self._attachment_dict(a) for a in conn.execute(
                "SELECT * FROM report_attachments WHERE report_id = ? ORDER BY id", (report_id,))]
            d["attachments"] = [a for a in atts if a["reply_id"] is None and a["status"] != "removed"]
            d["removed_attachments"] = [a for a in atts if a["reply_id"] is None and a["status"] == "removed"]
            replies = []
            for p in conn.execute("SELECT * FROM report_replies WHERE report_id = ? ORDER BY created_at, id",
                                  (report_id,)):
                replies.append({
                    "id": p["id"], "discord_message_id": p["discord_message_id"], "author_id": p["author_id"],
                    "author_name": p["author_name"], "author_is_bot": bool(p["author_is_bot"]),
                    "content": p["content"], "message_url": p["message_url"],
                    "reply_to_message_id": p["reply_to_message_id"], "created_at": p["created_at"],
                    "edited_at": p["edited_at"], "is_deleted": bool(p["is_deleted"]), "deleted_at": p["deleted_at"],
                    "attachments": [a for a in atts if a["reply_id"] == p["id"]],
                })
            d["replies"] = replies
            d["reply_count"] = sum(1 for p in replies if not p["is_deleted"])
            d["attachment_count"] = sum(1 for a in atts if a["status"] != "removed")
            d["activities"] = self._activities(conn, report_id, activity_limit)
            return d
        finally:
            conn.close()

    @staticmethod
    def _activities(conn, report_id: int, limit: int, before_id: Optional[int] = None) -> list[dict]:
        rows = conn.execute(
            "SELECT * FROM report_activities WHERE report_id = ? AND (? IS NULL OR id < ?) "
            "ORDER BY occurred_at DESC, id DESC LIMIT ?", (report_id, before_id, before_id, limit)).fetchall()
        out = []
        for a in rows:
            try:
                details = json.loads(a["details_json"] or "{}")
            except ValueError:
                details = {}
            out.append({"id": a["id"], "type": a["activity_type"], "actor_id": a["actor_id"],
                        "actor_name": a["actor_name"], "message_id": a["discord_message_id"],
                        "summary": a["summary"], "details": details, "occurred_at": a["occurred_at"],
                        "recorded_at": a["created_at"]})
        return out

    def list_activities(self, report_id: int, limit: int = 100, before_id: Optional[int] = None) -> Optional[list[dict]]:
        conn = connect(self.path)
        try:
            if conn.execute("SELECT 1 FROM bug_reports WHERE id = ?", (report_id,)).fetchone() is None:
                return None
            return self._activities(conn, report_id, limit, before_id)
        finally:
            conn.close()

    def report_id_for_thread(self, thread_id: str) -> Optional[int]:
        conn = connect(self.path)
        try:
            r = conn.execute("SELECT id FROM bug_reports WHERE discord_thread_id = ?", (thread_id,)).fetchone()
            return r["id"] if r else None
        finally:
            conn.close()

    def is_tracked_message(self, message_id: str) -> bool:
        conn = connect(self.path)
        try:
            return conn.execute(
                "SELECT 1 FROM report_replies WHERE discord_message_id = ? UNION ALL "
                "SELECT 1 FROM bug_reports WHERE discord_message_id = ?", (message_id, message_id)).fetchone() is not None
        finally:
            conn.close()

    def overview_counts(self) -> dict:
        conn = connect(self.path)
        try:
            r = conn.execute(
                """SELECT COUNT(*) AS total,
                     COALESCE(SUM(status = 'New'), 0) AS new,
                     COALESCE(SUM(status IN ('Reviewing','In Progress')), 0) AS in_progress,
                     COALESCE(SUM(status = 'Resolved'), 0) AS resolved,
                     COALESCE(SUM(severity IN ('High','Critical')), 0) AS high_or_critical
                   FROM bug_reports WHERE is_deleted = 0""").fetchone()
            return {k: int(r[k]) for k in r.keys()}
        finally:
            conn.close()
