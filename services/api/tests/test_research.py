import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DISCORD_BOT_TOKEN", "test-token")

try:  # offline tests: stub the SDK only when it is not installed
    import openai  # noqa: F401
except ImportError:
    import types

    stub = types.ModuleType("openai")
    for _name in ("APIConnectionError", "APIStatusError", "APITimeoutError", "AuthenticationError",
                  "BadRequestError", "NotFoundError", "RateLimitError"):
        setattr(stub, _name, type(_name, (Exception,), {}))
    stub.AsyncOpenAI = type("AsyncOpenAI", (), {})
    sys.modules["openai"] = stub

import ai_engine  # noqa: E402
import repo_search  # noqa: E402
from config import settings  # noqa: E402

EXPORT_PY = (
    "import csv\n\n\n"
    "def export_report(rows, path):\n"
    "    with open(path, 'w', newline='') as handle:\n"
    "        csv.writer(handle).writerows(rows)\n"
)
UI_TSX = "export function ExportButton() {\n  return <button>Download CSV</button>\n}\n"


def sh(*args, cwd):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def make_repo(root: Path) -> Path:
    repo = root / "repo"
    (repo / "app").mkdir(parents=True)
    (repo / "app" / "export.py").write_text(EXPORT_PY)
    (repo / "app" / "ExportButton.tsx").write_text(UI_TSX)
    (repo / "app" / "other.py").write_text("def unrelated():\n    return 1\n")
    (repo / ".env").write_text("SECRET_EXPORT_KEY=abcdefghijklmnopqrstuvwxyz\n")
    (repo / "token_store.py").write_text("export_token = 1\n")  # sensitive file name: never exposed
    sh("git", "init", "-q", cwd=repo)
    sh("git", "config", "user.email", "t@example.com", cwd=repo)
    sh("git", "config", "user.name", "T", cwd=repo)
    sh("git", "add", "-A", cwd=repo)
    sh("git", "commit", "-q", "-m", "init", cwd=repo)
    return repo


class LocalBackendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rs-test-"))
        self.repo = make_repo(self.tmp)
        self.backend = repo_search.LocalGitBackend(self.repo)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_list_paths_hides_sensitive_and_non_source_files(self):
        paths = self.backend.list_paths()
        self.assertIn("app/export.py", paths)
        self.assertNotIn(".env", paths)
        self.assertNotIn("token_store.py", paths)

    def test_search_finds_content_and_file_names_case_insensitively(self):
        hits = self.backend.search("EXPORT_REPORT")
        self.assertEqual([(h["path"], h["line"]) for h in hits if h["line"]], [("app/export.py", 4)])
        names = [h["path"] for h in self.backend.search("export button")]
        self.assertIn("app/ExportButton.tsx", names)  # file-name match even though the words differ in spacing

    def test_search_never_leaks_sensitive_files_and_treats_terms_literally(self):
        paths = {h["path"] for h in self.backend.search("export")}
        self.assertNotIn(".env", paths)
        self.assertNotIn("token_store.py", paths)
        self.assertEqual(self.backend.search("(.*)"), [])  # literal, not a regex

    def test_read_and_path_safety(self):
        self.assertEqual(self.backend.read("app/export.py"), EXPORT_PY)
        for bad in (".env", "../etc/passwd", "token_store.py", "app/missing.py"):
            with self.assertRaises((ValueError, FileNotFoundError)):
                self.backend.read(bad)

    def test_get_backend_prefers_the_local_clone(self):
        cfg = replace(settings, research_repo_path=str(self.repo))
        with mock.patch.object(repo_search, "settings", cfg):
            self.assertIsInstance(repo_search.get_backend(), repo_search.LocalGitBackend)
        none = replace(settings, research_repo_path="", patch_verify_repo_path="", github_token="", github_repository="")
        with mock.patch.object(repo_search, "settings", none):
            self.assertIsNone(repo_search.get_backend())


class FakeBackend:
    name = "fake"

    def __init__(self):
        self.files = {"app/export.py": EXPORT_PY, "app/ui.tsx": UI_TSX}

    def list_paths(self):
        return list(self.files)

    def search(self, term):
        return [{"path": p, "line": i, "text": line.strip()}
                for p, c in self.files.items() for i, line in enumerate(c.splitlines(), 1) if term.lower() in line.lower()]

    def read(self, path):
        return self.files[path]


class ScriptedLLM:
    """Plays a fixed list of JSON replies and records every call (messages + model)."""

    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    async def __call__(self, client, messages, max_tokens, model=None):
        self.calls.append({"messages": [dict(m) for m in messages], "model": model})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


FINISH_EXISTS = {"action": "finish", "feature_check": {
    "status": "exists", "summary": "CSV export is implemented in app/export.py.",
    "evidence": [{"path": "app/export.py", "snippet": "csv.writer(handle).writerows(rows)", "why": "writes the CSV"}]},
    "files_to_analyze": ["app/export.py", "app/ui.tsx", "nope.py"]}


class ResearchLoopTests(unittest.IsolatedAsyncioTestCase):
    async def run_research(self, replies, cfg=None, backend=None):
        llm = ScriptedLLM(replies)
        cfg = cfg or replace(settings, llm_strong_model="strong-1", research_max_steps=6)
        with mock.patch.object(ai_engine, "_get_client", return_value=object()), \
                mock.patch.object(ai_engine, "_chat_json", llm), \
                mock.patch.object(ai_engine, "settings", cfg):
            out = await ai_engine.investigate_repo("Export is missing", "Where is CSV export?", [], None, backend or FakeBackend())
        return out, llm

    async def test_search_read_finish_finds_existing_feature_with_verified_evidence(self):
        (research, files), llm = await self.run_research([
            {"action": "search", "terms": ["csv", "ab"]},                # 'ab' is too short and ignored
            {"action": "read", "paths": ["app/export.py", "missing.py"]},
            FINISH_EXISTS,
        ])
        self.assertEqual(research["status"], "exists")
        self.assertEqual(research["evidence"][0]["path"], "app/export.py")
        self.assertEqual(research["evidence"][0]["line"], 6)
        self.assertEqual(research["searched_terms"], ["csv"])            # computed by the script, not claimed by the model
        self.assertEqual(research["steps"], 3)
        self.assertEqual(research["backend"], "fake")
        self.assertEqual(research["model"], "strong-1")
        self.assertEqual([c["model"] for c in llm.calls], ["strong-1"] * 3)
        # conversation memory: each call sees all earlier actions and observations
        self.assertEqual([len(c["messages"]) for c in llm.calls], [2, 4, 6])
        self.assertIn("not in the repository file list", llm.calls[2]["messages"][-1]["content"])
        # files for the final diagnosis: only files the model really saw, never the invented 'nope.py'
        self.assertEqual([f["path"] for f in files], ["app/export.py"])

    async def test_invented_evidence_is_downgraded_to_unclear(self):
        bad = {"action": "finish", "feature_check": {"status": "exists", "summary": "It exists.", "evidence": [
            {"path": "app/export.py", "snippet": "def export_everything_to_pdf():", "why": "made up"}]}}
        (research, _), _ = await self.run_research([{"action": "search", "terms": ["export"]}, bad])
        self.assertEqual(research["status"], "unclear")
        self.assertEqual(research["evidence"], [])
        self.assertTrue(research["notes"])

    async def test_missing_needs_two_searches(self):
        miss = {"action": "finish", "feature_check": {"status": "missing", "summary": "Nothing."}}
        (one, _), _ = await self.run_research([{"action": "search", "terms": ["pdf"]}, miss])
        self.assertEqual(one["status"], "unclear")
        (two, _), _ = await self.run_research([{"action": "search", "terms": ["pdf"]}, {"action": "search", "terms": ["xlsx"]}, miss])
        self.assertEqual(two["status"], "missing")

    async def test_step_limit_forces_a_finish_message_and_unclear_result(self):
        cfg = replace(settings, llm_strong_model="", research_max_steps=2)
        (research, _), llm = await self.run_research(
            [{"action": "search", "terms": ["csv"]}, {"action": "search", "terms": ["xlsx"]}], cfg=cfg)
        self.assertIn("LAST step", llm.calls[1]["messages"][-1]["content"])
        self.assertEqual(research["status"], "unclear")
        self.assertIn("step limit", " ".join(research["notes"]))
        self.assertEqual(research["model"], settings.llm_model)         # no strong model configured
        self.assertIsNone(llm.calls[0]["model"])

    async def test_llm_failure_on_first_call_skips_the_stage_and_later_failure_keeps_partial_result(self):
        out, _ = await self.run_research([RuntimeError("router down")])
        self.assertEqual(out, (None, []))
        (research, files), _ = await self.run_research([
            {"action": "read", "paths": ["app/export.py"]}, RuntimeError("timeout")])
        self.assertEqual(research["status"], "unclear")
        self.assertEqual([f["path"] for f in files], ["app/export.py"])

    async def test_garbage_action_is_answered_with_an_error_not_a_crash(self):
        (research, _), llm = await self.run_research([{"action": "explode"}, {"action": "search", "terms": ["csv"]}, FINISH_EXISTS])
        self.assertIn("must be search, read or finish", llm.calls[1]["messages"][-1]["content"])
        self.assertEqual(research["status"], "exists")

    async def test_skipped_without_client_or_backend(self):
        with mock.patch.object(ai_engine, "_get_client", return_value=None):
            self.assertEqual(await ai_engine.investigate_repo("t", "d", [], None, FakeBackend()), (None, []))
        with mock.patch.object(ai_engine, "_get_client", return_value=object()):
            self.assertEqual(await ai_engine.investigate_repo("t", "d", [], None, None), (None, []))


class AnalyzeUsesResearchTests(unittest.IsolatedAsyncioTestCase):
    async def test_strong_model_and_research_reach_the_diagnosis(self):
        captured = {}

        async def fake_chat(client, messages, max_tokens, model=None):
            captured.update(model=model, user=messages[1]["content"], system=messages[0]["content"])
            return {"category": "Other", "severity": "low", "root_cause": "Hypothesis: x", "confidence": 40}

        research = {"status": "exists", "summary": "CSV export lives in app/export.py", "evidence": [],
                    "searched_terms": ["csv"], "files_read": ["app/export.py"], "not_checked": []}
        cfg = replace(settings, llm_strong_model="strong-1")
        with mock.patch.object(ai_engine, "_get_client", return_value=object()), \
                mock.patch.object(ai_engine, "_chat_json", fake_chat), \
                mock.patch.object(ai_engine, "settings", cfg):
            result = await ai_engine.analyze_bug("t", "d", [], [{"path": "app/export.py", "content": EXPORT_PY}], None, research)
        self.assertEqual(captured["model"], "strong-1")
        self.assertIn("Repository research", captured["user"])
        self.assertIn("CSV export lives in app/export.py", captured["user"])
        self.assertIn("REPOSITORY RESEARCH", captured["system"])
        self.assertEqual(result["research"]["status"], "exists")

    async def test_repair_falls_back_to_the_strong_model(self):
        seen = {}

        async def fake_chat(client, messages, max_tokens, model=None):
            seen["model"] = model
            return {"patches": []}

        for repair, strong, expected in (("", "strong-1", "strong-1"), ("fixer", "strong-1", "fixer"), ("", "", None)):
            cfg = replace(settings, llm_repair_model=repair, llm_strong_model=strong)
            with mock.patch.object(ai_engine, "_get_client", return_value=object()), \
                    mock.patch.object(ai_engine, "_chat_json", fake_chat), \
                    mock.patch.object(ai_engine, "settings", cfg):
                await ai_engine.repair_patches({"files": []})
            self.assertEqual(seen["model"], expected)


if __name__ == "__main__":
    unittest.main()
