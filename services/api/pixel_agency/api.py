"""HTTP API consumed by the dashboard (requires fastapi). Read-only in Phase 1."""
from __future__ import annotations

import hmac
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from .attachments import SAFE_INLINE_TYPES
from .config import Config
from .db import utcnow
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
                  severity: Optional[str] = None, include_deleted: bool = True) -> dict:
        return {"items": repo.list_reports(limit, status, severity, include_deleted)}

    @api.get("/bugs/{report_id}")
    def get_bug(report_id: int) -> dict:
        detail = repo.get_report_detail(report_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="Report not found")
        return detail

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

    @api.get("/agency/overview")
    def overview() -> dict:
        recent = [{"id": r["id"], "title": r["title"], "status": r["status"], "severity": r["severity"],
                   "created_at": r["created_at"], "ai_status": "Not started", "message_url": r["message_url"]}
                  for r in repo.list_reports(limit=8, include_deleted=False)]
        return {
            "service": SERVICE_NAME, "discord_connected": state.discord_connected, "patch_active": False,
            "spark_active": False, "debugger_active": False, "configured_agents": 0, "total_agent_slots": 5,
            "llm_configured": False, "github_configured": False, "active_analyses": 0,
            "reports": repo.overview_counts(), "recent_reports": recent, "generated_at": utcnow(),
        }

    app.include_router(api)
    return app
