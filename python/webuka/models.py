"""Typed, lightweight message context objects."""
from __future__ import annotations

from typing import Any


class Message:
    """A normalized view of a Rubika message update."""

    __slots__ = (
        "bot", "raw_data", "chat_id", "message_id", "sender_id",
        "text", "args", "type", "file", "aux_data", "chat_type",
    )

    def __init__(self, bot: Any, update: dict[str, Any]) -> None:
        self.bot = bot
        self.type = str(update.get("type", ""))
        raw = update.get("new_message") or update.get("updated_message") or update
        self.raw_data = raw
        self.chat_id = str(update.get("chat_id") or raw.get("chat_id") or "")
        self.chat_type = str(raw.get("chat_type") or update.get("chat_type") or "")
        self.message_id = str(raw.get("message_id") or "")
        self.sender_id = str(raw.get("sender_id") or "")
        self.text = str(raw.get("text") or "")
        self.args: list[str] = (
            self.text.lstrip()[1:].split()[1:]
            if self.text.lstrip().startswith("/") and len(self.text.lstrip().split()) > 1
            else []
        )
        self.file = raw.get("file")
        self.aux_data = raw.get("aux_data")

    @property
    def is_text(self) -> bool:
        return bool(self.text)

    @property
    def is_command(self) -> bool:
        return self.text.lstrip().startswith("/")

    @property
    def is_reply(self) -> bool:
        return bool(self.raw_data.get("reply_to_message_id") or self.raw_data.get("reply_to_message"))

    @property
    def is_forwarded(self) -> bool:
        return bool(self.raw_data.get("forwarded_from"))

    @property
    def has_file(self) -> bool:
        return self.file is not None

    @property
    def is_media(self) -> bool:
        return any(self.raw_data.get(key) for key in ("file", "sticker", "music", "video", "voice", "image"))

    @property
    def is_sticker(self) -> bool:
        file_data = self.file if isinstance(self.file, dict) else {}
        return bool(self.raw_data.get("sticker") or file_data.get("type") == "Sticker")

    @property
    def is_poll(self) -> bool:
        return self.raw_data.get("poll") is not None

    @property
    def is_contact(self) -> bool:
        return self.raw_data.get("contact") is not None or self.raw_data.get("contact_message") is not None

    @property
    def is_location(self) -> bool:
        return self.raw_data.get("location") is not None

    @property
    def is_group(self) -> bool:
        return self.chat_type.casefold() == "group"

    @property
    def is_private(self) -> bool:
        return self.chat_type.casefold() in {"user", "private", "privatechat"}

    @property
    def is_channel(self) -> bool:
        return self.chat_type.casefold() == "channel"

    async def reply(self, text: str, **options: Any) -> dict[str, Any]:
        if not self.chat_id:
            raise ValueError("Cannot reply: this update has no chat_id")
        if self.message_id:
            options.setdefault("reply_to_message_id", self.message_id)
        return await self.bot.send_message(self.chat_id, text, **options)

    answer = reply

    async def _reply_with(self, method_name: str, *args: Any, **options: Any) -> dict[str, Any]:
        if not self.chat_id:
            raise ValueError("Cannot reply: this update has no chat_id")
        if self.message_id:
            options.setdefault("reply_to_message_id", self.message_id)
        method = getattr(self.bot, method_name, None)
        if not callable(method):
            raise TypeError(f"Bot does not provide {method_name}()")
        return await method(self.chat_id, *args, **options)

    async def reply_poll(self, question: str, options: list[str], **params: Any) -> dict[str, Any]:
        return await self._reply_with("send_poll", question, options, **params)

    async def reply_file(self, file_id: str, **params: Any) -> dict[str, Any]:
        return await self._reply_with("send_file", file_id, **params)

    async def reply_document(self, path: str, **params: Any) -> dict[str, Any]:
        return await self._reply_with("send_document", path, **params)

    async def reply_image(self, path: str, **params: Any) -> dict[str, Any]:
        return await self._reply_with("send_image", path, **params)

    reply_photo = reply_image

    async def reply_video(self, path: str, **params: Any) -> dict[str, Any]:
        return await self._reply_with("send_video", path, **params)

    async def reply_music(self, path: str, **params: Any) -> dict[str, Any]:
        return await self._reply_with("send_music", path, **params)

    async def reply_voice(self, path: str, **params: Any) -> dict[str, Any]:
        return await self._reply_with("send_voice", path, **params)

    async def reply_gif(self, path: str, **params: Any) -> dict[str, Any]:
        return await self._reply_with("send_gif", path, **params)

    async def reply_sticker(self, sticker_id: str, **params: Any) -> dict[str, Any]:
        return await self._reply_with("send_sticker", sticker_id, **params)

    async def reply_location(self, latitude: float, longitude: float, **params: Any) -> dict[str, Any]:
        return await self._reply_with("send_location", latitude, longitude, **params)

    async def reply_contact(
        self, first_name: str, last_name: str, phone_number: str, **params: Any
    ) -> dict[str, Any]:
        return await self._reply_with(
            "send_contact", first_name, last_name, phone_number, **params
        )

    async def reply_keypad(self, text: str, chat_keypad: dict[str, Any], **params: Any) -> dict[str, Any]:
        return await self.reply(text, chat_keypad=chat_keypad, **params)

    async def reply_inline(self, text: str, inline_keypad: dict[str, Any], **params: Any) -> dict[str, Any]:
        return await self.reply(text, inline_keypad=inline_keypad, **params)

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


class InlineMessage:
    """Callback/inline interaction context received from a Rubika update."""

    __slots__ = (
        "bot", "raw_data", "chat_id", "message_id", "sender_id",
        "text", "file", "location", "aux_data", "button_id",
    )

    def __init__(self, bot: Any, raw_data: dict[str, Any]) -> None:
        self.bot = bot
        self.raw_data = raw_data
        self.chat_id = str(raw_data.get("chat_id") or "")
        self.message_id = str(raw_data.get("message_id") or "")
        self.sender_id = str(raw_data.get("sender_id") or "")
        self.text = str(raw_data.get("text") or "")
        self.file = raw_data.get("file")
        self.location = raw_data.get("location")
        self.aux_data = raw_data.get("aux_data")
        if isinstance(self.aux_data, dict):
            self.button_id = self.aux_data.get("button_id")
        else:
            self.button_id = getattr(self.aux_data, "button_id", None)

    async def reply(self, text: str, **options: Any) -> dict[str, Any]:
        if not self.chat_id:
            raise ValueError("Cannot reply to inline interaction: chat_id is missing")
        if self.message_id:
            options.setdefault("reply_to_message_id", self.message_id)
        return await self.bot.send_message(self.chat_id, text, **options)

    answer = reply

    def __repr__(self) -> str:
        return (
            f"InlineMessage(chat_id={self.chat_id!r}, message_id={self.message_id!r}, "
            f"button_id={self.button_id!r})"
        )
