"""Typed, lightweight message context objects."""
from __future__ import annotations

from typing import Any


class Message:
    """A normalized view of a Rubika message update."""

    __slots__ = (
        "bot", "raw_data", "chat_id", "message_id", "sender_id",
        "text", "args", "type", "file", "aux_data",
    )

    def __init__(self, bot: Any, update: dict[str, Any]) -> None:
        self.bot = bot
        self.type = str(update.get("type", ""))
        raw = update.get("new_message") or update.get("updated_message") or update
        self.raw_data = raw
        self.chat_id = str(update.get("chat_id") or raw.get("chat_id") or "")
        self.message_id = str(raw.get("message_id") or "")
        self.sender_id = str(raw.get("sender_id") or "")
        self.text = str(raw.get("text") or "")
        self.args: list[str] = []
        self.file = raw.get("file")
        self.aux_data = raw.get("aux_data")

    async def reply(self, text: str, **options: Any) -> dict[str, Any]:
        if not self.chat_id:
            raise ValueError("Cannot reply: this update has no chat_id")
        return await self.bot.send_message(
            self.chat_id, text, reply_to_message_id=self.message_id, **options
        )

    async def edit(self, text: str, **options: Any) -> dict[str, Any]:
        if not self.chat_id or not self.message_id:
            raise ValueError("Cannot edit: message context is missing chat_id or message_id")
        return await self.bot.edit_message_text(
            self.chat_id, self.message_id, text, **options
        )

    async def delete(self) -> dict[str, Any]:
        if not self.chat_id or not self.message_id:
            raise ValueError("Cannot delete: message context is missing chat_id or message_id")
        return await self.bot.delete_message(self.chat_id, self.message_id)

    def __repr__(self) -> str:
        return (
            f"Message(chat_id={self.chat_id!r}, message_id={self.message_id!r}, "
            f"sender_id={self.sender_id!r}, text={self.text[:40]!r})"
        )
