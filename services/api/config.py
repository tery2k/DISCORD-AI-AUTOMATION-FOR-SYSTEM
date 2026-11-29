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
    # Optional stronger model used ONLY for the patch-repair step (generate -> execute -> debug). Empty = use LLM_MODEL.
    llm_repair_model: str = os.getenv("LLM_REPAIR_MODEL", "").strip()
    # Optional strong model for the heavy reasoning stages (repository research + final diagnosis). The cheap stages
    # (problem understanding, file picking) keep using LLM_MODEL. Empty = use LLM_MODEL everywhere.
    llm_strong_model: str = os.getenv("LLM_STRONG_MODEL", "").strip()
    # AI research stage: searches the real code (several search/read steps) to check whether the reported feature exists.
    research_enabled: bool = os.getenv("RESEARCH_ENABLED", "true").strip().lower() in ("1", "true", "yes", "on")
    research_max_steps: int = int(os.getenv("RESEARCH_MAX_STEPS", "6"))
    # Local git clone to search with `git grep` (best). Empty = PATCH_VERIFY_REPO_PATH, else GitHub code search.
    research_repo_path: str = os.getenv("RESEARCH_REPO_PATH", "").strip()
    # Code Investigation (Debugger): read-only look at the connected GitHub repo for likely causes of ONE bug report.
    investigation_max_steps: int = int(os.getenv("INVESTIGATION_MAX_STEPS", "8"))
    # Start an investigation automatically the first time a report is opened in the dashboard (once per report).
    investigation_auto_on_select: bool = os.getenv("INVESTIGATION_AUTO_ON_SELECT", "true").strip().lower() in ("1", "true", "yes", "on")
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
    # Patch verification loop (generate -> execute -> debug). Off by default: it runs YOUR test command.
    patch_verify_enabled: bool = os.getenv("PATCH_VERIFY_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on")
    patch_verify_repo_path: str = os.getenv("PATCH_VERIFY_REPO_PATH", "").strip()
    patch_verify_command: str = os.getenv("PATCH_VERIFY_COMMAND", "").strip()
    patch_verify_max_rounds: int = int(os.getenv("PATCH_VERIFY_MAX_ROUNDS", "3"))
    patch_verify_timeout: float = float(os.getenv("PATCH_VERIFY_TIMEOUT", "180"))
    patch_verify_docker_image: str = os.getenv("PATCH_VERIFY_DOCKER_IMAGE", "").strip()
    patch_git_commit: bool = os.getenv("PATCH_GIT_COMMIT", "true").strip().lower() in ("1", "true", "yes", "on")
    patch_git_branch_prefix: str = os.getenv("PATCH_GIT_BRANCH_PREFIX", "ai/bug-").strip()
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
        if not (1 <= self.research_max_steps <= 12):
            raise RuntimeError("RESEARCH_MAX_STEPS must be between 1 and 12.")
        if not (1 <= self.investigation_max_steps <= 15):
            raise RuntimeError("INVESTIGATION_MAX_STEPS must be between 1 and 15.")
        if not (1 <= self.patch_verify_max_rounds <= 10):
            raise RuntimeError("PATCH_VERIFY_MAX_ROUNDS must be between 1 and 10.")
        if self.patch_verify_timeout <= 0:
            raise RuntimeError("PATCH_VERIFY_TIMEOUT must be greater than 0 seconds.")
        if not re.fullmatch(r"[A-Za-z0-9._/-]+", self.patch_git_branch_prefix or "ai/bug-") or ".." in self.patch_git_branch_prefix:
            raise RuntimeError("PATCH_GIT_BRANCH_PREFIX may only contain letters, digits, '.', '_', '-' and '/'.")
        origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
        object.__setattr__(self, "allowed_origins", [origin.strip() for origin in origins.split(",") if origin.strip()])


settings = Settings()
