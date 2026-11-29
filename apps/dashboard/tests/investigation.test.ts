import assert from "node:assert/strict";
import { test } from "node:test";
import {
  causeLabel, clampConfidence, confidenceLevel, formatLocation, getPhase, isCodeBacked, shouldAutoStart,
  type InvestigationCause, type InvestigationResult,
} from "../src/components/investigation.ts";

const result = (over: Partial<InvestigationResult> = {}): InvestigationResult => ({
  outcome: "findings", summary: "s", confidence: 60,
  causes: [{ title: "t", explanation: "e", certainty: "probable", locations: [{ path: "a.py", start_line: 5, end_line: 6, verified: true }] }],
  ...over,
});

test("phase follows the backend status and outcome", () => {
  assert.equal(getPhase(undefined, null), "not_started");
  assert.equal(getPhase("Not started", null), "not_started");
  assert.equal(getPhase("Running", null), "running");
  assert.equal(getPhase("Failed", null), "failed");
  assert.equal(getPhase("Completed", result()), "findings");
  assert.equal(getPhase("Completed", result({ outcome: "no_findings", causes: [] })), "no_findings");
  assert.equal(getPhase("Completed", result({ outcome: "insufficient_report", causes: [] })), "insufficient");
  assert.equal(getPhase("Completed", result({ causes: [] })), "no_findings"); // "findings" with no causes is not shown as findings
  assert.equal(getPhase("Completed", null), "not_started"); // unreadable stored JSON
});

test("locations are formatted as path:line or path:start-end", () => {
  assert.equal(formatLocation({ path: "src/auth.py", start_line: 5, end_line: 6 }), "src/auth.py:5-6");
  assert.equal(formatLocation({ path: "src/auth.py", start_line: 5, end_line: 5 }), "src/auth.py:5");
  assert.equal(formatLocation({ path: "src/auth.py", start_line: 0, end_line: 0 }), "src/auth.py");
});

test("confidence helpers are clamped and bucketed", () => {
  assert.equal(confidenceLevel(10), "low");
  assert.equal(confidenceLevel(35), "medium");
  assert.equal(confidenceLevel(85), "high");
  assert.equal(clampConfidence(250), 100);
  assert.equal(clampConfidence("abc"), 0);
  assert.equal(clampConfidence(-4), 0);
});

test("only verified code makes a cause code-backed; everything else is labelled a hypothesis", () => {
  const backed: InvestigationCause = result().causes[0];
  const bare: InvestigationCause = { title: "t", explanation: "e", certainty: "probable", locations: [] };
  const hypo: InvestigationCause = { ...backed, certainty: "hypothesis" };
  assert.equal(isCodeBacked(backed), true);
  assert.equal(isCodeBacked(bare), false);
  assert.equal(isCodeBacked(hypo), false);
  assert.match(causeLabel(backed), /verified/);
  assert.match(causeLabel(bare), /Hypothesis/);
});

test("auto-start is once-only, never after a failure, and only when the backend is ready", () => {
  const ready = { ready: true, problems: [], auto_on_select: true };
  assert.equal(shouldAutoStart({ status: "Not started", readiness: ready, alreadyTried: false }), true);
  assert.equal(shouldAutoStart({ status: undefined, readiness: ready, alreadyTried: false }), true);
  assert.equal(shouldAutoStart({ status: "Not started", readiness: ready, alreadyTried: true }), false);
  for (const status of ["Running", "Completed", "Failed"]) {
    assert.equal(shouldAutoStart({ status, readiness: ready, alreadyTried: false }), false, status);
  }
  assert.equal(shouldAutoStart({ status: "Not started", readiness: { ...ready, ready: false }, alreadyTried: false }), false);
  assert.equal(shouldAutoStart({ status: "Not started", readiness: { ...ready, auto_on_select: false }, alreadyTried: false }), false);
  assert.equal(shouldAutoStart({ status: "Not started", readiness: null, alreadyTried: false }), false);
});
