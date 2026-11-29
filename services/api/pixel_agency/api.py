"""HTTP API consumed by the dashboard (requires fastapi). Read-only in Phase 1."""
from __future__ import annotations

import hmac
import os
import json
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Body, Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from .attachments import SAFE_INLINE_TYPES
from .config import Config
from .db import connect, transaction, utcnow
from .llm import chat_completion, LLMError
from . import debugger
from .diagnosis import llm_ready, start_background
from .duplicates import find_similar_reports
from .repository import Repository
from .state import RuntimeState

SERVICE_NAME = "Pixel Agency API (Phase 1 – Discord intake)"


def create_app(cfg: Config, repo: Repository, state: RuntimeState) -> FastAPI:
    app = FastAPI(title="Pixel Agency API", version="0.4.0-phase1")
    app.add_middleware(
        CORSMiddleware, allow_origins=cfg.allowed_origins, allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Accept"])

    def require_token(authorization: Optional[str] = Header(default=None)) -> None:
        if not cfg.api_token:
            return
        supplied = (authorization or "").removeprefix("Bearer ").strip()
        if not hmac.compare_digest(supplied.encode(), cfg.api_token.encode()):
            raise HTTPException(status_code=401, detail="Invalid or missing API token")

    api = APIRouter(prefix="/api", dependencies=[Depends(require_token)])

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "service": SERVICE_NAME, "discord_connected": state.discord_connected}

    @api.get("/bugs")
    def list_bugs(limit: int = Query(100, ge=1, le=500), status: Optional[str] = None,
                  severity: Optional[str] = None, platform: Optional[list[str]] = Query(default=None),
                  include_deleted: bool = True) -> dict:
        items = repo.list_reports(500 if platform else limit, status, severity, include_deleted)
        if platform:
            wanted = {value.strip().casefold() for value in platform if value.strip()}
            items = [item for item in items if wanted.intersection(
                str(tag).casefold() for tag in item.get("tags", []))]
        return {"items": items[:limit]}

    @api.get("/bugs/{report_id}/similar")
    def similar_bugs(report_id: int, threshold: float = Query(0.32, ge=0.0, le=1.0),
                     limit: int = Query(5, ge=1, le=20)) -> dict:
        target = repo.get_report_detail(report_id)
        if target is None:
            raise HTTPException(status_code=404, detail="Report not found")
        candidates = repo.list_reports(limit=500, include_deleted=False)
        return {"items": find_similar_reports(target, candidates, threshold=threshold, limit=limit),
                "threshold": threshold, "automatic_merge": False}

    @api.get("/bugs/{report_id}")
    def get_bug(report_id: int) -> dict:
        detail = repo.get_report_detail(report_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="Report not found")
        return detail

    @api.get("/patch/status")
    def patch_status() -> dict:
        conn = connect(cfg.database_path)
        try:
            counts = {r["ai_status"]: r["n"] for r in conn.execute(
                "SELECT ai_status, COUNT(*) AS n FROM bug_reports WHERE is_deleted=0 GROUP BY ai_status")}
        finally:
            conn.close()
        return {"llm_configured": llm_ready(cfg), "model": cfg.llm_model, "auto_analyze": cfg.ai_auto_analyze,
                "discord_enabled": state.discord_enabled, "discord_connected": state.discord_connected,
                "counts": counts}

    @api.get("/debugger/status")
    def debugger_status() -> dict:
        return debugger.status(cfg)

    @api.post("/debugger/check")
    def debugger_check() -> dict:
        return debugger.check(cfg)

    @api.get("/debugger/runs")
    def debugger_runs(limit: int = Query(40, ge=1, le=200), report_id: Optional[int] = None) -> dict:
        return {"items": debugger.list_runs(cfg, limit, report_id)}

    @api.get("/debugger/runs/{run_id}")
    def debugger_run(run_id: int) -> dict:
        run = debugger.get_run(cfg, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return run

    @api.post("/debugger/runs", status_code=201)
    def debugger_start(payload: dict = Body(...)) -> dict:
        st = debugger.status(cfg)
        if not st["ready"]:
            raise HTTPException(status_code=503, detail=" ".join(st["problems"]))
        try:
            rid = payload.get("report_id")
            return debugger.start_run(cfg, repo, int(rid) if rid is not None else None, str(payload.get("question", "")))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @api.post("/bugs/{report_id}/reanalyze")
    def reanalyze(report_id: int) -> dict:
        if repo.get_report_detail(report_id) is None:
            raise HTTPException(status_code=404, detail="Report not found")
        if not llm_ready(cfg):
            raise HTTPException(status_code=503, detail="LLM is not configured. Set LLM_BASE_URL and LLM_MODEL in services/api/.env")
        if not start_background(cfg, repo, report_id):
            raise HTTPException(status_code=409, detail="Diagnosis already running or report is deleted")
        return {"report": repo.get_report_detail(report_id)}

    @api.post("/ai/test")
    def ai_test() -> dict:
        if not llm_ready(cfg):
            return {"ok": False, "error": "LLM_BASE_URL / LLM_MODEL not set"}
        try:
            chat_completion(cfg.llm_base_url, cfg.llm_api_key, cfg.llm_model, "Reply with: ok", "ping", timeout=30)
            return {"ok": True}
        except LLMError as exc:
            return {"ok": False, "error": str(exc)}

    @api.get("/bugs/{report_id}/activity")
    def get_activity(report_id: int, limit: int = Query(100, ge=1, le=500),
                     before_id: Optional[int] = None) -> dict:
        items = repo.list_activities(report_id, limit, before_id)
        if items is None:
            raise HTTPException(status_code=404, detail="Report not found")
        return {"items": items}

    @api.get("/attachments/{attachment_id}/file")
    def get_attachment_file(attachment_id: int) -> FileResponse:
        row = repo.get_attachment_row(attachment_id)
        if not row or row["download_status"] != "stored" or not row["local_path"]:
            raise HTTPException(status_code=404, detail="No stored copy of this attachment")
        root, path = cfg.attachment_path.resolve(), Path(row["local_path"]).resolve()
        if root not in path.parents or not path.is_file():
            raise HTTPException(status_code=404, detail="Stored file is missing")
        inline = row["content_type"] in SAFE_INLINE_TYPES       # everything else is forced to download
        return FileResponse(
            path, media_type=row["content_type"] if inline else "application/octet-stream",
            filename=row["filename"] or path.name, content_disposition_type="inline" if inline else "attachment",
            headers={"X-Content-Type-Options": "nosniff"})

    @api.get("/intake/status")
    def intake_status() -> dict:
        return {
            "discord_enabled": state.discord_enabled, "discord_connected": state.discord_connected,
            "channel_configured": bool(cfg.channel_id), "channel_mode": state.channel_mode,
            "last_event_at": state.last_event_at, "last_sync_at": state.last_sync_at,
            "last_error": state.last_error, "attachment_download": cfg.attachment_download,
            "reports": repo.overview_counts(),
        }

    allowed_employees = {"Echo", "Patch", "Debugger", "Spark", "Orbit", "Pixel"}

    def log_agency_activity(conn, employee: str, activity_type: str, summary: str,
                            task_id: int | None = None, details: dict | None = None) -> None:
        conn.execute(
            "INSERT INTO agency_activity (task_id, employee, activity_type, summary, details_json, created_at) VALUES (?,?,?,?,?,?)",
            (task_id, employee, activity_type, summary, json.dumps(details or {}, ensure_ascii=False), utcnow()),
        )

    @api.get("/agency/tasks")
    def list_agency_tasks(limit: int = Query(100, ge=1, le=500), status: Optional[str] = None,
                          employee: Optional[str] = None) -> dict:
        conn = connect(cfg.database_path)
        try:
            sql = "SELECT * FROM agency_tasks WHERE 1=1"
            params: list[object] = []
            if status:
                sql += " AND status = ?"; params.append(status)
            if employee:
                sql += " AND employee = ?"; params.append(employee)
            sql += " ORDER BY id DESC LIMIT ?"; params.append(limit)
            rows = [dict(row) for row in conn.execute(sql, params).fetchall()]
            return {"items": rows}
        finally:
            conn.close()

    @api.post("/agency/tasks", status_code=201)
    def create_agency_task(payload: dict = Body(...)) -> dict:
        employee = str(payload.get("employee", "")).strip()
        title = str(payload.get("title", "")).strip()
        instructions = str(payload.get("instructions", "")).strip()
        task_type = str(payload.get("task_type", "analysis")).strip() or "analysis"
        report_id = payload.get("report_id")
        if employee not in allowed_employees:
            raise HTTPException(status_code=422, detail="Unknown employee assignment")
        if not title or len(title) > 300 or not instructions or len(instructions) > 12000:
            raise HTTPException(status_code=422, detail="Title and instructions are required (max 300 / 12000 characters)")
        if report_id is not None:
            try: report_id = int(report_id)
            except (TypeError, ValueError): raise HTTPException(status_code=422, detail="report_id must be an integer")
            if repo.get_report_detail(report_id) is None:
                raise HTTPException(status_code=404, detail="Linked bug report not found")
        now = utcnow()
        with transaction(cfg.database_path) as conn:
            cur = conn.execute(
                "INSERT INTO agency_tasks (employee, report_id, task_type, title, instructions, status, created_at, updated_at) VALUES (?,?,?,?,?,'queued',?,?)",
                (employee, report_id, task_type, title, instructions, now, now),
            )
            task_id = cur.lastrowid
            log_agency_activity(conn, employee, "task_created", f"Task assigned to {employee}: {title}", task_id,
                                {"task_type": task_type, "report_id": report_id})
            row = dict(conn.execute("SELECT * FROM agency_tasks WHERE id = ?", (task_id,)).fetchone())
        return row

    @api.get("/agency/tasks/{task_id}/activity")
    def agency_task_activity(task_id: int, limit: int = Query(100, ge=1, le=500)) -> dict:
        conn = connect(cfg.database_path)
        try:
            if not conn.execute("SELECT 1 FROM agency_tasks WHERE id = ?", (task_id,)).fetchone():
                raise HTTPException(status_code=404, detail="Task not found")
            rows = conn.execute("SELECT * FROM agency_activity WHERE task_id = ? ORDER BY id DESC LIMIT ?", (task_id, limit)).fetchall()
            return {"items": [dict(row) for row in rows]}
        finally:
            conn.close()

    @api.post("/agency/tasks/{task_id}/run")
    def run_agency_task(task_id: int) -> dict:
        conn = connect(cfg.database_path)
        try:
            row = conn.execute("SELECT * FROM agency_tasks WHERE id = ?", (task_id,)).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Task not found")
            task = dict(row)
        finally:
            conn.close()
        if task["status"] not in {"queued", "failed"}:
            raise HTTPException(status_code=409, detail=f"Task cannot run from status '{task['status']}'")
        base_url = os.getenv("LLM_BASE_URL", "").strip()
        model = os.getenv("LLM_MODEL", "auto").strip() or "auto"
        api_key = os.getenv("LLM_API_KEY", "").strip()
        if not base_url:
            raise HTTPException(status_code=503, detail="FreeLLM API is not configured. Set LLM_BASE_URL in services/api/.env")
        now = utcnow()
        with transaction(cfg.database_path) as conn:
            claimed = conn.execute(
                "UPDATE agency_tasks SET status='running', error='', started_at=?, updated_at=? WHERE id=? AND status IN ('queued','failed')",
                (now, now, task_id),
            )
            if claimed.rowcount != 1:
                raise HTTPException(status_code=409, detail="Task was already claimed by another run")
            log_agency_activity(conn, task["employee"], "task_started", f"{task['employee']} started: {task['title']}", task_id)
        agent_briefs = {
            "Echo": "You are Echo, an intake and coordination analyst. Organize the request, identify missing information, and propose next steps.",
            "Patch": "You are Patch, a bug intelligence analyst. Analyze symptoms, likely causes, severity, reproduction clues, and safe fix recommendations. Do not claim to modify code.",
            "Debugger": "You are Debugger, a read-only code investigation analyst. Explain likely investigation paths and evidence needed. Do not claim repository access or code changes unless supplied in the prompt.",
            "Spark": "You are Spark, a product research analyst. Evaluate ideas for user value, feasibility, impact, complexity, and recommend a priority.",
            "Orbit": "You are Orbit, a release and planning analyst. Create a practical plan, dependencies, risks, and review checkpoints. Do not deploy or publish anything.",
            "Pixel": "You are Pixel, the agency coordinator. Triage the request, summarize decisions, and recommend which specialist should handle follow-up work.",
        }
        system = agent_briefs[task["employee"]] + " Work only from the information provided. Clearly label assumptions and unknowns. This task is analysis/drafting only: never claim you executed tools, edited files, committed code, sent messages, or deployed changes. Include a concise summary and actionable next steps."
        user = f"Task: {task['title']}\nTask type: {task['task_type']}\nInstructions / source context:\n{task['instructions']}"
        try:
            result = chat_completion(base_url, api_key, model, system, user)
            completed = utcnow()
            with transaction(cfg.database_path) as conn:
                conn.execute("UPDATE agency_tasks SET status='completed', result=?, error='', completed_at=?, updated_at=? WHERE id=?", (result, completed, completed, task_id))
                log_agency_activity(conn, task["employee"], "task_completed", f"{task['employee']} completed analysis: {task['title']}", task_id, {"model": model})
            return {"id": task_id, "status": "completed", "result": result}
        except (LLMError, Exception) as exc:
            message = str(exc)[:2000]
            failed = utcnow()
            with transaction(cfg.database_path) as conn:
                conn.execute("UPDATE agency_tasks SET status='failed', error=?, updated_at=? WHERE id=?", (message, failed, task_id))
                log_agency_activity(conn, task["employee"], "task_failed", f"{task['employee']} task failed: {message[:240]}", task_id)
            raise HTTPException(status_code=502, detail=f"FreeLLM task execution failed: {message}") from exc

    @api.get("/agency/activity")
    def agency_activity(limit: int = Query(100, ge=1, le=500)) -> dict:
        conn = connect(cfg.database_path)
        try:
            items = [dict(row) for row in conn.execute(
                "SELECT id, task_id, employee, activity_type, summary, details_json, created_at FROM agency_activity ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()]
            counts = {row["status"]: row["count"] for row in conn.execute("SELECT status, COUNT(*) AS count FROM agency_tasks GROUP BY status")}
            return {"items": items, "task_counts": {"total": sum(counts.values()), "queued": counts.get("queued", 0), "running": counts.get("running", 0), "completed": counts.get("completed", 0), "failed": counts.get("failed", 0)}, "integrations": {"discord_connected": state.discord_connected, "llm_configured": bool(os.getenv("LLM_BASE_URL") and os.getenv("LLM_MODEL", "auto")), "github_configured": bool(os.getenv("GITHUB_REPOSITORY") and os.getenv("GITHUB_TOKEN"))}, "generated_at": utcnow()}
        finally:
            conn.close()

    @api.get("/agency/overview")
    def overview() -> dict:
        recent = [{"id": r["id"], "title": r["title"], "status": r["status"], "severity": r["severity"],
                   "created_at": r["created_at"], "ai_status": r["ai_status"], "message_url": r["message_url"]}
                  for r in repo.list_reports(limit=8, include_deleted=False)]
        return {
            # Configuration is reported separately from live runtime health. This service
            # does not own the Patch/Spark/Debugger worker processes, so it never claims
            # they are active merely because environment variables exist.
            "service": SERVICE_NAME, "discord_connected": state.discord_connected,
            "patch_active": None, "spark_active": None, "debugger_active": None,
            "configured_agents": sum([bool(os.getenv("PATCH_VERIFY_REPO_PATH") and os.getenv("PATCH_VERIFY_COMMAND")),
                                      bool(os.getenv("SPARK_SUGGESTION_CHANNEL_IDS")),
                                      bool(os.getenv("DEBUGGER_BASE_URL"))]),
            "total_agent_slots": 3,
            "llm_configured": bool(os.getenv("LLM_BASE_URL") and os.getenv("LLM_MODEL", "auto")),
            "github_configured": bool(os.getenv("GITHUB_REPOSITORY") and os.getenv("GITHUB_TOKEN")),
            "active_analyses": None,
            "integrations": {
                "discord": {"configured": state.discord_enabled, "connected": state.discord_connected},
                "patch": {"configured": bool(os.getenv("PATCH_VERIFY_REPO_PATH") and os.getenv("PATCH_VERIFY_COMMAND")), "active": None},
                "spark": {"configured": bool(os.getenv("SPARK_SUGGESTION_CHANNEL_IDS")), "active": None},
                "debugger": {"configured": bool(os.getenv("DEBUGGER_BASE_URL")), "active": None},
                "llm": {"configured": bool(os.getenv("LLM_BASE_URL") and os.getenv("LLM_MODEL", "auto"))},
                "github": {"configured": bool(os.getenv("GITHUB_REPOSITORY") and os.getenv("GITHUB_TOKEN"))},
            },
            "reports": repo.overview_counts(), "recent_reports": recent, "generated_at": utcnow(),
        }

    app.include_router(api)
    return app
