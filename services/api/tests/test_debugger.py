import json
import os
import tempfile
from unittest import mock

from pixel_agency import debugger
from pixel_agency.config import Config
from pixel_agency.intake import IntakeService
from pixel_agency.repo_reader import LocalRepo, RepoError, allowed_path, redact
from tests.helpers import DbTestCase, mk_report


class Inline:
    def __init__(self, target, args=(), **kw):
        self.t, self.a = target, args

    def start(self):
        self.t(*self.a)


def script(*actions):
    it = iter(actions)
    return lambda *a, **k: json.dumps(next(it))


def write(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


class RepoReaderTests(DbTestCase):
    def setUp(self):
        super().setUp()
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        r = self.root.name
        os.makedirs(os.path.join(r, "src"))
        write(os.path.join(r, "src", "login.py"), "def login(user):\n    token = 'abcdef123456'\n    return user\n")
        write(os.path.join(r, ".env"), "SECRET=1\n")
        write(os.path.join(r, "outside.txt"), "x")
        self.cfg = Config(database_path=self.path, llm_base_url="http://x/v1", llm_model="m", research_repo_path=r)

    def test_allowlist_and_denylist(self):
        files = LocalRepo(self.root.name).files()
        self.assertIn("src/login.py", files)
        self.assertNotIn(".env", files)
        self.assertFalse(allowed_path("../x.py"))
        self.assertFalse(allowed_path("config/id_rsa.py"))

    def test_read_only_indexed_and_redacted(self):
        repo = LocalRepo(self.root.name)
        self.assertNotIn("abcdef123456", repo.read("src/login.py"))
        for bad in (".env", "../outside.txt", "src/nope.py"):
            with self.assertRaises(RepoError):
                repo.read(bad)
        self.assertIn("[REDACTED]", redact("api_key = 'sk-aaaaaaaaaaaaaaaaaaaaaaaa'"))

    def test_verify_evidence_uses_real_lines(self):
        repo = LocalRepo(self.root.name)
        good, bad = debugger.verify_evidence(repo, [
            {"path": "src/login.py", "snippet": "   1| def login(user):", "why": "entry"},
            {"path": "src/login.py", "snippet": "def made_up():"}])
        self.assertEqual((good[0]["path"], good[0]["line"]), ("src/login.py", 1))
        self.assertEqual(len(bad), 1)

    def test_run_stores_verified_result_and_note(self):
        rid = IntakeService(self.repo, self.bus).ingest_report(mk_report(title="Login broken")).report_id
        llm = script({"action": "search", "term": "login"}, {"action": "read", "path": "src/login.py"},
                     {"action": "finish", "verdict": "exists", "summary": "login lives in src/login.py",
                      "evidence": [{"path": "src/login.py", "snippet": "def login(user):", "why": "handler"}]})
        with mock.patch.object(debugger, "chat_completion", llm), mock.patch.object(debugger.threading, "Thread", Inline):
            run = debugger.start_run(self.cfg, self.repo, report_id=rid)
        run = debugger.get_run(self.cfg, run["id"])
        self.assertEqual((run["status"], run["verdict"]), ("completed", "exists"))
        res = run["result"]["research"]
        self.assertEqual(res["evidence"][0]["line"], 1)
        self.assertEqual(res["files_read"], ["src/login.py"])
        self.assertIn("[Debugger]", self.repo.get_report_detail(rid)["investigation_notes"])

    def test_unverified_claim_is_downgraded(self):
        llm = script({"action": "finish", "verdict": "exists", "summary": "trust me",
                      "evidence": [{"path": "src/login.py", "snippet": "def fake():"}]})
        with mock.patch.object(debugger, "chat_completion", llm), mock.patch.object(debugger.threading, "Thread", Inline):
            run = debugger.start_run(self.cfg, self.repo, question="Does login exist?")
        self.assertEqual(debugger.get_run(self.cfg, run["id"])["verdict"], "unclear")

    def test_handoff_rules(self):
        started = []
        with mock.patch.object(debugger, "start_run", lambda *a, **k: started.append(1)):
            self.assertTrue(debugger.maybe_auto_run(self.cfg, self.repo, 1, {"category": "bug", "confidence": 80}))
            self.assertFalse(debugger.maybe_auto_run(self.cfg, self.repo, 1, {"category": "feature_request", "confidence": 90}))
            self.assertFalse(debugger.maybe_auto_run(
                self.cfg, self.repo, 1, {"category": "bug", "confidence": 10, "missing_information": ["version"]}))
            self.cfg.research_repo_path = ""
            self.assertFalse(debugger.maybe_auto_run(self.cfg, self.repo, 1, {"category": "bug", "confidence": 80}))
        self.assertEqual(len(started), 1)
