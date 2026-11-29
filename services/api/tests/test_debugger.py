import asyncio
import os
import sys
import tempfile
import types
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DISCORD_BOT_TOKEN", "test-token")

try:  # offline tests: stub the SDK only when it is not installed
    import openai  # noqa: F401
except ImportError:
    stub = types.ModuleType("openai")
    for _name in ("APIConnectionError", "APIStatusError", "APITimeoutError", "AuthenticationError",
                  "BadRequestError", "NotFoundError", "RateLimitError"):
        setattr(stub, _name, type(_name, (Exception,), {}))
    stub.AsyncOpenAI = type("AsyncOpenAI", (), {})
    sys.modules["openai"] = stub

import database  # noqa: E402
import debugger_service  # noqa: E402
import repo_search  # noqa: E402
from config import settings  # noqa: E402


class FakeBackend:
    name = "fake"

    def __init__(self, paths=("app/export.py",), error=None):
        self._paths, self._error = list(paths), error

    def list_paths(self):
        if self._error:
            raise self._error
        return list(self._paths)


def research_result(status="exists"):
    return {"status": status, "summary": "Export lives in app/export.py.",
            "evidence": [{"path": "app/export.py", "line": 3, "snippet": "def export_report", "why": "implements it"}],
            "searched_terms": ["export"], "files_read": ["app/export.py"], "not_checked": [], "notes": [],
            "steps": 2, "max_steps": 6, "backend": "fake", "model": "m", "trace": []}


class DebuggerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.original = database.DB_PATH
        database.DB_PATH = Path(self.temp.name) / "test.sqlite3"
        database.init_db()
        debugger_service.init_db()
        self.configured = replace(settings, llm_api_key="k", github_token="t", github_repository="o/r")
        self.patches = [mock.patch.object(debugger_service, "settings", self.configured)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        database.DB_PATH = self.original
        self.temp.cleanup()

    def make_report(self):
        return database.save_report({
            "discord_message_id": "m1", "discord_thread_id": "t1", "discord_channel_id": "c1",
            "title": "Export to CSV is broken", "description": "Clicking export does nothing.", "tags": ["export"],
        })

    async def run_to_end(self, run):
        await debugger_service._tasks[run["id"]]
        return debugger_service.get_run(run["id"])

    async def test_question_run_completes_and_is_stored(self):
        async def fake_investigate(*args, **kwargs):
            return research_result("exists"), [{"path": "app/export.py", "content": "x"}]
        with mock.patch.object(repo_search, "get_backend", return_value=FakeBackend()), \
             mock.patch.object(debugger_service.ai_engine, "understand_report", mock.AsyncMock(return_value=None)), \
             mock.patch.object(debugger_service.ai_engine, "investigate_repo", fake_investigate):
            run = debugger_service.start_run(question="Does CSV export exist?")
            done = await self.run_to_end(run)
        self.assertEqual(done["status"], "completed")
        self.assertEqual(done["verdict"], "exists")
        self.assertEqual(done["verdict_label"], "Found in code")
        self.assertEqual(done["result"]["files_read"], ["app/export.py"])

    async def test_report_run_adds_a_note_to_the_bug(self):
        report_id = self.make_report()
        async def fake_investigate(*args, **kwargs):
            return research_result("partial"), []
        with mock.patch.object(repo_search, "get_backend", return_value=FakeBackend()), \
             mock.patch.object(debugger_service.ai_engine, "understand_report", mock.AsyncMock(return_value=None)), \
             mock.patch.object(debugger_service.ai_engine, "investigate_repo", fake_investigate):
            run = debugger_service.start_run(report_id=report_id)
            done = await self.run_to_end(run)
        self.assertEqual(done["status"], "completed")
        self.assertIn("Debugger check: Partly found", database.get_report(report_id)["investigation_notes"])

    async def test_missing_repository_fails_with_a_clear_reason(self):
        with mock.patch.object(repo_search, "get_backend", return_value=None):
            run = debugger_service.start_run(question="where is login?")
            done = await self.run_to_end(run)
        self.assertEqual(done["status"], "failed")
        self.assertIn("No repository", done["error"])

    async def test_github_not_found_is_explained(self):
        err = FileNotFoundError("GitHub repository or path not found; check repository access")
        with mock.patch.object(repo_search, "get_backend", return_value=FakeBackend(error=err)):
            run = debugger_service.start_run(question="where is login?")
            done = await self.run_to_end(run)
        self.assertEqual(done["status"], "failed")
        self.assertIn("GITHUB_REPOSITORY", done["error"])
        self.assertIn("GITHUB_BRANCH", done["error"])

    async def test_missing_llm_key_fails_cleanly(self):
        with mock.patch.object(debugger_service, "settings", replace(self.configured, llm_api_key="")):
            run = debugger_service.start_run(question="where is login?")
            done = await self.run_to_end(run)
        self.assertEqual(done["status"], "failed")
        self.assertIn("LLM_API_KEY", done["error"])

    async def test_validation_and_duplicate_runs(self):
        with self.assertRaises(debugger_service.DebuggerError):
            debugger_service.start_run()
        with self.assertRaises(debugger_service.DebuggerError) as ctx:
            debugger_service.start_run(report_id=999)
        self.assertEqual(ctx.exception.status_code, 404)
        report_id = self.make_report()
        gate = asyncio.Event()
        async def slow(*args, **kwargs):
            await gate.wait()
            return research_result(), []
        with mock.patch.object(repo_search, "get_backend", return_value=FakeBackend()), \
             mock.patch.object(debugger_service.ai_engine, "understand_report", mock.AsyncMock(return_value=None)), \
             mock.patch.object(debugger_service.ai_engine, "investigate_repo", slow):
            run = debugger_service.start_run(report_id=report_id)
            await asyncio.sleep(0.05)
            with self.assertRaises(debugger_service.DebuggerError) as ctx:
                debugger_service.start_run(report_id=report_id)
            self.assertEqual(ctx.exception.status_code, 409)
            gate.set()
            await self.run_to_end(run)

    async def test_auto_start_runs_debugger_after_analysis_and_respects_switch(self):
        report_id = self.make_report()
        async def fake_investigate(*args, **kwargs):
            return research_result(), []
        with mock.patch.object(repo_search, "get_backend", return_value=FakeBackend()), \
             mock.patch.object(debugger_service.ai_engine, "understand_report", mock.AsyncMock(return_value=None)), \
             mock.patch.object(debugger_service.ai_engine, "investigate_repo", fake_investigate):
            run = debugger_service.auto_start(report_id)
            self.assertIsNotNone(run)
            done = await self.run_to_end(run)
            self.assertEqual(done["status"], "completed")
            with mock.patch.object(debugger_service, "settings", replace(self.configured, debugger_auto_run=False)):
                self.assertIsNone(debugger_service.auto_start(report_id))
        self.assertIsNone(debugger_service.auto_start(99999))  # unknown report: swallowed, never raises

    def test_stale_runs_are_reset_after_restart(self):
        run_id = debugger_service._create_run(None, "q")
        self.assertEqual(debugger_service.reset_stale_runs(), 1)
        self.assertEqual(debugger_service.get_run(run_id)["status"], "failed")

    def test_readiness_lists_problems(self):
        bare = replace(self.configured, llm_api_key="", github_token="", github_repository="")
        with mock.patch.object(debugger_service, "settings", bare), \
             mock.patch.object(repo_search, "local_repo_path", return_value=None):
            info = debugger_service.readiness()
        self.assertFalse(info["ready"])
        self.assertEqual(info["backend"], "none")
        self.assertEqual(len(info["problems"]), 2)

    def test_probe_reports_not_found_hint(self):
        err = FileNotFoundError("GitHub repository or path not found")
        with mock.patch.object(repo_search, "get_backend", return_value=FakeBackend(error=err)), \
             mock.patch.object(repo_search, "local_repo_path", return_value=None):
            result = debugger_service.probe_repository()
        self.assertFalse(result["ok"])
        self.assertIn("Contents: Read-only", result["error"])


if __name__ == "__main__":
    unittest.main()
