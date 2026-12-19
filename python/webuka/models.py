"""Typed, lightweight message context objects."""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any

from .errors import ProtocolError


@dataclass(slots=True)
class JoinResult:
    """Partial result for a membership check across multiple chats."""

    joined: list[str]
    not_joined: list[str]

    @property
    def all_joined(self) -> bool:
        return not self.not_joined


def _member_payload(response: Any) -> dict[str, Any] | None:
    if not isinstance(response, dict):
        return None
    data = response.get("data", response)
    if not isinstance(data, dict):
        return None
    member = data.get("chat_member") or data.get("member")
    return member if isinstance(member, dict) and member else None


def _member_status(member: dict[str, Any] | None) -> str:
    if not member:
        return ""
    status = member.get("status") or member.get("member_status")
    if not isinstance(status, str):
        return ""
    return "".join(character for character in status.casefold() if character.isalnum())


def _is_active_member(member: dict[str, Any] | None) -> bool:
    if not member:
        return False
    explicit = member.get("is_member")
    if isinstance(explicit, bool):
        return explicit
    # Unknown or absent status is not proof of membership: fail closed.
    return _member_status(member) in {
        "member", "admin", "administrator", "creator", "owner",
        "joined", "active", "restricted",
    }


class Message:
    """A normalized view of a Rubika message update."""

    __slots__ = (
        "bot", "raw_data", "chat_id", "message_id", "sender_id",
        "text", "args", "type", "file", "aux_data", "chat_type",
    )

    def __init__(self, bot: Any, update: dict[str, Any]) -> None:
        if not isinstance(update, dict):
            raise ProtocolError("message update must be an object")
        self.bot = bot
        self.type = str(update.get("type", ""))
        raw = update.get("new_message") or update.get("updated_message") or update
        if not isinstance(raw, dict):
            raise ProtocolError("message payload must be an object")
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
    def _media_kind(self) -> str:
        file_data = self.file if isinstance(self.file, dict) else {}
        value = (
            file_data.get("type")
            or file_data.get("file_type")
            or self.raw_data.get("media_type")
            or ""
        )
        return "".join(character for character in str(value).casefold() if character.isalnum())

    @property
    def is_photo(self) -> bool:
        return self.raw_data.get("image") is not None or self.raw_data.get("photo") is not None or self._media_kind in {"image", "photo"}

    @property
    def is_video(self) -> bool:
        return self.raw_data.get("video") is not None or self._media_kind == "video"

    @property
    def is_audio(self) -> bool:
        return (
            self.raw_data.get("audio") is not None
            or self.is_music
            or self.is_voice
            or self._media_kind in {"audio", "sound"}
        )

    @property
    def is_music(self) -> bool:
        return self.raw_data.get("music") is not None or self._media_kind == "music"

    @property
    def is_voice(self) -> bool:
        return self.raw_data.get("voice") is not None or self._media_kind in {"voice", "voicemessage"}

    @property
    def is_document(self) -> bool:
        return (
            self.raw_data.get("document") is not None
            or self.raw_data.get("file") is not None and self._media_kind in {"file", "document"}
        )

    @property
    def is_gif(self) -> bool:
        return self.raw_data.get("gif") is not None or self.raw_data.get("mini_gif") is not None or self._media_kind in {"gif", "minigif"}

    @property
    def is_media(self) -> bool:
        return any((
            self.has_file, self.is_photo, self.is_video, self.is_audio,
            self.is_gif, self.is_sticker,
        ))

    @property
    def has_media(self) -> bool:
        return self.is_media

    @property
    def has_any_media(self) -> bool:
        return self.is_media

    @property
    def is_live_location(self) -> bool:
        return self.raw_data.get("live_location") is not None

    @property
    def is_edited(self) -> bool:
        update_type = self.type.casefold().replace("_", "")
        return bool(self.raw_data.get("is_edited")) or update_type in {
            "updatedmessage", "editedmessage", "messageedited",
        }

    @property
    def has_buttons(self) -> bool:
        if self.raw_data.get("inline_keypad") or self.raw_data.get("chat_keypad"):
            return True
        if isinstance(self.aux_data, dict):
            return bool(self.aux_data.get("button_id"))
        return bool(getattr(self.aux_data, "button_id", None))

    @property
    def has_link(self) -> bool:
        return bool(re.search(r"(?:https?://|www\\.)\\S+", self.text, flags=re.IGNORECASE))

    @property
    def is_formatted(self) -> bool:
        metadata = self.raw_data.get("metadata") or self.raw_data.get("meta_data")
        return isinstance(metadata, (dict, list)) and bool(metadata)

    @property
    def forwarded_from(self) -> Any:
        return self.raw_data.get("forwarded_from")

    @property
    def reply_to_message_id(self) -> str | None:
        value = self.raw_data.get("reply_to_message_id")
        return str(value) if value is not None else None

    @property
    def sender_type(self) -> Any:
        return self.raw_data.get("sender_type")

    @property
    def metadata(self) -> Any:
        return self.raw_data.get("metadata", self.raw_data.get("meta_data"))

    @property
    def poll(self) -> Any:
        return self.raw_data.get("poll")

    @property
    def location(self) -> Any:
        return self.raw_data.get("location")

    @property
    def live_location(self) -> Any:
        return self.raw_data.get("live_location")

    @property
    def contact_message(self) -> Any:
        return self.raw_data.get("contact_message", self.raw_data.get("contact"))

    @property
    def sticker(self) -> Any:
        return self.raw_data.get("sticker")

    @property
    def is_sticker(self) -> bool:
        return self.raw_data.get("sticker") is not None or self._media_kind == "sticker"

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

    async def is_member(
        self, chat_id: str | list[str] | None = None, user_id: str | None = None
    ) -> bool | JoinResult:
        """Check membership in one chat or a bounded list of chats."""
        target_chats = [self.chat_id] if chat_id is None else (
            [chat_id] if isinstance(chat_id, str) else list(chat_id)
        )
        target_user = user_id or self.sender_id
        if not target_chats or any(not isinstance(item, str) or not item for item in target_chats):
            raise ValueError("chat_id must be a non-empty string or list of chat IDs")
        if len(target_chats) > 64:
            raise ValueError("membership checks are limited to 64 chats per call")
        if not target_user:
            raise ValueError("user_id is required when the message has no sender_id")

        joined: list[str] = []
        not_joined: list[str] = []
        concurrency = min(16, max(1, int(getattr(self.bot, "max_concurrent_requests", 16))))
        for start in range(0, len(target_chats), concurrency):
            batch = target_chats[start:start + concurrency]
            responses = await asyncio.gather(*(
                self.bot.get_chat_member(chat_id=target_chat, user_id=target_user)
                for target_chat in batch
            ))
            for target_chat, response in zip(batch, responses):
                (joined if _is_active_member(_member_payload(response)) else not_joined).append(target_chat)

        if not not_joined:
            return True
        if not joined:
            return False
        return JoinResult(joined=joined, not_joined=not_joined)

    async def is_admin(
        self, chat_id: str | None = None, user_id: str | None = None
    ) -> bool:
        target_chat = chat_id or self.chat_id
        target_user = user_id or self.sender_id
        if not target_chat or not target_user:
            raise ValueError("chat_id and user_id are required for an admin check")
        member = await self.bot.get_chat_member(
            chat_id=target_chat,
            user_id=target_user,
        )
        payload = _member_payload(member)
        status = _member_status(payload)
        return status in {"admin", "administrator", "creator", "owner"}

    async def is_creator(
        self, chat_id: str | None = None, user_id: str | None = None
    ) -> bool:
        target_chat = chat_id or self.chat_id
        target_user = user_id or self.sender_id
        if not target_chat or not target_user:
            raise ValueError("chat_id and user_id are required for a creator check")
        member = await self.bot.get_chat_member(
            chat_id=target_chat,
            user_id=target_user,
        )
        payload = _member_payload(member)
        status = _member_status(payload)
        return status in {"creator", "owner"}

    async def is_join(
        self, chat_id: str | list[str] | None = None, user_id: str | None = None
    ) -> bool | JoinResult:
        return await self.is_member(chat_id=chat_id, user_id=user_id)

    async def check_join(
        self, chat_id: str | list[str] | None = None, user_id: str | None = None
    ) -> bool | JoinResult:
        return await self.is_member(chat_id=chat_id, user_id=user_id)

    @property
    async def author_info(self) -> dict[str, Any]:
        if not self.sender_id:
            return {}
        return await self.bot.get_chat(self.sender_id)

    @property
    async def author_name(self) -> str:
        if not self.sender_id:
            return ""
        result = await self.bot.get_name(chat_id=self.sender_id)
        data = result.get("data", result) if isinstance(result, dict) else result
        if isinstance(data, str):
            return data
        if not isinstance(data, dict):
            return ""
        full_name = " ".join(
            part for part in (str(data.get("first_name") or "").strip(),
                              str(data.get("last_name") or "").strip()) if part
        )
        return full_name or str(data.get("name") or data.get("title") or "")

    @property
    async def name(self) -> str:
        return await self.author_name

    @property
    async def username(self) -> str:
        if not self.sender_id:
            return ""
        result = await self.bot.get_username(chat_id=self.sender_id)
        data = result.get("data", result) if isinstance(result, dict) else result
        if isinstance(data, str):
            return data
        if isinstance(data, dict):
            return str(data.get("username") or "")
        return ""

    async def copy_message(
        self, to_chat_id: str, message_id: str | None = None, **params: Any
    ) -> dict[str, Any]:
        if not self.chat_id or not (message_id or self.message_id) or not to_chat_id:
            raise ValueError("Cannot copy: source chat_id, message_id and target chat_id are required")
        return await self.bot.api.copy_message(
            from_chat_id=self.chat_id,
            message_id=message_id or self.message_id,
            to_chat_id=to_chat_id,
            **params,
        )

    copy = copy_message

    async def forward(self, to_chat_id: str, **params: Any) -> dict[str, Any]:
        if not self.chat_id or not self.message_id or not to_chat_id:
            raise ValueError("Cannot forward: source chat_id, message_id and target chat_id are required")
        return await self.bot.forward_message(
            self.chat_id, self.message_id, to_chat_id, **params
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


class InlineMessage:
    """Callback/inline interaction context received from a Rubika update."""

    __slots__ = (
        "bot", "raw_data", "chat_id", "message_id", "sender_id",
        "text", "file", "location", "aux_data", "button_id",
    )

    def __init__(self, bot: Any, raw_data: dict[str, Any]) -> None:
        if not isinstance(raw_data, dict):
            raise ProtocolError("inline message payload must be an object")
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
