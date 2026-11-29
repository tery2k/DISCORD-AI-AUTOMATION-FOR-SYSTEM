"""Phase 1 bug intake: persist a Discord bug report, then (and only then) acknowledge it in Discord.

Kept free of discord/fastapi imports so the ordering rules can be unit-tested without a Discord connection.
bot.py decides *whether* a message is a bug report; this module decides what happens after it was accepted.
"""
import asyncio
import logging
from typing import Awaitable, Callable

log = logging.getLogger("pixel-bug-agent")


async def persist_then_acknowledge(
    report: dict,
    *,
    save: Callable[[dict], int | None],
    after_save: Callable[[int], Awaitable[None]],
    acknowledge: Callable[[int], Awaitable[None]],
) -> int | None:
    """Save the report; if it is new, run `after_save` (AI scheduling) and then send the acknowledgment.

    - A duplicate (save returns None) triggers nothing: no AI run, no second acknowledgment.
    - If saving raises, nothing is acknowledged, so the reporter is never told about a report that was not stored.
    - An acknowledgment failure is logged and swallowed. The report is already safely stored.
    """
    report_id = await asyncio.to_thread(save, report)
    if report_id is None:
        return None
    await after_save(report_id)
    try:
        await acknowledge(report_id)
    except Exception:
        log.exception("Bug #%s was saved but the Discord acknowledgment failed", report_id)
    return report_id
