"""Typed, lightweight message context objects."""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any

from .errors import ProtocolError


def _payload_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}



def _merge_update_context(payload: dict[str, Any], update: dict[str, Any] | None) -> dict[str, Any]:
    """Merge envelope defaults with event payload; payload fields always win."""
    if not isinstance(update, dict):
        return dict(payload)
    return {**update, **payload}

def _payload_str(data: dict[str, Any], key: str) -> str | None:
    value = data.get(key)
    return value if isinstance(value, str) else None


def _payload_int(data: dict[str, Any], key: str) -> int | None:
    value = data.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


@dataclass(slots=True, frozen=True)
class FileInfo:
    file_id: str | None = None
    file_name: str | None = None
    size: int | str | None = None
    mime_type: str | None = None
    media_type: str | None = None

    @classmethod
    def from_payload(cls, value: Any) -> FileInfo | None:
        data = _payload_dict(value)
        if not data:
            return None
        size = data.get("size", data.get("file_size"))
        if isinstance(size, bool) or not isinstance(size, (int, str)):
            size = None
        return cls(
            file_id=_payload_str(data, "file_id"),
            file_name=_payload_str(data, "file_name"),
            size=size,
            mime_type=_payload_str(data, "mime_type") or _payload_str(data, "mimeType"),
            media_type=_payload_str(data, "type"),
        )


@dataclass(slots=True, frozen=True)
class StickerInfo:
    sticker_id: str | None = None
    emoji_character: str | None = None
    file: FileInfo | None = None

    @classmethod
    def from_payload(cls, value: Any) -> StickerInfo | None:
        data = _payload_dict(value)
        if not data:
            return None
        return cls(
            sticker_id=_payload_str(data, "sticker_id"),
            emoji_character=_payload_str(data, "emoji_character"),
            file=FileInfo.from_payload(data.get("file")),
        )


@dataclass(slots=True, frozen=True)
class PollStatusInfo:
    state: str | None = None
    selection_index: int | None = None
    percent_vote_options: tuple[int, ...] = ()
    total_vote: int | None = None
    show_total_votes: bool | None = None

    @classmethod
    def from_payload(cls, value: Any) -> PollStatusInfo:
        data = _payload_dict(value)
        percentages = data.get("percent_vote_options", [])
        if not isinstance(percentages, list):
            percentages = []
        safe_percentages = tuple(
            item for item in percentages
            if isinstance(item, int) and not isinstance(item, bool)
        )
        show = data.get("show_total_votes")
        return cls(
            state=_payload_str(data, "state"),
            selection_index=_payload_int(data, "selection_index"),
            percent_vote_options=safe_percentages,
            total_vote=_payload_int(data, "total_vote"),
            show_total_votes=show if isinstance(show, bool) else None,
        )


@dataclass(slots=True, frozen=True)
class PollInfo:
    question: str | None = None
    options: tuple[str, ...] = ()
    poll_status: PollStatusInfo = PollStatusInfo()

    @classmethod
    def from_payload(cls, value: Any) -> PollInfo | None:
        data = _payload_dict(value)
        if not data:
            return None
        options = data.get("options", [])
        if not isinstance(options, list):
            options = []
        return cls(
            question=_payload_str(data, "question"),
            options=tuple(item for item in options if isinstance(item, str)),
            poll_status=PollStatusInfo.from_payload(data.get("poll_status")),
        )


@dataclass(slots=True, frozen=True)
class LocationInfo:
    latitude: str | None = None
    longitude: str | None = None

    @classmethod
    def from_payload(cls, value: Any) -> LocationInfo | None:
        data = _payload_dict(value)
        if not data:
            return None
        return cls(
            latitude=_payload_str(data, "latitude"),
            longitude=_payload_str(data, "longitude"),
        )


@dataclass(slots=True, frozen=True)
class LiveLocationInfo:
    start_time: str | None = None
    live_period: int | None = None
    current_location: LocationInfo | None = None
    user_id: str | None = None
    status: str | None = None
    last_update_time: str | None = None

    @classmethod
    def from_payload(cls, value: Any) -> LiveLocationInfo | None:
        data = _payload_dict(value)
        if not data:
            return None
        return cls(
            start_time=_payload_str(data, "start_time"),
            live_period=_payload_int(data, "live_period"),
            current_location=LocationInfo.from_payload(data.get("current_location")),
            user_id=_payload_str(data, "user_id"),
            status=_payload_str(data, "status"),
            last_update_time=_payload_str(data, "last_update_time"),
        )


@dataclass(slots=True, frozen=True)
class ContactInfo:
    phone_number: str | None = None
    first_name: str | None = None
    last_name: str | None = None

    @classmethod
    def from_payload(cls, value: Any) -> ContactInfo | None:
        data = _payload_dict(value)
        if not data:
            return None
        return cls(
            phone_number=_payload_str(data, "phone_number"),
            first_name=_payload_str(data, "first_name"),
            last_name=_payload_str(data, "last_name"),
        )


@dataclass(slots=True, frozen=True)
class ForwardedFromInfo:
    type_from: str | None = None
    message_id: str | None = None
    from_chat_id: str | None = None
    from_sender_id: str | None = None

    @classmethod
    def from_payload(cls, value: Any) -> ForwardedFromInfo | None:
        data = _payload_dict(value)
        if not data:
            return None
        return cls(
            type_from=_payload_str(data, "type_from"),
            message_id=_payload_str(data, "message_id"),
            from_chat_id=_payload_str(data, "from_chat_id"),
            from_sender_id=_payload_str(data, "from_sender_id"),
        )


@dataclass(slots=True, frozen=True)
class AuxDataInfo:
    start_id: str | None = None
    button_id: str | None = None

    @classmethod
    def from_payload(cls, value: Any) -> AuxDataInfo | None:
        data = _payload_dict(value)
        if not data:
            return None
        return cls(
            start_id=_payload_str(data, "start_id"),
            button_id=_payload_str(data, "button_id"),
        )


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
        "bot", "raw_data", "_update_data", "chat_id", "message_id", "sender_id",
        "text", "args", "type", "file", "aux_data", "chat_type",
    )

    def __init__(self, bot: Any, update: dict[str, Any]) -> None:
        if not isinstance(update, dict):
            raise ProtocolError("message update must be an object")
        self.bot = bot
        self.type = str(update.get("type", ""))
        if self.type == "NewMessage" and "new_message" in update:
            raw = update["new_message"]
        elif self.type == "UpdatedMessage" and "updated_message" in update:
            raw = update["updated_message"]
        elif "new_message" in update:
            raw = update["new_message"]
        elif "updated_message" in update:
            raw = update["updated_message"]
        else:
            raw = update
        if not isinstance(raw, dict):
            raise ProtocolError("message payload must be an object")
        self.raw_data = _merge_update_context(raw, update)
        self._update_data = update
        self.chat_id = str(raw.get("chat_id") or update.get("chat_id") or "")
        self.chat_type = str(raw.get("chat_type") or update.get("chat_type") or "")
        self.message_id = str(raw.get("message_id") or update.get("message_id") or "")
        self.sender_id = str(raw.get("sender_id") or update.get("sender_id") or "")
        self.text = str(raw.get("text") or update.get("text") or "")
        self.args: list[str] = (
            self.text.lstrip()[1:].split()[1:]
            if self.text.lstrip().startswith("/") and len(self.text.lstrip().split()) > 1
            else []
        )
        self.file = self.raw_data.get("file")
        self.aux_data = self.raw_data.get("aux_data")

    @property
    def session(self) -> dict[str, Any]:
        """Mutable per-chat session data, bounded and expired by the owning Webot."""
        if not self.chat_id:
            raise RuntimeError("message sessions require a non-empty chat_id")
        getter = getattr(self.bot, "_get_message_session", None)
        if not callable(getter):
            raise RuntimeError("message.session requires a Webot instance")
        return getter(self.chat_id)

    @property
    def object_guid(self) -> str:
        """Rubka-compatible alias for the chat identifier."""
        return self.chat_id

    @property
    def author_guid(self) -> str:
        """Rubka-compatible alias for the sender identifier."""
        return self.sender_id

    @property
    def is_user(self) -> bool:
        return self.is_private

    @property
    def is_live_location(self) -> bool:
        return self.live_location is not None

    @property
    def has_any_media(self) -> bool:
        return self.has_media

    @property
    def poll_data(self) -> dict[str, Any]:
        return self.poll if isinstance(self.poll, dict) else {}

    @property
    def poll_question(self) -> str:
        value = self.poll_data.get("question")
        return value if isinstance(value, str) else ""

    @property
    def poll_options(self) -> list[str]:
        value = self.poll_data.get("options", [])
        return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []

    @property
    def poll_status(self) -> dict[str, Any]:
        value = self.poll_data.get("poll_status")
        return value if isinstance(value, dict) else {}

    @property
    def poll_state(self) -> str | None:
        value = self.poll_status.get("state")
        return value if isinstance(value, str) else None

    @property
    def poll_selection_index(self) -> int | None:
        value = self.poll_status.get("selection_index")
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    @property
    def poll_percent_vote_options(self) -> list[int]:
        value = self.poll_status.get("percent_vote_options", [])
        return [item for item in value if isinstance(item, int) and not isinstance(item, bool)] if isinstance(value, list) else []

    @property
    def poll_total_vote(self) -> int | None:
        value = self.poll_status.get("total_vote")
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    @property
    def poll_show_total_votes(self) -> bool | None:
        value = self.poll_status.get("show_total_votes")
        return value if isinstance(value, bool) else None

    @property
    def is_mention(self) -> bool:
        return "MentionText" in self.meta_types or bool(re.search(r"@[A-Za-z0-9_]+", self.text))

    @property
    def meta_parts(self) -> list[dict[str, Any]]:
        parts = self.metadata.get("meta_data_parts", [])
        return [part for part in parts if isinstance(part, dict)] if isinstance(parts, list) else []

    @property
    def meta_link_positions(self) -> list[dict[str, Any]]:
        return [
            {
                "from": part.get("from_index"),
                "length": part.get("length"),
                "url": part.get("link_url"),
            }
            for part in self.meta_parts
            if part.get("type") == "Link"
        ]

    @property
    def is_text(self) -> bool:
        return bool(self.text)

    @property
    def is_command(self) -> bool:
        return self.text.lstrip().startswith("/")

    @property
    def is_reply(self) -> bool:
        return bool(self.reply_to_message_id or self.raw_data.get("reply_to_message"))

    @property
    def is_forwarded(self) -> bool:
        return self.forwarded_from is not None

    @property
    def has_file(self) -> bool:
        return isinstance(self.file, dict) and bool(self.file)

    @property
    def is_media(self) -> bool:
        return self.has_media

    @property
    def is_sticker(self) -> bool:
        file_data = self.file if isinstance(self.file, dict) else {}
        return bool(self.sticker or file_data.get("type") == "Sticker")

    @property
    def is_poll(self) -> bool:
        return self.poll is not None

    @property
    def is_contact(self) -> bool:
        return self.contact_message is not None

    @property
    def is_location(self) -> bool:
        return self.location is not None

    @property
    def is_group(self) -> bool:
        return self.chat_type.casefold() == "group"

    @property
    def is_private(self) -> bool:
        return self.chat_type.casefold() in {"user", "bot", "private", "privatechat"}

    @property
    def is_channel(self) -> bool:
        return self.chat_type.casefold() == "channel"

    @property
    def file_info(self) -> FileInfo | None:
        return FileInfo.from_payload(self.file)

    @property
    def sticker_info(self) -> StickerInfo | None:
        return StickerInfo.from_payload(self.sticker)

    @property
    def poll_info(self) -> PollInfo | None:
        return PollInfo.from_payload(self.poll)

    @property
    def location_info(self) -> LocationInfo | None:
        return LocationInfo.from_payload(self.location)

    @property
    def live_location_info(self) -> LiveLocationInfo | None:
        return LiveLocationInfo.from_payload(self.live_location)

    @property
    def contact_info(self) -> ContactInfo | None:
        return ContactInfo.from_payload(self.contact_message)

    @property
    def forwarded_from_info(self) -> ForwardedFromInfo | None:
        return ForwardedFromInfo.from_payload(self.forwarded_from)

    @property
    def aux_data_info(self) -> AuxDataInfo | None:
        return AuxDataInfo.from_payload(self.aux_data)

    @property
    def reply_to_message_id(self) -> str | None:
        value = self.raw_data.get("reply_to_message_id")
        return value if isinstance(value, str) and value else None

    @property
    def sticker(self) -> dict[str, Any] | None:
        value = self.raw_data.get("sticker")
        return value if isinstance(value, dict) else None

    @property
    def poll(self) -> dict[str, Any] | None:
        value = self.raw_data.get("poll")
        return value if isinstance(value, dict) else None

    @property
    def contact_message(self) -> dict[str, Any] | None:
        value = self.raw_data.get("contact_message") or self.raw_data.get("contact")
        return value if isinstance(value, dict) else None

    @property
    def location(self) -> dict[str, Any] | None:
        value = self.raw_data.get("location")
        return value if isinstance(value, dict) else None

    @property
    def live_location(self) -> dict[str, Any] | None:
        value = self.raw_data.get("live_location")
        return value if isinstance(value, dict) else None

    @property
    def forwarded_from(self) -> dict[str, Any] | None:
        value = self.raw_data.get("forwarded_from")
        return value if isinstance(value, dict) else None

    @property
    def has_media(self) -> bool:
        return any((self.has_file, self.sticker, self.poll, self.location, self.live_location))

    @property
    def file_id(self) -> str | None:
        value = self.file.get("file_id") if isinstance(self.file, dict) else None
        return value if isinstance(value, str) and value else None

    @property
    def file_name(self) -> str | None:
        value = self.file.get("file_name") if isinstance(self.file, dict) else None
        return value if isinstance(value, str) and value else None

    @property
    def file_size(self) -> int | str | None:
        if not isinstance(self.file, dict):
            return None
        value = self.file.get("size", self.file.get("file_size"))
        return value if isinstance(value, (int, str)) and not isinstance(value, bool) else None

    @property
    def mime_type(self) -> str | None:
        if not isinstance(self.file, dict):
            return None
        value = self.file.get("mime_type") or self.file.get("mimeType")
        return value if isinstance(value, str) and value else None

    @property
    def media_type(self) -> str | None:
        if not isinstance(self.file, dict):
            return None
        value = self.file.get("type") or self.raw_data.get("media_type")
        return value if isinstance(value, str) and value else None

    @property
    def metadata(self) -> dict[str, Any]:
        value = self.raw_data.get("metadata")
        return value if isinstance(value, dict) else {}

    @property
    def meta_types(self) -> list[str]:
        parts = self.metadata.get("meta_data_parts", [])
        if not isinstance(parts, list):
            return []
        return [part["type"] for part in parts if isinstance(part, dict) and isinstance(part.get("type"), str)]

    @property
    def has_metadata(self) -> bool:
        return bool(self.meta_types)

    @property
    def meta_links(self) -> list[str]:
        parts = self.metadata.get("meta_data_parts", [])
        if not isinstance(parts, list):
            return []
        return [part["link_url"] for part in parts if isinstance(part, dict) and part.get("type") == "Link" and isinstance(part.get("link_url"), str)]

    @property
    def has_link(self) -> bool:
        return "Link" in self.meta_types or bool(re.search(r"(?:https?://|www\.)\S+", self.text, re.IGNORECASE))

    @property
    def is_link(self) -> bool:
        return self.has_link

    @property
    def is_hashtag(self) -> bool:
        return bool(re.search(r"#\w+", self.text))

    @property
    def is_number(self) -> bool:
        return bool(re.search(r"\d+", self.text))

    @property
    def is_username(self) -> bool:
        return bool(re.search(r"@\w+", self.text))

    @property
    def is_id(self) -> bool:
        return self.is_username

    @property
    def is_edited(self) -> bool:
        return bool(self.raw_data.get("is_edited", False))

    @property
    def edited_text(self) -> str | None:
        value = self.raw_data.get("edited_text")
        return value if self.is_edited and isinstance(value, str) else None

    @property
    def sender_info(self) -> dict[str, Any]:
        for key in ("author", "sender", "user", "from"):
            value = self.raw_data.get(key)
            if isinstance(value, dict):
                return value
        return {}

    @property
    def sender_first_name(self) -> str:
        value = self.sender_info.get("first_name") or self.sender_info.get("name")
        return value.strip() if isinstance(value, str) else ""

    @property
    def sender_last_name(self) -> str:
        value = self.sender_info.get("last_name")
        return value.strip() if isinstance(value, str) else ""

    @property
    def sender_name(self) -> str:
        return " ".join(
            part for part in (self.sender_first_name, self.sender_last_name) if part
        )

    @property
    def sender_username(self) -> str:
        value = self.sender_info.get("username")
        return value.strip().lstrip("@") if isinstance(value, str) else ""

    @property
    def sender_type(self) -> str | None:
        value = self.raw_data.get("sender_type") or self._update_data.get("sender_type")
        return value if isinstance(value, str) else None

    @property
    def time(self) -> str | None:
        value = self.raw_data.get("time") or self._update_data.get("time")
        return value if isinstance(value, str) else None

    @property
    def has_buttons(self) -> bool:
        buttons = self.raw_data.get("buttons")
        return isinstance(buttons, (list, dict)) and bool(buttons)

    @property
    def is_bold(self) -> bool:
        return "Bold" in self.meta_types

    @property
    def is_italic(self) -> bool:
        return "Italic" in self.meta_types

    @property
    def is_strike(self) -> bool:
        return "Strike" in self.meta_types

    @property
    def is_underline(self) -> bool:
        return "Underline" in self.meta_types

    @property
    def is_quote(self) -> bool:
        return "Quote" in self.meta_types

    @property
    def is_spoiler(self) -> bool:
        return "Spoiler" in self.meta_types

    @property
    def is_pre(self) -> bool:
        return "Pre" in self.meta_types

    @property
    def is_mono(self) -> bool:
        return "Mono" in self.meta_types

    @property
    def is_link_meta(self) -> bool:
        return "Link" in self.meta_types

    @property
    def is_formatted(self) -> bool:
        return any(style in self.meta_types for style in ("Bold", "Italic", "Strike", "Underline", "Quote", "Spoiler", "Pre", "Mono"))

    def _file_has_extension(self, *extensions: str) -> bool:
        name = self.file_name
        return bool(name and name.casefold().endswith(tuple(ext.casefold() for ext in extensions)))

    @property
    def is_photo(self) -> bool:
        kind = (self.media_type or "").casefold()
        mime = (self.mime_type or "").casefold()
        return (
            kind in {"photo", "image"}
            or (mime.startswith("image/") and mime != "image/gif")
            or self._file_has_extension(".jpg", ".jpeg", ".png", ".webp", ".bmp")
        )

    @property
    def is_video(self) -> bool:
        kind = (self.media_type or "").casefold()
        return (
            kind == "video"
            or (self.mime_type or "").casefold().startswith("video/")
            or self._file_has_extension(".mp4", ".mov", ".avi", ".mkv", ".webm")
        )

    @property
    def is_gif(self) -> bool:
        return (
            (self.mime_type or "").casefold() == "image/gif"
            or (self.media_type or "").casefold() == "gif"
            or self._file_has_extension(".gif")
        )

    @property
    def is_audio(self) -> bool:
        kind = (self.media_type or "").casefold()
        return (
            kind in {"audio", "music", "voice"}
            or (self.mime_type or "").casefold().startswith("audio/")
            or self._file_has_extension(".mp3", ".wav", ".ogg", ".oga", ".opus", ".m4a", ".flac")
        )

    @property
    def is_music(self) -> bool:
        return self.is_audio and not self.is_voice

    @property
    def is_voice(self) -> bool:
        kind = (self.media_type or "").casefold()
        return kind in {"voice", "voicenote", "voice_note"} or self._file_has_extension(".ogg", ".oga", ".opus", ".m4a")

    @property
    def is_document(self) -> bool:
        kind = (self.media_type or "").casefold()
        return kind in {"document", "file"} or self._file_has_extension(".pdf", ".doc", ".docx", ".txt", ".xls", ".xlsx", ".ppt", ".pptx")

    @property
    def is_archive(self) -> bool:
        return self._file_has_extension(".zip", ".rar", ".7z", ".tar", ".gz")

    @property
    def is_executable(self) -> bool:
        return self._file_has_extension(".exe", ".msi", ".bat", ".sh")

    @property
    def is_font(self) -> bool:
        return self._file_has_extension(".ttf", ".otf", ".woff", ".woff2")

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
        if chat_id is None:
            target_chats = [self.chat_id]
        elif isinstance(chat_id, str):
            target_chats = [chat_id]
        elif isinstance(chat_id, (list, tuple)):
            target_chats = list(chat_id)
        else:
            raise ValueError("chat_id must be a string or a list of strings")
        target_user = self.sender_id if user_id is None else user_id
        if not target_chats or any(
            not isinstance(item, str) or not item.strip() for item in target_chats
        ):
            raise ValueError("chat_id must be a non-empty string or list of chat IDs")
        if len(target_chats) > 64:
            raise ValueError("membership checks are limited to 64 chats per call")
        if not isinstance(target_user, str) or not target_user.strip():
            raise ValueError("user_id is required and must be a non-empty string")

        joined: list[str] = []
        not_joined: list[str] = []
        concurrency = min(16, max(1, int(getattr(self.bot, "max_concurrent_requests", 16))))
        for start in range(0, len(target_chats), concurrency):
            batch = target_chats[start:start + concurrency]
            tasks = [
                asyncio.create_task(
                    self.bot.get_chat_member(chat_id=target_chat, user_id=target_user)
                )
                for target_chat in batch
            ]
            try:
                responses = await asyncio.gather(*tasks)
            except BaseException:
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                raise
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
        target_chat = self.chat_id if chat_id is None else chat_id
        target_user = self.sender_id if user_id is None else user_id
        if (
            not isinstance(target_chat, str) or not target_chat.strip()
            or not isinstance(target_user, str) or not target_user.strip()
        ):
            raise ValueError("chat_id and user_id must be non-empty strings for an admin check")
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
        target_chat = self.chat_id if chat_id is None else chat_id
        target_user = self.sender_id if user_id is None else user_id
        if (
            not isinstance(target_chat, str) or not target_chat.strip()
            or not isinstance(target_user, str) or not target_user.strip()
        ):
            raise ValueError("chat_id and user_id must be non-empty strings for a creator check")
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
        "bot", "raw_data", "_update_data", "chat_id", "message_id", "sender_id",
        "text", "file", "location", "aux_data", "button_id",
    )

    def __init__(
        self, bot: Any, raw_data: dict[str, Any], update_data: dict[str, Any] | None = None
    ) -> None:
        if not isinstance(raw_data, dict):
            raise ProtocolError("inline message payload must be an object")
        self.bot = bot
        self._update_data = update_data if isinstance(update_data, dict) else {}
        self.raw_data = _merge_update_context(raw_data, self._update_data)
        self.chat_id = str(self.raw_data.get("chat_id") or "")
        self.message_id = str(self.raw_data.get("message_id") or "")
        self.sender_id = str(self.raw_data.get("sender_id") or "")
        self.text = str(self.raw_data.get("text") or "")
        self.file = self.raw_data.get("file")
        self.location = self.raw_data.get("location")
        self.aux_data = self.raw_data.get("aux_data")
        if self.aux_data is not None and not isinstance(self.aux_data, dict):
            raise ProtocolError("inline message aux_data must be an object")
        button_id = self.aux_data.get("button_id") if self.aux_data is not None else None
        if button_id is not None and (not isinstance(button_id, str) or not button_id.strip()):
            raise ProtocolError("inline message button_id must be a non-empty string")
        self.button_id = button_id

    @property
    def session(self) -> dict[str, Any]:
        """Mutable per-chat session shared with Message and other inline updates."""
        if not self.chat_id:
            raise RuntimeError("inline message sessions require a non-empty chat_id")
        getter = getattr(self.bot, "_get_message_session", None)
        if not callable(getter):
            raise RuntimeError("inline_message.session requires a Webot instance")
        return getter(self.chat_id)

    async def reply(self, text: str, **options: Any) -> dict[str, Any]:
        if not self.chat_id:
            raise ValueError("Cannot reply to inline interaction: chat_id is missing")
        if self.message_id:
            options.setdefault("reply_to_message_id", self.message_id)
        return await self.bot.send_message(self.chat_id, text, **options)

    answer = reply

    @property
    def is_text(self) -> bool:
        return bool(self.text)

    @property
    def has_file(self) -> bool:
        return isinstance(self.file, dict) and bool(self.file)

    @property
    def is_media(self) -> bool:
        return self.has_file or self.is_sticker

    @property
    def reply_to_message_id(self) -> str | None:
        value = self.raw_data.get("reply_to_message_id")
        return value if isinstance(value, str) and value else None

    @property
    def is_reply(self) -> bool:
        return self.reply_to_message_id is not None

    @property
    def is_forwarded(self) -> bool:
        value = self.raw_data.get("forwarded_from")
        return isinstance(value, dict) and bool(value)

    @property
    def is_command(self) -> bool:
        return self.text.startswith("/")

    @property
    def is_private(self) -> bool:
        return self.chat_id.startswith("b")

    @property
    def is_user(self) -> bool:
        return self.is_private

    @property
    def is_group(self) -> bool:
        return self.chat_id.startswith("g")

    @property
    def is_channel(self) -> bool:
        return self.chat_id.startswith("c")

    @property
    def has_link(self) -> bool:
        return bool(re.search(
            r"(?:https?://|www\\.)\\S+|@[A-Za-z0-9_]+|\\b\\d{1,3}(?:\\.\\d{1,3}){3}\\b",
            self.text,
            flags=re.IGNORECASE,
        ))

    @property
    def time(self) -> str | None:
        value = self.raw_data.get("time")
        return str(value) if value is not None else None

    @property
    def is_edited(self) -> bool:
        return self.raw_data.get("is_edited") is True

    @property
    def edited_text(self) -> str | None:
        value = self.raw_data.get("edited_text")
        return value if self.is_edited and isinstance(value, str) else None

    @property
    def sender_type(self) -> str | None:
        value = self.raw_data.get("sender_type")
        return value if isinstance(value, str) else None

    @property
    def forwarded_from(self) -> dict[str, Any] | None:
        value = self.raw_data.get("forwarded_from")
        return value if isinstance(value, dict) else None

    @property
    def sticker(self) -> dict[str, Any] | None:
        value = self.raw_data.get("sticker")
        return value if isinstance(value, dict) else None

    @property
    def is_sticker(self) -> bool:
        return self.sticker is not None

    @property
    def contact_message(self) -> dict[str, Any] | None:
        value = self.raw_data.get("contact_message")
        return value if isinstance(value, dict) else None

    @property
    def is_contact(self) -> bool:
        return self.contact_message is not None

    @property
    def has_any_media(self) -> bool:
        return self.has_file or self.is_sticker

    @property
    def is_photo(self) -> bool:
        return self._file_matches(
            {"image/jpeg", "image/png", "image/webp", "image/bmp"},
            {".jpg", ".jpeg", ".png", ".webp", ".bmp"},
        )

    @property
    def is_video(self) -> bool:
        return self._file_matches(
            {"video/mp4", "video/webm", "video/quicktime", "video/x-msvideo"},
            {".mp4", ".mov", ".avi", ".mkv", ".webm", ".3gp"},
        )

    @property
    def is_gif(self) -> bool:
        return self._file_matches({"image/gif"}, {".gif"})

    @property
    def is_audio(self) -> bool:
        return self._file_matches(
            {"audio/mpeg", "audio/mp4", "audio/ogg", "audio/wav", "audio/flac"},
            {".mp3", ".m4a", ".ogg", ".wav", ".flac", ".opus"},
        )

    @property
    def is_voice(self) -> bool:
        file_data = self.file if isinstance(self.file, dict) else {}
        media_type = str(file_data.get("type") or "").lower()
        return media_type == "voice" or self._file_matches(
            {"audio/ogg", "audio/opus"}, {".ogg", ".opus"}
        )

    @property
    def is_document(self) -> bool:
        return self._file_matches(
            {"application/pdf"},
            {".pdf", ".doc", ".docx", ".txt", ".xls", ".xlsx", ".ppt", ".pptx"},
        )

    def _file_matches(self, mime_types: set[str], extensions: set[str]) -> bool:
        file_data = self.file if isinstance(self.file, dict) else {}
        mime = str(file_data.get("mime_type") or "").lower()
        media_type = str(file_data.get("type") or "").lower()
        name = str(file_data.get("file_name") or "").lower()
        if media_type in {"image", "photo"} and ".gif" not in name:
            return bool(extensions.intersection({".jpg", ".jpeg", ".png", ".webp", ".bmp"})) and not mime.endswith("gif")
        if media_type == "video":
            return True
        if media_type in {"audio", "music"}:
            return True
        if media_type in {"document", "file"} and ".pdf" in extensions:
            return True
        return mime in mime_types or any(name.endswith(ext) for ext in extensions)

    @property
    def sender_info(self) -> dict[str, Any]:
        value = self.raw_data.get("sender")
        return value if isinstance(value, dict) else {}

    @property
    def sender_first_name(self) -> str:
        return str(self.sender_info.get("first_name") or "")

    @property
    def sender_last_name(self) -> str:
        return str(self.sender_info.get("last_name") or "")

    @property
    def sender_name(self) -> str:
        return " ".join(
            part for part in (self.sender_first_name.strip(), self.sender_last_name.strip())
            if part
        ) or str(self.sender_info.get("name") or "")

    @property
    def sender_username(self) -> str:
        return str(self.sender_info.get("username") or "").lstrip("@")

    @property
    async def author_info(self) -> dict[str, Any]:
        if not self.sender_id:
            return {}
        result = await self.bot.get_chat(self.sender_id)
        return result if isinstance(result, dict) else {}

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

    async def _reply_with(
        self, method_name: str, *args: Any, **options: Any
    ) -> dict[str, Any]:
        if not self.chat_id:
            raise ValueError("Cannot reply: this inline interaction has no chat_id")
        if self.message_id:
            options.setdefault("reply_to_message_id", self.message_id)
        method = getattr(self.bot, method_name, None)
        if not callable(method):
            raise TypeError(f"Bot does not provide {method_name}()")
        return await method(self.chat_id, *args, **options)

    async def reply_file(self, file_id: str, **params: Any) -> dict[str, Any]:
        return await self._reply_with("send_file", file_id, **params)

    async def reply_poll(
        self, question: str, options: list[str], **params: Any
    ) -> dict[str, Any]:
        return await self._reply_with("send_poll", question, options, **params)

    async def reply_image(
        self, path: str | None = None, **params: Any
    ) -> dict[str, Any]:
        return await self._reply_with("send_image", path, **params)

    reply_photo = reply_image

    async def reply_video(
        self, path: str | None = None, **params: Any
    ) -> dict[str, Any]:
        return await self._reply_with("send_video", path, **params)

    async def reply_document(
        self, path: str | None = None, **params: Any
    ) -> dict[str, Any]:
        return await self._reply_with("send_document", path, **params)

    async def reply_music(
        self, path: str | None = None, **params: Any
    ) -> dict[str, Any]:
        return await self._reply_with("send_music", path, **params)

    async def reply_voice(
        self, path: str | None = None, **params: Any
    ) -> dict[str, Any]:
        return await self._reply_with("send_voice", path, **params)

    async def reply_gif(
        self, path: str | None = None, **params: Any
    ) -> dict[str, Any]:
        return await self._reply_with("send_gif", path, **params)

    async def reply_sticker(self, sticker_id: str, **params: Any) -> dict[str, Any]:
        return await self._reply_with("send_sticker", sticker_id, **params)

    async def reply_location(
        self, latitude: str | float, longitude: str | float, **params: Any
    ) -> dict[str, Any]:
        return await self._reply_with(
            "send_location", latitude, longitude, **params
        )

    async def reply_contact(
        self, first_name: str, last_name: str, phone_number: str, **params: Any
    ) -> dict[str, Any]:
        return await self._reply_with(
            "send_contact", first_name, last_name, phone_number, **params
        )

    async def reply_keypad(
        self, text: str, chat_keypad: dict[str, Any], **params: Any
    ) -> dict[str, Any]:
        params.setdefault("chat_keypad_type", "New")
        params.setdefault("chat_keypad", chat_keypad)
        return await self.reply(text, **params)

    async def reply_inline(
        self, text: str, inline_keypad: dict[str, Any], **params: Any
    ) -> dict[str, Any]:
        params.setdefault("inline_keypad", inline_keypad)
        return await self.reply(text, **params)

    async def edit(self, text: str, **options: Any) -> dict[str, Any]:
        if not self.chat_id or not self.message_id:
            raise ValueError(
                "Cannot edit inline interaction: chat_id or message_id is missing"
            )
        return await self.bot.edit_message_text(
            self.chat_id, self.message_id, text, **options
        )

    async def delete(self) -> dict[str, Any]:
        if not self.chat_id or not self.message_id:
            raise ValueError(
                "Cannot delete inline interaction: chat_id or message_id is missing"
            )
        return await self.bot.delete_message(self.chat_id, self.message_id)

    def __repr__(self) -> str:
        return (
            f"InlineMessage(chat_id={self.chat_id!r}, message_id={self.message_id!r}, "
            f"button_id={self.button_id!r})"
        )

@dataclass(slots=True, frozen=True)
class Update:
    """Typed envelope for a Rubika update, preserving unknown event payloads."""

    type: str
    chat_id: str | None
    raw_data: dict[str, Any]
    message: Message | None = None
    inline_message: InlineMessage | None = None

    @classmethod
    def from_payload(cls, bot: Any, value: Any) -> Update:
        if not isinstance(value, dict):
            raise ProtocolError("update payload must be an object")
        if "update" in value:
            nested_update = value["update"]
            if not isinstance(nested_update, dict):
                raise ProtocolError("update envelope must contain an update object")
            envelope = {key: item for key, item in value.items() if key != "update"}
            value = {**envelope, **nested_update}
        elif "inline_message" in value and "type" not in value:
            inline_payload = value["inline_message"]
            if not isinstance(inline_payload, dict):
                raise ProtocolError("inline message envelope must contain an object")
            envelope = {
                key: item for key, item in value.items()
                if key not in {"inline_message", "type"}
            }
            value = {
                **envelope,
                "type": "ReceiveQuery",
                "inline_message": inline_payload,
            }
        update_type = value.get("type")
        if not isinstance(update_type, str) or not update_type.strip():
            raise ProtocolError("update type must be a non-empty string")
        event_data = value.get("event_data")
        event_data = event_data if isinstance(event_data, dict) else {}
        chat_id_value = value.get("chat_id")
        if not isinstance(chat_id_value, str):
            chat_id_value = event_data.get("chat_id")
        chat_id = chat_id_value if isinstance(chat_id_value, str) else None
        message = None
        inline_message = None
        if update_type in {"NewMessage", "UpdatedMessage"}:
            message_key = (
                "new_message" if update_type == "NewMessage" else "updated_message"
            )
            if message_key not in value:
                raise ProtocolError(f"{update_type} update is missing its message payload")
            message = Message(bot, value)
            chat_id = message.chat_id or chat_id
        elif update_type == "ReceiveQuery":
            payload = value.get("inline_message")
            if not isinstance(payload, dict):
                raise ProtocolError("ReceiveQuery update requires an inline_message object")
            inline_message = InlineMessage(bot, payload, value)
            chat_id = inline_message.chat_id or chat_id
        return cls(
            type=update_type,
            chat_id=chat_id,
            raw_data=dict(value),
            message=message,
            inline_message=inline_message,
        )

    @property
    def context(self) -> dict[str, Any]:
        """Normalized event context; message payloads are nested-first, other events stay intact."""
        if self.message is not None:
            return self.message.raw_data
        if self.inline_message is not None:
            return self.inline_message.raw_data
        event_data = self.raw_data.get("event_data")
        if isinstance(event_data, dict):
            # Event-specific fields fill gaps; the explicit update envelope wins.
            return {**event_data, **self.raw_data}
        return self.raw_data

    @property
    def sender_id(self) -> str:
        value = self.context.get("sender_id")
        return str(value) if value is not None else ""

    @property
    def message_id(self) -> str:
        value = self.context.get("message_id")
        return str(value) if value is not None else ""

    @property
    def text(self) -> str:
        value = self.context.get("text")
        return value if isinstance(value, str) else ""

    @property
    def chat_type(self) -> str:
        value = self.context.get("chat_type")
        return str(value) if value is not None else ""

    @property
    def sender_type(self) -> str:
        value = self.context.get("sender_type")
        return str(value) if value is not None else ""

    @property
    def time(self) -> str | None:
        value = self.context.get("time")
        return str(value) if value is not None else None

    @property
    def file(self) -> Any:
        return self.context.get("file")

    @property
    def aux_data(self) -> Any:
        return self.context.get("aux_data")

    @property
    def event_data(self) -> dict[str, Any]:
        value = self.raw_data.get("event_data")
        return value if isinstance(value, dict) else {}

    @property
    def is_message(self) -> bool:
        return self.message is not None

    @property
    def is_inline_query(self) -> bool:
        return self.inline_message is not None

    @property
    def is_edited_message(self) -> bool:
        return self.type == "UpdatedMessage"

    @property
    def is_event(self) -> bool:
        return self.message is None and self.inline_message is None

    def __getattr__(self, name: str) -> Any:
        """Expose event-specific context keys as attributes without fixed schemas."""
        if name.startswith("_"):
            raise AttributeError(name)
        context = object.__getattribute__(self, "context")
        if name in context:
            return context[name]
        raise AttributeError(
            f"{type(self).__name__!s} has no attribute {name!r}"
        )

