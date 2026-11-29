"""Debugger agent: read-only code investigation. Verifies every quoted snippet against the real file."""
from __future__ import annotations

import json
import logging
import re
import threading
from typing import Optional

from .config import Config
from .db import connect, transaction, utcnow
from .llm import chat_completion
from .repository import Repository
from .repo_reader import Repo, RepoError, open_repo

log = logging.getLogger(__name__)
LABELS = {"exists": "Found in code", "partial": "Partly in code", "missing": "Not found in code", "unclear": "Unclear"}

SYSTEM = (
    "You are Debugger, a read-only code investigator. You never edit code and never claim to run it. "
    "Each turn reply with ONE JSON object, no markdown. Actions: "
    '{"action":"search","term":"..."} | {"action":"read","path":"..."} | '
    '{"action":"finish","verdict":"exists|partial|missing|unclear","summary":"...",'
    '"evidence":[{"path":"...","snippet":"exact lines copied from the file, no line numbers","why":"..."}],'
    '"notes":["..."],"next_step":"..."}. '
    "Only read paths from the file list. Quote snippets exactly. If you did not see the code, verdict is unclear."
)


def _repo(cfg: Config) -> Optional[Repo]:
    return open_repo(cfg.research_repo_path, cfg.github_repository, cfg.github_branch, cfg.github_token)


def status(cfg: Config) -> dict:
    repo, problems = _repo(cfg), []
    if repo is None:
        problems.append("No repository: set RESEARCH_REPO_PATH, or GITHUB_REPOSITORY and GITHUB_TOKEN.")
    if not (cfg.llm_base_url and cfg.llm_model):
        problems.append("LLM is not configured (LLM_BASE_URL / LLM_MODEL).")
    conn = connect(cfg.database_path)
    try:
        active = conn.execute("SELECT COUNT(*) FROM debug_runs WHERE status='running'").fetchone()[0]
        total = conn.execute("SELECT COUNT(*) FROM debug_runs").fetchone()[0]
    finally:
        conn.close()
    return {"ready": not problems, "problems": problems, "backend": repo.backend if repo else "none",
            "repository": repo.name if repo else "", "branch": repo.branch if repo else "",
            "llm_configured": bool(cfg.llm_base_url and cfg.llm_model), "model": cfg.llm_model,
            "max_steps": cfg.debugger_max_steps, "auto_run": cfg.debugger_auto_run,
            "active_runs": active, "runs": total}


def check(cfg: Config) -> dict:
    repo = _repo(cfg)
    if repo is None:
        return {"ok": False, "backend": "none", "files": 0, "error": "No repository configured."}
    try:
        n = len(repo.files())
        return {"ok": n > 0, "backend": repo.backend, "files": n, "error": "" if n else "Repository has no readable source files."}
    except RepoError as exc:
        return {"ok": False, "backend": repo.backend, "files": 0, "error": str(exc)}


def _row(r) -> dict:
    d = {k: r[k] for k in ("id", "report_id", "question", "status", "verdict", "verdict_label", "summary", "error",
                           "created_at", "finished_at")}
    try:
        d["result"] = json.loads(r["result_json"]) if r["result_json"] else None
    except ValueError:
        d["result"] = None
    return d


def list_runs(cfg: Config, limit: int = 40, report_id: Optional[int] = None) -> list[dict]:
    conn = connect(cfg.database_path)
    try:
        sql, args = "SELECT * FROM debug_runs", []
        if report_id is not None:
            sql += " WHERE report_id=?"; args.append(report_id)
        return [_row(r) for r in conn.execute(sql + " ORDER BY id DESC LIMIT ?", (*args, limit))]
    finally:
        conn.close()


def get_run(cfg: Config, run_id: int) -> Optional[dict]:
    conn = connect(cfg.database_path)
    try:
        r = conn.execute("SELECT * FROM debug_runs WHERE id=?", (run_id,)).fetchone()
        return _row(r) if r else None
    finally:
        conn.close()


def _json_object(text: str) -> Optional[dict]:
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b <= a:
        return None
    try:
        obj = json.loads(text[a:b + 1])
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def _numbered(text: str, limit: int = 220) -> str:
    return "\n".join(f"{i:>4}| {line}" for i, line in enumerate(text.splitlines()[:limit], 1))


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def verify_evidence(repo: Repo, items: list) -> tuple[list[dict], list[str]]:
    """Keep only snippets that really appear in the file; return real line numbers and the real text."""
    good, bad = [], []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        path, snippet = str(it.get("path", "")), str(it.get("snippet", ""))
        lines = [re.sub(r"^\s*\d+\|\s?", "", ln) for ln in snippet.splitlines() if ln.strip()]
        try:
            src = repo.read(path).splitlines()
        except RepoError:
            bad.append(f"{path} (not readable)")
            continue
        first = _norm(lines[0]) if lines else ""
        at = next((i for i, ln in enumerate(src) if first and _norm(ln) == first), None)
        if at is None or any(_norm(a) != _norm(b) for a, b in zip(lines, src[at:at + len(lines)])):
            bad.append(f"{path} (quoted code not found)")
            continue
        good.append({"path": path, "line": at + 1, "snippet": "\n".join(src[at:at + min(len(lines), 12)]),
                     "why": str(it.get("why", ""))[:300]})
    return good, bad


def _investigate(cfg: Config, repo: Repo, task: str) -> dict:
    files = repo.files()
    tree = "\n".join(files[:300]) + (f"\n... (+{len(files) - 300} more)" if len(files) > 300 else "")
    log_lines, searched, read = [], [], []
    max_steps = cfg.debugger_max_steps
    result: Optional[dict] = None
    bad_json = 0
    for step in range(1, max_steps + 1):
        last = step == max_steps
        prompt = (f"Task:\n{task}\n\nFiles:\n{tree}\n\nHistory:\n" + "\n".join(log_lines[-8:])
                  + (f"\n\nStep {step}/{max_steps}." + (" You MUST finish now." if last else "")))
        action = _json_object(chat_completion(cfg.llm_base_url, cfg.llm_api_key, cfg.llm_model, SYSTEM, prompt))
        if action is None:
            bad_json += 1
            log_lines.append("Observation: reply was not valid JSON. Reply with one JSON object.")
            if bad_json >= 2:
                break
            continue
        kind = action.get("action")
        if kind == "finish":
            result = action
            break
        if last:
            break
        if kind == "search":
            term = str(action.get("term", ""))[:80]
            searched.append(term)
            hits = repo.search(term)
            obs = "\n".join(f"{h['path']}:{h['line']} {h['text']}" if h["line"] else h["path"] for h in hits) or "no matches"
            log_lines.append(f"Action: search {term!r}\nObservation:\n{obs}")
        elif kind == "read":
            path = str(action.get("path", ""))
            try:
                body = _numbered(repo.read(path))
                if path not in read:
                    read.append(path)
            except RepoError as exc:
                body = f"error: {exc}"
            log_lines.append(f"Action: read {path}\nObservation:\n{body}")
        else:
            log_lines.append("Observation: unknown action.")
    steps = len(log_lines) + (1 if result else 0)
    return {"final": result, "searched": searched, "read": read, "steps": min(steps, max_steps)}


def _finish_result(cfg: Config, repo: Repo, raw: dict, task_title: str) -> dict:
    final = raw["final"] or {}
    verdict = final.get("verdict") if final.get("verdict") in LABELS else "unclear"
    evidence, unverified = verify_evidence(repo, final.get("evidence"))
    notes = [str(n) for n in final.get("notes", []) if str(n).strip()] if isinstance(final.get("notes"), list) else []
    if verdict in ("exists", "partial") and not evidence:
        verdict = "unclear"
        notes.append("Downgraded: no quoted code could be verified in the repository.")
    if not raw["final"]:
        notes.append("Investigation stopped before the model gave a final answer.")
    research = {"status": verdict, "summary": str(final.get("summary") or "No conclusion reached.")[:1200],
                "evidence": evidence, "searched_terms": raw["searched"], "files_read": raw["read"],
                "not_checked": unverified, "notes": notes, "steps": raw["steps"], "max_steps": cfg.debugger_max_steps,
                "backend": repo.backend, "model": cfg.llm_model}
    return {"understanding": {"summary": task_title, "next_step": str(final.get("next_step") or "")},
            "research": research, "files_read": raw["read"]}


def _activity(conn, kind: str, summary: str, details: Optional[dict] = None) -> None:
    conn.execute("INSERT INTO agency_activity (task_id, employee, activity_type, summary, details_json, created_at) "
                 "VALUES (NULL,'Debugger',?,?,?,?)", (kind, summary, json.dumps(details or {}, ensure_ascii=False), utcnow()))


def run_investigation(cfg: Config, repo_db: Repository, run_id: int, task: str, title: str, report_id: Optional[int]) -> None:
    repo = _repo(cfg)
    try:
        if repo is None:
            raise RepoError("No repository configured.")
        result = _finish_result(cfg, repo, _investigate(cfg, repo, task), title)
        r = result["research"]
        err, st = "", "completed"
    except Exception as exc:  # noqa: BLE001 - stored for the dashboard
        log.warning("Debugger run %s failed: %s", run_id, exc)
        result, r, err, st = None, {"status": "unclear", "summary": ""}, str(exc)[:500], "failed"
    now = utcnow()
    with transaction(cfg.database_path) as conn:
        conn.execute("UPDATE debug_runs SET status=?, verdict=?, verdict_label=?, summary=?, error=?, result_json=?, "
                     "finished_at=? WHERE id=?",
                     (st, r["status"] if st == "completed" else "", LABELS.get(r["status"], "") if st == "completed" else "",
                      r.get("summary", ""), err, json.dumps(result, ensure_ascii=False) if result else "", now, run_id))
        _activity(conn, "task_completed" if st == "completed" else "task_failed",
                  f"Debugger {'finished' if st == 'completed' else 'failed'}: {title[:120]}",
                  {"run_id": run_id, "verdict": r["status"] if st == "completed" else "", "error": err})
        if st == "completed" and report_id is not None:
            note = f"[Debugger] {LABELS[r['status']]}: {r['summary'][:300]}"
            conn.execute("UPDATE bug_reports SET investigation_notes = CASE WHEN investigation_notes='' THEN ? "
                         "ELSE investigation_notes || char(10) || ? END, updated_at=? WHERE id=?", (note, note, now, report_id))


def start_run(cfg: Config, repo_db: Repository, report_id: Optional[int] = None, question: str = "") -> dict:
    """Creates the run row and starts a worker thread. Raises ValueError for bad input."""
    if report_id is not None:
        d = repo_db.get_report_detail(report_id)
        if d is None:
            raise ValueError("Report not found")
        ai = d.get("ai_analysis") or {}
        title = f"Investigate bug report: {d['title'][:200]}"
        task = (f"Find where this bug report's problem lives in the code.\nTitle: {d['title']}\n"
                f"Description:\n{(d['description'] or '')[:4000]}\n"
                + (f"Patch's hypothesis: {ai.get('root_cause', '')}\nSuspected component: {ai.get('affected_component', '')}\n" if ai else ""))
    else:
        question = question.strip()
        if not question or len(question) > 2000:
            raise ValueError("Provide a report_id or a question (max 2000 characters)")
        title, task = question[:300], f"Answer from the code: {question}"
    with transaction(cfg.database_path) as conn:
        if report_id is not None and conn.execute(
                "SELECT 1 FROM debug_runs WHERE report_id=? AND status='running'", (report_id,)).fetchone():
            raise ValueError("An investigation for this report is already running")
        run_id = conn.execute("INSERT INTO debug_runs (report_id, question, status, created_at) VALUES (?,?, 'running', ?)",
                              (report_id, title, utcnow())).lastrowid
        _activity(conn, "task_started", f"Debugger started: {title[:120]}", {"run_id": run_id})
    threading.Thread(target=run_investigation, args=(cfg, repo_db, run_id, task, title, report_id), daemon=True,
                     name=f"debugger-{run_id}").start()
    return get_run(cfg, run_id)  # type: ignore[return-value]


def maybe_auto_run(cfg: Config, repo_db: Repository, report_id: int, analysis: dict) -> bool:
    """Patch -> Debugger handoff: only real, reasonably clear bugs, and only when the Debugger can run."""
    if not cfg.debugger_auto_run or not status(cfg)["ready"] or analysis.get("category") != "bug":
        return False
    if analysis.get("missing_information") and analysis.get("confidence", 0) < 40:
        return False
    try:
        start_run(cfg, repo_db, report_id=report_id)
        return True
    except ValueError:
        return False


def recover_stuck(cfg: Config) -> None:
    with transaction(cfg.database_path) as conn:
        conn.execute("UPDATE debug_runs SET status='failed', error='Interrupted by restart', finished_at=? "
                     "WHERE status='running'", (utcnow(),))
