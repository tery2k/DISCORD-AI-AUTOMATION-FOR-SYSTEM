"""Tiny in-process event bus. Phase 1 only publishes; future AI agents subscribe here."""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import Callable

log = logging.getLogger(__name__)

REPORT_CREATED = "report.created"
REPORT_UPDATED = "report.updated"
REPORT_DELETED = "report.deleted"
REPLY_CREATED = "reply.created"
REPLY_UPDATED = "reply.updated"
REPLY_DELETED = "reply.deleted"
ATTACHMENT_ADDED = "attachment.added"
ATTACHMENT_REMOVED = "attachment.removed"

Handler = Callable[[str, dict], None]


class EventBus:
    """Synchronous fan-out. A failing subscriber never breaks intake. Handlers may run in a worker thread."""

    def __init__(self) -> None:
        self._subs: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, event: str, handler: Handler) -> None:
        """Subscribe to one event name, or '*' for all."""
        self._subs[event].append(handler)

    def publish(self, event: str, payload: dict) -> None:
        for handler in [*self._subs.get(event, []), *self._subs.get("*", [])]:
            try:
                handler(event, payload)
            except Exception:  # noqa: BLE001 - isolate subscribers
                log.exception("Event handler failed for %s", event)
