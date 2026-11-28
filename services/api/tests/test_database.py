import tempfile
import unittest
from pathlib import Path

import database


class BugDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_path = database.DB_PATH
        database.DB_PATH = Path(self.temp_dir.name) / "test.sqlite3"
        database.init_db()

    def tearDown(self):
        database.DB_PATH = self.original_path
        self.temp_dir.cleanup()

    def make_report(self, message_id="message-1", title="App crashes on launch"):
        return {
            "discord_message_id": message_id,
            "discord_thread_id": "thread-" + message_id,
            "discord_channel_id": "channel-1",
            "title": title,
            "description": "The app crashes on launch after the update.",
            "tags": ["crash"],
            "reporter_name": "Test reporter",
        }

    def test_new_report_is_saved_before_ai_and_gets_intake_severity(self):
        report_id = database.save_report(self.make_report())
        report = database.get_report(report_id)
        self.assertEqual(report["ai_status"], "Pending")
        self.assertEqual(report["severity"], "High")

    def test_structured_ai_result_is_persisted(self):
        report_id = database.save_report(self.make_report())
        result = {
            "category": "Backend",
            "severity": "Critical",
            "root_cause": "Hypothesis: sample",
            "affected_component": "Unknown",
            "investigation_steps": ["Inspect logs"],
            "suggested_fix": "Reproduce first",
            "code_example": "Not provided",
            "confidence": 25,
            "confidence_explanation": "Sparse report",
            "evidence": ["Crash after update"],
            "missing_information": ["Stack trace"],
        }
        database.save_ai_result(report_id, result, "Legacy notes")
        report = database.get_report(report_id)
        self.assertEqual(report["ai_status"], "Completed")
        self.assertEqual(report["ai_analysis"]["category"], "Backend")
        self.assertEqual(report["investigation_notes"], "Legacy notes")
        self.assertEqual(report["severity"], "Critical")

    def test_ai_cannot_downgrade_deterministic_severity(self):
        report_id = database.save_report(self.make_report())
        result = {
            "category": "Other", "severity": "Low", "root_cause": "Not confirmed",
            "affected_component": "Unknown", "investigation_steps": ["Check"],
            "suggested_fix": "Investigate", "code_example": "Not provided",
            "confidence": 10, "confidence_explanation": "Low evidence",
            "evidence": ["Crash"], "missing_information": ["Logs"],
        }
        database.save_ai_result(report_id, result, "Notes")
        self.assertEqual(database.get_report(report_id)["severity"], "High")
        self.assertEqual(database.get_report(report_id)["ai_analysis"]["severity"], "Low")

    def test_duplicate_discord_message_is_ignored(self):
        self.assertIsNotNone(database.save_report(self.make_report()))
        self.assertIsNone(database.save_report(self.make_report()))

    def test_dashboard_summary_returns_exact_totals_and_recent_reports(self):
        first = database.save_report(self.make_report("summary-1", "First issue"))
        second = database.save_report(self.make_report("summary-2", "Second issue"))
        database.update_report(second, {"status": "Resolved"})
        summary = database.get_dashboard_summary()
        self.assertEqual(summary["reports"]["total"], 2)
        self.assertEqual(summary["reports"]["new"], 1)
        self.assertEqual(summary["reports"]["resolved"], 1)
        self.assertEqual([item["id"] for item in summary["recent_reports"]], [second, first])

    def test_duplicate_cycle_is_rejected(self):
        first = database.save_report(self.make_report("m1", "First issue"))
        second = database.save_report(self.make_report("m2", "Second issue"))
        database.link_duplicate(second, first)
        with self.assertRaises(ValueError):
            database.link_duplicate(first, second)

    def test_verification_is_attached_without_touching_the_analysis_or_owner_notes(self):
        import patch_verifier
        report_id = database.save_report(self.make_report())
        self.assertIsNone(database.save_verification(report_id, {"status": "running"}))  # no analysis stored yet
        database.save_ai_result(report_id, {"severity": "Low", "root_cause": "Hypothesis: x", "patches": [{"path": "a.py"}]}, "AI notes")
        database.update_report(report_id, {"investigation_notes": "my own note"})

        block = patch_verifier.format_summary({"status": "verified", "rounds": []})
        report = database.save_verification(report_id, {"status": "verified", "rounds": []}, block, patch_verifier.merge_notes)
        self.assertEqual(report["ai_analysis"]["verification"]["status"], "verified")
        self.assertEqual(report["ai_analysis"]["root_cause"], "Hypothesis: x")
        self.assertEqual(report["ai_analysis"]["patches"], [{"path": "a.py"}])
        self.assertTrue(report["investigation_notes"].startswith("my own note"))
        self.assertIn("VERIFIED", report["investigation_notes"])

        again = database.save_verification(report_id, {"status": "failed", "rounds": []}, patch_verifier.format_summary({"status": "failed"}), patch_verifier.merge_notes)
        self.assertEqual(again["investigation_notes"].count(patch_verifier.NOTES_MARKER), 1)

    def test_stale_running_verifications_are_marked_failed_on_restart(self):
        report_id = database.save_report(self.make_report())
        database.save_ai_result(report_id, {"severity": "Low", "patches": []}, "notes")
        database.save_verification(report_id, {"status": "running", "reason": "..."})
        self.assertEqual(database.reset_stale_verifications(), 1)
        verification = database.get_report(report_id)["ai_analysis"]["verification"]
        self.assertEqual(verification["status"], "failed")
        self.assertIn("restart", verification["reason"])
        self.assertEqual(database.reset_stale_verifications(), 0)


if __name__ == "__main__":
    unittest.main()
