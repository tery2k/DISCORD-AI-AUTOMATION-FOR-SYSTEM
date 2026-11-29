"""Optional local copies of attachments, because Discord CDN links expire or get deleted."""
from __future__ import annotations

import logging
import os
import re
import urllib.request
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from .repository import Repository

log = logging.getLogger(__name__)
DISCORD_CDN_SUFFIXES = (".discordapp.com", ".discordapp.net")
SAFE_INLINE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}


def is_discord_cdn_url(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and host.endswith(DISCORD_CDN_SUFFIXES)


class AttachmentStore:
    def __init__(self, repo: Repository, directory: str | Path, *, enabled: bool = True,
                 max_bytes: int = 25 * 1024 * 1024, timeout: float = 20.0,
                 url_allowed: Callable[[str], bool] = is_discord_cdn_url):
        self.repo = repo
        self.directory = Path(directory)
        self.enabled = enabled
        self.max_bytes = max_bytes
        self.timeout = timeout
        self.url_allowed = url_allowed

    def _target(self, row: dict) -> Path:
        suffix = Path(row["filename"] or "").suffix
        ext = suffix if re.fullmatch(r"\.[A-Za-z0-9]{1,8}", suffix) else ""
        root = self.directory.resolve()
        target = (root / str(row["report_id"]) / f"{row['id']}{ext}").resolve()
        if root not in target.parents:               # never write outside the store
            raise ValueError("unsafe attachment path")
        return target

    def download(self, attachment_id: int) -> str:
        """Fetch one attachment. Never raises; the outcome is recorded on the row. Returns the new status."""
        if not self.enabled:
            return "disabled"
        row = self.repo.get_attachment_row(attachment_id)
        if row is None or row["status"] != "available" or not row["url"]:
            return "skipped"
        if row["download_status"] == "stored" and row["local_path"] and Path(row["local_path"]).exists():
            return "stored"
        if not self.url_allowed(row["url"]):
            self.repo.record_download(attachment_id, status="skipped", error="URL host not allowed")
            return "skipped"
        if row["size_bytes"] and row["size_bytes"] > self.max_bytes:
            self.repo.record_download(attachment_id, status="skipped", error="file larger than limit")
            return "skipped"
        tmp = None
        try:
            target = self._target(row)
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(target.suffix + ".part")
            req = urllib.request.Request(row["url"], headers={"User-Agent": "PixelAgencyBot/1.0"})
            total = 0
            with urllib.request.urlopen(req, timeout=self.timeout) as resp, open(tmp, "wb") as out:
                declared = resp.headers.get("Content-Length")
                if declared and declared.isdigit() and int(declared) > self.max_bytes:
                    raise _TooLarge()
                while chunk := resp.read(64 * 1024):
                    total += len(chunk)
                    if total > self.max_bytes:
                        raise _TooLarge()
                    out.write(chunk)
            os.replace(tmp, target)
            self.repo.record_download(attachment_id, status="stored", local_path=str(target))
            return "stored"
        except _TooLarge:
            self._cleanup(tmp)
            self.repo.record_download(attachment_id, status="skipped", error="file larger than limit")
            return "skipped"
        except Exception as exc:  # noqa: BLE001 - network/disk errors must not break intake
            self._cleanup(tmp)
            log.warning("Attachment %s download failed: %s", attachment_id, exc)
            self.repo.record_download(attachment_id, status="failed", error=str(exc))
            return "failed"

    @staticmethod
    def _cleanup(tmp: Path | None) -> None:
        try:
            if tmp and tmp.exists():
                tmp.unlink()
        except OSError:
            pass

    def download_many(self, ids: list[int]) -> None:
        for attachment_id in ids:
            self.download(attachment_id)

    def retry_pending(self) -> None:
        self.download_many(self.repo.pending_downloads())


class _TooLarge(Exception):
    pass
