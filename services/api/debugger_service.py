"""Debugger: a dedicated AI employee that does read-only code investigation.

It reuses the research stage (multi-step search/read of the real repository) but runs on its own, with its own
history table, so the dashboard can give it a tab. Nothing here changes, commits or pushes code.

Two ways to start a run:
- for a stored bug report (report_id): it investigates that report
- for a free-form question (question): "where is login handled?", "does export to CSV exist?"
"""
import asyncio
import json
import logging
from typing import Any

import ai_engine
import github_reader
import patch_verifier
import repo_search
from config import settings
from database import connect, get_report, now_iso, update_report

log = logging.getLogger("pixel-bug-agent.debugger")

RUN_STATUSES = {"running", "completed", "failed"}
VERDICT_LABELS = {
    "exists": "Found in code",
    "partial": "Partly found",
    "missing": "Not found in code",
    "unclear": "Unclear",
}
MAX_QUESTION_CHARS = 2000

_tasks: dict[int, asyncio.Task] = {}
_semaphore: asyncio.Semaphore | None = None


class DebuggerError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


# --------------------------------------------------------------------------- storage
def init_db() -> None:
    with connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS debug_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                report_id INTEGER,
                question TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'running',
                verdict TEXT NOT NULL DEFAULT '',
                summary TEXT NOT NULL DEFAULT '',
                result_json TEXT NOT NULL DEFAULT '',
                error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                finished_at TEXT
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS idx_debug_runs_report ON debug_runs(report_id)")


def _row(row) -> dict[str, Any]:
    item = dict(row)
    raw = item.pop("result_json", "") or ""
    try:
        item["result"] = json.loads(raw) if raw else None
    except json.JSONDecodeError:
        item["result"] = None
    item["verdict_label"] = VERDICT_LABELS.get(item.get("verdict") or "", "")
    return item


def get_run(run_id: int) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute("SELECT * FROM debug_runs WHERE id = ?", (run_id,)).fetchone()
    return _row(row) if row else None


def list_runs(limit: int = 30, report_id: int | None = None) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), 200))
    with connect() as db:
        if report_id is None:
            rows = db.execute("SELECT * FROM debug_runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        else:
            rows = db.execute("SELECT * FROM debug_runs WHERE report_id = ? ORDER BY id DESC LIMIT ?",
                              (report_id, limit)).fetchall()
    return [_row(r) for r in rows]


def _create_run(report_id: int | None, question: str) -> int:
    with connect() as db:
        cursor = db.execute(
            "INSERT INTO debug_runs (report_id, question, status, created_at) VALUES (?, ?, 'running', ?)",
            (report_id, question, now_iso()),
        )
        return int(cursor.lastrowid)


def _finish(run_id: int, status: str, verdict: str = "", summary: str = "", result: dict | None = None,
            error: str = "") -> None:
    with connect() as db:
        db.execute(
            "UPDATE debug_runs SET status = ?, verdict = ?, summary = ?, result_json = ?, error = ?, finished_at = ? "
            "WHERE id = ?",
            (status, verdict, summary[:2000], json.dumps(result, ensure_ascii=False) if result else "", error[:2000],
             now_iso(), run_id),
        )


def reset_stale_runs() -> int:
    """A restart kills running investigations. Mark leftovers as interrupted so the UI does not spin forever."""
    with connect() as db:
        cursor = db.execute(
            "UPDATE debug_runs SET status = 'failed', error = ?, finished_at = ? WHERE status = 'running'",
            ("Interrupted by a service restart. Run the investigation again.", now_iso()),
        )
        return cursor.rowcount


def active_count() -> int:
    return sum(1 for task in _tasks.values() if not task.done())


# --------------------------------------------------------------------------- readiness
def _backend_kind() -> str:
    if repo_search.local_repo_path():
        return "local"
    if settings.github_token and settings.github_repository:
        return "github"
    return "none"


def readiness() -> dict[str, Any]:
    """Cheap, offline check of what the Debugger needs. Never calls GitHub or the LLM."""
    backend = _backend_kind()
    problems: list[str] = []
    if not settings.llm_api_key:
        problems.append("LLM_API_KEY is not set in services/api/.env, so the Debugger cannot reason about code.")
    if backend == "none":
        problems.append(
            "No repository is connected. Set GITHUB_REPOSITORY and GITHUB_TOKEN (read-only), "
            "or point RESEARCH_REPO_PATH at a local git clone."
        )
    if not settings.research_enabled:
        problems.append("RESEARCH_ENABLED is false. Set it to true to let the Debugger search the code.")
    return {
        "ready": not problems,
        "problems": problems,
        "backend": backend,
        "repository": settings.github_repository if backend == "github" else (
            str(repo_search.local_repo_path()) if backend == "local" else ""),
        "branch": settings.github_branch if backend == "github" else "",
        "llm_configured": bool(settings.llm_api_key),
        "model": settings.llm_strong_model or settings.llm_model,
        "max_steps": settings.research_max_steps,
        "auto_run": settings.debugger_auto_run,
        "active_runs": active_count(),
    }


def explain_repo_error(exc: BaseException) -> str:
    """Turn a repository access failure into a plain explanation with the likely fix."""
    text = str(exc) or type(exc).__name__
    if isinstance(exc, FileNotFoundError) or "not found" in text.lower():
        return (
            f"{text}. GitHub answers 'Not Found' when the repository name or branch is wrong, or when the token "
            f"cannot see a private repository. Check GITHUB_REPOSITORY (currently '{settings.github_repository}'), "
            f"GITHUB_BRANCH (currently '{settings.github_branch}') and that the token has Contents: Read-only access "
            "to that exact repository."
        )
    return text


def probe_repository() -> dict[str, Any]:
    """Live check: can the repository really be listed? Blocking, run it in a thread."""
    kind = _backend_kind()
    if kind == "none":
        return {"ok": False, "backend": kind, "files": 0, "error": "; ".join(readiness()["problems"]) or "No repository."}
    try:
        backend = repo_search.get_backend()
        paths = backend.list_paths() if backend else []
    except Exception as exc:  # noqa: BLE001 - surfaced to the user as text
        return {"ok": False, "backend": kind, "files": 0, "error": explain_repo_error(exc)}
    if not paths:
        return {"ok": False, "backend": kind, "files": 0,
                "error": "The repository was reachable but has no readable source files (check GITHUB_BRANCH)."}
    return {"ok": True, "backend": kind, "files": len(paths), "error": ""}


# --------------------------------------------------------------------------- running
def _notes_block(run: dict[str, Any], research: dict[str, Any]) -> str:
    lines = [f"Debugger check: {VERDICT_LABELS.get(research.get('status'), 'Unclear')}"]
    if research.get("summary"):
        lines.append(str(research["summary"]))
    for item in research.get("evidence", [])[:6]:
        lines.append(f"  - {item.get('path')}:{item.get('line', '?')}")
    return "\n".join(lines) + "\n"


async def _execute(run_id: int) -> None:
    run = get_run(run_id)
    if run is None:
        return
    try:
        report = get_report(run["report_id"]) if run.get("report_id") else None
        if report:
            title, body, tags = report["title"], report.get("description") or "", report.get("tags") or []
        else:
            title, body, tags = run["question"][:300], run["question"], []

        if not settings.llm_api_key:
            return _finish(run_id, "failed", error="LLM_API_KEY is not set in services/api/.env.")
        backend = await asyncio.to_thread(repo_search.get_backend)
        if backend is None:
            return _finish(run_id, "failed", error="No repository is connected. " + " ".join(readiness()["problems"]))
        try:
            paths = await asyncio.to_thread(backend.list_paths)
        except Exception as exc:  # noqa: BLE001
            return _finish(run_id, "failed", error=explain_repo_error(exc))
        if not paths:
            return _finish(run_id, "failed", error="The repository has no readable source files (check GITHUB_BRANCH).")

        understanding = await ai_engine.understand_report(title, body, tags)
        research, files = await ai_engine.investigate_repo(title, body, tags, understanding, backend)
        if research is None:
            return _finish(run_id, "failed",
                           error="The AI could not complete the code search. " + (ai_engine.get_last_error() or
                                 "Test the LLM connection and try again."))

        result = {
            "understanding": {k: (understanding or {}).get(k) for k in
                              ("summary", "report_type", "expected_behavior", "actual_behavior",
                               "hypotheses", "next_step", "clarifying_questions")} if understanding else None,
            "research": research,
            "files_read": [f["path"] for f in files] or research.get("files_read", []),
        }
        _finish(run_id, "completed", verdict=research["status"], summary=research.get("summary", ""), result=result)
        if report:
            try:
                row = get_run(run_id) or run
                existing = (get_report(report["id"]) or {}).get("investigation_notes") or ""
                update_report(report["id"], {"investigation_notes":
                              patch_verifier.merge_notes(existing, _notes_block(row, research))[:20000]})
            except Exception:  # noqa: BLE001 - notes are a nicety, the run itself already succeeded
                log.exception("Could not attach Debugger notes to bug #%s", report["id"])
    except asyncio.CancelledError:
        _finish(run_id, "failed", error="Cancelled because the service is shutting down.")
        raise
    except Exception as exc:  # noqa: BLE001
        log.exception("Debugger run #%s crashed", run_id)
        _finish(run_id, "failed", error=f"Unexpected error: {type(exc).__name__}: {str(exc)[:300]}")


async def _guarded(run_id: int) -> None:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(2)
    async with _semaphore:
        await _execute(run_id)


def auto_start(report_id: int) -> dict[str, Any] | None:
    """Hand a freshly analysed report to the Debugger. Never raises: the analysis is already saved and must stay intact."""
    if not settings.debugger_auto_run:
        return None
    try:
        run = start_run(report_id=report_id)
        log.info("Debugger started automatically for bug #%s (run #%s)", report_id, run.get("id"))
        return run
    except DebuggerError as exc:
        log.info("Debugger auto-run skipped for bug #%s: %s", report_id, exc.message)
    except Exception:  # noqa: BLE001
        log.exception("Debugger auto-run failed to start for bug #%s", report_id)
    return None


def start_run(report_id: int | None = None, question: str = "") -> dict[str, Any]:
    """Create a run and start it in the background. Must be called from the running event loop."""
    question = (question or "").strip()
    if report_id is None and not question:
        raise DebuggerError("Give the Debugger a bug report or a question to investigate.", 422)
    if len(question) > MAX_QUESTION_CHARS:
        raise DebuggerError(f"Question is too long (max {MAX_QUESTION_CHARS} characters).", 422)
    if report_id is not None and get_report(report_id) is None:
        raise DebuggerError("Bug report not found.", 404)
    if report_id is not None and any(
        r["status"] == "running" for r in list_runs(limit=20, report_id=report_id)
    ):
        raise DebuggerError("The Debugger is already investigating this report.", 409)
    run_id = _create_run(report_id, question)
    task = asyncio.get_running_loop().create_task(_guarded(run_id))
    _tasks[run_id] = task
    task.add_done_callback(lambda _t, rid=run_id: _tasks.pop(rid, None))
    return get_run(run_id) or {"id": run_id}


async def shutdown() -> None:
    pending = list(_tasks.values())
    for task in pending:
        task.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)
