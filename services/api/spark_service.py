import asyncio
import logging
from typing import Awaitable, Callable

import spark_db
import spark_engine
from config import settings

log = logging.getLogger("pixel-bug-agent.spark")

MIN_SUGGESTION_CHARS = 10
MAX_CONSECUTIVE_AI_FAILURES = 3
MAX_SCHEDULED_ATTEMPTS = 3
SendEmbed = Callable[[int, dict], Awaitable[str]]


class SparkSendError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


_run_lock = asyncio.Lock()
_sending: set[int] = set()


def is_running() -> bool:
    return _run_lock.locked()


def collect(item: dict) -> dict | None:
    """Store one Discord suggestion. Returns None for empty, too-short, or already-stored messages."""
    if len((item.get("content") or "").strip()) < MIN_SUGGESTION_CHARS:
        return None
    item = {**item, "content": item["content"].strip()}
    return spark_db.save_suggestion(item, settings.spark_group_threshold)


def build_embed(evaluation: dict, rank: int) -> dict:
    result = evaluation["result"]
    scores = result["scores"]
    supporters = evaluation["supporter_count"]
    footer = f"Score {evaluation['score']}/100 · {supporters} supporter{'s' if supporters != 1 else ''} · {evaluation['suggestion_count']} suggestion{'s' if evaluation['suggestion_count'] != 1 else ''}"
    return {
        "title": f"#{rank} · {result['feature_name']}"[:256],
        "color": 0xF5A623,
        "fields": [
            {"name": "Problem it solves", "value": result["problem"][:1024], "inline": False},
            {"name": "Proposed functionality", "value": result["functionality"][:1024], "inline": False},
            {"name": "Expected benefits", "value": "\n".join(f"• {b}" for b in result["benefits"])[:1024], "inline": False},
            {
                "name": "Feasibility & complexity",
                "value": f"Feasibility: **{spark_engine.level(scores['feasibility'])}** ({scores['feasibility']}/10) · Complexity: **{spark_engine.level(scores['complexity'])}** ({scores['complexity']}/10)\n{result['feasibility_notes']}"[:1024],
                "inline": False,
            },
            {"name": "Reason for selection", "value": result["reason"][:1024], "inline": False},
        ],
        "footer": {"text": ("SPARK · " + footer)[:2048]},
    }


async def evaluate_pending(run_id: int, max_attempts: int | None) -> tuple[int, int, str]:
    evaluated = failed = consecutive = 0
    abort = ""
    for group in spark_db.groups_needing_evaluation(max_attempts):
        suggestions = [s for s in spark_db.group_suggestions(group["id"]) if s["duplicate_of"] is None]
        result, error = await spark_engine.evaluate_idea(suggestions)
        if result is None:
            spark_db.record_failure(group["id"], error)
            failed += 1
            consecutive += 1
            if consecutive >= MAX_CONSECUTIVE_AI_FAILURES:
                abort = f"Stopped after {consecutive} consecutive AI failures: {error}"
                break
            continue
        consecutive = 0
        total_supporters = len({s["author_id"] or s["discord_message_id"] for s in spark_db.group_suggestions(group["id"])})
        spark_db.save_evaluation(group["id"], run_id, spark_engine.compute_score(result["scores"], total_supporters), result)
        evaluated += 1
    return evaluated, failed, abort


async def notify_top(send: SendEmbed) -> tuple[int, str]:
    channel_id = settings.spark_report_channel_id
    if not channel_id:
        return 0, "SPARK_REPORT_CHANNEL_ID is not configured"
    candidates = [
        e for e in spark_db.latest_evaluations()
        if e["score"] >= settings.spark_min_score and not e["dismissed_at"]
    ]
    notified_ids = {e["group_id"] for e in candidates if e["notified_at"]}
    selected = [e for e in candidates if e["group_id"] not in notified_ids][:max(0, settings.spark_top_n)]
    sent = 0
    for rank, evaluation in enumerate(selected, start=1):
        try:
            message_id = await send(channel_id, build_embed(evaluation, rank))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("SPARK could not send recommendation for group %s", evaluation["group_id"])
            return sent, f"Discord send failed: {type(exc).__name__}"
        if spark_db.record_notification(evaluation["group_id"], evaluation["evaluation_id"], str(channel_id), str(message_id)):
            sent += 1
    return sent, ""


async def send_idea(group_id: int, send: SendEmbed) -> dict:
    """Send one reviewed idea to the report channel on the user's request."""
    channel_id = settings.spark_report_channel_id
    if not channel_id:
        raise SparkSendError(503, "SPARK_REPORT_CHANNEL_ID is not configured")
    ranked = spark_db.latest_evaluations()
    position = next((i for i, e in enumerate(ranked) if e["group_id"] == group_id), None)
    if position is None:
        raise SparkSendError(404, "Idea has not been evaluated")
    evaluation = ranked[position]
    if evaluation["notified_at"] or group_id in _sending:
        raise SparkSendError(409, "This idea was already sent to Discord")
    if evaluation["dismissed_at"]:
        raise SparkSendError(409, "This idea was skipped. Restore it before sending")
    _sending.add(group_id)
    try:
        message_id = await send(channel_id, build_embed(evaluation, position + 1))
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        log.exception("SPARK could not send idea %s", group_id)
        raise SparkSendError(502, f"Discord send failed: {type(exc).__name__}")
    finally:
        _sending.discard(group_id)
    spark_db.record_notification(group_id, evaluation["evaluation_id"], str(channel_id), str(message_id))
    return next(e for e in spark_db.latest_evaluations() if e["group_id"] == group_id)


BULK_LIMIT = 25


def _ready_ideas() -> list[dict]:
    """Evaluated, not sent, not skipped, and scoring at least SPARK_MIN_SCORE (best first)."""
    return [
        e for e in spark_db.latest_evaluations()
        if not e["notified_at"] and not e["dismissed_at"] and e["score"] >= settings.spark_min_score
    ]


def reporting_summary() -> dict:
    ideas = spark_db.latest_evaluations()
    open_ideas = [e for e in ideas if not e["notified_at"] and not e["dismissed_at"]]
    ready = _ready_ideas()
    stats = spark_db.stats()
    return {
        "channel_configured": bool(settings.spark_report_channel_id),
        "auto_notify": settings.spark_auto_notify,
        "min_score": settings.spark_min_score,
        "running": is_running(),
        "pending_suggestions": stats["pending_suggestions"],
        "ready_to_send": len(ready),
        "below_min_score": len(open_ideas) - len(ready),
        "skipped": stats["dismissed_groups"],
        "sent": stats["notified_groups"],
    }


async def send_pending(send: SendEmbed, limit: int = BULK_LIMIT) -> dict:
    """Send every ready idea, best score first. Ideas below SPARK_MIN_SCORE stay for manual review."""
    if not settings.spark_report_channel_id:
        raise SparkSendError(503, "SPARK_REPORT_CHANNEL_ID is not configured")
    sent = 0
    errors: list[str] = []
    for idea in _ready_ideas()[:limit]:
        try:
            await send_idea(idea["group_id"], send)
            sent += 1
        except SparkSendError as exc:
            if exc.status_code == 409:
                continue
            errors.append(f"{idea['result']['feature_name']}: {exc.message}")
            if exc.status_code in (502, 503):
                break
    return {"sent": sent, "errors": errors, "remaining": len(_ready_ideas())}


def _find_idea(group_id: int) -> dict:
    idea = next((e for e in spark_db.latest_evaluations() if e["group_id"] == group_id), None)
    if idea is None:
        raise SparkSendError(404, "Idea has not been evaluated")
    return idea


def dismiss_idea(group_id: int) -> dict:
    """Skip an evaluated idea so it is never sent to Discord unless restored."""
    idea = _find_idea(group_id)
    if idea["notified_at"]:
        raise SparkSendError(409, "This idea was already sent to Discord")
    spark_db.dismiss_idea(group_id)
    return _find_idea(group_id)


def restore_idea(group_id: int) -> dict:
    _find_idea(group_id)
    spark_db.restore_idea(group_id)
    return _find_idea(group_id)


async def run_evaluation(trigger: str, send: SendEmbed, notify: bool = True) -> dict | None:
    """Returns the finished run record, or None if another run is already in progress."""
    if _run_lock.locked():
        return None
    async with _run_lock:
        run_id = spark_db.start_run(trigger)
        evaluated = failed = notified = 0
        errors: list[str] = []
        try:
            evaluated, failed, abort = await evaluate_pending(run_id, MAX_SCHEDULED_ATTEMPTS if trigger == "scheduled" else None)
            if abort:
                errors.append(abort)
            if notify:
                notified, notify_error = await notify_top(send)
                if notify_error:
                    errors.append(notify_error)
        except asyncio.CancelledError:
            spark_db.finish_run(run_id, "Cancelled", evaluated, failed, notified, "Run cancelled")
            raise
        except Exception as exc:
            log.exception("SPARK run %s crashed", run_id)
            errors.append(f"Unexpected error: {type(exc).__name__}")
        status = "Failed" if errors and not (evaluated or notified) else "Partial" if errors else "Completed"
        spark_db.finish_run(run_id, status, evaluated, failed, notified, "; ".join(errors))
        return next(r for r in spark_db.list_runs(5) if r["id"] == run_id)


async def schedule_loop(send: SendEmbed) -> None:
    interval = settings.spark_interval_hours * 3600
    if interval <= 0:
        return
    while True:
        await asyncio.sleep(interval)
        try:
            await run_evaluation("scheduled", send, notify=settings.spark_auto_notify)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("SPARK scheduled run failed")
