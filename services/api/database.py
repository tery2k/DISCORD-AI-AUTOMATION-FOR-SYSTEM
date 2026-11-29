import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "bug_reports.sqlite3"

STATUSES = {"New", "Reviewing", "In Progress", "Resolved"}
SEVERITIES = {"Untriaged", "Low", "Medium", "High", "Critical"}
AI_STATUSES = {"Not started", "Pending", "Analyzing", "Completed", "Failed"}
INVESTIGATION_STATUSES = {"Not started", "Running", "Completed", "Failed"}


def now_iso():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def connect():
    """Open a SQLite connection and always close it after the unit of work.

    sqlite3.Connection's built-in context manager commits/rolls back but does
    not close the connection. Explicitly closing here prevents locked database
    files on Windows, especially during temporary-database test cleanup.
    """
    connection = sqlite3.connect(DB_PATH, timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 15000")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def init_db():
    with connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS bug_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                discord_message_id TEXT NOT NULL UNIQUE,
                discord_thread_id TEXT NOT NULL,
                discord_channel_id TEXT NOT NULL,
                guild_id TEXT,
                reporter_id TEXT,
                reporter_name TEXT,
                title TEXT NOT NULL,
                description TEXT,
                message_url TEXT,
                attachments_json TEXT NOT NULL DEFAULT '[]',
                tags_json TEXT NOT NULL DEFAULT '[]',
                severity TEXT NOT NULL DEFAULT 'Untriaged',
                status TEXT NOT NULL DEFAULT 'New',
                duplicate_of INTEGER,
                created_at TEXT NOT NULL
            )
        """)
        existing = {row["name"] for row in db.execute("PRAGMA table_info(bug_reports)").fetchall()}
        migrations = {
            "investigation_notes": "TEXT NOT NULL DEFAULT ''",
            "updated_at": "TEXT",
            "ai_status": "TEXT NOT NULL DEFAULT 'Not started'",
            "ai_error": "TEXT NOT NULL DEFAULT ''",
            "ai_analyzed_at": "TEXT",
            "ai_result_json": "TEXT NOT NULL DEFAULT ''",
            "fixed_at": "TEXT",
            "fix_note": "TEXT NOT NULL DEFAULT ''",
            "fix_notified_at": "TEXT",
            "fix_channel_id": "TEXT",
            "fix_message_id": "TEXT",
            # Code Investigation (Debugger). Separate from the Patch analysis, which rewrites ai_result_json.
            "investigation_status": "TEXT NOT NULL DEFAULT 'Not started'",
            "investigation_error": "TEXT NOT NULL DEFAULT ''",
            "investigation_at": "TEXT",
            "investigation_json": "TEXT NOT NULL DEFAULT ''",
        }
        for column, definition in migrations.items():
            if column not in existing:
                db.execute(f"ALTER TABLE bug_reports ADD COLUMN {column} {definition}")
        db.execute("UPDATE bug_reports SET updated_at = created_at WHERE updated_at IS NULL OR updated_at = ''")
        db.execute("CREATE INDEX IF NOT EXISTS idx_bug_status ON bug_reports(status)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_bug_severity ON bug_reports(severity)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_bug_duplicate ON bug_reports(duplicate_of)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_bug_ai_status ON bug_reports(ai_status)")


def infer_severity(title: str, description: str, tags: list[str]) -> str:
    text = f"{title} {description} {' '.join(tags)}".lower()
    critical_terms = (
        "permanent data loss", "security breach", "account takeover",
        "exposed password", "exposed credentials", "unauthorized access",
        "remote code execution", "widespread outage", "database wiped",
    )
    high_terms = (
        "crash", "payment", "billing", "sync failure", "unable to log in",
        "cannot log in", "can't log in", "data loss", "data corruption", "privacy leak",
        "permission bypass", "not working for all users",
    )
    medium_terms = ("timeout", "failed to load", "broken", "incorrect", "error", "not responding")
    if any(term in text for term in critical_terms):
        return "Critical"
    if any(term in text for term in high_terms):
        return "High"
    if any(term in text for term in medium_terms):
        return "Medium"
    return "Untriaged"


def normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def find_possible_duplicate(db, title: str):
    candidate = normalize(title)
    if not candidate:
        return None
    rows = db.execute("SELECT id, title FROM bug_reports ORDER BY id DESC LIMIT 300").fetchall()
    candidate_words = set(candidate.split())
    for row in rows:
        existing_words = set(normalize(row["title"]).split())
        if not existing_words:
            continue
        overlap = len(candidate_words & existing_words) / max(1, len(candidate_words | existing_words))
        if overlap >= 0.82:
            return row["id"]
    return None


def save_report(report: dict) -> int | None:
    """Insert a Discord bug report. Returns the new report ID, or None if this Discord message is already stored.

    The same starter post can arrive twice (on_message + on_thread_create, or a restart backfill) and the two
    handlers run in separate threads. BEGIN IMMEDIATE makes concurrent saves queue up, and ON CONFLICT DO NOTHING
    is the final guard, so exactly one caller ever gets an ID back and no caller sees an IntegrityError.
    """
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        exists = db.execute(
            "SELECT id FROM bug_reports WHERE discord_message_id = ?",
            (report["discord_message_id"],),
        ).fetchone()
        if exists:
            return None
        duplicate_of = find_possible_duplicate(db, report["title"])
        severity = infer_severity(report["title"], report.get("description", ""), report.get("tags", []))
        now = now_iso()
        cursor = db.execute("""
            INSERT INTO bug_reports (
                discord_message_id, discord_thread_id, discord_channel_id,
                guild_id, reporter_id, reporter_name, title, description,
                message_url, attachments_json, tags_json, severity,
                duplicate_of, created_at, updated_at, ai_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(discord_message_id) DO NOTHING
        """, (
            report["discord_message_id"], report["discord_thread_id"], report["discord_channel_id"],
            report.get("guild_id", ""), report.get("reporter_id", ""), report.get("reporter_name", ""),
            report["title"], report.get("description", ""), report.get("message_url", ""),
            json.dumps(report.get("attachments", [])), json.dumps(report.get("tags", [])),
            severity, duplicate_of, now, now, "Pending",
        ))
        return int(cursor.lastrowid) if cursor.rowcount else None


def row_to_dict(row):
    item = dict(row)
    item["attachments"] = json.loads(item.pop("attachments_json") or "[]")
    item["tags"] = json.loads(item.pop("tags_json") or "[]")
    item["investigation_notes"] = item.get("investigation_notes") or ""
    raw_result = item.pop("ai_result_json", "") or ""
    try:
        item["ai_analysis"] = json.loads(raw_result) if raw_result else None
    except (TypeError, json.JSONDecodeError):
        item["ai_analysis"] = None
    raw_investigation = item.pop("investigation_json", "") or ""
    try:
        item["investigation"] = json.loads(raw_investigation) if raw_investigation else None
    except (TypeError, json.JSONDecodeError):
        item["investigation"] = None
    item.setdefault("ai_status", "Not started")
    item.setdefault("ai_error", "")
    item.setdefault("investigation_status", "Not started")
    item.setdefault("investigation_error", "")
    return item


def list_reports(limit=100, status=None, severity=None):
    query = "SELECT * FROM bug_reports"
    clauses, params = [], []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if severity:
        clauses.append("severity = ?")
        params.append(severity)
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    with connect() as db:
        return [row_to_dict(row) for row in db.execute(query, params).fetchall()]


def get_report(report_id: int):
    with connect() as db:
        row = db.execute("SELECT * FROM bug_reports WHERE id = ?", (report_id,)).fetchone()
        return row_to_dict(row) if row else None


def update_report(report_id: int, fields: dict):
    allowed = {"status", "severity", "investigation_notes"}
    if not fields or set(fields) - allowed:
        raise ValueError("Provide at least one supported field: status, severity, investigation_notes.")
    if "status" in fields and fields["status"] not in STATUSES:
        raise ValueError(f"Invalid status. Allowed values: {', '.join(sorted(STATUSES))}.")
    if "severity" in fields and fields["severity"] not in SEVERITIES:
        raise ValueError(f"Invalid severity. Allowed values: {', '.join(sorted(SEVERITIES))}.")
    if "investigation_notes" in fields and not isinstance(fields["investigation_notes"], str):
        raise ValueError("investigation_notes must be text.")
    if "investigation_notes" in fields and len(fields["investigation_notes"]) > 20000:
        raise ValueError("investigation_notes exceeds 20000 characters.")
    assignments = [f"{key} = ?" for key in fields]
    values = list(fields.values())
    assignments.append("updated_at = ?")
    values.append(now_iso())
    values.append(report_id)
    with connect() as db:
        exists = db.execute("SELECT id FROM bug_reports WHERE id = ?", (report_id,)).fetchone()
        if not exists:
            return None
        db.execute(f"UPDATE bug_reports SET {', '.join(assignments)} WHERE id = ?", values)
    return get_report(report_id)


def set_ai_state(report_id: int, status: str, error: str = ""):
    if status not in AI_STATUSES:
        raise ValueError("Invalid AI status.")
    with connect() as db:
        db.execute(
            "UPDATE bug_reports SET ai_status = ?, ai_error = ?, updated_at = ? WHERE id = ?",
            (status, error[:1000], now_iso(), report_id),
        )
    return get_report(report_id)


def save_ai_result(report_id: int, result: dict, notes: str):
    severity = result.get("severity")
    if severity not in SEVERITIES - {"Untriaged"}:
        severity = None
    with connect() as db:
        if severity:
            # AI may raise severity, but it cannot silently downgrade the deterministic intake assessment.
            ranks = {"Untriaged": 0, "Low": 1, "Medium": 2, "High": 3, "Critical": 4}
            current = db.execute("SELECT severity FROM bug_reports WHERE id = ?", (report_id,)).fetchone()
            if current and ranks.get(severity, 0) >= ranks.get(current["severity"], 0):
                db.execute("UPDATE bug_reports SET severity = ? WHERE id = ?", (severity, report_id))
        db.execute("""
            UPDATE bug_reports
            SET ai_status = 'Completed', ai_error = '', ai_analyzed_at = ?,
                ai_result_json = ?, investigation_notes = ?, updated_at = ?
            WHERE id = ?
        """, (now_iso(), json.dumps(result, ensure_ascii=False), notes[:20000], now_iso(), report_id))
    return get_report(report_id)


def set_investigation_state(report_id: int, status: str, error: str = ""):
    """Move a report's code investigation to Running / Failed (Completed goes through save_investigation)."""
    if status not in INVESTIGATION_STATUSES:
        raise ValueError("Invalid investigation status.")
    with connect() as db:
        db.execute(
            "UPDATE bug_reports SET investigation_status = ?, investigation_error = ? WHERE id = ?",
            (status, error[:1000], report_id),
        )
    return get_report(report_id)


def save_investigation(report_id: int, result: dict):
    """Store a finished investigation. Touches ONLY the investigation_* columns: the report, notes and AI analysis stay as they were."""
    with connect() as db:
        db.execute(
            "UPDATE bug_reports SET investigation_status = 'Completed', investigation_error = '', "
            "investigation_at = ?, investigation_json = ? WHERE id = ?",
            (now_iso(), json.dumps(result, ensure_ascii=False), report_id),
        )
    return get_report(report_id)


def reset_stale_investigations() -> int:
    """After a restart no investigation task is alive: a leftover 'Running' would block the button forever."""
    with connect() as db:
        cursor = db.execute(
            "UPDATE bug_reports SET investigation_status = 'Failed', "
            "investigation_error = 'The service restarted while this investigation was running. Run it again.' "
            "WHERE investigation_status = 'Running'"
        )
        return cursor.rowcount


def save_verification(report_id: int, verification: dict, notes_block: str = "", merge_notes=None):
    """Attach a patch-verification result to an existing AI analysis.

    Only touches the `verification` key of ai_result_json. The notes block (if given) is merged by
    `merge_notes(existing, block)` so anything the owner wrote in investigation_notes is kept.
    Returns the updated report, or None when the report has no stored analysis.
    """
    with connect() as db:
        row = db.execute("SELECT ai_result_json, investigation_notes FROM bug_reports WHERE id = ?", (report_id,)).fetchone()
        if row is None or not row["ai_result_json"]:
            return None
        try:
            analysis = json.loads(row["ai_result_json"])
        except (TypeError, json.JSONDecodeError):
            return None
        analysis["verification"] = verification
        notes = row["investigation_notes"] or ""
        if notes_block and merge_notes:
            notes = merge_notes(notes, notes_block)[:20000]
        db.execute(
            "UPDATE bug_reports SET ai_result_json = ?, investigation_notes = ?, updated_at = ? WHERE id = ?",
            (json.dumps(analysis, ensure_ascii=False), notes, now_iso(), report_id),
        )
    return get_report(report_id)


def reset_stale_verifications() -> int:
    """A restart kills running verification tasks. Mark any leftover 'running' state as interrupted."""
    fixed = 0
    with connect() as db:
        rows = db.execute("SELECT id, ai_result_json FROM bug_reports WHERE ai_result_json LIKE '%\"running\"%'").fetchall()
        for row in rows:
            try:
                analysis = json.loads(row["ai_result_json"])
            except (TypeError, json.JSONDecodeError):
                continue
            verification = analysis.get("verification")
            if isinstance(verification, dict) and verification.get("status") == "running":
                analysis["verification"] = {**verification, "status": "failed",
                                            "reason": "Interrupted by a service restart. Run verification again."}
                db.execute("UPDATE bug_reports SET ai_result_json = ? WHERE id = ?",
                           (json.dumps(analysis, ensure_ascii=False), row["id"]))
                fixed += 1
    return fixed


def record_fix(report_id: int, note: str, channel_id: str, message_id: str):
    """Mark a report Resolved after its "fixed" message was posted to Discord.

    Only call this once the Discord send succeeded, so a failed send leaves the
    report untouched and the button can simply be pressed again.
    """
    now = now_iso()
    with connect() as db:
        cursor = db.execute(
            """
            UPDATE bug_reports
            SET status = 'Resolved', fixed_at = ?, fix_note = ?, fix_notified_at = ?,
                fix_channel_id = ?, fix_message_id = ?, updated_at = ?
            WHERE id = ?
            """,
            (now, note[:1000], now, channel_id, message_id, now, report_id),
        )
        if cursor.rowcount == 0:
            return None
    return get_report(report_id)


def link_duplicate(report_id: int, duplicate_of: int):
    if report_id == duplicate_of:
        raise ValueError("A report cannot be marked as a duplicate of itself.")
    with connect() as db:
        current = db.execute("SELECT id FROM bug_reports WHERE id = ?", (report_id,)).fetchone()
        target = db.execute("SELECT id, duplicate_of FROM bug_reports WHERE id = ?", (duplicate_of,)).fetchone()
        if not current or not target:
            return None
        cursor = target
        visited = set()
        while cursor is not None:
            cursor_id = int(cursor["id"])
            if cursor_id == report_id:
                raise ValueError("This link would create a duplicate cycle.")
            if cursor_id in visited:
                raise ValueError("The selected report already contains a duplicate cycle.")
            visited.add(cursor_id)
            next_id = cursor["duplicate_of"]
            if next_id is None:
                break
            cursor = db.execute("SELECT id, duplicate_of FROM bug_reports WHERE id = ?", (next_id,)).fetchone()
        db.execute(
            "UPDATE bug_reports SET duplicate_of = ?, updated_at = ? WHERE id = ?",
            (duplicate_of, now_iso(), report_id),
        )
    return get_report(report_id)


def get_dashboard_summary():
    """Return exact report totals plus the latest eight records for the dashboard."""
    with connect() as db:
        totals = db.execute("""
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status = 'New' THEN 1 ELSE 0 END) AS new,
                SUM(CASE WHEN status = 'In Progress' THEN 1 ELSE 0 END) AS in_progress,
                SUM(CASE WHEN status = 'Resolved' THEN 1 ELSE 0 END) AS resolved,
                SUM(CASE WHEN severity IN ('High', 'Critical') THEN 1 ELSE 0 END) AS high_or_critical
            FROM bug_reports
        """).fetchone()
        recent_rows = db.execute("SELECT * FROM bug_reports ORDER BY id DESC LIMIT 8").fetchall()
        return {
            "reports": {key: int(totals[key] or 0) for key in (
                "total", "new", "in_progress", "resolved", "high_or_critical"
            )},
            "recent_reports": [row_to_dict(row) for row in recent_rows],
        }
