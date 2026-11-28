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
import patch_verifier  # noqa: E402
from config import settings  # noqa: E402

BUGGY = "def add(a, b):\n    return a - b\n"
TEST = (
    "import unittest\n"
    "from calc import add\n\n\n"
    "class AddTest(unittest.TestCase):\n"
    "    def test_add(self):\n"
    "        self.assertEqual(add(2, 3), 5)\n"
)
# Proves the sandbox scrubs the bot's own secrets: this test fails if the token leaks into the command.
ENV_TEST = (
    "import os\nimport unittest\n\n\n"
    "class EnvTest(unittest.TestCase):\n"
    "    def test_no_secrets(self):\n"
    "        self.assertNotIn('DISCORD_BOT_TOKEN', os.environ)\n"
    "        self.assertNotIn('LLM_API_KEY', os.environ)\n"
)


def sh(*args, cwd):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def patch(path, before, after):
    return {"path": path, "explanation": "test", "before": before, "after": after, "diff": ""}


def make_repo(root: Path) -> Path:
    repo = root / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "calc.py").write_text(BUGGY)
    (repo / "tests" / "test_calc.py").write_text(TEST)
    (repo / "tests" / "test_env.py").write_text(ENV_TEST)
    sh("git", "init", "-q", cwd=repo)
    sh("git", "config", "user.email", "t@example.com", cwd=repo)
    sh("git", "config", "user.name", "T", cwd=repo)
    sh("git", "add", "-A", cwd=repo)
    sh("git", "commit", "-q", "-m", "init", cwd=repo)
    return repo


class VerifierBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pv-test-"))
        self.repo = make_repo(self.tmp)
        self.head = sh("git", "rev-parse", "HEAD", cwd=self.repo)
        self.start_branch = sh("git", "branch", "--show-current", cwd=self.repo)
        self.cfg = replace(
            settings, patch_verify_enabled=True, patch_verify_repo_path=str(self.repo),
            patch_verify_command=f'"{sys.executable}" -m unittest discover -s tests',
            patch_verify_max_rounds=3, patch_verify_timeout=60, patch_git_commit=True, patch_git_branch_prefix="ai/bug-",
        )
        self.env = mock.patch.dict(os.environ, {"DISCORD_BOT_TOKEN": "super-secret-token", "LLM_API_KEY": "sk-secret"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    async def run_loop(self, patches, repair, **kw):
        return await patch_verifier.run_verification(
            report_id=7, title="Add returns wrong sum", root_cause="Hypothesis: subtraction used", patches=patches,
            repair=repair, cfg=kw.pop("cfg", self.cfg),
        )

    def worktrees(self):
        return [line for line in sh("git", "worktree", "list", cwd=self.repo).splitlines() if line.strip()]


class LoopTests(VerifierBase):
    async def test_wrong_patch_then_repaired_is_committed_to_a_new_branch(self):
        calls = []

        async def repair(ctx):
            calls.append(ctx)
            return [patch("calc.py", "return a * b", "return a + b")]

        # Round 1: the AI's first patch is wrong (multiplies). Round 2: it fixes it using the real test output.
        result = await self.run_loop([patch("calc.py", "return a - b", "return a * b")], repair)

        self.assertEqual(result["status"], "verified", result)
        self.assertEqual([r["round"] for r in result["rounds"]], [1, 2])
        self.assertNotEqual(result["rounds"][0]["exit_code"], 0)
        self.assertEqual(result["rounds"][1]["exit_code"], 0)
        self.assertNotEqual(result["baseline"]["exit_code"], 0)
        self.assertTrue(result["fix_demonstrated"])
        # The assistant received the real failure output and the patched file, not the original.
        self.assertIn("AssertionError", calls[0]["output"])
        self.assertIn("a * b", next(f["content"] for f in calls[0]["files"] if f["path"] == "calc.py"))

        # Commit idea: new local branch, one commit on top of the original HEAD, only calc.py changed.
        self.assertEqual(result["branch"], "ai/bug-7-add-returns-wrong-sum")
        self.assertEqual(sh("git", "rev-parse", result["branch"] + "~1", cwd=self.repo), self.head)
        self.assertEqual(sh("git", "show", "--name-only", "--format=", result["branch"], cwd=self.repo), "calc.py")
        message = sh("git", "log", "-1", "--format=%B", result["branch"], cwd=self.repo)
        self.assertIn("fix: Add returns wrong sum (bug #7)", message)
        self.assertIn("Bug-Report: #7", message)
        self.assertIn("a + b", sh("git", "show", result["branch"] + ":calc.py", cwd=self.repo))
        self.assertIn("+    return a + b", result["diff"])

        # The owner's checkout is untouched and no scratch worktree is left behind.
        self.assertEqual((self.repo / "calc.py").read_text(), BUGGY)
        self.assertEqual(sh("git", "rev-parse", "HEAD", cwd=self.repo), self.head)
        self.assertEqual(sh("git", "branch", "--show-current", cwd=self.repo), self.start_branch)
        self.assertEqual(len(self.worktrees()), 1)

    async def test_first_patch_passes_without_calling_the_assistant(self):
        async def repair(ctx):
            raise AssertionError("repair must not run when tests already pass")

        result = await self.run_loop([patch("calc.py", "return a - b", "return a + b")], repair)
        self.assertEqual(result["status"], "verified")
        self.assertEqual(len(result["rounds"]), 1)
        self.assertTrue(result["commit"])

    async def test_assistant_gives_up_leaves_no_branch_and_no_worktree(self):
        async def repair(ctx):
            return []

        result = await self.run_loop([patch("calc.py", "return a - b", "return a * b")], repair)
        self.assertEqual(result["status"], "failed")
        self.assertIn("no further patch", result["reason"])
        self.assertEqual(result["branch"], "")
        self.assertEqual(sh("git", "branch", "--list", "ai/*", cwd=self.repo), "")
        self.assertEqual(len(self.worktrees()), 1)

    async def test_stops_at_max_rounds(self):
        async def repair(ctx):
            return [patch("calc.py", "return a * b", "return a * b * 1")]  # still wrong

        cfg = replace(self.cfg, patch_verify_max_rounds=2)
        result = await self.run_loop([patch("calc.py", "return a - b", "return a * b")], repair, cfg=cfg)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(len(result["rounds"]), 2)
        self.assertIn("2 round", result["reason"])

    async def test_patches_to_test_files_are_refused(self):
        seen = {}

        async def repair(ctx):
            seen["output"] = ctx["output"]
            return []

        cheat = patch("tests/test_calc.py", "self.assertEqual(add(2, 3), 5)", "self.assertEqual(add(2, 3), -1)")
        result = await self.run_loop([cheat], repair)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["rounds"][0]["applied"], [])
        self.assertIn("tests are the oracle", result["rounds"][0]["problems"][0])
        self.assertIn("tests are the oracle", seen["output"])
        self.assertIn("assertEqual(add(2, 3), 5)", (self.repo / "tests" / "test_calc.py").read_text())

    async def test_stale_patch_is_reported_back_to_the_assistant(self):
        seen = {}

        async def repair(ctx):
            seen["output"] = ctx["output"]
            return [patch("calc.py", "return a - b", "return a + b")]

        result = await self.run_loop([patch("calc.py", "return a  -  b", "return a + b")], repair)
        self.assertIn("did not apply", seen["output"])
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["rounds"][1]["source"], "repair")

    async def test_syntax_breaking_patch_is_refused_without_running_tests_then_repaired(self):
        seen = {}

        async def repair(ctx):
            seen["output"] = ctx["output"]
            return [patch("calc.py", "return a - b", "return a + b")]

        broken = patch("calc.py", "return a - b", "return (a +")
        result = await self.run_loop([broken], repair)
        self.assertIn("not valid Python", seen["output"])
        self.assertEqual(result["rounds"][0]["applied"], [])
        self.assertIsNone(result["rounds"][0]["exit_code"])  # no test run was wasted on broken code
        self.assertEqual(result["status"], "verified")

    async def test_commit_can_be_disabled_but_diff_is_still_returned(self):
        async def repair(ctx):
            return []

        cfg = replace(self.cfg, patch_git_commit=False)
        result = await self.run_loop([patch("calc.py", "return a - b", "return a + b")], repair, cfg=cfg)
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["branch"], "")
        self.assertIn("+    return a + b", result["diff"])
        self.assertEqual(sh("git", "branch", "--list", "ai/*", cwd=self.repo), "")

    async def test_timeout_is_reported_and_the_process_is_killed(self):
        (self.repo / "slow.py").write_text("import time\ntime.sleep(30)\n")
        sh("git", "add", "-A", cwd=self.repo)
        sh("git", "commit", "-q", "-m", "slow", cwd=self.repo)
        cfg = replace(self.cfg, patch_verify_command=f'"{sys.executable}" slow.py', patch_verify_timeout=1)

        async def repair(ctx):
            self.assertIn("timed out", ctx["output"])
            return []

        result = await self.run_loop([patch("calc.py", "return a - b", "return a + b")], repair, cfg=cfg)
        self.assertEqual(result["status"], "failed")
        self.assertTrue(result["rounds"][0]["timed_out"])
        self.assertLess(result["duration_s"], 15)

    async def test_existing_branch_name_gets_a_suffix(self):
        sh("git", "branch", "ai/bug-7-add-returns-wrong-sum", cwd=self.repo)

        async def repair(ctx):
            return []

        result = await self.run_loop([patch("calc.py", "return a - b", "return a + b")], repair)
        self.assertEqual(result["branch"], "ai/bug-7-add-returns-wrong-sum-2")

    async def test_crlf_files_keep_their_line_endings(self):
        (self.repo / "calc.py").write_bytes(BUGGY.replace("\n", "\r\n").encode())
        sh("git", "-c", "core.autocrlf=false", "add", "-A", cwd=self.repo)
        sh("git", "commit", "-q", "-m", "crlf", cwd=self.repo)

        async def repair(ctx):
            return []

        result = await self.run_loop([patch("calc.py", "return a - b", "return a + b")], repair)
        self.assertEqual(result["status"], "verified", result)
        blob = subprocess.run(["git", "show", f"{result['branch']}:calc.py"], cwd=self.repo, capture_output=True).stdout
        self.assertIn(b"\r\n", blob)
        self.assertNotIn(b"\n\n", blob.replace(b"\r\n", b""))


    async def test_repair_receives_history_of_earlier_rounds(self):
        seen = []

        async def repair(ctx):
            seen.append(ctx["history"])
            if ctx["round"] == 1:
                return [patch("calc.py", "return a * b", "return a / b")]  # still wrong
            return [patch("calc.py", "return a / b", "return a + b")]

        cfg = replace(self.cfg, patch_verify_max_rounds=4)
        result = await self.run_loop([patch("calc.py", "return a - b", "return a * b")], repair, cfg=cfg)
        self.assertEqual(result["status"], "verified")
        self.assertEqual(len(seen), 2)
        self.assertEqual(seen[0], [])                                   # first repair: no earlier repair rounds
        self.assertEqual([h["round"] for h in seen[1]], [1])            # second repair sees round 1
        self.assertEqual(seen[1][0]["patches"][0]["after"], "return a * b")
        self.assertNotEqual(seen[1][0]["exit_code"], 0)


class RepairModelTests(unittest.IsolatedAsyncioTestCase):
    async def _run(self, repair_model, history=None):
        captured = {}

        async def fake_chat(client, messages, max_tokens, model=None):
            captured["model"] = model
            captured["user"] = messages[1]["content"]
            return {"patches": []}

        cfg = replace(settings, llm_repair_model=repair_model)
        with mock.patch.object(ai_engine, "_get_client", return_value=object()), \
                mock.patch.object(ai_engine, "_chat_json", fake_chat), \
                mock.patch.object(ai_engine, "settings", cfg):
            await ai_engine.repair_patches({"title": "t", "root_cause": "r", "round": 2, "command": "pytest",
                                            "output": "boom", "files": [], "history": history})
        return captured

    async def test_repair_uses_the_repair_model_when_set(self):
        self.assertEqual((await self._run("strong-model"))["model"], "strong-model")

    async def test_repair_falls_back_to_default_model_when_unset(self):
        self.assertIsNone((await self._run(""))["model"])

    async def test_history_is_sent_bounded(self):
        history = [{"round": i, "patches": [{"path": "a.py", "explanation": "e", "before": "b" * 5000, "after": "a" * 5000}],
                    "applied": ["a.py"], "problems": [], "exit_code": 1, "timed_out": False, "output_tail": "x" * 9000}
                   for i in range(1, 8)]
        user = (await self._run("", history))["user"]
        payload = json.loads(user.split("\n\nCurrent repository files")[0].split("attempt:\n", 1)[1])
        prev = payload["previous_attempts"]
        self.assertEqual([h["round"] for h in prev], [4, 5, 6, 7])      # only the latest rounds
        self.assertLessEqual(len(prev[0]["output_tail"]), 1500)
        self.assertLessEqual(len(prev[0]["patches_tried"][0]["after"]), 800)


class SkipTests(VerifierBase):
    async def test_skipped_when_not_configured(self):
        async def repair(ctx):
            return []

        for changes, text in (
            ({"patch_verify_command": ""}, "PATCH_VERIFY_COMMAND"),
            ({"patch_verify_repo_path": str(self.tmp / "missing")}, "PATCH_VERIFY_REPO_PATH"),
        ):
            result = await self.run_loop([patch("calc.py", "a", "b")], repair, cfg=replace(self.cfg, **changes))
            self.assertEqual(result["status"], "skipped")
            self.assertIn(text, result["reason"])

    async def test_skipped_without_patches(self):
        async def repair(ctx):
            return []

        result = await self.run_loop([], repair)
        self.assertEqual(result["status"], "skipped")

    def test_readiness(self):
        self.assertTrue(patch_verifier.readiness(self.cfg)["ready"])
        self.assertFalse(patch_verifier.readiness(replace(self.cfg, patch_verify_enabled=False))["ready"])
        self.assertTrue(patch_verifier.readiness(replace(self.cfg, patch_verify_command=""))["problems"])


class HelperTests(unittest.TestCase):
    def test_clean_output_strips_ansi_paths_and_secrets(self):
        text = "\x1b[31mFAIL\x1b[0m /work/x/calc.py api_key = abcdefghijklmnop1234 ghp_" + "a" * 36
        cleaned = patch_verifier.clean_output(text, Path("/work/x"))
        self.assertNotIn("\x1b", cleaned)
        self.assertNotIn("/work/x", cleaned)
        self.assertNotIn("abcdefghijklmnop1234", cleaned)
        self.assertIn("<repo>/calc.py", cleaned)

    def test_test_paths_are_recognised(self):
        for path in ("tests/test_a.py", "src/test_login.py", "src/login.test.ts", "app/__tests__/a.tsx", "conftest.py", "a/b_test.py"):
            self.assertTrue(patch_verifier.is_test_path(path), path)
        for path in ("src/login.py", "app/latest.py", "contest.py"):
            self.assertFalse(patch_verifier.is_test_path(path), path)

    def test_commit_message_is_single_line_subject_even_for_hostile_titles(self):
        subject, body = patch_verifier.build_commit_message(9, "bad\nSigned-off-by: x\x00\r\n" + "x" * 200, "cause", "pytest", 2, True)
        self.assertNotIn("\n", subject)
        self.assertLessEqual(len(subject), 80)
        self.assertIn("a test that failed before", body)

    def test_merge_notes_keeps_owner_text_and_replaces_old_block(self):
        first = patch_verifier.merge_notes("my own note", patch_verifier.format_summary({"status": "running"}))
        second = patch_verifier.merge_notes(first, patch_verifier.format_summary({"status": "verified", "rounds": []}))
        self.assertTrue(second.startswith("my own note"))
        self.assertEqual(second.count(patch_verifier.NOTES_MARKER), 1)
        self.assertIn("VERIFIED", second)

    def test_split_command_handles_quotes(self):
        self.assertEqual(patch_verifier._split_command('"a b/python" -m unittest'), ["a b/python", "-m", "unittest"])


class RepairStepTests(unittest.IsolatedAsyncioTestCase):
    async def test_repair_patches_are_checked_against_the_files_shown(self):
        files = [{"path": "calc.py", "content": BUGGY}]
        raw = {"patches": [
            {"path": "calc.py", "before": "return a - b", "after": "return a + b", "explanation": "ok"},
            {"path": "calc.py", "before": "return INVENTED", "after": "return 1", "explanation": "made up"},
        ]}

        async def fake_chat(client, messages, max_tokens, model=None):
            self.assertIn("untrusted", messages[1]["content"].lower())
            return raw

        with mock.patch.object(ai_engine, "_get_client", return_value=object()), \
                mock.patch.object(ai_engine, "_chat_json", fake_chat):
            patches = await ai_engine.repair_patches({"title": "t", "root_cause": "r", "round": 1, "command": "pytest",
                                                      "output": "boom", "files": files})
        self.assertEqual([p["after"] for p in patches], ["return a + b"])
        self.assertTrue(patches[0]["verified_against_repo"])

    def test_build_patches_rejects_placeholders_and_broken_python_but_keeps_good_code(self):
        files = [{"path": "calc.py", "content": BUGGY}]
        build = lambda after: ai_engine._build_patches(
            [{"path": "calc.py", "before": "return a - b", "after": after, "explanation": "x"}], files)
        self.assertEqual(len(build("return a + b")), 1)
        self.assertEqual(build("return (a +"), [])                      # invalid Python
        self.assertEqual(build("return a + b\n    # rest of code"), [])  # placeholder comment
        self.assertEqual(build("    ...\n    return a + b"), [])           # lone ellipsis
        self.assertEqual(len(build("return a + b  # existing users unaffected")), 1)  # normal comment is fine

    async def test_repair_without_llm_key_returns_empty(self):
        with mock.patch.object(ai_engine, "_get_client", return_value=None):
            self.assertEqual(await ai_engine.repair_patches({"files": []}), [])


if __name__ == "__main__":
    unittest.main()
