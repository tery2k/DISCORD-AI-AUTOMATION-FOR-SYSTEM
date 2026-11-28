"""Tests for the AI Senior Researcher stages: problem understanding, bug / not-a-bug verdict, major root cause."""
import asyncio
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DISCORD_BOT_TOKEN", "test-token")

try:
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
REPORT = 'Login says "Invalid credentials" even with the right password'


class UnderstandingTests(unittest.TestCase):
    def test_cleans_and_defaults(self):
        result = ai_engine._clean_understanding({
            "summary": "User cannot log in.", "report_type": "BUG", "search_terms": ["login", "x", "Invalid credentials", 5],
            "hypotheses": [{"idea": "plain compare", "how_to_check": "read auth.py"}, "string idea", {"idea": ""}, 9],
            "next_step": "Read auth.py", "clarifying_questions": ["Which browser?"],
        })
        self.assertEqual(result["report_type"], "bug")
        self.assertEqual(result["search_terms"], ["login", "Invalid credentials"])  # too-short / non-string dropped
        self.assertEqual([h["idea"] for h in result["hypotheses"]], ["plain compare", "string idea"])

    def test_unknown_type_becomes_unclear_and_garbage_is_none(self):
        self.assertEqual(ai_engine._clean_understanding({"summary": "x", "report_type": "weird"})["report_type"], "unclear")
        for value in (None, "x", 4, [], {}, {"report_type": "bug"}):
            self.assertIsNone(ai_engine._clean_understanding(value))

    def test_stage_never_raises_and_skips_without_client(self):
        with mock.patch.object(ai_engine, "_get_client", return_value=None):
            self.assertIsNone(asyncio.run(ai_engine.understand_report("t", "d", [])))

        async def boom(*args, **kwargs):
            raise RuntimeError("router down")

        with mock.patch.object(ai_engine, "_get_client", return_value=object()), mock.patch.object(ai_engine, "_chat_json", boom):
            self.assertIsNone(asyncio.run(ai_engine.understand_report("t", "d", [])))


class VerdictTests(unittest.TestCase):
    EVIDENCE = [{"path": "app/auth.py", "snippet": "if user.password == password:", "why": "plain compare"}]

    def test_confirmed_bug_with_verified_snippet_stays_confirmed(self):
        v = ai_engine._build_verdict({"classification": "confirmed_bug", "reasoning": "Compares raw text.",
                                      "code_evidence": self.EVIDENCE}, SHOWN, REPORT)
        self.assertEqual(v["classification"], "confirmed_bug")
        self.assertIs(v["is_bug"], True)
        self.assertEqual(v["code_evidence"][0]["line"], 2)
        self.assertFalse(v["downgraded"])

    def test_confirmed_bug_with_invented_snippet_is_downgraded(self):
        fake = [{"path": "app/auth.py", "snippet": "this code does not exist"}, {"path": "app/nope.py", "snippet": "if user.password == password:"}]
        v = ai_engine._build_verdict({"classification": "confirmed_bug", "code_evidence": fake}, SHOWN, REPORT)
        self.assertEqual(v["classification"], "needs_more_info")
        self.assertIsNone(v["is_bug"])
        self.assertTrue(v["downgraded"])
        self.assertEqual(v["code_evidence"], [])

    def test_confirmed_bug_downgrades_to_likely_when_report_quote_is_real(self):
        v = ai_engine._build_verdict({"classification": "confirmed_bug", "report_quote": "Invalid credentials"}, SHOWN, REPORT)
        self.assertEqual(v["classification"], "likely_bug")
        self.assertIs(v["is_bug"], True)

    def test_invented_report_quote_does_not_count(self):
        v = ai_engine._build_verdict({"classification": "likely_bug", "report_quote": "the app exploded"}, SHOWN, REPORT)
        self.assertEqual(v["classification"], "needs_more_info")
        self.assertEqual(v["report_quote"], "")

    def test_not_a_bug_needs_evidence_too(self):
        self.assertEqual(ai_engine._build_verdict({"classification": "not_a_bug"}, SHOWN, REPORT)["classification"], "needs_more_info")
        ok = ai_engine._build_verdict({"classification": "not_a_bug", "code_evidence": self.EVIDENCE}, SHOWN, REPORT)
        self.assertEqual(ok["classification"], "not_a_bug")
        self.assertIs(ok["is_bug"], False)

    def test_feature_request_and_config_error_are_not_bugs(self):
        for kind in ("feature_request", "config_or_user_error"):
            v = ai_engine._build_verdict({"classification": kind, "reasoning": "Never implemented."}, SHOWN, REPORT)
            self.assertEqual(v["classification"], kind)
            self.assertIs(v["is_bug"], False)

    def test_invalid_or_garbage_input_is_needs_more_info_and_never_raises(self):
        for value in (None, "x", 5, [], {"classification": 3}, {"classification": "maybe"}, {"code_evidence": "nope"}):
            v = ai_engine._build_verdict(value, SHOWN, REPORT)
            self.assertEqual(v["classification"], "needs_more_info")
            self.assertIsNone(v["is_bug"])

    def test_works_without_any_repo_files(self):
        v = ai_engine._build_verdict({"classification": "confirmed_bug", "code_evidence": self.EVIDENCE}, [], REPORT)
        self.assertEqual(v["classification"], "needs_more_info")


class RootCauseTests(unittest.TestCase):
    VERDICT = {"classification": "likely_bug"}
    EVIDENCE = [{"path": "app/auth.py", "snippet": "return False", "why": "fallthrough"}]

    def test_none_without_major_cause(self):
        for value in (None, {}, {"major_cause": ""}, "x"):
            self.assertIsNone(ai_engine._build_root_cause(value, SHOWN, self.VERDICT))

    def test_confirmed_requires_verified_evidence(self):
        rc = ai_engine._build_root_cause({"major_cause": "Plain compare", "certainty": "confirmed"}, SHOWN, self.VERDICT)
        self.assertEqual(rc["certainty"], "hypothesis")
        self.assertTrue(rc["major_cause"].startswith("Hypothesis:"))

    def test_confirmed_with_evidence_keeps_text_unprefixed(self):
        rc = ai_engine._build_root_cause({"major_cause": "login() returns False for valid input", "certainty": "confirmed",
                                          "cause_type": "logic_error", "evidence": self.EVIDENCE,
                                          "causal_chain": ["User submits", "compare fails", "False returned"],
                                          "contributing_factors": ["no logging"],
                                          "ruled_out": [{"hypothesis": "DB down", "reason": "no DB in login()"}, {"hypothesis": ""}]},
                                         SHOWN, self.VERDICT)
        self.assertEqual(rc["certainty"], "confirmed")
        self.assertFalse(rc["major_cause"].startswith("Hypothesis"))
        self.assertEqual(rc["cause_type"], "logic_error")
        self.assertEqual(len(rc["causal_chain"]), 3)
        self.assertEqual(len(rc["ruled_out"]), 1)
        self.assertEqual(rc["evidence"][0]["line"], 4)

    def test_confirmed_is_capped_when_verdict_is_unclear(self):
        rc = ai_engine._build_root_cause({"major_cause": "x cause", "certainty": "confirmed", "evidence": self.EVIDENCE},
                                         SHOWN, {"classification": "needs_more_info"})
        self.assertEqual(rc["certainty"], "probable")
        self.assertTrue(rc["major_cause"].startswith("Hypothesis:"))

    def test_invalid_enums_fall_back(self):
        rc = ai_engine._build_root_cause({"major_cause": "Hypothesis: y", "cause_type": "aliens", "certainty": "sure"}, SHOWN, self.VERDICT)
        self.assertEqual((rc["cause_type"], rc["certainty"]), ("unknown", "hypothesis"))


class AnalyzeBugResearcherTests(unittest.TestCase):
    def run_analysis(self, fake, understanding=None):
        async def fake_chat(client, messages, max_tokens, model=None):
            self.assertIn("AI SENIOR RESEARCHER", messages[0]["content"])
            if understanding:
                self.assertIn("Stage 1 problem understanding", messages[1]["content"])
            return fake

        with mock.patch.object(ai_engine, "_get_client", return_value=object()), mock.patch.object(ai_engine, "_chat_json", fake_chat):
            return asyncio.run(ai_engine.analyze_bug("Login broken", REPORT, [], SHOWN, understanding))

    def test_result_carries_understanding_verdict_and_major_cause(self):
        fake = {
            "category": "Backend", "severity": "High", "root_cause": "legacy field ignored",
            "verdict": {"classification": "confirmed_bug", "reasoning": "login() returns False for valid users.",
                        "expected_vs_actual": {"expected": "login succeeds", "actual": "Invalid credentials"},
                        "code_evidence": [{"path": "app/auth.py", "snippet": "return False", "why": "always falls through"}]},
            "root_cause_analysis": {"major_cause": "Hypothesis: raw compare fails against hashed column", "certainty": "probable",
                                    "evidence": [{"path": "app/auth.py", "snippet": "if user.password == password:"}],
                                    "causal_chain": ["submit", "compare", "False"]},
        }
        understanding = {"summary": "Cannot log in", "report_type": "bug", "search_terms": ["login"], "hypotheses": [], "next_step": "read auth.py"}
        result = self.run_analysis(fake, understanding)
        self.assertEqual(result["understanding"]["next_step"], "read auth.py")
        self.assertEqual(result["verdict"]["classification"], "confirmed_bug")
        self.assertIs(result["verdict"]["is_bug"], True)
        self.assertEqual(result["root_cause_analysis"]["certainty"], "probable")
        self.assertEqual(result["root_cause"], result["root_cause_analysis"]["major_cause"])  # legacy field mirrors it

    def test_old_style_model_output_still_works(self):
        result = self.run_analysis({"category": "Backend", "severity": "Low", "root_cause": "Hypothesis: old style"})
        self.assertEqual(result["root_cause"], "Hypothesis: old style")
        self.assertEqual(result["verdict"]["classification"], "needs_more_info")
        self.assertEqual(result["root_cause_analysis"], {})
        self.assertEqual(result["understanding"], {})


if __name__ == "__main__":
    unittest.main()
