"""Rubka-compatible synchronous API import path."""
from .sync import Bot, SyncInlineMessage, SyncMessage

Robot = Bot
Message = SyncMessage
InlineMessage = SyncInlineMessage

__all__ = ["Robot", "Bot", "Message", "InlineMessage"]
