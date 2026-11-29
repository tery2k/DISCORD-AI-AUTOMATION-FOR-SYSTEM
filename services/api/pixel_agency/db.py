"""SQLite access + forward-only migrations (stdlib only)."""
from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

log = logging.getLogger(__name__)
MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def connect(path: str | Path) -> sqlite3.Connection:
    """New autocommit connection; transactions are opened explicitly with BEGIN."""
    conn = sqlite3.connect(str(path), timeout=30, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


@contextmanager
def transaction(path: str | Path) -> Iterator[sqlite3.Connection]:
    conn = connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")
    finally:
        conn.close()


def migrate(path: str | Path) -> list[str]:
    """Apply pending *.sql files in name order. Safe to run on every start. Returns applied versions."""
    Path(path).expanduser().parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    applied: list[str] = []
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        done = {r["version"] for r in conn.execute("SELECT version FROM schema_migrations")}
        for sql_file in sorted(MIGRATIONS_DIR.glob("*.sql")):
            version = sql_file.stem
            if version in done:
                continue

            # Some releases shipped two migrations adding the same column under
            # different filenames. Make that exact operation idempotent so both
            # fresh and already-upgraded databases can safely converge.
            statements = [part.strip() for part in sql_file.read_text(encoding="utf-8").split(";") if part.strip()]
            try:
                conn.execute("BEGIN IMMEDIATE")
                for statement in statements:
                    normalized = " ".join(statement.lower().split())
                    if normalized.startswith("alter table bug_reports add column platform_tags"):
                        pragma_cursor = conn.execute("PRAGMA table_info(bug_reports)")
                        column_rows = pragma_cursor.fetchall()
                        pragma_cursor.close()
                        columns = {row["name"] for row in column_rows}
                        if "platform_tags" in columns:
                            continue
                    conn.execute(statement)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    (version, utcnow()),
                )
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            applied.append(version)
            log.info("Applied migration %s", version)
    finally:
        conn.close()
    return applied
