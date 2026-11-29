import asyncio
import tempfile
import threading
import unittest
from pathlib import Path

import database
from bug_intake import persist_then_acknowledge


def make_report(message_id="1001", **overrides):
    report = {
        "discord_message_id": message_id,
        "discord_thread_id": message_id,
        "discord_channel_id": "555",
        "guild_id": "9",
        "reporter_id": "42",
        "reporter_name": "tester#0001",
        "title": "Login button does nothing",
        "description": "Tapping login on Android 14 shows no reaction.",
        "message_url": f"https://discord.com/channels/9/{message_id}/{message_id}",
        "attachments": [{"filename": "shot.png", "url": "https://cdn.example/shot.png", "content_type": "image/png"}],
        "tags": ["android", "login"],
    }
    report.update(overrides)
    return report


class TempDbCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_path = database.DB_PATH
        database.DB_PATH = Path(self.temp_dir.name) / "test.sqlite3"
        database.init_db()

    def tearDown(self):
        database.DB_PATH = self.original_path
        self.temp_dir.cleanup()


class IntakePersistenceTests(TempDbCase):
    def test_all_available_details_are_persisted_and_listed_for_the_dashboard(self):
        report_id = database.save_report(make_report())
        stored = database.get_report(report_id)
        self.assertEqual(stored["title"], "Login button does nothing")
        self.assertEqual(stored["description"], "Tapping login on Android 14 shows no reaction.")
        self.assertEqual(stored["reporter_id"], "42")
        self.assertEqual(stored["reporter_name"], "tester#0001")
        self.assertEqual(stored["discord_message_id"], "1001")
        self.assertEqual(stored["discord_thread_id"], "1001")
        self.assertEqual(stored["discord_channel_id"], "555")
        self.assertTrue(stored["created_at"])
        self.assertEqual(stored["attachments"][0]["filename"], "shot.png")
        self.assertEqual(stored["tags"], ["android", "login"])
        # The dashboard reads /api/bugs and the summary, both built from these functions.
        self.assertEqual([r["id"] for r in database.list_reports()], [report_id])
        self.assertEqual(database.get_dashboard_summary()["recent_reports"][0]["id"], report_id)

    def test_same_discord_message_is_stored_once(self):
        first = database.save_report(make_report())
        second = database.save_report(make_report())
        self.assertIsNotNone(first)
        self.assertIsNone(second)
        self.assertEqual(len(database.list_reports()), 1)

    def test_concurrent_deliveries_of_one_message_store_one_row_and_raise_nothing(self):
        results, errors = [], []
        barrier = threading.Barrier(6)

        def worker():
            try:
                barrier.wait()
                results.append(database.save_report(make_report("2002")))
            except Exception as error:  # an IntegrityError / "database is locked" here is the bug being guarded
                errors.append(error)

        threads = [threading.Thread(target=worker) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(len([r for r in results if r is not None]), 1)
        self.assertEqual(len(database.list_reports()), 1)

    def test_different_messages_are_both_stored(self):
        a = database.save_report(make_report("1", title="Crash when opening settings page"))
        b = database.save_report(make_report("2", title="Payment screen shows wrong currency"))
        self.assertNotEqual(a, b)
        self.assertEqual(len(database.list_reports()), 2)


class AcknowledgmentTimingTests(TempDbCase):
    def run_intake(self, report, events, ack_error=None, save=None):
        async def after_save(report_id):
            events.append(("after_save", report_id))

        async def acknowledge(report_id):
            # Prove the report is already readable from the database when the acknowledgment goes out.
            events.append(("ack", report_id, database.get_report(report_id) is not None))
            if ack_error:
                raise ack_error

        return asyncio.run(persist_then_acknowledge(
            report, save=save or database.save_report, after_save=after_save, acknowledge=acknowledge,
        ))

    def test_ack_is_sent_after_the_report_is_persisted(self):
        events = []
        report_id = self.run_intake(make_report(), events)
        self.assertIsNotNone(report_id)
        self.assertEqual(events, [("after_save", report_id), ("ack", report_id, True)])

    def test_duplicate_delivery_sends_no_second_ack_and_no_second_ai_run(self):
        events = []
        first = self.run_intake(make_report(), events)
        events.clear()
        second = self.run_intake(make_report(), events)  # e.g. on_thread_create after on_message, or a backfill
        self.assertIsNotNone(first)
        self.assertIsNone(second)
        self.assertEqual(events, [])

    def test_no_ack_when_persistence_fails(self):
        events = []

        def failing_save(_report):
            raise RuntimeError("disk full")

        with self.assertRaises(RuntimeError):
            self.run_intake(make_report(), events, save=failing_save)
        self.assertEqual(events, [])
        self.assertEqual(database.list_reports(), [])

    def test_ack_failure_keeps_the_saved_report(self):
        events = []
        report_id = self.run_intake(make_report(), events, ack_error=RuntimeError("Discord 503"))
        self.assertIsNotNone(report_id)
        self.assertEqual(database.get_report(report_id)["title"], "Login button does nothing")
        # A retry of the same message must not produce a second ack.
        events.clear()
        self.assertIsNone(self.run_intake(make_report(), events))
        self.assertEqual(events, [])


if __name__ == "__main__":
    unittest.main()
