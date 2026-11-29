import unittest
from datetime import datetime, timezone
from types import SimpleNamespace as NS

from pixel_agency import discord_adapter as ad
from pixel_agency.routing import CHANNEL_REPORT, FORUM_STARTER, IGNORE, THREAD_REPLY, classify_message

DT = datetime(2026, 11, 29, 1, 0, 0, tzinfo=timezone.utc)


def user(uid=5, name="Alice", bot=False):
    return NS(id=uid, display_name=name, name=name, bot=bot)


def att(i=1, **kw):
    base = dict(id=i, filename="a.png", url="https://cdn.discordapp.com/a.png", proxy_url="", content_type="image/png",
                size=3, width=1, height=1)
    base.update(kw)
    return NS(**base)


def msg(mid=10, channel=None, author=None, content="hello", mtype=0, attachments=None, **kw):
    return NS(id=mid, channel=channel or NS(id=1), author=author or user(), content=content, type=mtype,
              attachments=attachments or [], created_at=DT, edited_at=None, guild=NS(id=77), reference=None,
              jump_url=f"https://discord.com/channels/77/1/{mid}", **kw)


class AdapterTests(unittest.TestCase):
    def test_iso_normalises_to_utc_milliseconds(self):
        self.assertEqual(ad.iso(DT), "2026-11-29T01:00:00.000+00:00")
        self.assertEqual(ad.iso("2026-11-29T09:00:00+08:00"), "2026-11-29T01:00:00.000+00:00")
        self.assertIsNone(ad.iso(None))
        self.assertIsNone(ad.iso("garbage"))

    def test_forum_platform_tags_are_canonical_and_multiple_are_preserved(self):
        thread = NS(
            id=500, parent_id=9, guild=NS(id=1), owner_id=2,
            owner=NS(display_name="Reporter"), name="Bug title",
            applied_tags=[NS(name="ios"), NS(name="ANDROID"),
                          NS(name="Web"), NS(name="iOS")],
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        report = ad.report_from_forum_post(thread, None)
        self.assertEqual(report.platform_tags, ["iOS", "Android", "Web"])

    def test_forum_post_with_starter(self):
        thread = NS(id=500, parent_id=9, name="Crash on login", guild=NS(id=77), owner_id=5, created_at=DT)
        starter = msg(500, channel=thread, content="steps...", attachments=[att(1), att(2)])
        r = ad.report_from_forum_post(thread, starter)
        self.assertEqual((r.message_id, r.thread_id, r.channel_id, r.guild_id), ("500", "500", "9", "77"))
        self.assertEqual((r.title, r.description, r.author_name, r.starter_complete), ("Crash on login", "steps...", "Alice", True))
        self.assertEqual([a.discord_id for a in r.attachments], ["1", "2"])

    def test_forum_post_without_starter_is_metadata_only(self):
        thread = NS(id=500, parent_id=9, name="Crash", guild=NS(id=77), owner_id=5, owner=user(), created_at=DT)
        r = ad.report_from_forum_post(thread, None)
        self.assertFalse(r.starter_complete)
        self.assertEqual((r.description, r.author_id), ("", "5"))

    def test_channel_message_title_from_first_line_and_thread_link(self):
        m = msg(30, channel=NS(id=9), content="\n\nApp freezes on save\nmore detail", thread=NS(id=30))
        r = ad.report_from_channel_message(m)
        self.assertEqual((r.title, r.thread_id, r.source_kind), ("App freezes on save", "30", "channel_message"))
        long = ad.report_from_channel_message(msg(31, channel=NS(id=9), content="x" * 300))
        self.assertEqual(len(long.title), 98)
        empty = ad.report_from_channel_message(msg(32, channel=NS(id=9), content=""))
        self.assertEqual(empty.title, "Bug report from Alice")

    def test_reply_with_reference_and_bot_flag(self):
        m = msg(11, channel=NS(id=500, parent_id=9), author=user(6, "Helper", bot=True))
        m.reference = NS(message_id=10)
        r = ad.reply_from_message(m)
        self.assertEqual((r.thread_id, r.reply_to_message_id, r.author_is_bot), ("500", "10", True))

    def test_malformed_and_id_less_attachments_do_not_crash(self):
        class Broken:
            @property
            def filename(self):
                raise RuntimeError("boom")
            id = 3
        m = msg(12, attachments=[Broken(), att(None, url="")])
        out = ad.attachments_from_message(m)
        self.assertEqual(len(out), 2)
        self.assertTrue(all(a.discord_id for a in out))
        self.assertEqual(out[1].url, "")

    def test_edit_payload_distinguishes_missing_from_empty(self):
        self.assertEqual(ad.edit_from_payload_data({"id": "1", "embeds": []}), (None, None, None))
        content, atts, edited = ad.edit_from_payload_data(
            {"id": "1", "content": "", "attachments": [], "edited_timestamp": "2026-11-29T01:00:00+00:00"})
        self.assertEqual((content, atts, edited), ("", [], "2026-11-29T01:00:00.000+00:00"))
        _, atts, _ = ad.edit_from_payload_data({"id": "1", "attachments": [{"id": "7", "filename": "x", "url": "u"}]})
        self.assertEqual(atts[0].discord_id, "7")


class RoutingTests(unittest.TestCase):
    def kw(self, mode="forum"):
        return dict(channel_id="9", mode=mode, own_user_id=999)

    def test_forum_starter_vs_reply(self):
        thread = NS(id=500, parent_id=9)
        self.assertEqual(classify_message(msg(500, channel=thread), **self.kw()), FORUM_STARTER)
        self.assertEqual(classify_message(msg(501, channel=thread), **self.kw()), THREAD_REPLY)

    def test_other_channels_and_threads_ignored(self):
        self.assertEqual(classify_message(msg(1, channel=NS(id=500, parent_id=8)), **self.kw()), IGNORE)
        self.assertEqual(classify_message(msg(1, channel=NS(id=8)), **self.kw("text")), IGNORE)

    def test_text_mode(self):
        self.assertEqual(classify_message(msg(1, channel=NS(id=9)), **self.kw("text")), CHANNEL_REPORT)
        self.assertEqual(classify_message(msg(1, channel=NS(id=9), author=user(bot=True)), **self.kw("text")), IGNORE)
        self.assertEqual(classify_message(msg(2, channel=NS(id=500, parent_id=9)), **self.kw("text")), THREAD_REPLY)
        self.assertEqual(classify_message(msg(500, channel=NS(id=500, parent_id=9)), **self.kw("text")), THREAD_REPLY)

    def test_own_messages_and_system_messages_ignored(self):
        thread = NS(id=500, parent_id=9)
        self.assertEqual(classify_message(msg(501, channel=thread, author=user(999)), **self.kw()), IGNORE)
        self.assertEqual(classify_message(msg(501, channel=thread, mtype=21), **self.kw()), IGNORE)   # thread starter marker
        self.assertEqual(classify_message(msg(501, channel=thread, mtype=19), **self.kw()), THREAD_REPLY)  # inline reply
        self.assertEqual(classify_message(msg(501, channel=thread, author=user(6, bot=True)), **self.kw()), THREAD_REPLY)


if __name__ == "__main__":
    unittest.main()
