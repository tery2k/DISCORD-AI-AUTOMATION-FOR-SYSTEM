ALTER TABLE bug_reports ADD COLUMN ai_status TEXT NOT NULL DEFAULT 'Not started';
ALTER TABLE bug_reports ADD COLUMN ai_error TEXT NOT NULL DEFAULT '';
ALTER TABLE bug_reports ADD COLUMN ai_analysis TEXT NOT NULL DEFAULT '';
ALTER TABLE bug_reports ADD COLUMN ai_analyzed_at TEXT
