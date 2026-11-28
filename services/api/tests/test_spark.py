import asyncio
import os
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DISCORD_BOT_TOKEN", "test-token")

import database
import spark_db
import spark_engine
import spark_service
from config import settings

GOOD = {
    "feature_name": "Dark mode",
    "problem": "Bright screens are tiring at night.",
    "functionality": "A theme switch in settings with system-default option.",
    "benefits": ["Less eye strain", "Better battery life on OLED"],
    "feasibility_notes": "Theme tokens already centralized.",
    "reason": "Requested repeatedly and low effort.",
    "scores": {"user_value": 8, "usefulness": 8, "feasibility": 9, "impact": 7, "complexity": 3},
}


def msg(mid, content, author="u1", title=""):
    return {"discord_message_id": mid, "discord_channel_id": "c1", "author_id": author,
            "author_name": author, "title": title, "content": content, "message_url": f"https://d/{mid}"}


class SparkTestCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.orig_path = spark_db.DB_PATH
        spark_db.DB_PATH = Path(self.tmp.name) / "spark.sqlite3"
        spark_db.init_db()
        self.cfg = replace(settings, spark_report_channel_id=999, spark_top_n=2, spark_min_score=60.0)
        patcher = patch.object(spark_service, "settings", self.cfg)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.sent = []

    def tearDown(self):
        spark_db.DB_PATH = self.orig_path
        self.tmp.cleanup()

    async def send(self, channel_id, embed):
        self.sent.append((channel_id, embed))
        return str(1000 + len(self.sent))

    def fake_ai(self, scores_by_title=None, fail_titles=()):
        async def evaluate(suggestions):
            title = suggestions[0]["content"]
            if any(t in title for t in fail_titles):
                return None, "AI request failed: Boom"
            result = {**GOOD, "feature_name": title[:40], "scores": {**GOOD["scores"], **((scores_by_title or {}).get(title, {}))}}
            return result, ""
        return patch.object(spark_engine, "evaluate_idea", evaluate)


class CollectionTests(SparkTestCase):
    def test_collects_and_ignores_duplicates_short_and_empty(self):
        self.assertIsNotNone(spark_service.collect(msg("1", "Add a dark mode to the app")))
        self.assertIsNone(spark_service.collect(msg("1", "Add a dark mode to the app")))
        self.assertIsNone(spark_service.collect(msg("2", "dark")))
        self.assertIsNone(spark_service.collect(msg("3", "")))
        self.assertEqual(spark_db.stats()["suggestions"], 1)

    def test_groups_related_and_separates_unrelated(self):
        a = spark_service.collect(msg("1", "Add dark mode", "u1"))
        b = spark_service.collect(msg("2", "Please add a dark theme mode option", "u2"))
        c = spark_service.collect(msg("3", "Export tasks to PDF report", "u3"))
        self.assertEqual(a["group_id"], b["group_id"])
        self.assertNotEqual(a["group_id"], c["group_id"])
        self.assertEqual(spark_db.stats()["idea_groups"], 2)

    def test_exact_repeat_is_flagged_duplicate_but_kept(self):
        first = spark_service.collect(msg("1", "Add dark mode", "u1"))
        again = spark_service.collect(msg("2", "add dark mode!!", "u2"))
        self.assertEqual(again["duplicate_of"], first["id"])
        self.assertEqual(spark_db.stats()["suggestions"], 2)

    def test_data_persists_across_connections(self):
        spark_service.collect(msg("1", "Add dark mode"))
        spark_db.init_db()
        self.assertEqual(len(spark_db.list_suggestions()), 1)


class EngineTests(unittest.IsolatedAsyncioTestCase):
    def client(self, content=None, error=None, choices=True):
        async def create(**kwargs):
            if error:
                raise error
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))] if choices else [])
        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

    async def run_eval(self, client):
        with patch.object(spark_engine, "_get_client", lambda: client):
            return await spark_engine.evaluate_idea([{"title": "", "content": "Add dark mode"}])

    async def test_valid_and_fenced_json_accepted(self):
        import json
        for content in (json.dumps(GOOD), "```json\n" + json.dumps(GOOD) + "\n```", "Here you go: " + json.dumps(GOOD)):
            result, error = await self.run_eval(self.client(content))
            self.assertEqual(error, "")
            self.assertEqual(result["feature_name"], "Dark mode")

    async def test_invalid_responses_rejected(self):
        import json
        bad_scores = {**GOOD, "scores": {**GOOD["scores"], "impact": 11}}
        bool_score = {**GOOD, "scores": {**GOOD["scores"], "impact": True}}
        missing = {k: v for k, v in GOOD.items() if k != "problem"}
        no_benefits = {**GOOD, "benefits": []}
        for content in ("not json", "[]", json.dumps(bad_scores), json.dumps(bool_score), json.dumps(missing), json.dumps(no_benefits), ""):
            result, error = await self.run_eval(self.client(content))
            self.assertIsNone(result, content)
            self.assertTrue(error.startswith("Invalid AI response"), error)

    async def test_api_failure_and_missing_choices_and_no_key(self):
        result, error = await self.run_eval(self.client(error=ConnectionError("down")))
        self.assertIsNone(result)
        self.assertIn("ConnectionError", error)
        result, error = await self.run_eval(self.client(choices=False))
        self.assertIsNone(result)
        result, error = await self.run_eval(None)
        self.assertIn("not configured", error)

    def test_score_formula_and_levels(self):
        scores = GOOD["scores"]
        self.assertEqual(spark_engine.compute_score(scores, 1), 80.0)
        self.assertEqual(spark_engine.compute_score(scores, 3), 86.0)
        self.assertEqual(spark_engine.compute_score({**scores, "complexity": 10, "feasibility": 1, "user_value": 1, "usefulness": 1, "impact": 1}, 1), 10.0)
        self.assertLessEqual(spark_engine.compute_score({k: 10 for k in scores} | {"complexity": 1}, 20), 100.0)
        self.assertEqual([spark_engine.level(v) for v in (1, 4, 7, 10)], ["Low", "Medium", "High", "High"])


class EvaluationTests(SparkTestCase):
    def seed(self):
        spark_service.collect(msg("1", "Add dark mode", "u1"))
        spark_service.collect(msg("2", "Please add a dark theme mode option", "u2"))
        spark_service.collect(msg("3", "Export tasks to PDF report", "u3"))
        spark_service.collect(msg("4", "Offline caching for sync", "u4"))

    async def test_evaluates_ranks_and_persists(self):
        self.seed()
        scores = {"Export tasks to PDF report": {"user_value": 3, "usefulness": 3, "feasibility": 3, "impact": 3, "complexity": 9}}
        with self.fake_ai(scores):
            run = await spark_service.run_evaluation("manual", self.send, notify=False)
        self.assertEqual((run["status"], run["evaluated"], run["failed"]), ("Completed", 3, 0))
        ranked = spark_db.latest_evaluations()
        self.assertEqual(len(ranked), 3)
        self.assertEqual([e["score"] for e in ranked], sorted((e["score"] for e in ranked), reverse=True))
        self.assertEqual(ranked[-1]["result"]["feature_name"], "Export tasks to PDF report")
        self.assertEqual(max(ranked, key=lambda e: e["supporter_count"])["supporter_count"], 2)

    async def test_unchanged_groups_not_reevaluated_but_grown_groups_are(self):
        self.seed()
        with self.fake_ai():
            await spark_service.run_evaluation("manual", self.send, notify=False)
            second = await spark_service.run_evaluation("manual", self.send, notify=False)
            self.assertEqual(second["evaluated"], 0)
            spark_service.collect(msg("5", "Offline caching and sync support", "u5"))
            third = await spark_service.run_evaluation("manual", self.send, notify=False)
        self.assertEqual(third["evaluated"], 1)
        self.assertEqual(len(spark_db.latest_evaluations()), 3)
        with spark_db.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM evaluations").fetchone()[0], 4)

    async def test_ai_failure_keeps_suggestions_and_records_error(self):
        self.seed()
        with self.fake_ai(fail_titles=("Export",)):
            run = await spark_service.run_evaluation("manual", self.send, notify=False)
        self.assertEqual((run["status"], run["evaluated"], run["failed"]), ("Completed", 2, 1))
        self.assertEqual(spark_db.stats()["suggestions"], 4)
        pending = spark_db.groups_needing_evaluation(None)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["eval_attempts"], 1)

    async def test_aborts_after_consecutive_failures_and_scheduled_attempt_cap(self):
        for i, text in enumerate(["Dark mode support", "Export pdf report", "Offline cache sync", "Voice notes recording"]):
            spark_service.collect(msg(str(i), text, f"u{i}"))
        with self.fake_ai(fail_titles=("",)):
            run = await spark_service.run_evaluation("manual", self.send, notify=False)
        self.assertEqual((run["status"], run["failed"]), ("Failed", 3))
        self.assertIn("consecutive AI failures", run["error"])
        with self.fake_ai(fail_titles=("",)):
            for _ in range(6):
                await spark_service.run_evaluation("scheduled", self.send, notify=False)
            pending_scheduled = spark_db.groups_needing_evaluation(spark_service.MAX_SCHEDULED_ATTEMPTS)
        self.assertEqual(len(pending_scheduled), 0)
        self.assertEqual(len(spark_db.groups_needing_evaluation(None)), 4)

    async def test_concurrent_run_rejected(self):
        self.seed()
        gate = asyncio.Event()

        async def slow(suggestions):
            await gate.wait()
            return GOOD, ""
        with patch.object(spark_engine, "evaluate_idea", slow):
            first = asyncio.create_task(spark_service.run_evaluation("manual", self.send, notify=False))
            await asyncio.sleep(0.05)
            self.assertTrue(spark_service.is_running())
            self.assertIsNone(await spark_service.run_evaluation("manual", self.send, notify=False))
            gate.set()
            await first


class NotificationTests(SparkTestCase):
    def seed_three(self):
        spark_service.collect(msg("1", "Add dark mode", "u1"))
        spark_service.collect(msg("2", "Export tasks to PDF report", "u2"))
        spark_service.collect(msg("3", "Offline caching for sync", "u3"))
        return {
            "Add dark mode": {"user_value": 9, "usefulness": 9, "feasibility": 9, "impact": 9, "complexity": 2},
            "Export tasks to PDF report": {"user_value": 6, "usefulness": 6, "feasibility": 7, "impact": 6, "complexity": 4},
            "Offline caching for sync": {"user_value": 2, "usefulness": 2, "feasibility": 2, "impact": 2, "complexity": 9},
        }

    async def test_sends_top_n_above_threshold_with_required_embed_fields(self):
        scores = self.seed_three()
        with self.fake_ai(scores):
            run = await spark_service.run_evaluation("manual", self.send)
        self.assertEqual((run["status"], run["notified"]), ("Completed", 2))
        self.assertEqual([c for c, _ in self.sent], [999, 999])
        first, second = self.sent[0][1], self.sent[1][1]
        self.assertTrue(first["title"].startswith("#1 · Add dark mode"))
        self.assertTrue(second["title"].startswith("#2 · Export tasks"))
        self.assertEqual([f["name"] for f in first["fields"]], [
            "Problem it solves", "Proposed functionality", "Expected benefits",
            "Feasibility & complexity", "Reason for selection"])
        self.assertTrue(all(len(f["value"]) <= 1024 for f in first["fields"]))
        self.assertIn("Score", first["footer"]["text"])

    async def test_no_duplicate_notifications_across_runs(self):
        scores = self.seed_three()
        with self.fake_ai(scores):
            await spark_service.run_evaluation("manual", self.send)
            again = await spark_service.run_evaluation("manual", self.send)
        self.assertEqual(again["notified"], 0)
        self.assertEqual(len(self.sent), 2)
        spark_service.collect(msg("9", "Add dark mode toggle in settings", "u9"))
        with self.fake_ai(scores):
            await spark_service.run_evaluation("manual", self.send)
        self.assertEqual(len(self.sent), 2)
        with spark_db.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM notifications").fetchone()[0], 2)

    async def test_next_run_notifies_next_best_when_cap_hit(self):
        scores = self.seed_three()
        with patch.object(spark_service, "settings", replace(self.cfg, spark_top_n=1)), self.fake_ai(scores):
            await spark_service.run_evaluation("manual", self.send)
            await spark_service.run_evaluation("manual", self.send)
            third = await spark_service.run_evaluation("manual", self.send)
        self.assertEqual([e["title"][:8] for _, e in self.sent], ["#1 · Add", "#1 · Exp"])
        self.assertEqual(third["notified"], 0)

    async def test_discord_failure_is_recorded_and_retried(self):
        scores = self.seed_three()

        async def broken(channel_id, embed):
            raise RuntimeError("403 Missing Access")
        with self.fake_ai(scores):
            run = await spark_service.run_evaluation("manual", broken)
            self.assertEqual((run["status"], run["notified"]), ("Partial", 0))
            self.assertIn("Discord send failed", run["error"])
            self.assertEqual(spark_db.stats()["notified_groups"], 0)
            retry = await spark_service.run_evaluation("manual", self.send)
        self.assertEqual(retry["notified"], 2)

    async def test_missing_report_channel_reported(self):
        scores = self.seed_three()
        with patch.object(spark_service, "settings", replace(self.cfg, spark_report_channel_id=0)), self.fake_ai(scores):
            run = await spark_service.run_evaluation("manual", self.send)
        self.assertEqual(run["evaluated"], 3)
        self.assertIn("SPARK_REPORT_CHANNEL_ID", run["error"])
        self.assertEqual(self.sent, [])


class ManualSendTests(SparkTestCase):
    seed_three = NotificationTests.seed_three
    async def evaluated_ideas(self):
        scores = self.seed_three()
        with self.fake_ai(scores):
            await spark_service.run_evaluation("manual", self.send, notify=False)
        return spark_db.latest_evaluations()

    async def test_evaluate_only_lists_everything_and_sends_nothing(self):
        ideas = await self.evaluated_ideas()
        self.assertEqual(len(ideas), 3)
        self.assertEqual(self.sent, [])
        self.assertTrue(all(i["notified_at"] is None for i in ideas))

    async def test_send_idea_sends_chosen_idea_even_below_min_score(self):
        ideas = await self.evaluated_ideas()
        weakest = ideas[-1]
        self.assertLess(weakest["score"], self.cfg.spark_min_score)
        sent = await spark_service.send_idea(weakest["group_id"], self.send)
        self.assertIsNotNone(sent["notified_at"])
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(self.sent[0][1]["title"].startswith("#3 · "))
        self.assertEqual(spark_db.stats()["notified_groups"], 1)

    async def test_send_idea_rejects_repeat_unknown_and_missing_channel(self):
        ideas = await self.evaluated_ideas()
        gid = ideas[0]["group_id"]
        await spark_service.send_idea(gid, self.send)
        with self.assertRaises(spark_service.SparkSendError) as repeat:
            await spark_service.send_idea(gid, self.send)
        self.assertEqual(repeat.exception.status_code, 409)
        with self.assertRaises(spark_service.SparkSendError) as unknown:
            await spark_service.send_idea(9999, self.send)
        self.assertEqual(unknown.exception.status_code, 404)
        with patch.object(spark_service, "settings", replace(self.cfg, spark_report_channel_id=0)):
            with self.assertRaises(spark_service.SparkSendError) as nochan:
                await spark_service.send_idea(ideas[1]["group_id"], self.send)
        self.assertEqual(nochan.exception.status_code, 503)
        self.assertEqual(len(self.sent), 1)

    async def test_send_failure_not_recorded_and_can_retry(self):
        ideas = await self.evaluated_ideas()
        gid = ideas[0]["group_id"]

        async def broken(channel_id, embed):
            raise RuntimeError("403")
        with self.assertRaises(spark_service.SparkSendError) as failed:
            await spark_service.send_idea(gid, broken)
        self.assertEqual(failed.exception.status_code, 502)
        self.assertEqual(spark_db.stats()["notified_groups"], 0)
        await spark_service.send_idea(gid, self.send)
        self.assertEqual(spark_db.stats()["notified_groups"], 1)

    async def test_double_click_sends_once(self):
        ideas = await self.evaluated_ideas()
        gid = ideas[0]["group_id"]
        gate = asyncio.Event()

        async def slow(channel_id, embed):
            await gate.wait()
            return "1"
        first = asyncio.create_task(spark_service.send_idea(gid, slow))
        await asyncio.sleep(0.05)
        with self.assertRaises(spark_service.SparkSendError) as second:
            await spark_service.send_idea(gid, slow)
        self.assertEqual(second.exception.status_code, 409)
        gate.set()
        await first
        self.assertEqual(spark_db.stats()["notified_groups"], 1)

    async def test_scheduled_run_respects_auto_notify_setting(self):
        scores = self.seed_three()
        calls = []

        async def stop_after_one(_):
            calls.append(1)
            if len(calls) > 1:
                raise asyncio.CancelledError
        for auto, expected in ((False, 0), (True, 2)):
            with patch.object(spark_service, "settings", replace(self.cfg, spark_interval_hours=1.0, spark_auto_notify=auto)), \
                 patch.object(spark_service.asyncio, "sleep", stop_after_one), self.fake_ai(scores):
                calls.clear()
                with self.assertRaises(asyncio.CancelledError):
                    await spark_service.schedule_loop(self.send)
            self.assertEqual(spark_db.stats()["notified_groups"], expected)
            with spark_db.connect() as db:
                db.execute("DELETE FROM notifications")
                db.execute("DELETE FROM evaluations")
                db.execute("UPDATE idea_groups SET evaluated_count = 0")


class SkipAndPendingTests(SparkTestCase):
    seed_three = NotificationTests.seed_three

    async def evaluated_ideas(self):
        scores = self.seed_three()
        with self.fake_ai(scores):
            await spark_service.run_evaluation("manual", self.send, notify=False)
        return spark_db.latest_evaluations()

    def test_new_suggestions_are_pending_until_evaluated(self):
        spark_service.collect(msg("m1", "Please add a shuffle option for flashcards"))
        self.assertTrue(all(s["pending"] for s in spark_db.list_suggestions()))
        self.assertEqual(spark_db.stats()["pending_groups"], 1)

    async def test_pending_clears_after_evaluation_and_returns_for_new_suggestion(self):
        spark_service.collect(msg("m1", "Please add a shuffle option for flashcards"))
        with self.fake_ai():
            await spark_service.run_evaluation("manual", self.send, notify=False)
        self.assertFalse(any(s["pending"] for s in spark_db.list_suggestions()))
        self.assertEqual(spark_db.stats()["pending_groups"], 0)
        spark_service.collect(msg("m2", "Shuffle option for flashcards would help memorization", author="u2"))
        pending = [s for s in spark_db.list_suggestions() if s["pending"]]
        self.assertEqual([s["discord_message_id"] for s in pending], ["m2"])

    async def test_skipped_idea_cannot_be_sent_until_restored(self):
        ideas = await self.evaluated_ideas()
        gid = ideas[0]["group_id"]
        skipped = spark_service.dismiss_idea(gid)
        self.assertIsNotNone(skipped["dismissed_at"])
        self.assertEqual(spark_db.stats()["dismissed_groups"], 1)
        with self.assertRaises(spark_service.SparkSendError) as ctx:
            await spark_service.send_idea(gid, self.send)
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(self.sent, [])
        restored = spark_service.restore_idea(gid)
        self.assertIsNone(restored["dismissed_at"])
        await spark_service.send_idea(gid, self.send)
        self.assertEqual(len(self.sent), 1)

    async def test_skipped_idea_excluded_from_auto_notify(self):
        ideas = await self.evaluated_ideas()
        top = ideas[0]
        spark_service.dismiss_idea(top["group_id"])
        sent, error = await spark_service.notify_top(self.send)
        self.assertEqual(error, "")
        sent_groups = {i["group_id"] for i in spark_db.latest_evaluations() if i["notified_at"]}
        self.assertNotIn(top["group_id"], sent_groups)

    async def test_cannot_skip_sent_or_unevaluated_idea(self):
        ideas = await self.evaluated_ideas()
        await spark_service.send_idea(ideas[0]["group_id"], self.send)
        with self.assertRaises(spark_service.SparkSendError) as sent_ctx:
            spark_service.dismiss_idea(ideas[0]["group_id"])
        self.assertEqual(sent_ctx.exception.status_code, 409)
        with self.assertRaises(spark_service.SparkSendError) as missing_ctx:
            spark_service.dismiss_idea(99999)
        self.assertEqual(missing_ctx.exception.status_code, 404)

    async def test_new_evaluation_clears_skip(self):
        spark_service.collect(msg("m1", "Please add a shuffle option for flashcards"))
        with self.fake_ai():
            await spark_service.run_evaluation("manual", self.send, notify=False)
        gid = spark_db.latest_evaluations()[0]["group_id"]
        spark_service.dismiss_idea(gid)
        spark_service.collect(msg("m2", "Shuffle option for flashcards would help memorization", author="u2"))
        with self.fake_ai():
            await spark_service.run_evaluation("manual", self.send, notify=False)
        self.assertIsNone(spark_db.latest_evaluations()[0]["dismissed_at"])


class BulkSendTests(SparkTestCase):
    seed_three = NotificationTests.seed_three

    async def evaluated(self):
        scores = self.seed_three()
        with self.fake_ai(scores):
            await spark_service.run_evaluation("manual", self.send, notify=False)
        return spark_db.latest_evaluations()

    async def test_summary_counts_pending_ready_below_skipped_and_sent(self):
        spark_service.collect(msg("p1", "Add a leaderboard for weekly streaks across friends"))
        before = spark_service.reporting_summary()
        self.assertEqual(before["pending_suggestions"], 1)
        self.assertEqual(before["ready_to_send"], 0)
        ideas = await self.evaluated()
        above = [i for i in ideas if i["score"] >= self.cfg.spark_min_score]
        below = [i for i in ideas if i["score"] < self.cfg.spark_min_score]
        summary = spark_service.reporting_summary()
        self.assertEqual(summary["pending_suggestions"], 0)
        self.assertEqual(summary["ready_to_send"], len(above))
        self.assertEqual(summary["below_min_score"], len(below))
        spark_service.dismiss_idea(above[0]["group_id"])
        await spark_service.send_idea(above[1]["group_id"], self.send) if len(above) > 1 else None
        after = spark_service.reporting_summary()
        self.assertEqual(after["skipped"], 1)
        self.assertEqual(after["ready_to_send"], len(above) - 1 - (1 if len(above) > 1 else 0))

    async def test_bulk_send_sends_ready_ideas_only_once(self):
        ideas = await self.evaluated()
        above = [i for i in ideas if i["score"] >= self.cfg.spark_min_score]
        below = [i for i in ideas if i["score"] < self.cfg.spark_min_score]
        self.assertTrue(above and below)
        result = await spark_service.send_pending(self.send)
        self.assertEqual(result["sent"], len(above))
        self.assertEqual(result["remaining"], 0)
        sent_groups = {i["group_id"] for i in spark_db.latest_evaluations() if i["notified_at"]}
        self.assertEqual(sent_groups, {i["group_id"] for i in above})
        again = await spark_service.send_pending(self.send)
        self.assertEqual(again["sent"], 0)
        self.assertEqual(len(self.sent), len(above))

    async def test_bulk_send_skips_dismissed_and_stops_on_discord_failure(self):
        ideas = await self.evaluated()
        above = [i for i in ideas if i["score"] >= self.cfg.spark_min_score]
        spark_service.dismiss_idea(above[0]["group_id"])

        async def broken(channel_id, embed):
            raise RuntimeError("403 Missing Access")

        result = await spark_service.send_pending(broken)
        self.assertEqual(result["sent"], 0)
        self.assertEqual(len(result["errors"]), 1)
        ok = await spark_service.send_pending(self.send)
        self.assertEqual(ok["sent"], len(above) - 1)
        with patch.object(spark_service, "settings", replace(self.cfg, spark_report_channel_id=0)):
            with self.assertRaises(spark_service.SparkSendError) as ctx:
                await spark_service.send_pending(self.send)
        self.assertEqual(ctx.exception.status_code, 503)


class IsolationTests(unittest.TestCase):
    def test_spark_uses_its_own_database_file(self):
        self.assertNotEqual(spark_db.DB_PATH, database.DB_PATH)
        self.assertEqual(spark_db.DB_PATH.name, "spark.sqlite3")


if __name__ == "__main__":
    unittest.main()
