"""Plain data objects exchanged between the Discord layer, intake service and repository."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class AttachmentInput:
    discord_id: str
    filename: str = ""
    url: str = ""
    proxy_url: str = ""
    content_type: str = ""
    size: Optional[int] = None
    width: Optional[int] = None
    height: Optional[int] = None


@dataclass
class ReportInput:
    message_id: str
    channel_id: str
    author_id: str
    author_name: str
    title: str
    description: str
    created_at: str
    guild_id: str = ""
    thread_id: Optional[str] = None
    message_url: str = ""
    edited_at: Optional[str] = None
    source_kind: str = "forum_post"
    starter_complete: bool = True
    attachments: Optional[list[AttachmentInput]] = field(default_factory=list)
    platform_tags: list[str] = field(default_factory=list)


@dataclass
class ReplyInput:
    message_id: str
    thread_id: str
    author_id: str
    author_name: str
    content: str
    created_at: str
    author_is_bot: bool = False
    message_url: str = ""
    reply_to_message_id: Optional[str] = None
    edited_at: Optional[str] = None
    attachments: Optional[list[AttachmentInput]] = field(default_factory=list)


@dataclass
class IntakeResult:
    """Outcome of one intake operation. `events` are published only after the DB commit."""
    report_id: Optional[int] = None
    reply_id: Optional[int] = None
    created: bool = False
    changed: list[str] = field(default_factory=list)
    skipped: str = ""                       # e.g. "no_report", "unknown_message", "already_deleted"
    new_attachment_ids: list[int] = field(default_factory=list)
    events: list[tuple[str, dict]] = field(default_factory=list)

    @property
    def touched(self) -> bool:
        return self.created or bool(self.changed)
