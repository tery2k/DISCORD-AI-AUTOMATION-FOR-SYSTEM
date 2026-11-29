"""Intake service: the single entry point the Discord layer calls. Persists, then publishes events.

All methods are synchronous (SQLite) — async callers run them with asyncio.to_thread.
"""
from __future__ import annotations

import logging
from typing import Optional

from .events import EventBus
from .models import AttachmentInput, IntakeResult, ReplyInput, ReportInput
from .repository import Repository

log = logging.getLogger(__name__)


class IntakeService:
    def __init__(self, repo: Repository, bus: Optional[EventBus] = None):
        self.repo = repo
        self.bus = bus or EventBus()

    def _publish(self, res: IntakeResult) -> IntakeResult:
        for name, payload in res.events:      # only after the transaction committed
            self.bus.publish(name, payload)
        return res

    def ingest_report(self, report: ReportInput) -> IntakeResult:
        return self._publish(self.repo.upsert_report(report))

    def ingest_reply(self, reply: ReplyInput) -> IntakeResult:
        return self._publish(self.repo.upsert_reply(reply))

    def handle_edit(self, message_id: str, content: Optional[str], attachments: Optional[list[AttachmentInput]],
                    edited_at: Optional[str]) -> IntakeResult:
        return self._publish(self.repo.apply_edit(message_id, content, attachments, edited_at))

    def handle_message_delete(self, message_id: str, occurred_at: Optional[str] = None) -> IntakeResult:
        return self._publish(self.repo.mark_message_deleted(message_id, occurred_at))

    def handle_thread_delete(self, thread_id: str, occurred_at: Optional[str] = None) -> IntakeResult:
        return self._publish(self.repo.mark_thread_deleted(thread_id, occurred_at))

    def handle_thread_rename(self, thread_id: str, new_title: str, occurred_at: Optional[str] = None) -> IntakeResult:
        return self._publish(self.repo.update_title(thread_id, new_title, occurred_at))

    def link_thread(self, message_id: str, thread_id: str) -> IntakeResult:
        return self._publish(self.repo.link_thread(message_id, thread_id))

    def reconcile_thread(self, thread_id: str, seen_message_ids: set[str]) -> IntakeResult:
        return self._publish(self.repo.reconcile_thread(thread_id, seen_message_ids))
