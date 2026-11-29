"""API tests. Need fastapi + httpx (requirements-dev.txt); skipped automatically when they are not installed."""
import unittest

try:
    from fastapi.testclient import TestClient
    HAVE_FASTAPI = True
except Exception:  # noqa: BLE001
    HAVE_FASTAPI = False

from pixel_agency.config import Config
from pixel_agency.state import RuntimeState
from tests.helpers import DbTestCase, mk_att, mk_reply, mk_report


@unittest.skipUnless(HAVE_FASTAPI, "fastapi/httpx not installed")
class ApiTests(DbTestCase):
    def setUp(self):
        super().setUp()
        from pixel_agency.api import create_app
        self.cfg = Config(channel_id="9", api_token="secret", database_path=self.path,
                          attachment_dir=self.tmp.name + "/att")
        self.state = RuntimeState(discord_enabled=True, discord_connected=True)
        self.client = TestClient(create_app(self.cfg, self.repo, self.state))
        self.auth = {"Authorization": "Bearer secret"}
        self.rid = self.svc.ingest_report(mk_report("100", attachments=[mk_att()])).report_id
        self.svc.ingest_reply(mk_reply("101"))

    def test_auth_required_except_health(self):
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertEqual(self.client.get("/api/bugs").status_code, 401)
        self.assertEqual(self.client.get("/api/bugs", headers={"Authorization": "Bearer nope"}).status_code, 401)

    def test_list_and_detail_shapes_match_dashboard(self):
        items = self.client.get("/api/bugs", headers=self.auth).json()["items"]
        self.assertEqual(len(items), 1)
        for key in ("id", "title", "description", "reporter_name", "status", "severity", "created_at",
                    "discord_thread_id", "attachments", "tags", "duplicate_of", "reply_count"):
            self.assertIn(key, items[0])
        detail = self.client.get(f"/api/bugs/{self.rid}", headers=self.auth).json()
        self.assertEqual(len(detail["replies"]), 1)
        self.assertEqual([a["type"] for a in detail["activities"]][::-1], ["report_created", "reply_added"])
        self.assertEqual(self.client.get("/api/bugs/9999", headers=self.auth).status_code, 404)

    def test_activity_endpoint_and_overview(self):
        acts = self.client.get(f"/api/bugs/{self.rid}/activity", headers=self.auth).json()["items"]
        self.assertEqual(len(acts), 2)
        ov = self.client.get("/api/agency/overview", headers=self.auth).json()
        self.assertTrue(ov["discord_connected"])
        self.assertEqual(ov["reports"]["total"], 1)
        self.assertEqual(ov["recent_reports"][0]["id"], self.rid)

    def test_platform_filter_matches_any_selected_platform(self):
        from tests.helpers import mk_report
        self.svc.ingest_report(mk_report("200", platform_tags=["iOS", "Web"]))
        ios = self.client.get("/api/bugs?platform=iOS", headers=self.auth).json()["items"]
        android = self.client.get("/api/bugs?platform=Android", headers=self.auth).json()["items"]
        self.assertEqual([item["id"] for item in ios], [2])
        self.assertEqual(android, [])

    def test_similar_reports_endpoint_is_advisory(self):
        self.svc.ingest_report(mk_report("202", title="Login crash on Android",
                                         description="App closes when user taps sign in"))
        response = self.client.get(f"/api/bugs/{self.rid}/similar", headers=self.auth)
        self.assertEqual(response.status_code, 200)
        self.assertIn("items", response.json())
        self.assertFalse(response.json()["automatic_merge"])

    def test_stored_attachment_is_served_and_unstored_is_404(self):
        att_id = self.repo.get_report_detail(self.rid)["attachments"][0]["id"]
        self.assertEqual(self.client.get(f"/api/attachments/{att_id}/file", headers=self.auth).status_code, 404)
        import os
        os.makedirs(self.cfg.attachment_dir + "/1", exist_ok=True)
        path = os.path.join(self.cfg.attachment_dir, "1", f"{att_id}.png")
        open(path, "wb").write(b"png-bytes")
        self.repo.record_download(att_id, status="stored", local_path=path)
        r = self.client.get(f"/api/attachments/{att_id}/file", headers=self.auth)
        self.assertEqual((r.status_code, r.content), (200, b"png-bytes"))
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")
