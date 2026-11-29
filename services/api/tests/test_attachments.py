import functools
import http.server
import threading
from pathlib import Path

from pixel_agency.attachments import AttachmentStore, is_discord_cdn_url
from pixel_agency.models import AttachmentInput
from tests.helpers import DbTestCase, mk_report


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/missing.png":
            self.send_response(404); self.end_headers(); return
        body = b"x" * (5000 if self.path == "/big.bin" else 20)
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class AttachmentStoreTests(DbTestCase):
    def setUp(self):
        super().setUp()
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.store = AttachmentStore(self.repo, Path(self.tmp.name) / "att", max_bytes=1000,
                                     url_allowed=lambda u: u.startswith(self.base))

    def add(self, name, path):
        res = self.svc.ingest_report(mk_report("100", attachments=[AttachmentInput("a1", name, self.base + path, size=None)]))
        return res.new_attachment_ids[0], res.report_id

    def test_stores_file_and_exposes_local_url(self):
        att_id, rid = self.add("shot.png", "/ok.png")
        self.assertEqual(self.store.download(att_id), "stored")
        row = self.repo.get_attachment_row(att_id)
        self.assertEqual(Path(row["local_path"]).read_bytes(), b"x" * 20)
        self.assertEqual(self.repo.get_report_detail(rid)["attachments"][0]["local_url"], f"/api/attachments/{att_id}/file")

    def test_unsafe_filename_cannot_escape_store(self):
        att_id, _ = self.add("../../evil.sh;.png", "/ok.png")
        self.assertEqual(self.store.download(att_id), "stored")
        path = Path(self.repo.get_attachment_row(att_id)["local_path"]).resolve()
        self.assertIn((Path(self.tmp.name) / "att").resolve(), path.parents)

    def test_expired_link_is_recorded_as_failed_and_retried_then_abandoned(self):
        att_id, _ = self.add("gone.png", "/missing.png")
        self.assertEqual(self.store.download(att_id), "failed")
        row = self.repo.get_attachment_row(att_id)
        self.assertEqual(row["download_status"], "failed")
        self.assertIn("404", row["download_error"])
        self.assertEqual(self.repo.pending_downloads(), [att_id])
        self.store.download(att_id); self.store.download(att_id)
        self.assertEqual(self.repo.pending_downloads(), [])             # 3 attempts, then give up

    def test_oversize_is_skipped_and_leaves_no_partial_file(self):
        att_id, rid = self.add("big.bin", "/big.bin")
        self.assertEqual(self.store.download(att_id), "skipped")
        self.assertEqual(list((Path(self.tmp.name) / "att").rglob("*.part")), [])
        self.assertIsNone(self.repo.get_report_detail(rid)["attachments"][0]["local_url"])

    def test_disallowed_host_and_disabled_store(self):
        att_id, _ = self.add("a.png", "/ok.png")
        strict = AttachmentStore(self.repo, Path(self.tmp.name) / "att2")           # default: Discord CDN only
        self.assertEqual(strict.download(att_id), "skipped")
        off = AttachmentStore(self.repo, Path(self.tmp.name) / "att3", enabled=False)
        self.assertEqual(off.download(att_id), "disabled")

    def test_cdn_host_check(self):
        self.assertTrue(is_discord_cdn_url("https://cdn.discordapp.com/a/b.png"))
        self.assertTrue(is_discord_cdn_url("https://media.discordapp.net/a.png"))
        self.assertFalse(is_discord_cdn_url("http://cdn.discordapp.com/a.png"))
        self.assertFalse(is_discord_cdn_url("https://discordapp.com.evil.io/a.png"))
        self.assertFalse(is_discord_cdn_url("https://evil.io/cdn.discordapp.com"))
