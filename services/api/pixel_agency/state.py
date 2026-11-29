"""Runtime status shared between the Discord client and the API."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class RuntimeState:
    discord_enabled: bool = False
    discord_connected: bool = False
    channel_mode: str = ""            # "forum" | "text" once the channel is resolved
    last_event_at: Optional[str] = None
    last_sync_at: Optional[str] = None
    last_error: str = ""
