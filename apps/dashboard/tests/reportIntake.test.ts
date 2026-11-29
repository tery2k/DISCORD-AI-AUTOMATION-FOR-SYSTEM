import assert from "node:assert/strict";
import { test } from "node:test";
import {
  activityDetailLines, activityLabel, activityTone, attachmentHref, attachmentState, attachmentStateLabel, formatBytes, plural,
} from "../src/components/reportIntake.ts";

test("activity labels and tones", () => {
  assert.equal(activityLabel("reply_added"), "Reply added");
  assert.equal(activityLabel("some_future_type"), "Some future type");
  assert.equal(activityLabel(""), "Activity");
  assert.equal(activityTone("reply_deleted"), "danger");
  assert.equal(activityTone("attachment_removed"), "danger");
  assert.equal(activityTone("report_created"), "success");
  assert.equal(activityTone("attachment_added"), "success");
  assert.equal(activityTone("reply_edited"), "info");
});

test("formatBytes handles missing and large values", () => {
  assert.equal(formatBytes(null), "");
  assert.equal(formatBytes(-1), "");
  assert.equal(formatBytes(512), "512 B");
  assert.equal(formatBytes(2048), "2.0 KB");
  assert.equal(formatBytes(5 * 1024 * 1024), "5.0 MB");
});

test("attachment links prefer the stored copy and never offer removed or missing files", () => {
  const base = "http://127.0.0.1:8765/";
  assert.equal(attachmentHref({ url: "https://cdn.discordapp.com/a.png", local_url: "/api/attachments/3/file", status: "available" }, base),
    "http://127.0.0.1:8765/api/attachments/3/file");
  assert.equal(attachmentHref({ url: "https://cdn.discordapp.com/a.png", local_url: null, status: "available" }, base), "https://cdn.discordapp.com/a.png");
  assert.equal(attachmentHref({ url: "https://x", status: "removed" }, base), undefined);
  assert.equal(attachmentHref({ url: "", status: "missing" }, base), undefined);
});

test("attachment state labels", () => {
  assert.equal(attachmentState({ status: "removed", url: "u" }), "removed");
  assert.equal(attachmentState({ status: "available", url: "u", local_url: "/x" }), "stored");
  assert.equal(attachmentState({ status: "available", url: "u" }), "discord_link");
  assert.equal(attachmentState({ status: "missing", url: "" }), "missing");
  assert.equal(attachmentStateLabel({ status: "missing", url: "" }), "Unavailable");
});

test("activity detail lines show what changed", () => {
  assert.deepEqual(activityDetailLines({ type: "reply_edited", details: { before: "v1", after: "v2" } }), ["Before: v1", "After: v2"]);
  assert.deepEqual(activityDetailLines({ type: "report_edited", details: { field: "title", before: "A", after: "B" } }), ["Title: A → B"]);
  assert.deepEqual(
    activityDetailLines({ type: "report_edited", details: { before: { title: "T", description: "old" }, after: { title: "T", description: "new" } } }),
    ["Before: old", "After: new"]);
  assert.deepEqual(activityDetailLines({ type: "attachment_removed", details: { filename: "a.png" } }), ["a.png"]);
  assert.deepEqual(activityDetailLines({ type: "report_created", details: { attachment_count: 2 } }), ["2 attachments"]);
  assert.deepEqual(activityDetailLines({ type: "report_created", details: { attachment_count: 0 } }), []);
  assert.deepEqual(activityDetailLines({ type: "unknown", details: {} }), []);
  assert.equal(activityDetailLines({ type: "reply_edited", details: { before: "x".repeat(500), after: "y" } })[0].length, 8 + 220);
});

test("plural", () => {
  assert.equal(plural(1, "reply", "replies"), "1 reply");
  assert.equal(plural(0, "reply", "replies"), "0 replies");
  assert.equal(plural(2, "attachment"), "2 attachments");
});
