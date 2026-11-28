import asyncio
import logging
from typing import Awaitable, Callable

import database
from config import settings

log = logging.getLogger("pixel-bug-agent.patch")

SendEmbed = Callable[[int, dict], Awaitable[str]]

SEVERITY_COLORS = {
    "Critical": 0xE5484D,
    "High": 0xF5A623,
    "Medium": 0xF7D038,
    "Low": 0x3DD68C,
    "Untriaged": 0x8B8D98,
}


class PatchSendError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


_sending: set[int] = set()


def _clip(value, limit: int) -> str:
    text = str(value or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "\u2026"


def _bullets(items, count: int, limit: int) -> str:
    lines = [f"\u2022 {_clip(item, 200)}" for item in (items or [])[:count] if str(item).strip()]
    return _clip("\n".join(lines), limit)


def build_embed(report: dict) -> dict:
    """Discord embed for one bug report. Kept well under Discord's 6000-character embed limit."""
    analysis = report.get("ai_analysis") or None
    severity = report.get("severity") or "Untriaged"
    fields: list[dict] = []

    def add(name: str, value: str, inline: bool = False) -> None:
        if value:
            fields.append({"name": name, "value": value, "inline": inline})

    overview = f"Severity: **{severity}** \u00b7 Status: **{report.get('status', 'New')}**"
    if analysis:
        overview += f" \u00b7 Category: **{analysis.get('category', 'Other')}**"
    add("Overview", overview)
    add("Reporter", _clip(report.get("reporter_name") or "Unknown", 100), inline=True)
    if report.get("tags"):
        add("Tags", _clip(", ".join(f"#{t}" for t in report["tags"]), 200), inline=True)
    add("Description", _clip(report.get("description") or "No description provided.", 600))

    if analysis:
        add("Likely root cause", _clip(analysis.get("root_cause"), 600))
        add("Affected component", _clip(analysis.get("affected_component"), 300))
        add("Investigation steps", _bullets(analysis.get("investigation_steps"), 5, 700))
        add("Suggested fix", _clip(analysis.get("suggested_fix"), 600))
        add("Missing information", _bullets(analysis.get("missing_information"), 4, 500))
        confidence = analysis.get("confidence")
        if confidence is not None:
            add("Confidence", f"{confidence}% \u2014 {_clip(analysis.get('confidence_explanation'), 300)}")
    else:
        add("AI analysis", "Not available for this report yet.")

    if report.get("duplicate_of") is not None:
        add("Possible duplicate", f"Linked to report #{report['duplicate_of']}", inline=True)
    if report.get("attachments"):
        add("Attachments", f"{len(report['attachments'])} file(s) on the original post", inline=True)
    if report.get("message_url"):
        add("Original report", _clip(report["message_url"], 300))

    return {
        "title": _clip(f"Bug #{report['id']} \u00b7 {report.get('title') or 'Untitled bug report'}", 256),
        "color": SEVERITY_COLORS.get(severity, SEVERITY_COLORS["Untriaged"]),
        "fields": fields,
        "footer": {"text": "PATCH \u00b7 AI preliminary triage. Verify before changing code."},
    }


async def send_report(report_id: int, send: SendEmbed) -> dict:
    """Post one bug report to the report channel on the user's request."""
    channel_id = settings.bug_report_channel_id
    if not channel_id:
        raise PatchSendError(503, "BUG_REPORT_CHANNEL_ID is not configured")
    report = database.get_report(report_id)
    if report is None:
        raise PatchSendError(404, "Bug report not found")
    if report.get("reported_at") or report_id in _sending:
        raise PatchSendError(409, "This report was already sent to Discord")
    _sending.add(report_id)
    try:
        message_id = await send(channel_id, build_embed(report))
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        log.exception("PATCH could not send bug report %s", report_id)
        raise PatchSendError(502, f"Discord send failed: {type(exc).__name__}")
    finally:
        _sending.discard(report_id)
    database.mark_reported(report_id, str(channel_id), str(message_id))
    return database.get_report(report_id)


async def auto_notify(report_id: int, send: SendEmbed) -> None:
    """Called after an AI analysis finishes. Only posts when BUG_AUTO_NOTIFY is on; never raises."""
    if not settings.bug_auto_notify or not settings.bug_report_channel_id:
        return
    try:
        await send_report(report_id, send)
    except PatchSendError as exc:
        log.warning("PATCH auto-send skipped for bug #%s: %s", report_id, exc.message)
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("PATCH auto-send crashed for bug #%s", report_id)


BULK_LIMIT = 25


def reporting_summary() -> dict:
    return {
        "channel_configured": bool(settings.bug_report_channel_id),
        "auto_notify": settings.bug_auto_notify,
        **database.report_stats(),
    }


async def send_pending(send: SendEmbed, limit: int = BULK_LIMIT) -> dict:
    """Send every ready report (oldest first). Skips duplicates and reports still being analyzed."""
    if not settings.bug_report_channel_id:
        raise PatchSendError(503, "BUG_REPORT_CHANNEL_ID is not configured")
    sent = 0
    errors: list[str] = []
    for report_id in database.list_ready_report_ids(limit):
        try:
            await send_report(report_id, send)
            sent += 1
        except PatchSendError as exc:
            if exc.status_code == 409:
                continue
            errors.append(f"Bug #{report_id}: {exc.message}")
            if exc.status_code in (502, 503):
                break  # Discord is rejecting sends; do not keep hammering it
    return {"sent": sent, "errors": errors, "remaining": database.report_stats()["ready_to_send"]}
