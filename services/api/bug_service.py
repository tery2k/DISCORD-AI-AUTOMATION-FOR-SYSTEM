"""PATCH: mark a bug as fixed and announce it in Discord.

Same shape as spark_service.send_idea: the caller passes in a `send` coroutine,
the Discord send happens first, and the database is only updated after Discord
accepted the message. A failed send therefore changes nothing and can be retried.
"""
import asyncio
import logging
from typing import Awaitable, Callable

import database
from config import settings

log = logging.getLogger("pixel-bug-agent.fix")

SendFix = Callable[[int, dict], Awaitable[str]]
GREEN = 0x2ECC71


class BugFixError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


_announcing: set[int] = set()


def build_fix_message(report: dict, note: str) -> dict:
    """Returns {"content": str | None, "embed": dict} for the Discord send."""
    fields = [
        {"name": "Reported issue", "value": (report["title"] or "Untitled bug report")[:1024], "inline": False},
        {"name": "What was fixed", "value": (note.strip() or "The issue has been resolved.")[:1024], "inline": False},
    ]
    if report.get("message_url"):
        fields.append({"name": "Original report", "value": f"[Jump to report]({report['message_url']})", "inline": False})
    reporter_id = str(report.get("reporter_id") or "")
    return {
        "content": f"<@{reporter_id}> your bug report has been fixed." if reporter_id.isdigit() else None,
        "embed": {
            "title": f"✅ Bug #{report['id']} fixed"[:256],
            "color": GREEN,
            "fields": fields,
            "footer": {"text": "PATCH · Pixel Agency"},
        },
    }


def target_channel_id(report: dict) -> int:
    """BUG_FIXED_CHANNEL_ID if configured, otherwise the report's own forum thread."""
    if settings.bug_fixed_channel_id:
        return settings.bug_fixed_channel_id
    try:
        return int(report["discord_thread_id"])
    except (TypeError, ValueError):
        raise BugFixError(422, "This report has no valid Discord thread to reply in. Set BUG_FIXED_CHANNEL_ID.")


async def announce_fixed(report_id: int, note: str, send: SendFix) -> dict:
    report = database.get_report(report_id)
    if report is None:
        raise BugFixError(404, "Bug report not found")
    if report_id in _announcing or (report["fix_notified_at"] and report["status"] == "Resolved"):
        raise BugFixError(409, "This bug was already announced as fixed")
    channel_id = target_channel_id(report)
    note = (note or "").strip()
    _announcing.add(report_id)
    try:
        message_id = await send(channel_id, build_fix_message(report, note))
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        log.exception("PATCH could not announce fix for bug #%s", report_id)
        raise BugFixError(502, f"Discord send failed: {type(exc).__name__}")
    finally:
        _announcing.discard(report_id)
    try:
        updated = database.record_fix(report_id, note, str(channel_id), str(message_id))
    except Exception:
        log.exception("Fix for bug #%s was posted (message %s) but could not be saved", report_id, message_id)
        raise BugFixError(500, "The fix was posted to Discord but could not be saved. Do not press the button again.")
    if updated is None:
        raise BugFixError(404, "Bug report not found")
    return updated
