"""Decides what an incoming Discord message means for intake. Pure function, no discord import."""
from __future__ import annotations

from typing import Any, Optional

FORUM_STARTER = "forum_starter"
THREAD_REPLY = "thread_reply"
CHANNEL_REPORT = "channel_report"
IGNORE = "ignore"

_USER_MESSAGE_TYPES = {0, 19}      # MessageType.default, MessageType.reply


def is_user_message(message: Any) -> bool:
    t = getattr(message, "type", 0)
    return getattr(t, "value", t) in _USER_MESSAGE_TYPES


def classify_message(message: Any, *, channel_id: str, mode: str, own_user_id: Optional[int]) -> str:
    """`mode` is "forum" or "text" (the type of the designated channel, resolved at startup)."""
    author = getattr(message, "author", None)
    if own_user_id is not None and getattr(author, "id", None) == own_user_id:
        return IGNORE
    if not is_user_message(message):
        return IGNORE
    ch = message.channel
    parent_id = getattr(ch, "parent_id", None)
    if parent_id is not None:                                  # message is inside a thread
        if str(parent_id) != channel_id:
            return IGNORE
        if mode == "forum" and message.id == ch.id:
            return FORUM_STARTER
        return THREAD_REPLY
    if mode == "text" and str(ch.id) == channel_id:
        return IGNORE if getattr(author, "bot", False) else CHANNEL_REPORT
    return IGNORE
