import assert from "node:assert/strict";
import { test } from "node:test";
import { deriveEmployees } from "../src/components/aiEmployees.ts";

const by = (rows: ReturnType<typeof deriveEmployees>, id: string) => rows.find((r) => r.id === id)!;

test("lists the four employees in order with the expected default text", () => {
  const rows = deriveEmployees({});
  assert.deepEqual(rows.map((r) => r.name), ["Patch", "Debugger", "Sentinel", "Orbit"]);
  assert.equal(by(rows, "sentinel").description, "Will validate the proposed solution after a fix is prepared.");
  assert.equal(by(rows, "orbit").description, "Tracks the task and its progress.");
  assert.equal(by(rows, "orbit").status, "Waiting");
});

test("while Patch analyzes, Debugger investigates and the rest wait", () => {
  const rows = deriveEmployees({ aiStatus: "Analyzing", reportStatus: "New" });
  assert.equal(by(rows, "patch").status, "Analyzing");
  assert.equal(by(rows, "debugger").status, "Investigating");
  assert.equal(by(rows, "sentinel").status, "Waiting");
  assert.equal(by(rows, "orbit").status, "Waiting");
});

test("completed analysis uses the category and reports inspected files", () => {
  const rows = deriveEmployees({
    aiStatus: "Completed",
    analysis: { category: "Authentication", repository_files_inspected: ["a.py", "b.py"] },
  });
  assert.equal(by(rows, "patch").description, "Identifies the problem as a possible authentication issue.");
  assert.equal(by(rows, "debugger").status, "Done");
  assert.match(by(rows, "debugger").description, /2 relevant source files/);
});

test("completed without repository files says so instead of claiming work", () => {
  const rows = deriveEmployees({ aiStatus: "Completed", analysis: { repository_files_inspected: [] } });
  assert.equal(by(rows, "debugger").status, "No repo access");
});

test("Sentinel follows the real verification result; Orbit follows report status", () => {
  const verified = deriveEmployees({ aiStatus: "Completed", reportStatus: "Resolved", analysis: { verification: { status: "verified" } } });
  assert.equal(by(verified, "sentinel").status, "Verified");
  assert.equal(by(verified, "orbit").status, "Done");
  const running = deriveEmployees({ reportStatus: "In Progress", analysis: { verification: { status: "running" } } });
  assert.equal(by(running, "sentinel").status, "Validating");
  assert.equal(by(running, "orbit").status, "Tracking");
  assert.equal(by(deriveEmployees({ aiStatus: "Failed" }), "patch").tone, "red");
});
