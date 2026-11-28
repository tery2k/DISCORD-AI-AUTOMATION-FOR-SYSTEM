import ipaddress
import os
import re
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")


def _secret(name: str) -> str:
    value = os.getenv(name, "").strip()
    if value.lower().startswith(("paste_", "your_", "replace_", "insert_")):
        return ""
    return value


def _id_list(name: str) -> tuple[int, ...]:
    raw = os.getenv(name, "")
    try:
        return tuple(int(part) for part in raw.replace(" ", "").split(",") if part)
    except ValueError:
        raise RuntimeError(f"{name} must be a comma-separated list of Discord channel IDs.")


@dataclass(frozen=True)
class Settings:
    discord_bot_token: str = _secret("DISCORD_BOT_TOKEN")
    bug_forum_channel_id: int = int(os.getenv("BUG_FORUM_CHANNEL_ID", "0") or 0)
    api_host: str = os.getenv("API_HOST", "127.0.0.1").strip()
    api_port: int = int(os.getenv("API_PORT", "8765"))
    api_token: str = _secret("BUG_API_TOKEN")
    llm_base_url: str = os.getenv("LLM_BASE_URL", "http://127.0.0.1:31415/v1").strip()
    llm_api_key: str = _secret("LLM_API_KEY")
    llm_model: str = os.getenv("LLM_MODEL", "auto").strip() or "auto"
    llm_timeout: float = float(os.getenv("LLM_TIMEOUT", "120"))
    ai_auto_analyze: bool = os.getenv("AI_AUTO_ANALYZE", "true").strip().lower() in ("1", "true", "yes", "on")
    github_repository: str = os.getenv("GITHUB_REPOSITORY", "").strip().strip("/")
    github_branch: str = os.getenv("GITHUB_BRANCH", "main").strip() or "main"
    github_token: str = _secret("GITHUB_TOKEN")
    bug_fixed_channel_id: int = int(os.getenv("BUG_FIXED_CHANNEL_ID", "0") or 0)
    spark_suggestion_channel_ids: tuple[int, ...] = _id_list("SPARK_SUGGESTION_CHANNEL_IDS")
    spark_report_channel_id: int = int(os.getenv("SPARK_REPORT_CHANNEL_ID", "0") or 0)
    spark_interval_hours: float = float(os.getenv("SPARK_INTERVAL_HOURS", "24"))
    spark_top_n: int = int(os.getenv("SPARK_TOP_N", "3"))
    spark_min_score: float = float(os.getenv("SPARK_MIN_SCORE", "60"))
    spark_auto_notify: bool = os.getenv("SPARK_AUTO_NOTIFY", "false").strip().lower() in ("1", "true", "yes", "on")
    spark_group_threshold: float = float(os.getenv("SPARK_GROUP_THRESHOLD", "0.4"))
    spark_llm_model: str = os.getenv("SPARK_LLM_MODEL", "").strip()
    allowed_origins: list[str] | None = None

    def __post_init__(self):
        if not self.discord_bot_token:
            raise RuntimeError("DISCORD_BOT_TOKEN is missing. Copy .env.example to .env and add your bot token.")
        try:
            is_loopback = ipaddress.ip_address(self.api_host).is_loopback
        except ValueError:
            is_loopback = self.api_host.lower() == "localhost"
        if not is_loopback and not self.api_token:
            raise RuntimeError("BUG_API_TOKEN is required when API_HOST is not loopback. Keep API_HOST=127.0.0.1 for local-only use.")
        if not (1 <= self.api_port <= 65535):
            raise RuntimeError("API_PORT must be between 1 and 65535.")
        if self.github_repository and not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", self.github_repository):
            raise RuntimeError("GITHUB_REPOSITORY must use owner/repository format.")
        origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
        object.__setattr__(self, "allowed_origins", [origin.strip() for origin in origins.split(",") if origin.strip()])


settings = Settings()
