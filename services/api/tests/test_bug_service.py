import asyncio
import os
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DISCORD_BOT_TOKEN", "test-token")

import bug_service
import database
from config import settings


def make_report(message_id="1001", thread_id="2001", reporter_id="3001", title="Login button does nothing"):
    return {
        "discord_message_id": message_id,
        "discord_thread_id": thread_id,
        "discord_channel_id": "4001",
        "reporter_id": reporter_id,
        "reporter_name": "tester",
        "title": title,
        "description": "Tapping login does nothing.",
        "message_url": f"https://discord.com/channels/1/2/{message_id}",
        "tags": [],
    }


class BugFixTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.orig_path = database.DB_PATH
        database.DB_PATH = Path(self.tmp.name) / "bugs.sqlite3"
        database.init_db()
        self.set_channel(0)
        self.sent = []
        bug_service._announcing.clear()

    def tearDown(self):
        database.DB_PATH = self.orig_path
        self.tmp.cleanup()

    def set_channel(self, channel_id):
        patcher = patch.object(bug_service, "settings", replace(settings, bug_fixed_channel_id=channel_id))
        patcher.start()
        self.addCleanup(patcher.stop)

    async def send(self, channel_id, message):
        self.sent.append((channel_id, message))
        return str(9000 + len(self.sent))

    async def test_fixed_posts_in_reporters_thread_and_marks_resolved(self):
        report_id = database.save_report(make_report())
        result = await bug_service.announce_fixed(report_id, "Fixed the login handler", self.send)
        self.assertEqual(len(self.sent), 1)
        channel_id, message = self.sent[0]
        self.assertEqual(channel_id, 2001)
        self.assertEqual(message["content"], "<@3001> your bug report has been fixed.")
        self.assertIn("Fixed the login handler", [f["value"] for f in message["embed"]["fields"]])
        self.assertEqual(result["status"], "Resolved")
        self.assertEqual(result["fix_note"], "Fixed the login handler")
        self.assertEqual(result["fix_message_id"], "9001")
        self.assertEqual(result["fix_channel_id"], "2001")
        self.assertTrue(result["fixed_at"] and result["fix_notified_at"])

    async def test_configured_channel_overrides_thread(self):
        self.set_channel(777)
        report_id = database.save_report(make_report())
        result = await bug_service.announce_fixed(report_id, "", self.send)
        self.assertEqual(self.sent[0][0], 777)
        self.assertEqual(result["fix_channel_id"], "777")

    async def test_default_note_when_none_given(self):
        report_id = database.save_report(make_report())
        await bug_service.announce_fixed(report_id, "   ", self.send)
        values = [f["value"] for f in self.sent[0][1]["embed"]["fields"]]
        self.assertIn("The issue has been resolved.", values)

    async def test_second_press_is_rejected_and_sends_nothing(self):
        report_id = database.save_report(make_report())
        await bug_service.announce_fixed(report_id, "", self.send)
        with self.assertRaises(bug_service.BugFixError) as ctx:
            await bug_service.announce_fixed(report_id, "", self.send)
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(len(self.sent), 1)

    async def test_double_click_at_the_same_time_sends_once(self):
        report_id = database.save_report(make_report())

        async def slow_send(channel_id, message):
            await asyncio.sleep(0.05)
            return await self.send(channel_id, message)

        results = await asyncio.gather(
            bug_service.announce_fixed(report_id, "", slow_send),
            bug_service.announce_fixed(report_id, "", slow_send),
            return_exceptions=True,
        )
        self.assertEqual(len(self.sent), 1)
        errors = [r for r in results if isinstance(r, bug_service.BugFixError)]
        self.assertEqual([e.status_code for e in errors], [409])

    async def test_discord_failure_leaves_report_untouched_and_can_retry(self):
        report_id = database.save_report(make_report())

        async def broken(channel_id, message):
            raise RuntimeError("403 Missing Access")

        with self.assertRaises(bug_service.BugFixError) as ctx:
            await bug_service.announce_fixed(report_id, "note", broken)
        self.assertEqual(ctx.exception.status_code, 502)
        report = database.get_report(report_id)
        self.assertEqual(report["status"], "New")
        self.assertIsNone(report["fix_notified_at"])
        await bug_service.announce_fixed(report_id, "note", self.send)
        self.assertEqual(database.get_report(report_id)["status"], "Resolved")

    async def test_unknown_report_is_404(self):
        with self.assertRaises(bug_service.BugFixError) as ctx:
            await bug_service.announce_fixed(12345, "", self.send)
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual(self.sent, [])

    async def test_reopened_bug_can_be_announced_again(self):
        report_id = database.save_report(make_report())
        await bug_service.announce_fixed(report_id, "first fix", self.send)
        database.update_report(report_id, {"status": "In Progress"})
        await bug_service.announce_fixed(report_id, "second fix", self.send)
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(database.get_report(report_id)["fix_note"], "second fix")

    async def test_no_mention_when_reporter_id_is_not_a_discord_id(self):
        report_id = database.save_report(make_report(reporter_id="@everyone"))
        await bug_service.announce_fixed(report_id, "", self.send)
        self.assertIsNone(self.sent[0][1]["content"])

    async def test_bad_thread_id_without_fallback_channel_is_422(self):
        report_id = database.save_report(make_report(thread_id="not-a-number"))
        with self.assertRaises(bug_service.BugFixError) as ctx:
            await bug_service.announce_fixed(report_id, "", self.send)
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(self.sent, [])

    async def test_existing_database_is_migrated_without_losing_reports(self):
        import sqlite3
        old = Path(self.tmp.name) / "old.sqlite3"
        con = sqlite3.connect(old)
        con.execute("""CREATE TABLE bug_reports (id INTEGER PRIMARY KEY AUTOINCREMENT,
            discord_message_id TEXT NOT NULL UNIQUE, discord_thread_id TEXT NOT NULL,
            discord_channel_id TEXT NOT NULL, guild_id TEXT, reporter_id TEXT, reporter_name TEXT,
            title TEXT NOT NULL, description TEXT, message_url TEXT,
            attachments_json TEXT NOT NULL DEFAULT '[]', tags_json TEXT NOT NULL DEFAULT '[]',
            severity TEXT NOT NULL DEFAULT 'Untriaged', status TEXT NOT NULL DEFAULT 'New',
            duplicate_of INTEGER, created_at TEXT NOT NULL)""")
        con.execute("INSERT INTO bug_reports (discord_message_id, discord_thread_id, discord_channel_id, title, created_at) "
                    "VALUES ('m','t','c','Old bug','2026-01-01T00:00:00+00:00')")
        con.commit()
        con.close()
        database.DB_PATH = old
        database.init_db()
        row = database.get_report(1)
        self.assertEqual(row["title"], "Old bug")
        self.assertIsNone(row["fix_notified_at"])
        self.assertEqual(row["fix_note"], "")


if __name__ == "__main__":
    unittest.main()
