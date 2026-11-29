"""Entry point: runs the Discord intake client and the dashboard API in one process.  `python bot.py`"""
from __future__ import annotations

import asyncio
import logging
import sys

from dotenv import load_dotenv

from pixel_agency.attachments import AttachmentStore
from pixel_agency.config import Config
from pixel_agency.db import migrate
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
    bus = EventBus()          # future AI agents: bus.subscribe("report.created", handler)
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
