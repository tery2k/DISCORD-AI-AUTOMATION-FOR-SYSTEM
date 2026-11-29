"""Entry point: runs the Discord intake client and the dashboard API in one process.  `python bot.py`"""
from __future__ import annotations

import asyncio
import logging
import json
import sys

from dotenv import load_dotenv

from pixel_agency.attachments import AttachmentStore
from pixel_agency.config import Config
from pixel_agency.db import migrate, transaction, utcnow
from pixel_agency import debugger
from pixel_agency.diagnosis import llm_ready, recover_stuck, start_background
from pixel_agency.events import EventBus
from pixel_agency.intake import IntakeService
from pixel_agency.repository import Repository
from pixel_agency.state import RuntimeState

log = logging.getLogger("pixel_agency")


async def run_discord(client, token: str, state: RuntimeState) -> None:
    try:
        await client.start(token)                       # discord.py reconnects automatically
    except Exception as exc:  # noqa: BLE001 - e.g. bad token; keep the API/dashboard up
        state.last_error = f"Discord client stopped: {exc}"
        state.discord_connected = False
        log.error("Discord client stopped: %s", exc)


async def main() -> None:
    import uvicorn
    from pixel_agency.api import create_app

    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = Config.from_env()
    cfg.validate()
    applied = migrate(cfg.database_path)
    if applied:
        log.info("Database migrated: %s", ", ".join(applied))

    repo = Repository(cfg.database_path)
    bus = EventBus()

    def record_discord_activity(event_name: str, payload: dict) -> None:
        report_id = payload.get("report_id")
        labels = {
            "report.created": "New Discord bug report received",
            "report.updated": "Discord bug report updated",
            "report.deleted": "Discord bug report deleted",
            "reply.created": "New Discord reply received",
            "reply.updated": "Discord reply updated",
            "reply.deleted": "Discord reply deleted",
            "attachment.added": "Discord attachment added",
            "attachment.removed": "Discord attachment removed",
        }
        summary = labels.get(event_name, f"Discord event: {event_name}")
        if report_id is not None:
            summary += f" · Bug #{report_id}"
        with transaction(cfg.database_path) as conn:
            conn.execute(
                "INSERT INTO agency_activity (task_id, employee, activity_type, summary, details_json, created_at) VALUES (NULL,?,?,?,?,?)",
                ("Discord Bot", event_name.replace(".", "_"), summary,
                 json.dumps(payload, ensure_ascii=False), utcnow()),
            )

    bus.subscribe("*", record_discord_activity)

    def auto_diagnose(_event: str, payload: dict) -> None:
        if cfg.ai_auto_analyze and llm_ready(cfg) and payload.get("report_id") is not None:
            start_background(cfg, repo, int(payload["report_id"]))

    debugger.recover_stuck(cfg)
    bus.subscribe("report.created", auto_diagnose)
    if cfg.ai_auto_analyze and llm_ready(cfg):
        log.info("AI diagnosis queued for %d pending report(s)", recover_stuck(cfg, repo))
    service = IntakeService(repo, bus)
    store = AttachmentStore(repo, cfg.attachment_path, enabled=cfg.attachment_download,
                            max_bytes=cfg.attachment_max_bytes)
    state = RuntimeState(discord_enabled=cfg.discord_ready)

    server = uvicorn.Server(uvicorn.Config(create_app(cfg, repo, state), host=cfg.api_host, port=cfg.api_port,
                                           log_level="info"))
    tasks = [asyncio.create_task(server.serve())]
    client = None
    if cfg.discord_ready:
        from pixel_agency.discord_bot import PixelBugClient
        client = PixelBugClient(cfg, service, store, state)
        tasks.append(asyncio.create_task(run_discord(client, cfg.discord_token, state)))
    else:
        log.warning("DISCORD_BOT_TOKEN / BUG_FORUM_CHANNEL_ID not set — running the API only (no Discord intake).")
    try:
        await tasks[0]                                   # the API owns the process lifetime
    finally:
        if client is not None:
            await client.close()
        await asyncio.gather(*tasks, return_exceptions=True)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
