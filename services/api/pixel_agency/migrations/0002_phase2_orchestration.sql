CREATE TABLE IF NOT EXISTS employee_tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  report_id INTEGER REFERENCES bug_reports(id) ON DELETE CASCADE,
  employee TEXT NOT NULL CHECK(employee IN ('Echo','Patch','Debugger','Sentinel','Orbit','Pixel')),
  task_type TEXT NOT NULL DEFAULT 'analysis',
  title TEXT NOT NULL DEFAULT '',
  instructions TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','completed','failed','cancelled')),
  result TEXT NOT NULL DEFAULT '',
  error TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  started_at TEXT,
  completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_employee_tasks_status ON employee_tasks(status, employee, id);
CREATE INDEX IF NOT EXISTS idx_employee_tasks_report ON employee_tasks(report_id, id);
CREATE TABLE IF NOT EXISTS employee_activity (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id INTEGER REFERENCES employee_tasks(id) ON DELETE CASCADE,
  employee TEXT NOT NULL,
  activity_type TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '',
  details_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_employee_activity_task ON employee_activity(task_id, id);
