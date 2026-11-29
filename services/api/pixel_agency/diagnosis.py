"""Patch agent: initial AI diagnosis: category, severity suggestion, root cause, missing info. Suggestions only."""
from __future__ import annotations

import json
import logging
import threading
from typing import Optional

from .config import Config
from .db import connect, transaction, utcnow
from .llm import LLMError, chat_completion
from .repository import Repository

log = logging.getLogger(__name__)

CATEGORIES = ["bug", "feature_request", "question", "config_or_usage", "unclear"]
SEVERITIES = ["Low", "Medium", "High", "Critical"]

SYSTEM = (
    "You are Patch, a bug triage analyst. Read the report and reply with ONE JSON object only, no markdown. "
    f"Keys: category (one of {CATEGORIES}), severity (one of {SEVERITIES}), root_cause (string, hypothesis only), "
    "affected_component (string), investigation_steps (string[]), suggested_fix (string), confidence (0-100 integer), "
    "confidence_explanation (string), evidence (string[] quoting the report), missing_information (string[]). "
    "Never claim you ran code or tests. If the report lacks detail, say so in missing_information and lower confidence."
)


def build_prompt(d: dict) -> str:
    parts = [f"Title: {d.get('title', '')}", f"Reporter: {d.get('reporter_name', '')}",
             f"Platform tags: {', '.join(d.get('tags') or []) or 'none'}",
             f"Description:\n{(d.get('description') or '')[:6000]}"]
    atts = d.get("attachments") or []
    if atts:
        parts.append("Attachments (metadata only, content not visible):\n" + "\n".join(
            f"- {a.get('filename') or 'file'} ({a.get('content_type') or 'unknown'})" for a in atts[:20]))
    replies = [r for r in (d.get("replies") or []) if not r.get("author_is_bot") and not r.get("is_deleted")]
    if replies:
        parts.append("Thread replies:\n" + "\n".join(
            f"- {r.get('author_name', '')}: {(r.get('content') or '')[:500]}" for r in replies[:15]))
    return "\n\n".join(parts)


def parse_analysis(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise LLMError("AI reply contained no JSON object")
    try:
        raw = json.loads(text[start:end + 1])
    except ValueError as exc:
        raise LLMError(f"AI reply was not valid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise LLMError("AI reply JSON was not an object")

    def strs(v) -> list[str]:
        return [str(x) for x in v if str(x).strip()] if isinstance(v, list) else []

    category = raw.get("category") if raw.get("category") in CATEGORIES else "unclear"
    severity = raw.get("severity") if raw.get("severity") in SEVERITIES else "Medium"
    try:
        confidence = max(0, min(100, int(float(raw.get("confidence", 0)))))
    except (TypeError, ValueError):
        confidence = 0
    return {
        "category": category, "severity": severity,
        "root_cause": str(raw.get("root_cause") or "Not confirmed."),
        "affected_component": str(raw.get("affected_component") or ""),
        "investigation_steps": strs(raw.get("investigation_steps")),
        "suggested_fix": str(raw.get("suggested_fix") or ""),
        "confidence": confidence, "confidence_explanation": str(raw.get("confidence_explanation") or ""),
        "evidence": strs(raw.get("evidence")), "missing_information": strs(raw.get("missing_information")),
        "repository_context_available": False,
    }


def llm_ready(cfg: Config) -> bool:
    return bool(cfg.llm_base_url and cfg.llm_model)


def mark_pending(cfg: Config, report_id: int) -> bool:
    """Atomically claim a report. False if missing/deleted or already running."""
    with transaction(cfg.database_path) as conn:
        cur = conn.execute(
            "UPDATE bug_reports SET ai_status='Pending', ai_error='', updated_at=? "
            "WHERE id=? AND is_deleted=0 AND ai_status NOT IN ('Pending','Analyzing')", (utcnow(), report_id))
        return cur.rowcount == 1


def _activity(conn, task_id: int, kind: str, summary: str, details: Optional[dict] = None) -> None:
    conn.execute(
        "INSERT INTO agency_activity (task_id, employee, activity_type, summary, details_json, created_at) "
        "VALUES (?,?,?,?,?,?)", (task_id, "Patch", kind, summary, json.dumps(details or {}, ensure_ascii=False), utcnow()))


def run_diagnosis(cfg: Config, repo: Repository, report_id: int, task_id: Optional[int] = None) -> None:
    """Blocking. Call after mark_pending(). Records the run as a Patch task + activity entries."""
    detail = repo.get_report_detail(report_id)
    if detail is None:
        return
    label = detail.get("report_code") or f"#{report_id}"
    now = utcnow()
    with transaction(cfg.database_path) as conn:
        conn.execute("UPDATE bug_reports SET ai_status='Analyzing' WHERE id=?", (report_id,))
        if task_id is None:
            task_id = conn.execute(
                "INSERT INTO agency_tasks (employee, report_id, task_type, title, instructions, status, created_at, "
                "updated_at) VALUES ('Patch',?,'diagnosis',?,?,'queued',?,?)",
                (report_id, f"Diagnose {label}: {detail['title'][:200]}", build_prompt(detail)[:12000], now, now)).lastrowid
        conn.execute("UPDATE agency_tasks SET status='running', error='', started_at=?, updated_at=? WHERE id=?",
                     (now, now, task_id))
        _activity(conn, task_id, "task_started", f"Patch started diagnosis of {label}")
    try:
        text = chat_completion(cfg.llm_base_url, cfg.llm_api_key, cfg.llm_model, SYSTEM, build_prompt(detail))
        analysis = parse_analysis(text)
        status, error, payload = "Completed", "", json.dumps(analysis, ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001 - store the reason for the dashboard
        log.warning("AI diagnosis failed for report %s: %s", report_id, exc)
        status, error, payload = "Failed", str(exc)[:500], None
    now = utcnow()
    with transaction(cfg.database_path) as conn:
        if payload is None:
            conn.execute("UPDATE bug_reports SET ai_status=?, ai_error=?, updated_at=? WHERE id=?",
                         (status, error, now, report_id))
            conn.execute("UPDATE agency_tasks SET status='failed', error=?, updated_at=? WHERE id=?",
                         (error, now, task_id))
            _activity(conn, task_id, "task_failed", f"Patch failed diagnosis of {label}", {"error": error})
        else:
            conn.execute("UPDATE bug_reports SET ai_status=?, ai_error='', ai_analysis=?, ai_analyzed_at=?, "
                         "updated_at=? WHERE id=?", (status, payload, now, now, report_id))
            conn.execute("UPDATE agency_tasks SET status='completed', result=?, error='', completed_at=?, "
                         "updated_at=? WHERE id=?", (payload, now, now, task_id))
            _activity(conn, task_id, "task_completed", f"Patch completed diagnosis of {label}",
                      {"category": json.loads(payload)["category"], "model": cfg.llm_model})
    if payload is not None:
        from .debugger import maybe_auto_run
        try:
            maybe_auto_run(cfg, repo, report_id, json.loads(payload))
        except Exception:  # noqa: BLE001 - a handoff problem must never fail Patch's own result
            log.exception("Debugger handoff failed for report %s", report_id)


def start_background(cfg: Config, repo: Repository, report_id: int) -> bool:
    if not mark_pending(cfg, report_id):
        return False
    threading.Thread(target=run_diagnosis, args=(cfg, repo, report_id), daemon=True,
                     name=f"patch-diagnosis-{report_id}").start()
    return True


def recover_stuck(cfg: Config, repo: Repository) -> int:
    """On startup: reset Pending/Analyzing left by a crash, and queue auto-analysis for untouched reports."""
    conn = connect(cfg.database_path)
    try:
        conn.execute("UPDATE bug_reports SET ai_status='Failed', ai_error='Interrupted by restart' "
                     "WHERE ai_status IN ('Pending','Analyzing')")
        conn.execute("UPDATE agency_tasks SET status='failed', error='Interrupted by restart' "
                     "WHERE employee='Patch' AND task_type='diagnosis' AND status IN ('queued','running')")
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM bug_reports WHERE is_deleted=0 AND starter_complete=1 AND ai_status='Not started'")]
    finally:
        conn.close()
    return sum(1 for i in ids if start_background(cfg, repo, i))
