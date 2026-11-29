-- Phase 1: Discord intake + report tracking.
-- Column names of bug_reports follow what the existing dashboard (BugOperations.tsx) already reads.

CREATE TABLE IF NOT EXISTS bug_reports (
  id                    INTEGER PRIMARY KEY AUTOINCREMENT,
  report_code           TEXT UNIQUE,                       -- human-friendly ID, e.g. BUG-000042
  discord_message_id    TEXT NOT NULL UNIQUE,              -- dedupe key (forum starter message / channel message)
  discord_thread_id     TEXT,                              -- thread that holds the replies (forum post id)
  discord_channel_id    TEXT NOT NULL,
  guild_id              TEXT NOT NULL DEFAULT '',
  reporter_id           TEXT NOT NULL DEFAULT '',
  reporter_name         TEXT NOT NULL DEFAULT '',
  title                 TEXT NOT NULL DEFAULT '',
  description           TEXT NOT NULL DEFAULT '',
  message_url           TEXT NOT NULL DEFAULT '',
  source_kind           TEXT NOT NULL DEFAULT 'forum_post', -- forum_post | channel_message
  starter_complete      INTEGER NOT NULL DEFAULT 1,         -- 0 = created from thread metadata, starter text not loaded yet
  severity              TEXT NOT NULL DEFAULT 'Untriaged',
  status                TEXT NOT NULL DEFAULT 'New',
  duplicate_of          INTEGER REFERENCES bug_reports(id),
  investigation_notes   TEXT NOT NULL DEFAULT '',
  is_deleted            INTEGER NOT NULL DEFAULT 0,
  deleted_at            TEXT,
  discord_edited_at     TEXT,
  created_at            TEXT NOT NULL,                     -- when the report was posted on Discord
  ingested_at           TEXT NOT NULL,                     -- when we stored it
  updated_at            TEXT NOT NULL,
  last_activity_at      TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_reports_thread  ON bug_reports(discord_thread_id) WHERE discord_thread_id IS NOT NULL;
CREATE INDEX        IF NOT EXISTS idx_reports_status  ON bug_reports(status);
CREATE INDEX        IF NOT EXISTS idx_reports_created ON bug_reports(created_at);

CREATE TABLE IF NOT EXISTS report_replies (
  id                    INTEGER PRIMARY KEY AUTOINCREMENT,
  report_id             INTEGER NOT NULL REFERENCES bug_reports(id) ON DELETE CASCADE,
  discord_message_id    TEXT NOT NULL UNIQUE,
  discord_thread_id     TEXT NOT NULL,
  author_id             TEXT NOT NULL DEFAULT '',
  author_name           TEXT NOT NULL DEFAULT '',
  author_is_bot         INTEGER NOT NULL DEFAULT 0,
  content               TEXT NOT NULL DEFAULT '',
  message_url           TEXT NOT NULL DEFAULT '',
  reply_to_message_id   TEXT,
  created_at            TEXT NOT NULL,                     -- Discord timestamp
  edited_at             TEXT,
  is_deleted            INTEGER NOT NULL DEFAULT 0,
  deleted_at            TEXT,
  ingested_at           TEXT NOT NULL,
  updated_at            TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_replies_report ON report_replies(report_id, created_at);

CREATE TABLE IF NOT EXISTS report_attachments (
  id                    INTEGER PRIMARY KEY AUTOINCREMENT,
  report_id             INTEGER NOT NULL REFERENCES bug_reports(id) ON DELETE CASCADE,
  reply_id              INTEGER REFERENCES report_replies(id) ON DELETE CASCADE,  -- NULL = on the original report
  discord_message_id    TEXT NOT NULL,
  discord_attachment_id TEXT NOT NULL,
  filename              TEXT NOT NULL DEFAULT '',
  url                   TEXT NOT NULL DEFAULT '',
  proxy_url             TEXT NOT NULL DEFAULT '',
  content_type          TEXT NOT NULL DEFAULT '',
  size_bytes            INTEGER,
  width                 INTEGER,
  height                INTEGER,
  status                TEXT NOT NULL DEFAULT 'available',  -- available | missing | removed
  local_path            TEXT,
  download_status       TEXT NOT NULL DEFAULT 'pending',    -- pending | stored | failed | skipped
  download_attempts     INTEGER NOT NULL DEFAULT 0,
  download_error        TEXT NOT NULL DEFAULT '',
  first_seen_at         TEXT NOT NULL,
  last_seen_at          TEXT NOT NULL,
  removed_at            TEXT,
  UNIQUE (discord_message_id, discord_attachment_id)
);
CREATE INDEX IF NOT EXISTS idx_attach_report ON report_attachments(report_id);

CREATE TABLE IF NOT EXISTS report_activities (
  id                    INTEGER PRIMARY KEY AUTOINCREMENT,
  report_id             INTEGER NOT NULL REFERENCES bug_reports(id) ON DELETE CASCADE,
  activity_type         TEXT NOT NULL,   -- report_created | report_edited | report_deleted | reply_added | reply_edited | reply_deleted | attachment_added | attachment_removed
  actor_id              TEXT NOT NULL DEFAULT '',
  actor_name            TEXT NOT NULL DEFAULT '',
  discord_message_id    TEXT,
  summary               TEXT NOT NULL DEFAULT '',
  details_json          TEXT NOT NULL DEFAULT '{}',
  occurred_at           TEXT NOT NULL,   -- when it happened on Discord
  created_at            TEXT NOT NULL,   -- when we recorded it
  dedupe_key            TEXT UNIQUE      -- makes replays after a restart idempotent
);
CREATE INDEX IF NOT EXISTS idx_activity_report ON report_activities(report_id, occurred_at, id);
