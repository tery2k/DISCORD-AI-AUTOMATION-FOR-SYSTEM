"""Exercises PixelBugClient with a minimal fake `discord` module (the real library is not needed to run these)."""
import asyncio
import sys
import types
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace as NS

# ---- minimal fake of the discord.py surface the client touches -------------------------------------------
fake = types.ModuleType("discord")


class _Err(Exception):
    pass


class NotFound(_Err): pass
class Forbidden(_Err): pass
class HTTPException(_Err): pass


class Client:
    def __init__(self, intents=None):
        self.user = NS(id=999)
        self._channels = {}
    def get_channel(self, cid): return self._channels.get(cid)
    async def fetch_channel(self, cid): raise NotFound("unknown channel")
    async def close(self): pass


class ForumChannel:
    def __init__(self, cid, threads=(), archived=()):
        self.id, self.name, self.threads, self._archived = cid, "bugs", list(threads), list(archived)
    async def archived_threads(self, limit=100):
        for t in self._archived:
            yield t


class TextChannel(ForumChannel):
    def __init__(self, cid, messages=(), **kw):
        super().__init__(cid, **kw)
        self.messages = list(messages)
    async def history(self, limit=100, oldest_first=True):
        for m in self.messages:
            yield m
    async def fetch_message(self, mid):
        for m in self.messages:
            if m.id == mid:
                return m
        raise NotFound("gone")


class Thread:
    def __init__(self, tid, parent_id, name="Crash", messages=(), fail_starter_times=0, forbid=False):
        self.id, self.parent_id, self.name = tid, parent_id, name
        self.guild, self.owner_id, self.owner = NS(id=77), 5, NS(id=5, display_name="Alice", name="Alice", bot=False)
        self.created_at = datetime(2026, 11, 29, 1, 0, tzinfo=timezone.utc)
        self.starter_message = None
        self.messages, self._fails, self._forbid = list(messages), fail_starter_times, forbid
    async def fetch_message(self, mid):
        if self._forbid:
            raise Forbidden("no access")
        if self._fails > 0:
            self._fails -= 1
            raise NotFound("not yet")
        for m in self.messages:
            if m.id == mid:
                return m
        raise NotFound("gone")
    async def history(self, limit=100, oldest_first=True):
        for m in self.messages:
            yield m


fake.NotFound, fake.Forbidden, fake.HTTPException = NotFound, Forbidden, HTTPException
fake.Client, fake.ForumChannel, fake.TextChannel, fake.Thread = Client, ForumChannel, TextChannel, Thread
fake.Intents = types.SimpleNamespace(default=lambda: NS(message_content=False))
for name in ("Message", "RawMessageUpdateEvent", "RawMessageDeleteEvent", "RawBulkMessageDeleteEvent",
             "RawThreadDeleteEvent", "RawThreadUpdateEvent"):
    setattr(fake, name, type(name, (), {}))
fake.abc = types.SimpleNamespace(GuildChannel=object)
_real = sys.modules.get("discord")
sys.modules["discord"] = fake
from pixel_agency import discord_bot  # noqa: E402
from pixel_agency.config import Config  # noqa: E402
from pixel_agency.state import RuntimeState  # noqa: E402
from tests.helpers import DbTestCase  # noqa: E402
if _real is None:
    sys.modules.pop("discord", None)
else:
    sys.modules["discord"] = _real

DT = datetime(2026, 11, 29, 1, 0, tzinfo=timezone.utc)


def user(uid=5, name="Alice", bot=False):
    return NS(id=uid, display_name=name, name=name, bot=bot)


def msg(mid, channel, content="hi", author=None, atts=(), mtype=0, **kw):
    return NS(id=mid, channel=channel, author=author or user(), content=content, type=mtype, attachments=list(atts),
              created_at=DT, edited_at=None, guild=NS(id=77), reference=None,
              jump_url=f"https://discord.com/channels/77/{channel.id}/{mid}", **kw)


def att(i):
    return NS(id=i, filename="a.png", url="https://cdn.discordapp.com/a.png", proxy_url="", content_type="image/png",
              size=1, width=1, height=1)


class BotTests(DbTestCase):
    def make(self, channel, mode):
        self.state = RuntimeState(discord_enabled=True)
        cfg = Config(channel_id="9")
        self.client = discord_bot.PixelBugClient(cfg, self.svc, None, self.state)
        self.client._channels = {9: channel}
        self.client.channel, self.client.mode = channel, mode
        return self.client

    def run_(self, coro):
        return asyncio.run(coro)

    def test_forum_post_then_reply_then_edit_and_delete(self):
        forum = ForumChannel(9)
        c = self.make(forum, "forum")
        thread = Thread(500, 9, "Crash on login")
        starter = msg(500, thread, "steps", atts=[att(1)])
        thread.messages = [starter]

        async def flow():
            await c.on_thread_create(thread)
            await c.on_message(starter)                                   # duplicate of the above
            await c.on_message(msg(501, thread, "me too", author=user(6, "Bob")))
            await c.on_raw_message_edit(NS(message_id=501, data={"content": "me too!", "attachments": [],
                                                                  "edited_timestamp": "2026-11-29T02:00:00+00:00"}))
            await c.on_raw_message_edit(NS(message_id=501, data={"embeds": []}))   # embed-only: ignored
            await c.on_raw_message_delete(NS(message_id=501))
        self.run_(flow())
        reports = self.repo.list_reports()
        self.assertEqual(len(reports), 1)
        d = self.repo.get_report_detail(reports[0]["id"])
        self.assertEqual(d["replies"][0]["content"], "me too!")
        self.assertTrue(d["replies"][0]["is_deleted"])
        self.assertEqual(len(d["attachments"]), 1)
        self.assertEqual(self.activity_types(d["id"]),
                         ["report_created", "reply_added", "reply_edited", "reply_deleted"])
        self.assertEqual(self.state.last_error, "")

    def test_reply_in_thread_we_never_saw_creates_the_report_first(self):
        c = self.make(ForumChannel(9), "forum")
        thread = Thread(500, 9)
        thread.messages = [msg(500, thread, "orig")]
        self.run_(c.on_message(msg(501, thread, "late reply", author=user(6, "Bob"))))
        d = self.repo.get_report_detail(self.repo.list_reports()[0]["id"])
        self.assertEqual((d["description"], d["replies"][0]["content"]), ("orig", "late reply"))

    def test_starter_not_readable_yet_is_retried_then_filled_in(self):
        discord_bot.STARTER_RETRY_DELAYS = (0.0, 0.0, 0.0)
        c = self.make(ForumChannel(9), "forum")
        thread = Thread(500, 9, fail_starter_times=2)
        thread.messages = [msg(500, thread, "arrived")]
        self.run_(c.on_thread_create(thread))
        self.assertEqual(self.repo.get_report_detail(self.repo.list_reports()[0]["id"])["description"], "arrived")

    def test_unreadable_starter_stores_metadata_then_on_message_completes_it(self):
        discord_bot.STARTER_RETRY_DELAYS = (0.0,)
        c = self.make(ForumChannel(9), "forum")
        thread = Thread(500, 9, forbid=True)
        self.run_(c.on_thread_create(thread))
        rid = self.repo.list_reports()[0]["id"]
        self.assertEqual(self.repo.get_report_detail(rid)["description"], "")
        self.run_(c.on_message(msg(500, thread, "now visible")))
        self.assertEqual(self.repo.get_report_detail(rid)["description"], "now visible")
        self.assertEqual(len(self.repo.list_reports()), 1)

    def test_thread_rename_and_delete(self):
        c = self.make(ForumChannel(9), "forum")
        thread = Thread(500, 9, "Old")
        thread.messages = [msg(500, thread)]
        async def flow():
            await c.on_thread_create(thread)
            await c.on_raw_thread_update(NS(thread_id=500, thread=NS(name="New"), data={}))
            await c.on_raw_thread_delete(NS(thread_id=500, parent_id=9))
            await c.on_raw_thread_delete(NS(thread_id=777, parent_id=1))      # other channel: ignored
        self.run_(flow())
        d = self.repo.get_report_detail(self.repo.list_reports()[0]["id"])
        self.assertEqual(d["title"], "New")
        self.assertTrue(d["is_deleted"])

    def test_messages_from_other_channels_are_ignored(self):
        c = self.make(ForumChannel(9), "forum")
        other = Thread(600, 8)
        self.run_(c.on_message(msg(600, other)))
        self.assertEqual(self.repo.list_reports(), [])

    def test_handler_errors_never_propagate(self):
        c = self.make(ForumChannel(9), "forum")
        c.service = None                                                   # forces an AttributeError inside the handler
        thread = Thread(500, 9)
        self.run_(c.on_message(msg(500, thread)))                          # must not raise
        self.assertIn("on_message", self.state.last_error)

    def test_text_channel_message_and_thread_replies(self):
        channel = TextChannel(9)
        c = self.make(channel, "text")
        origin = msg(30, channel, "App freezes\nwhen saving", atts=[att(3)])
        channel.messages = [origin]
        thread = Thread(30, 9)
        thread.messages = [msg(31, thread, "same here", author=user(6, "Bob"))]
        async def flow():
            await c.on_message(origin)
            await c.on_message(msg(32, channel, "bot chatter", author=user(8, "Bot", bot=True)))   # ignored
            await c.on_thread_create(thread)                                                        # links thread
            await c.on_message(thread.messages[0])
        self.run_(flow())
        reports = self.repo.list_reports()
        self.assertEqual(len(reports), 1)
        d = self.repo.get_report_detail(reports[0]["id"])
        self.assertEqual((d["title"], d["source_kind"], d["discord_thread_id"]), ("App freezes", "channel_message", "30"))
        self.assertEqual(d["replies"][0]["content"], "same here")

    def test_startup_backfill_recovers_missed_messages_and_deletions(self):
        thread = Thread(500, 9)
        starter = msg(500, thread, "orig")
        thread.messages = [starter, msg(501, thread, "kept"), msg(503, thread, "added while offline")]
        forum = ForumChannel(9, threads=[thread])
        c = self.make(forum, "forum")
        # state before the outage: replies 501 and 502 were stored
        self.svc.ingest_report(discord_bot.report_from_forum_post(thread, starter))
        for mid, text in ((501, "kept"), (502, "deleted while offline")):
            self.svc.ingest_reply(discord_bot.reply_from_message(msg(mid, thread, text)))
        self.run_(c._startup_sync())
        self.run_(c._startup_sync())                                       # second reconnect: no duplicates
        d = self.repo.get_report_detail(self.repo.list_reports()[0]["id"])
        by = {r["discord_message_id"]: r for r in d["replies"]}
        self.assertEqual(sorted(by), ["501", "502", "503"])
        self.assertTrue(by["502"]["is_deleted"])
        self.assertFalse(by["503"]["is_deleted"])
        self.assertIsNotNone(self.state.last_sync_at)
        self.assertEqual(self.activity_types(d["id"]).count("reply_added"), 3)


if __name__ == "__main__":
    unittest.main()
