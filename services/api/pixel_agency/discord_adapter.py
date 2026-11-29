"""Converts discord.py objects (or raw gateway payload dicts) into plain intake models.

Deliberately duck-typed and free of `import discord`, so it is unit-testable without the library
and tolerant of missing fields (deleted users, absent attachment data, etc.).
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Optional

from .models import AttachmentInput, ReplyInput, ReportInput


def iso(value: Any) -> Optional[str]:
    """Datetime (or ISO string) -> UTC ISO-8601 with milliseconds, the format stored in the DB."""
    if value is None or value == "":
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _str(value: Any) -> str:
    return "" if value is None else str(value)


def _int_or_none(value: Any) -> Optional[int]:
    try:
        return None if value is None else int(value)
    except (TypeError, ValueError):
        return None


def _fallback_id(seed: str, index: int) -> str:
    return "noid-" + hashlib.sha1(f"{seed}:{index}".encode()).hexdigest()[:12]


def attachment_from_obj(att: Any, index: int = 0, seed: str = "") -> AttachmentInput:
    raw_id = _str(getattr(att, "id", ""))
    return AttachmentInput(
        discord_id=raw_id or _fallback_id(seed + _str(getattr(att, "url", "")), index),
        filename=_str(getattr(att, "filename", "")), url=_str(getattr(att, "url", "")),
        proxy_url=_str(getattr(att, "proxy_url", "")), content_type=_str(getattr(att, "content_type", "")),
        size=_int_or_none(getattr(att, "size", None)), width=_int_or_none(getattr(att, "width", None)),
        height=_int_or_none(getattr(att, "height", None)),
    )


def attachment_from_dict(data: dict, index: int = 0, seed: str = "") -> AttachmentInput:
    raw_id = _str(data.get("id"))
    return AttachmentInput(
        discord_id=raw_id or _fallback_id(seed + _str(data.get("url")), index),
        filename=_str(data.get("filename")), url=_str(data.get("url")), proxy_url=_str(data.get("proxy_url")),
        content_type=_str(data.get("content_type")), size=_int_or_none(data.get("size")),
        width=_int_or_none(data.get("width")), height=_int_or_none(data.get("height")),
    )


def attachments_from_message(message: Any) -> list[AttachmentInput]:
    out: list[AttachmentInput] = []
    for i, att in enumerate(getattr(message, "attachments", None) or []):
        try:
            out.append(attachment_from_obj(att, i, _str(getattr(message, "id", ""))))
        except Exception:  # noqa: BLE001 - a malformed attachment is recorded as "missing", not fatal
            out.append(AttachmentInput(discord_id=_fallback_id(_str(getattr(message, "id", "")), i),
                                       filename="(unreadable attachment)"))
    return out


def edit_from_payload_data(data: dict) -> tuple[Optional[str], Optional[list[AttachmentInput]], Optional[str]]:
    """(content, attachments, edited_at) from a raw MESSAGE_UPDATE dict. Missing keys -> None (= unchanged)."""
    mid = _str(data.get("id"))
    content = data.get("content") if "content" in data else None
    attachments = None
    if "attachments" in data and isinstance(data["attachments"], list):
        attachments = [attachment_from_dict(a, i, mid) for i, a in enumerate(data["attachments"])
                       if isinstance(a, dict)]
    return content, attachments, iso(data.get("edited_timestamp"))


def _name(user: Any) -> str:
    return _str(getattr(user, "display_name", None) or getattr(user, "name", None))


def _jump(message: Any, guild_id: str, channel_id: str) -> str:
    return _str(getattr(message, "jump_url", "")) or f"https://discord.com/channels/{guild_id or '@me'}/{channel_id}/{message.id}"


def report_from_forum_post(thread: Any, starter: Any = None) -> ReportInput:
    """Forum post -> report. `starter` may be None when Discord has not made the first message available yet."""
    guild_id = _str(getattr(getattr(thread, "guild", None), "id", "") or getattr(thread, "guild_id", ""))
    thread_id = _str(thread.id)
    applied_tags = getattr(thread, "applied_tags", None) or []
    platform_tags = []
    canonical = {"ios": "iOS", "android": "Android", "web": "Web"}
    for tag in applied_tags:
        name = str(getattr(tag, "name", tag)).strip()
        if not name:
            continue
        normalized = canonical.get(name.casefold(), name)
        if normalized not in platform_tags:
            platform_tags.append(normalized)
    base = dict(message_id=thread_id, thread_id=thread_id, channel_id=_str(thread.parent_id), guild_id=guild_id,
                title=_str(getattr(thread, "name", "")) or "Untitled report", source_kind="forum_post",
                platform_tags=platform_tags)
    if starter is None:
        owner = getattr(thread, "owner", None)
        return ReportInput(
            author_id=_str(getattr(thread, "owner_id", "")), author_name=_name(owner) if owner else "",
            description="", created_at=iso(getattr(thread, "created_at", None)) or _now_iso(),
            message_url=f"https://discord.com/channels/{guild_id or '@me'}/{thread_id}",
            starter_complete=False, attachments=[], **base)
    author = starter.author
    return ReportInput(
        author_id=_str(getattr(author, "id", "")), author_name=_name(author), description=_str(starter.content),
        created_at=iso(starter.created_at) or _now_iso(), edited_at=iso(getattr(starter, "edited_at", None)),
        message_url=_jump(starter, guild_id, thread_id), attachments=attachments_from_message(starter), **base)


def report_from_channel_message(message: Any) -> ReportInput:
    """Top-level message in a plain text channel -> report."""
    author = message.author
    content = _str(message.content)
    first_line = next((ln.strip() for ln in content.splitlines() if ln.strip()), "")
    title = (first_line[:97] + "…") if len(first_line) > 100 else first_line
    guild_id = _str(getattr(getattr(message, "guild", None), "id", ""))
    channel_id = _str(message.channel.id)
    thread = getattr(message, "thread", None)
    return ReportInput(
        message_id=_str(message.id), channel_id=channel_id, guild_id=guild_id,
        thread_id=_str(thread.id) if thread is not None else None, author_id=_str(getattr(author, "id", "")),
        author_name=_name(author), title=title or f"Bug report from {_name(author) or 'unknown'}",
        description=content, created_at=iso(message.created_at) or _now_iso(),
        edited_at=iso(getattr(message, "edited_at", None)), message_url=_jump(message, guild_id, channel_id),
        source_kind="channel_message", attachments=attachments_from_message(message))


def reply_from_message(message: Any) -> ReplyInput:
    author = message.author
    ref = getattr(message, "reference", None)
    guild_id = _str(getattr(getattr(message, "guild", None), "id", ""))
    thread_id = _str(message.channel.id)
    return ReplyInput(
        message_id=_str(message.id), thread_id=thread_id, author_id=_str(getattr(author, "id", "")),
        author_name=_name(author), author_is_bot=bool(getattr(author, "bot", False)),
        content=_str(message.content), message_url=_jump(message, guild_id, thread_id),
        reply_to_message_id=_str(getattr(ref, "message_id", None)) or None,
        created_at=iso(message.created_at) or _now_iso(), edited_at=iso(getattr(message, "edited_at", None)),
        attachments=attachments_from_message(message))
