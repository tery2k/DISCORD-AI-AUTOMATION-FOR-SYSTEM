import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "spark.sqlite3"

STOPWORDS = frozenset(
    "a an the and or but for to of in on at by with from into is are be it this that these those "
    "i we you they me my our your can could should would will please add have has make want need "
    "like able allow so as if when then also just more some any app feature idea suggestion".split()
)
DUPLICATE_SIMILARITY = 0.85


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def connect():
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


def init_db() -> None:
    with connect() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS idea_groups (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                tokens_json TEXT NOT NULL,
                eval_attempts INTEGER NOT NULL DEFAULT 0,
                last_error TEXT NOT NULL DEFAULT '',
                evaluated_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS suggestions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                discord_message_id TEXT NOT NULL UNIQUE,
                discord_channel_id TEXT NOT NULL,
                author_id TEXT NOT NULL DEFAULT '',
                author_name TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL DEFAULT '',
                content TEXT NOT NULL,
                message_url TEXT NOT NULL DEFAULT '',
                group_id INTEGER NOT NULL REFERENCES idea_groups(id),
                duplicate_of INTEGER REFERENCES suggestions(id),
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trigger TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Running',
                evaluated INTEGER NOT NULL DEFAULT 0,
                failed INTEGER NOT NULL DEFAULT 0,
                notified INTEGER NOT NULL DEFAULT 0,
                error TEXT NOT NULL DEFAULT '',
                started_at TEXT NOT NULL,
                finished_at TEXT
            );
            CREATE TABLE IF NOT EXISTS evaluations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_id INTEGER NOT NULL REFERENCES idea_groups(id),
                run_id INTEGER REFERENCES runs(id),
                score REAL NOT NULL,
                result_json TEXT NOT NULL,
                suggestion_count INTEGER NOT NULL,
                supporter_count INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_id INTEGER NOT NULL UNIQUE REFERENCES idea_groups(id),
                evaluation_id INTEGER NOT NULL REFERENCES evaluations(id),
                channel_id TEXT NOT NULL,
                discord_message_id TEXT NOT NULL DEFAULT '',
                sent_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS dismissals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_id INTEGER NOT NULL UNIQUE REFERENCES idea_groups(id),
                evaluation_id INTEGER NOT NULL REFERENCES evaluations(id),
                dismissed_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_spark_sug_group ON suggestions(group_id);
            CREATE INDEX IF NOT EXISTS idx_spark_eval_group ON evaluations(group_id);
        """)


def tokenize(text: str) -> frozenset[str]:
    words = re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).split()
    return frozenset(word for word in words if len(word) > 2 and word not in STOPWORDS)


def similarity(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def save_suggestion(item: dict, group_threshold: float = 0.4) -> dict | None:
    """Store a suggestion, assigning it to the closest idea group. Returns None when the message was already stored."""
    tokens = tokenize(f"{item.get('title', '')} {item['content']}")
    with connect() as db:
        if db.execute("SELECT 1 FROM suggestions WHERE discord_message_id = ?", (item["discord_message_id"],)).fetchone():
            return None
        best_group, best_score = None, 0.0
        for row in db.execute("SELECT id, tokens_json FROM idea_groups").fetchall():
            score = similarity(tokens, frozenset(json.loads(row["tokens_json"])))
            if score > best_score:
                best_group, best_score = row["id"], score
        now = now_iso()
        if best_group is None or best_score < group_threshold:
            title = (item.get("title") or item["content"]).strip().splitlines()[0][:120]
            best_group = db.execute(
                "INSERT INTO idea_groups (title, tokens_json, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (title, json.dumps(sorted(tokens)), now, now),
            ).lastrowid
        else:
            merged = frozenset(json.loads(db.execute("SELECT tokens_json FROM idea_groups WHERE id = ?", (best_group,)).fetchone()[0])) | tokens
            db.execute(
                "UPDATE idea_groups SET tokens_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(sorted(merged)), now, best_group),
            )
        duplicate_of = None
        for row in db.execute("SELECT id, title, content FROM suggestions WHERE group_id = ? ORDER BY id", (best_group,)).fetchall():
            if similarity(tokens, tokenize(f"{row['title']} {row['content']}")) >= DUPLICATE_SIMILARITY:
                duplicate_of = row["id"]
                break
        suggestion_id = db.execute(
            """INSERT INTO suggestions (discord_message_id, discord_channel_id, author_id, author_name, title,
               content, message_url, group_id, duplicate_of, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                item["discord_message_id"], item["discord_channel_id"], item.get("author_id", ""),
                item.get("author_name", ""), item.get("title", ""), item["content"],
                item.get("message_url", ""), best_group, duplicate_of, now,
            ),
        ).lastrowid
    return {"id": suggestion_id, "group_id": best_group, "duplicate_of": duplicate_of}


def list_suggestions(limit: int = 100) -> list[dict]:
    with connect() as db:
        rows = db.execute(
            """
            SELECT s.*,
                   CASE WHEN s.created_at > COALESCE(
                       (SELECT MAX(e.created_at) FROM evaluations e WHERE e.group_id = s.group_id), '')
                        THEN 1 ELSE 0 END AS pending
            FROM suggestions s ORDER BY s.id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
    items = [dict(r) for r in rows]
    for item in items:
        item["pending"] = bool(item["pending"])
    return items


def group_suggestions(group_id: int) -> list[dict]:
    with connect() as db:
        return [dict(r) for r in db.execute("SELECT * FROM suggestions WHERE group_id = ? ORDER BY id", (group_id,)).fetchall()]


def groups_needing_evaluation(max_attempts: int | None) -> list[dict]:
    with connect() as db:
        rows = db.execute("""
            SELECT g.id, g.title, g.eval_attempts, g.evaluated_count
            FROM idea_groups g
            WHERE (SELECT COUNT(*) FROM suggestions s WHERE s.group_id = g.id) > g.evaluated_count
            ORDER BY g.id
        """).fetchall()
    return [dict(r) for r in rows if max_attempts is None or r["eval_attempts"] < max_attempts]


def start_run(trigger: str) -> int:
    with connect() as db:
        return db.execute("INSERT INTO runs (trigger, started_at) VALUES (?, ?)", (trigger, now_iso())).lastrowid


def finish_run(run_id: int, status: str, evaluated: int, failed: int, notified: int, error: str = "") -> None:
    with connect() as db:
        db.execute(
            "UPDATE runs SET status = ?, evaluated = ?, failed = ?, notified = ?, error = ?, finished_at = ? WHERE id = ?",
            (status, evaluated, failed, notified, error[:1000], now_iso(), run_id),
        )


def list_runs(limit: int = 20) -> list[dict]:
    with connect() as db:
        return [dict(r) for r in db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]


def record_failure(group_id: int, error: str) -> None:
    with connect() as db:
        db.execute(
            "UPDATE idea_groups SET eval_attempts = eval_attempts + 1, last_error = ?, updated_at = ? WHERE id = ?",
            (error[:500], now_iso(), group_id),
        )


def save_evaluation(group_id: int, run_id: int | None, score: float, result: dict) -> int:
    with connect() as db:
        total = db.execute("SELECT COUNT(*) FROM suggestions WHERE group_id = ?", (group_id,)).fetchone()[0]
        supporters = db.execute(
            "SELECT COUNT(DISTINCT CASE WHEN author_id != '' THEN author_id ELSE discord_message_id END) FROM suggestions WHERE group_id = ?",
            (group_id,),
        ).fetchone()[0]
        evaluation_id = db.execute(
            """INSERT INTO evaluations (group_id, run_id, score, result_json, suggestion_count, supporter_count, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (group_id, run_id, score, json.dumps(result, ensure_ascii=False), total, supporters, now_iso()),
        ).lastrowid
        db.execute(
            "UPDATE idea_groups SET evaluated_count = ?, eval_attempts = 0, last_error = '', updated_at = ? WHERE id = ?",
            (total, now_iso(), group_id),
        )
        # New suggestions changed the evaluation, so an earlier "skip" no longer applies.
        db.execute("DELETE FROM dismissals WHERE group_id = ?", (group_id,))
    return evaluation_id


def latest_evaluations() -> list[dict]:
    """Latest evaluation per group, with notification state, ranked by score."""
    with connect() as db:
        rows = db.execute("""
            SELECT e.id AS evaluation_id, e.group_id, e.score, e.result_json, e.suggestion_count,
                   e.supporter_count, e.created_at AS evaluated_at, g.title AS group_title,
                   n.sent_at AS notified_at, n.discord_message_id AS notification_message_id,
                   d.dismissed_at AS dismissed_at
            FROM evaluations e
            JOIN idea_groups g ON g.id = e.group_id
            LEFT JOIN notifications n ON n.group_id = e.group_id
            LEFT JOIN dismissals d ON d.group_id = e.group_id
            WHERE e.id = (SELECT MAX(id) FROM evaluations WHERE group_id = e.group_id)
            ORDER BY e.score DESC, e.id ASC
        """).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        item["result"] = json.loads(item.pop("result_json"))
        items.append(item)
    return items


def record_notification(group_id: int, evaluation_id: int, channel_id: str, message_id: str) -> bool:
    try:
        with connect() as db:
            db.execute(
                "INSERT INTO notifications (group_id, evaluation_id, channel_id, discord_message_id, sent_at) VALUES (?, ?, ?, ?, ?)",
                (group_id, evaluation_id, channel_id, message_id, now_iso()),
            )
        return True
    except sqlite3.IntegrityError:
        return False


def dismiss_idea(group_id: int) -> bool:
    """Mark an evaluated idea as skipped. Returns False when the idea has no evaluation."""
    with connect() as db:
        row = db.execute("SELECT MAX(id) FROM evaluations WHERE group_id = ?", (group_id,)).fetchone()
        if row is None or row[0] is None:
            return False
        db.execute(
            """INSERT INTO dismissals (group_id, evaluation_id, dismissed_at) VALUES (?, ?, ?)
               ON CONFLICT(group_id) DO UPDATE SET evaluation_id = excluded.evaluation_id, dismissed_at = excluded.dismissed_at""",
            (group_id, row[0], now_iso()),
        )
    return True


def restore_idea(group_id: int) -> bool:
    with connect() as db:
        return db.execute("DELETE FROM dismissals WHERE group_id = ?", (group_id,)).rowcount > 0


def stats() -> dict:
    with connect() as db:
        return {
            "pending_groups": db.execute(
                "SELECT COUNT(*) FROM idea_groups g WHERE (SELECT COUNT(*) FROM suggestions s WHERE s.group_id = g.id) > g.evaluated_count"
            ).fetchone()[0],
            "dismissed_groups": db.execute("SELECT COUNT(*) FROM dismissals").fetchone()[0],
            "pending_suggestions": db.execute(
                """SELECT COUNT(*) FROM suggestions s WHERE s.created_at >
                   COALESCE((SELECT MAX(e.created_at) FROM evaluations e WHERE e.group_id = s.group_id), '')"""
            ).fetchone()[0],
            "suggestions": db.execute("SELECT COUNT(*) FROM suggestions").fetchone()[0],
            "idea_groups": db.execute("SELECT COUNT(*) FROM idea_groups").fetchone()[0],
            "evaluated_groups": db.execute("SELECT COUNT(DISTINCT group_id) FROM evaluations").fetchone()[0],
            "notified_groups": db.execute("SELECT COUNT(*) FROM notifications").fetchone()[0],
        }
