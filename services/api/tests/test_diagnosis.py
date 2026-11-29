import json
from unittest import mock

from pixel_agency import diagnosis
from pixel_agency.config import Config
from pixel_agency.db import connect
from pixel_agency.llm import LLMError
from tests.helpers import DbTestCase, mk_att, mk_report

GOOD = json.dumps({"category": "bug", "severity": "High", "root_cause": "null token", "confidence": 140,
                   "investigation_steps": ["check auth"], "missing_information": ["app version"]})


class DiagnosisTests(DbTestCase):
    def setUp(self):
        super().setUp()
        self.cfg = Config(database_path=self.path, llm_base_url="http://x/v1", llm_model="m")
        self.rid = self.service.ingest_report(mk_report(attachments=[mk_att()])).report_id \
            if hasattr(self, "service") else None
        if self.rid is None:
            from pixel_agency.intake import IntakeService
            self.rid = IntakeService(self.repo, self.bus).ingest_report(
                mk_report(attachments=[mk_att()])).report_id

    def test_parse_clamps_and_defaults(self):
        a = diagnosis.parse_analysis("noise " + GOOD + " tail")
        self.assertEqual((a["category"], a["severity"], a["confidence"]), ("bug", "High", 100))
        self.assertEqual(diagnosis.parse_analysis('{"category":"x","severity":"y"}')["category"], "unclear")
        with self.assertRaises(LLMError):
            diagnosis.parse_analysis("no json")

    def test_success_stores_analysis_and_keeps_intake_severity(self):
        before = self.repo.get_report_detail(self.rid)["severity"]
        self.assertTrue(diagnosis.mark_pending(self.cfg, self.rid))
        self.assertFalse(diagnosis.mark_pending(self.cfg, self.rid))
        with mock.patch.object(diagnosis, "chat_completion", return_value=GOOD) as m:
            diagnosis.run_diagnosis(self.cfg, self.repo, self.rid)
        self.assertIn("shot.png", m.call_args.args[4])
        d = self.repo.get_report_detail(self.rid)
        self.assertEqual(d["ai_status"], "Completed")
        self.assertEqual(d["ai_analysis"]["severity"], "High")
        self.assertEqual(d["severity"], before)
        c = connect(self.path)
        try:
            task = c.execute("SELECT employee, task_type, status FROM agency_tasks WHERE report_id=?", (self.rid,)).fetchone()
            acts = [r[0] for r in c.execute("SELECT activity_type FROM agency_activity WHERE employee='Patch' ORDER BY id")]
        finally:
            c.close()
        self.assertEqual(tuple(task), ("Patch", "diagnosis", "completed"))
        self.assertEqual(acts, ["task_started", "task_completed"])

    def test_failure_sets_failed(self):
        diagnosis.mark_pending(self.cfg, self.rid)
        with mock.patch.object(diagnosis, "chat_completion", side_effect=LLMError("down")):
            diagnosis.run_diagnosis(self.cfg, self.repo, self.rid)
        d = self.repo.get_report_detail(self.rid)
        self.assertEqual((d["ai_status"], d["ai_error"]), ("Failed", "down"))
