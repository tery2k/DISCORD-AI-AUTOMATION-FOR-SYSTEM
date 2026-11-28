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

import database
import patch_reporter
from config import settings

ANALYSIS = {
    "category": "Backend",
    "severity": "High",
    "root_cause": "Hypothesis: session token expires too early.",
    "affected_component": "Auth service",
    "investigation_steps": ["Check token TTL", "Review refresh logic"],
    "suggested_fix": "Extend the refresh window.",
    "code_example": "",
    "confidence": 55,
    "confidence_explanation": "Limited detail in the report.",
    "evidence": ["User logged out after 5 minutes"],
    "missing_information": ["App version", "Device model"],
}


def report(mid="m1", title="Users get logged out"):
    return {
        "discord_message_id": mid, "discord_thread_id": "t" + mid, "discord_channel_id": "c1",
        "title": title, "description": "Logged out randomly after a few minutes.",
        "tags": ["auth"], "reporter_name": "tester", "message_url": f"https://discord.test/{mid}",
    }


class PatchReportTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.orig_path = database.DB_PATH
        database.DB_PATH = Path(self.tmp.name) / "bugs.sqlite3"
        database.init_db()
        self.cfg = replace(settings, bug_report_channel_id=555, bug_auto_notify=False)
        patcher = patch.object(patch_reporter, "settings", self.cfg)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.sent = []

    def tearDown(self):
        database.DB_PATH = self.orig_path
        self.tmp.cleanup()

    async def send(self, channel_id, embed):
        self.sent.append((channel_id, embed))
        return str(2000 + len(self.sent))

    def analyzed(self, mid="m1", title=None):
        # Distinct titles by default so the intake duplicate detector does not link test reports together.
        rid = database.save_report(report(mid, title or f"{mid} unique issue {mid * 3}"))
        database.save_ai_result(rid, ANALYSIS, "notes")
        return rid

    async def test_send_posts_embed_and_records_it(self):
        rid = self.analyzed()
        updated = await patch_reporter.send_report(rid, self.send)
        self.assertIsNotNone(updated["reported_at"])
        self.assertEqual(updated["report_channel_id"], "555")
        self.assertEqual(len(self.sent), 1)
        channel_id, embed = self.sent[0]
        self.assertEqual(channel_id, 555)
        names = {f["name"] for f in embed["fields"]}
        for expected in ("Overview", "Description", "Likely root cause", "Suggested fix", "Original report"):
            self.assertIn(expected, names)
        self.assertEqual(database.report_stats()["reported_to_discord"], 1)

    async def test_report_without_ai_analysis_can_still_be_sent(self):
        rid = database.save_report(report())
        await patch_reporter.send_report(rid, self.send)
        names = {f["name"] for f in self.sent[0][1]["fields"]}
        self.assertIn("AI analysis", names)

    async def test_rejects_repeat_unknown_and_missing_channel(self):
        rid = self.analyzed()
        await patch_reporter.send_report(rid, self.send)
        with self.assertRaises(patch_reporter.PatchSendError) as repeat:
            await patch_reporter.send_report(rid, self.send)
        self.assertEqual(repeat.exception.status_code, 409)
        with self.assertRaises(patch_reporter.PatchSendError) as unknown:
            await patch_reporter.send_report(9999, self.send)
        self.assertEqual(unknown.exception.status_code, 404)
        with patch.object(patch_reporter, "settings", replace(self.cfg, bug_report_channel_id=0)):
            with self.assertRaises(patch_reporter.PatchSendError) as missing:
                await patch_reporter.send_report(rid, self.send)
        self.assertEqual(missing.exception.status_code, 503)
        self.assertEqual(len(self.sent), 1)

    async def test_failed_send_is_not_recorded_and_can_retry(self):
        rid = self.analyzed()

        async def broken(channel_id, embed):
            raise RuntimeError("403 Missing Access")

        with self.assertRaises(patch_reporter.PatchSendError) as ctx:
            await patch_reporter.send_report(rid, broken)
        self.assertEqual(ctx.exception.status_code, 502)
        self.assertIsNone(database.get_report(rid)["reported_at"])
        await patch_reporter.send_report(rid, self.send)
        self.assertEqual(len(self.sent), 1)

    async def test_double_click_sends_once(self):
        rid = self.analyzed()
        gate = asyncio.Event()

        async def slow(channel_id, embed):
            await gate.wait()
            return await self.send(channel_id, embed)

        first = asyncio.create_task(patch_reporter.send_report(rid, slow))
        await asyncio.sleep(0)
        with self.assertRaises(patch_reporter.PatchSendError) as ctx:
            await patch_reporter.send_report(rid, slow)
        self.assertEqual(ctx.exception.status_code, 409)
        gate.set()
        await first
        self.assertEqual(len(self.sent), 1)

    async def test_auto_notify_only_when_enabled(self):
        rid = self.analyzed()
        await patch_reporter.auto_notify(rid, self.send)
        self.assertEqual(self.sent, [])
        with patch.object(patch_reporter, "settings", replace(self.cfg, bug_auto_notify=True)):
            await patch_reporter.auto_notify(rid, self.send)
        self.assertEqual(len(self.sent), 1)

    async def test_auto_notify_never_raises_on_discord_failure(self):
        rid = self.analyzed()

        async def broken(channel_id, embed):
            raise RuntimeError("boom")

        with patch.object(patch_reporter, "settings", replace(self.cfg, bug_auto_notify=True)):
            await patch_reporter.auto_notify(rid, broken)
        self.assertIsNone(database.get_report(rid)["reported_at"])

    def test_embed_stays_within_discord_limits(self):
        long = "x" * 5000
        big = {**report(title=long), "id": 1, "status": "New", "severity": "Critical", "duplicate_of": 3,
               "description": long, "reporter_name": long, "tags": ["t" * 50] * 10, "attachments": [{}] * 4,
               "message_url": "https://d/" + long,
               "ai_analysis": {**ANALYSIS, "root_cause": long, "suggested_fix": long,
                               "investigation_steps": [long] * 9, "missing_information": [long] * 9,
                               "confidence_explanation": long}}
        embed = patch_reporter.build_embed(big)
        self.assertLessEqual(len(embed["title"]), 256)
        self.assertLessEqual(len(embed["fields"]), 25)
        total = len(embed["title"]) + len(embed["footer"]["text"])
        for field in embed["fields"]:
            self.assertLessEqual(len(field["name"]), 256)
            self.assertLessEqual(len(field["value"]), 1024)
            total += len(field["name"]) + len(field["value"])
        self.assertLess(total, 6000)

    async def test_bulk_send_skips_duplicates_and_reports_still_analyzing(self):
        ready_a = self.analyzed("a", "Users get logged out")
        ready_b = self.analyzed("b")
        waiting = database.save_report(report("c", "Totally different crash on settings page"))  # stays Pending
        dup = database.save_report(report("d", "Users get logged out"))                      # duplicate of a
        database.save_ai_result(dup, ANALYSIS, "notes")
        summary = patch_reporter.reporting_summary()
        self.assertEqual(summary["ready_to_send"], 2)
        self.assertEqual(summary["waiting_for_analysis"], 1)
        self.assertEqual(summary["unsent_duplicates"], 1)
        result = await patch_reporter.send_pending(self.send)
        self.assertEqual(result["sent"], 2)
        self.assertEqual(result["remaining"], 0)
        self.assertEqual(result["errors"], [])
        titles = [e[1]["title"] for e in self.sent]
        self.assertTrue(titles[0].startswith(f"Bug #{ready_a}"))
        self.assertTrue(titles[1].startswith(f"Bug #{ready_b}"))
        self.assertIsNone(database.get_report(waiting)["reported_at"])
        self.assertIsNone(database.get_report(dup)["reported_at"])
        again = await patch_reporter.send_pending(self.send)
        self.assertEqual(again["sent"], 0)
        self.assertEqual(len(self.sent), 2)

    async def test_bulk_send_stops_after_discord_failure_and_requires_channel(self):
        self.analyzed("a")
        self.analyzed("b")

        async def broken(channel_id, embed):
            raise RuntimeError("403 Missing Access")

        result = await patch_reporter.send_pending(broken)
        self.assertEqual(result["sent"], 0)
        self.assertEqual(len(result["errors"]), 1)  # stopped after the first failure
        self.assertEqual(result["remaining"], 2)
        with patch.object(patch_reporter, "settings", replace(self.cfg, bug_report_channel_id=0)):
            with self.assertRaises(patch_reporter.PatchSendError) as ctx:
                await patch_reporter.send_pending(self.send)
        self.assertEqual(ctx.exception.status_code, 503)

    def test_existing_database_is_migrated(self):
        import sqlite3
        legacy = Path(self.tmp.name) / "legacy.sqlite3"
        con = sqlite3.connect(legacy)
        con.execute("""CREATE TABLE bug_reports (id INTEGER PRIMARY KEY AUTOINCREMENT, discord_message_id TEXT NOT NULL UNIQUE,
            discord_thread_id TEXT NOT NULL, discord_channel_id TEXT NOT NULL, guild_id TEXT, reporter_id TEXT, reporter_name TEXT,
            title TEXT NOT NULL, description TEXT, message_url TEXT, attachments_json TEXT NOT NULL DEFAULT '[]',
            tags_json TEXT NOT NULL DEFAULT '[]', severity TEXT NOT NULL DEFAULT 'Untriaged', status TEXT NOT NULL DEFAULT 'New',
            duplicate_of INTEGER, created_at TEXT NOT NULL)""")
        con.execute("INSERT INTO bug_reports (discord_message_id, discord_thread_id, discord_channel_id, title, created_at) VALUES ('a','b','c','Old bug','2026-01-01')")
        con.commit(); con.close()
        database.DB_PATH = legacy
        database.init_db()
        item = database.get_report(1)
        self.assertIsNone(item["reported_at"])
        self.assertEqual(item["title"], "Old bug")


if __name__ == "__main__":
    unittest.main()
