"""Environment configuration. Reuses the variable names already documented for this project."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number, got {raw!r}") from exc


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    return default if not raw else raw in {"1", "true", "yes", "on"}


@dataclass
class Config:
    discord_token: str = ""
    channel_id: str = ""                       # the designated bug-report channel (forum or text)
    api_host: str = "127.0.0.1"
    api_port: int = 8765
    allowed_origins: list[str] = field(default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"])
    api_token: str = ""
    database_path: str = "bug_reports.sqlite3"
    attachment_dir: str = "attachments"
    attachment_download: bool = True
    attachment_max_bytes: int = 25 * 1024 * 1024
    backfill_threads: int = 100                # archived threads scanned on startup (active ones are always scanned)
    backfill_messages: int = 500               # messages scanned per thread / text channel on startup
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = "auto"
    ai_auto_analyze: bool = True
    research_repo_path: str = ""
    github_repository: str = ""
    github_branch: str = "main"
    github_token: str = ""
    debugger_max_steps: int = 8
    debugger_auto_run: bool = True

    @classmethod
    def from_env(cls) -> "Config":
        origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
        return cls(
            discord_token=os.getenv("DISCORD_BOT_TOKEN", "").strip(),
            channel_id=(os.getenv("BUG_FORUM_CHANNEL_ID") or os.getenv("BUG_CHANNEL_ID") or "").strip(),
            api_host=os.getenv("API_HOST", "127.0.0.1").strip() or "127.0.0.1",
            api_port=_int("API_PORT", 8765),
            allowed_origins=[o.strip() for o in origins.split(",") if o.strip()],
            api_token=os.getenv("BUG_API_TOKEN", "").strip(),
            database_path=os.getenv("DATABASE_PATH", "bug_reports.sqlite3").strip() or "bug_reports.sqlite3",
            attachment_dir=os.getenv("ATTACHMENT_DIR", "attachments").strip() or "attachments",
            attachment_download=_bool("ATTACHMENT_DOWNLOAD", True),
            attachment_max_bytes=_int("ATTACHMENT_MAX_BYTES", 25 * 1024 * 1024),
            backfill_threads=_int("BACKFILL_THREADS", 100),
            backfill_messages=_int("BACKFILL_MESSAGES", 500),
            llm_base_url=os.getenv("LLM_BASE_URL", "").strip(),
            llm_api_key=os.getenv("LLM_API_KEY", "").strip(),
            llm_model=os.getenv("LLM_MODEL", "auto").strip() or "auto",
            ai_auto_analyze=_bool("AI_AUTO_ANALYZE", True),
            research_repo_path=os.getenv("RESEARCH_REPO_PATH", "").strip(),
            github_repository=os.getenv("GITHUB_REPOSITORY", "").strip(),
            github_branch=os.getenv("GITHUB_BRANCH", "main").strip() or "main",
            github_token=os.getenv("GITHUB_TOKEN", "").strip(),
            debugger_max_steps=max(2, min(20, _int("DEBUGGER_MAX_STEPS", 8))),
            debugger_auto_run=_bool("DEBUGGER_AUTO_RUN", True),
        )

    def validate(self) -> None:
        if self.api_host not in LOOPBACK_HOSTS and not self.api_token:
            raise ValueError("BUG_API_TOKEN is required when API_HOST is not a loopback address.")
        if self.channel_id and not self.channel_id.isdigit():
            raise ValueError("BUG_FORUM_CHANNEL_ID must be a numeric Discord channel ID.")

    @property
    def discord_ready(self) -> bool:
        return bool(self.discord_token and self.channel_id)

    @property
    def attachment_path(self) -> Path:
        return Path(self.attachment_dir).expanduser()
