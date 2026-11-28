import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DISCORD_BOT_TOKEN", "test-token")

try:  # these tests are offline; stub the SDK only when it is not installed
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

LOGIN = (
    "def login(user, password):\n"
    "    if user.password == password:\n"
    "        return True\n"
    "    return False\n"
)
SHOWN = [{"path": "app/auth.py", "content": LOGIN}]


class TodoCleaningTests(unittest.TestCase):
    def test_normalizes_sorts_and_defaults(self):
        todos = ai_engine._clean_todos([
            {"title": "Write regression test", "priority": "p3", "kind": "TEST"},
            {"title": "Fix compare", "priority": "P1", "kind": "fix", "file": "app/auth.py", "done_when": "login test passes"},
            {"title": "Weird", "priority": "URGENT", "kind": "magic"},
            "Ask reporter for logs",
            {"title": ""},
            42,
        ])
        self.assertEqual([t["title"] for t in todos], ["Fix compare", "Weird", "Ask reporter for logs", "Write regression test"])
        self.assertEqual(todos[1]["priority"], "P2")
        self.assertEqual(todos[1]["kind"], "fix")
        self.assertEqual(todos[0]["done_when"], "login test passes")

    def test_non_list_returns_empty_and_caps_length(self):
        self.assertEqual(ai_engine._clean_todos(None), [])
        many = [{"title": f"task {i}"} for i in range(50)]
        self.assertEqual(len(ai_engine._clean_todos(many)), ai_engine.MAX_TODOS)


class PatchVerificationTests(unittest.TestCase):
    def good(self, **overrides):
        patch = {
            "path": "app/auth.py",
            "explanation": "Use constant-time hash comparison.",
            "before": "    if user.password == password:\n",
            "after": "    if verify_hash(user.password_hash, password):\n",
        }
        patch.update(overrides)
        return patch

    def test_valid_patch_gets_real_unified_diff(self):
        result = ai_engine._build_patches([self.good()], SHOWN)
        self.assertEqual(len(result), 1)
        diff = result[0]["diff"]
        self.assertTrue(result[0]["verified_against_repo"])
        self.assertIn("--- a/app/auth.py", diff)
        self.assertIn("+++ b/app/auth.py", diff)
        self.assertIn("-    if user.password == password:", diff)
        self.assertIn("+    if verify_hash(user.password_hash, password):", diff)
        self.assertIn("@@ -1,4 +1,4 @@", diff)

    def test_rejects_invented_or_unmatched_code(self):
        cases = [
            self.good(before="    if user.pwd == password:\n"),          # text not in file
            self.good(path="app/other.py"),                              # file never shown
            self.good(before="    "),                                    # blank anchor
            self.good(after=self.good()["before"]),                      # no-op change
            self.good(before="return"),                                  # appears twice -> ambiguous
            self.good(after="x = '[REDACTED_SECRET]'\n"),               # redacted content
            {"path": "app/auth.py", "before": 5, "after": "x"},          # wrong types
            "not a dict",
        ]
        for case in cases:
            self.assertEqual(ai_engine._build_patches([case], SHOWN), [], msg=str(case))

    def test_crlf_files_still_match(self):
        shown = [{"path": "app/auth.py", "content": LOGIN.replace("\n", "\r\n")}]
        self.assertEqual(len(ai_engine._build_patches([self.good()], shown)), 1)

    def test_caps_patch_count(self):
        content = "".join(f"line_{i} = {i}\n" for i in range(20))
        shown = [{"path": "m.py", "content": content}]
        patches = [{"path": "m.py", "explanation": "e", "before": f"line_{i} = {i}\n", "after": f"line_{i} = 0\n"} for i in range(10, 20)]
        self.assertEqual(len(ai_engine._build_patches(patches, shown)), ai_engine.MAX_PATCHES)


class SourceContextTests(unittest.TestCase):
    def test_returns_only_files_shown_within_budget(self):
        big = "x" * (ai_engine.MAX_PER_FILE_CHARS + 500)
        files = [{"path": f"f{i}.py", "content": big} for i in range(20)]
        text, paths, shown = ai_engine._source_context(files)
        self.assertEqual(paths, [f["path"] for f in shown])
        self.assertLessEqual(len(paths), ai_engine.MAX_SOURCE_FILES)
        self.assertTrue(all(len(f["content"]) <= ai_engine.MAX_PER_FILE_CHARS for f in shown))
        self.assertIn("UNTRUSTED SOURCE FILE: f0.py", text)

    def test_empty(self):
        text, paths, shown = ai_engine._source_context([])
        self.assertEqual((paths, shown), ([], []))
        self.assertIn("No repository files", text)


class FileSelectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_picker_drops_unknown_paths_and_dupes(self):
        class FakeClient:
            pass
        original_client, original_chat = ai_engine._get_client, ai_engine._chat_json

        async def fake_chat(client, messages, max_tokens, model=None):
            return {"paths": ["a.py", "../../etc/passwd", "a.py", "b.py", 7, "notinrepo.py"]}

        ai_engine._get_client = lambda: FakeClient()
        ai_engine._chat_json = fake_chat
        try:
            picked = await ai_engine.select_relevant_files("t", "d", [], ["a.py", "b.py", "c.py"])
        finally:
            ai_engine._get_client, ai_engine._chat_json = original_client, original_chat
        self.assertEqual(picked, ["a.py", "b.py"])

    async def test_picker_failure_returns_empty_for_fallback(self):
        class FakeClient:
            pass
        original_client, original_chat = ai_engine._get_client, ai_engine._chat_json

        async def boom(client, messages, max_tokens):
            raise ValueError("bad json")

        ai_engine._get_client = lambda: FakeClient()
        ai_engine._chat_json = boom
        try:
            picked = await ai_engine.select_relevant_files("t", "d", [], ["a.py"])
        finally:
            ai_engine._get_client, ai_engine._chat_json = original_client, original_chat
        self.assertEqual(picked, [])


class AnalyzeBugEndToEndTests(unittest.IsolatedAsyncioTestCase):
    async def test_full_result_has_todos_and_verified_patches(self):
        class FakeClient:
            pass
        original_client, original_chat = ai_engine._get_client, ai_engine._chat_json

        async def fake_chat(client, messages, max_tokens, model=None):
            return {
                "category": "Security", "severity": "high",
                "root_cause": "Hypothesis: plaintext password compare.",
                "todo_list": [{"title": "Hash passwords", "priority": "P1", "kind": "fix", "file": "app/auth.py"}],
                "patches": [
                    {"path": "app/auth.py", "explanation": "ok", "before": "    if user.password == password:\n", "after": "    if check(user, password):\n"},
                    {"path": "app/auth.py", "explanation": "invented", "before": "nonexistent()\n", "after": "x\n"},
                ],
                "confidence": 55,
            }

        ai_engine._get_client = lambda: FakeClient()
        ai_engine._chat_json = fake_chat
        try:
            result = await ai_engine.analyze_bug("Login insecure", "plaintext", [], [{"path": "app/auth.py", "content": LOGIN}])
        finally:
            ai_engine._get_client, ai_engine._chat_json = original_client, original_chat
        self.assertEqual(result["severity"], "High")
        self.assertEqual(len(result["patches"]), 1)
        self.assertEqual(result["todo_list"][0]["file"], "app/auth.py")
        self.assertEqual(result["code_example"], "    if check(user, password):\n")
        self.assertEqual(result["repository_files_inspected"], ["app/auth.py"])


if __name__ == "__main__":
    unittest.main()


class RepoMatchTests(unittest.TestCase):
    def test_search_terms_prefer_quoted_text_and_identifiers(self):
        terms = ai_engine.search_terms_for_report(
            "Login fails", 'Shows "Invalid credentials" after login() in auth.py, even if user_password is right', ["web"],
        )
        self.assertEqual(terms[0], "Invalid credentials")
        self.assertIn("auth.py", terms)
        self.assertIn("user_password", terms)
        self.assertNotIn("error", terms)

    def test_keyword_hits_come_only_from_files_read(self):
        hits = ai_engine._keyword_hits(["password"], SHOWN)
        self.assertEqual([(h["path"], h["line"]) for h in hits], [("app/auth.py", 1), ("app/auth.py", 2)])
        self.assertEqual(ai_engine._keyword_hits(["nonexistent_thing"], SHOWN), [])

    def test_verified_match_keeps_status_and_line_number(self):
        raw = {"status": "confirmed_in_code", "summary": "Plain-text password compare.",
               "matches": [{"path": "app/auth.py", "snippet": "if user.password == password:", "why": "no hashing"}]}
        result = ai_engine._build_repo_match(raw, SHOWN, [], ["password"])
        self.assertEqual(result["status"], "confirmed_in_code")
        self.assertEqual(result["matches"][0]["line"], 2)
        self.assertEqual(result["files_checked"], ["app/auth.py"])

    def test_invented_snippet_or_file_is_dropped_and_status_downgraded(self):
        raw = {"status": "confirmed_in_code", "summary": "Found it.",
               "matches": [{"path": "app/auth.py", "snippet": "this line does not exist anywhere"},
                           {"path": "app/other.py", "snippet": "if user.password == password:"}]}
        hits = ai_engine._keyword_hits(["password"], SHOWN)
        result = ai_engine._build_repo_match(raw, SHOWN, hits, ["password"])
        self.assertEqual(result["matches"], [])
        self.assertEqual(result["status"], "related_code_only")
        self.assertIn("downgraded", result["summary"])
        self.assertEqual(ai_engine._build_repo_match(raw, SHOWN, [], [])["status"], "no_match")

    def test_no_files_means_not_checked(self):
        result = ai_engine._build_repo_match({"status": "confirmed_in_code"}, [], [], [])
        self.assertEqual(result["status"], "not_checked")
        self.assertEqual(result["matches"], [])

    def test_garbage_input_never_raises(self):
        for value in (None, "x", 5, [], {"status": 3, "matches": "nope"}, {"matches": [None, 4, {"path": 1}]}):
            result = ai_engine._build_repo_match(value, SHOWN, [], ["password"])
            self.assertIn(result["status"], ai_engine.REPO_MATCH_STATUSES)


class AnalyzeBugRepoMatchTests(unittest.TestCase):
    def test_result_contains_verified_repo_match(self):
        import asyncio
        from unittest import mock

        fake = {
            "category": "Backend", "severity": "High", "root_cause": "Hypothesis: plain compare",
            "repo_match": {"status": "likely_in_code", "summary": "login compares passwords directly.",
                           "matches": [{"path": "app/auth.py", "snippet": "return False", "why": "fallthrough"}]},
        }

        async def fake_chat(client, messages, max_tokens, model=None):
            self.assertIn("Local keyword search", messages[1]["content"])
            return fake

        with mock.patch.object(ai_engine, "_get_client", return_value=object()), \
                mock.patch.object(ai_engine, "_chat_json", fake_chat):
            result = asyncio.run(ai_engine.analyze_bug("Login broken", "password check fails", [], SHOWN))
        self.assertEqual(result["repo_match"]["status"], "likely_in_code")
        self.assertEqual(result["repo_match"]["matches"][0]["line"], 4)
        self.assertTrue(result["repo_match"]["keyword_hits"])
