"""Discord gateway client for Phase 1 intake (requires discord.py >= 2.4).

Event handlers never raise into the gateway loop; every failure is logged and surfaced in RuntimeState.
On every (re)connect a backfill re-reads the designated channel so anything missed while the bot was
down is stored, and offline edits/deletions are detected. All writes are idempotent (see repository.py).
"""
from __future__ import annotations

import asyncio
import functools
import logging
from typing import Optional

import discord

from .attachments import AttachmentStore
from .config import Config
from .db import utcnow
from .discord_adapter import (edit_from_payload_data, iso, reply_from_message, report_from_channel_message,
                              report_from_forum_post)
from .intake import IntakeService
from .models import IntakeResult
from .routing import CHANNEL_REPORT, FORUM_STARTER, IGNORE, THREAD_REPLY, classify_message
from .state import RuntimeState

log = logging.getLogger(__name__)
STARTER_RETRY_DELAYS = (1.0, 2.0, 4.0)     # Discord can announce a forum post before its first message is readable


def guarded(fn):
    @functools.wraps(fn)
    async def wrapper(self: "PixelBugClient", *args, **kwargs):
        try:
            return await fn(self, *args, **kwargs)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - a bad event must never kill the gateway loop
            log.exception("Intake handler %s failed", fn.__name__)
            self.state.last_error = f"{fn.__name__}: {exc}"
    return wrapper


class PixelBugClient(discord.Client):
    def __init__(self, cfg: Config, service: IntakeService, store: Optional[AttachmentStore], state: RuntimeState):
        intents = discord.Intents.default()
        intents.message_content = True          # privileged: enable "Message Content Intent" in the Developer Portal
        super().__init__(intents=intents)
        self.cfg, self.service, self.store, self.state = cfg, service, store, state
        self.channel: Optional[discord.abc.GuildChannel] = None
        self.mode = ""
        self._sync_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()

    # ------------------------------------------------------------------ plumbing
    async def _run(self, fn, *args):
        return await asyncio.to_thread(fn, *args)

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _queue_downloads(self, res: IntakeResult) -> None:
        if self.store and self.store.enabled and res.new_attachment_ids:
            self._spawn(self._run(self.store.download_many, list(res.new_attachment_ids)))

    def _touch(self) -> None:
        self.state.last_event_at = utcnow()

    async def _resolve_channel(self) -> bool:
        if self.mode and self.channel is not None:
            return True
        channel_id = int(self.cfg.channel_id)
        try:
            channel = self.get_channel(channel_id) or await self.fetch_channel(channel_id)
        except (discord.NotFound, discord.Forbidden) as exc:
            self.state.last_error = f"Cannot access channel {channel_id}: {exc}"
            log.error(self.state.last_error)
            return False
        if isinstance(channel, discord.ForumChannel):
            self.mode = "forum"
        elif isinstance(channel, discord.TextChannel):
            self.mode = "text"
        else:
            self.state.last_error = f"Channel {channel_id} must be a forum or text channel, got {type(channel).__name__}"
            log.error(self.state.last_error)
            return False
        self.channel = channel
        self.state.channel_mode = self.mode
        self.state.last_error = ""
        log.info("Watching %s channel #%s (%s)", self.mode, getattr(channel, "name", channel_id), channel_id)
        return True

    # ------------------------------------------------------------------ connection lifecycle
    @guarded
    async def on_ready(self) -> None:
        self.state.discord_connected = True
        log.info("Connected as %s", self.user)
        if await self._resolve_channel():
            self._spawn(self._startup_sync())

    async def on_disconnect(self) -> None:
        self.state.discord_connected = False

    async def on_resumed(self) -> None:
        self.state.discord_connected = True

    # ------------------------------------------------------------------ live events
    @guarded
    async def on_thread_create(self, thread: discord.Thread) -> None:
        if str(thread.parent_id) != self.cfg.channel_id or not await self._resolve_channel():
            return
        self._touch()
        await self._ensure_thread_report(thread)

    @guarded
    async def on_message(self, message: discord.Message) -> None:
        if not await self._resolve_channel():
            return
        kind = classify_message(message, channel_id=self.cfg.channel_id, mode=self.mode,
                                own_user_id=self.user.id if self.user else None)
        if kind == IGNORE:
            return
        self._touch()
        if kind == FORUM_STARTER:
            res = await self._run(self.service.ingest_report, report_from_forum_post(message.channel, message))
            self._queue_downloads(res)
            await self._ack_forum_report(message.channel, res)
        elif kind == CHANNEL_REPORT:
            self._queue_downloads(await self._run(self.service.ingest_report, report_from_channel_message(message)))
        elif kind == THREAD_REPLY:
            await self._handle_reply(message)

    @guarded
    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent) -> None:
        data = payload.data or {}
        if "content" not in data and "attachments" not in data:
            return                                        # e.g. a link-embed refresh: nothing the user changed
        message_id = str(payload.message_id)
        if not await self._run(self.service.repo.is_tracked_message, message_id):
            return
        self._touch()
        content, attachments, edited_at = edit_from_payload_data({**data, "id": message_id})
        self._queue_downloads(await self._run(self.service.handle_edit, message_id, content, attachments, edited_at))

    @guarded
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent) -> None:
        self._touch()
        await self._run(self.service.handle_message_delete, str(payload.message_id))

    @guarded
    async def on_raw_bulk_message_delete(self, payload: discord.RawBulkMessageDeleteEvent) -> None:
        self._touch()
        for message_id in payload.message_ids:
            await self._run(self.service.handle_message_delete, str(message_id))

    @guarded
    async def on_raw_thread_delete(self, payload: discord.RawThreadDeleteEvent) -> None:
        if str(payload.parent_id) != self.cfg.channel_id:
            return
        self._touch()
        await self._run(self.service.handle_thread_delete, str(payload.thread_id))

    @guarded
    async def on_raw_thread_update(self, payload: discord.RawThreadUpdateEvent) -> None:
        thread = payload.thread
        name = thread.name if thread is not None else (payload.data or {}).get("name")
        if name:
            self._touch()
            await self._run(self.service.handle_thread_rename, str(payload.thread_id), name, iso(None))

    # ------------------------------------------------------------------ report / reply helpers
    async def _fetch_forum_starter(self, thread: discord.Thread) -> Optional[discord.Message]:
        cached = getattr(thread, "starter_message", None)
        if cached is not None:
            return cached
        for attempt in range(len(STARTER_RETRY_DELAYS) + 1):
            try:
                return await thread.fetch_message(thread.id)
            except discord.Forbidden:
                log.warning("Missing access to read the first message of thread %s", thread.id)
                return None
            except (discord.NotFound, discord.HTTPException) as exc:
                if attempt == len(STARTER_RETRY_DELAYS):
                    log.warning("First message of thread %s unavailable (%s); storing metadata only", thread.id, exc)
                    return None
                await asyncio.sleep(STARTER_RETRY_DELAYS[attempt])
        return None

    async def _ensure_thread_report(self, thread: discord.Thread) -> bool:
        """Make sure a report exists for this thread. Returns True if one exists afterwards."""
        if self.mode == "forum":
            starter = await self._fetch_forum_starter(thread)
            res = await self._run(self.service.ingest_report, report_from_forum_post(thread, starter))
            self._queue_downloads(res)
            await self._ack_forum_report(thread, res)
            return res.report_id is not None
        linked = await self._run(self.service.link_thread, str(thread.id), str(thread.id))
        if linked.report_id is not None:
            return True
        try:                                             # thread was started from a message we have not stored yet
            origin = await self.channel.fetch_message(thread.id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as exc:
            log.warning("Origin message of thread %s unavailable: %s", thread.id, exc)
            return False
        if classify_message(origin, channel_id=self.cfg.channel_id, mode=self.mode,
                            own_user_id=self.user.id if self.user else None) != CHANNEL_REPORT:
            return False
        report = report_from_channel_message(origin)
        report.thread_id = str(thread.id)
        res = await self._run(self.service.ingest_report, report)
        self._queue_downloads(res)
        return res.report_id is not None

    async def _ack_forum_report(self, thread: discord.Thread, res: IntakeResult) -> None:
        if not res.created or res.report_id is None:
            return
        detail = await self._run(self.service.repo.get_report_detail, res.report_id)
        code = detail.get("report_code") if detail else None
        if not code:
            return
        sender = getattr(thread, "send", None)
        if sender is None:
            log.debug("Thread %s does not expose send(); intake remains successful", getattr(thread, "id", "?"))
            return
        try:
            await sender(f"Bug report received: **{code}**. Thanks for reporting it!")
        except (discord.Forbidden, discord.HTTPException) as exc:
            log.warning("Could not acknowledge report %s: %s", code, exc)

    async def _handle_reply(self, message: discord.Message) -> None:
        reply = reply_from_message(message)
        res = await self._run(self.service.ingest_reply, reply)
        if res.skipped == "no_report" and await self._ensure_thread_report(message.channel):
            res = await self._run(self.service.ingest_reply, reply)
        self._queue_downloads(res)

    # ------------------------------------------------------------------ restart / reconnect recovery
    async def _startup_sync(self) -> None:
        async with self._sync_lock:
            try:
                await self._backfill()
                if self.store:
                    await self._run(self.store.retry_pending)
                self.state.last_sync_at = utcnow()
                log.info("Startup sync finished")
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.exception("Startup sync failed")
                self.state.last_error = f"startup sync: {exc}"

    async def _backfill(self) -> None:
        assert self.channel is not None
        own_id = self.user.id if self.user else None
        threads: dict[int, discord.Thread] = {t.id: t for t in self.channel.threads}
        try:
            async for t in self.channel.archived_threads(limit=self.cfg.backfill_threads):
                threads.setdefault(t.id, t)
        except (discord.Forbidden, discord.HTTPException) as exc:
            log.warning("Could not list archived threads: %s", exc)
        if self.mode == "text":
            try:
                async for m in self.channel.history(limit=self.cfg.backfill_messages, oldest_first=True):
                    if classify_message(m, channel_id=self.cfg.channel_id, mode="text", own_user_id=own_id) == CHANNEL_REPORT:
                        self._queue_downloads(await self._run(self.service.ingest_report, report_from_channel_message(m)))
            except (discord.Forbidden, discord.HTTPException) as exc:
                log.warning("Could not read channel history: %s", exc)
        for thread in threads.values():
            try:
                await self._sync_thread(thread)
            except (discord.Forbidden, discord.HTTPException) as exc:
                log.warning("Skipping thread %s during sync: %s", thread.id, exc)

    async def _sync_thread(self, thread: discord.Thread) -> None:
        if not await self._ensure_thread_report(thread):
            return
        own_id = self.user.id if self.user else None
        seen: set[str] = {str(thread.id)}
        count = 0
        async for m in thread.history(limit=self.cfg.backfill_messages, oldest_first=True):
            count += 1
            seen.add(str(m.id))
            if classify_message(m, channel_id=self.cfg.channel_id, mode=self.mode, own_user_id=own_id) == THREAD_REPLY:
                self._queue_downloads(await self._run(self.service.ingest_reply, reply_from_message(m)))
        if count < self.cfg.backfill_messages:            # only trust the history when we read all of it
            await self._run(self.service.reconcile_thread, str(thread.id), seen)

    async def close(self) -> None:
        self.state.discord_connected = False
        await super().close()
