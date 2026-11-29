CREATE TABLE IF NOT EXISTS agency_tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  employee TEXT NOT NULL CHECK(employee IN ('Echo','Patch','Debugger','Spark','Orbit','Pixel')),
  report_id INTEGER REFERENCES bug_reports(id) ON DELETE SET NULL,
  task_type TEXT NOT NULL DEFAULT 'analysis',
  title TEXT NOT NULL,
  instructions TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','completed','failed','cancelled')),
  result TEXT NOT NULL DEFAULT '',
  error TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  started_at TEXT,
  completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_agency_tasks_status ON agency_tasks(status, employee, id);
CREATE TABLE IF NOT EXISTS agency_activity (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id INTEGER REFERENCES agency_tasks(id) ON DELETE CASCADE,
  employee TEXT NOT NULL DEFAULT 'Agency',
  activity_type TEXT NOT NULL,
  summary TEXT NOT NULL,
  details_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agency_activity_created ON agency_activity(id DESC);
