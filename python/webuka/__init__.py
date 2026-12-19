"""Webuka: a Rust-powered SDK for the Rubika Bot API.

Keep this module deliberately thin: API payload construction belongs here,
while HTTP, concurrency control and serialization belong to the Rust core.
"""

from __future__ import annotations

import asyncio
import inspect
import math
import mimetypes
import time
from typing import Any, Iterable

from ._native import NativeClient, version
from .models import InlineMessage, JoinResult, Message
from .keyboards import ChatKeypadBuilder, InlineBuilder
from .router import Router
from .middleware import MiddlewareManager, MiddlewarePriority
from .conversations import Conversation, ConversationManager
from .webhook import WebhookApp
from .plugins import PluginManager
from .storage import MemoryStateStore, SQLiteStateStore, StateCapacityError
from . import filters
from .errors import (
    APIError,
    CapacityError,
    HTTPError,
    ProtocolError,
    ResponseLimitError,
    TransportError,
    TransferError,
    TransferLimitError,
    WebukaError,
    translate_native_error,
)

__version__ = version()


class _APIProxy:
    """Dynamic snake_case-to-Rubika-method adapter; no wrapper edits required."""

    __slots__ = ("_bot",)

    def __init__(self, bot: "Webot") -> None:
        self._bot = bot

    async def call(self, method: str, **params: Any) -> dict[str, Any]:
        return await self._bot.api_call(method, **params)

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)
        method = name if "_" not in name else (
            name.split("_", 1)[0]
            + "".join(part[:1].upper() + part[1:] for part in name.split("_")[1:])
        )

        async def invoke(**params: Any) -> dict[str, Any]:
            return await self._bot.api_call(method, **params)

        invoke.__name__ = name
        return invoke


class Webot:
    """A simple Rubika bot client powered by Webuka's native Rust transport."""

    def __init__(
        self,
        token: str,
        *,
        base_url: str = "https://botapi.rubika.ir/v3",
        timeout: float = 30,
        max_concurrent_requests: int = 16,
        max_requests_per_second: float = 0,
        max_response_bytes: int = 4 * 1024 * 1024,
        max_upload_bytes: int = 50 * 1024 * 1024,
        max_concurrent_handlers: int = 32,
        max_background_tasks: int = 1000,
        state_store: Any = None,
        state_db: str | None = None,
        persist_offset: bool = False,
        offset_key: str = "polling",
    ) -> None:
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0 or timeout > 31_536_000:
            raise ValueError("timeout must be finite and between zero and one year")
        for name, value in (
            ("max_concurrent_requests", max_concurrent_requests),
            ("max_response_bytes", max_response_bytes),
            ("max_upload_bytes", max_upload_bytes),
            ("max_concurrent_handlers", max_concurrent_handlers),
            ("max_background_tasks", max_background_tasks),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if (
            isinstance(max_requests_per_second, bool)
            or not isinstance(max_requests_per_second, (int, float))
            or not math.isfinite(max_requests_per_second)
            or max_requests_per_second < 0
            or max_requests_per_second > 1_000_000
            or (0 < max_requests_per_second < 1 / 86_400)
        ):
            raise ValueError(
                "max_requests_per_second must be zero or between 1/day and 1,000,000/second"
            )
        if max_concurrent_handlers > 4096:
            raise ValueError("max_concurrent_handlers must be between 1 and 4096")
        if max_background_tasks > 100_000:
            raise ValueError("max_background_tasks must not exceed 100000")

        self.max_concurrent_handlers = max_concurrent_handlers
        self.max_background_tasks = max_background_tasks
        self.max_concurrent_requests = max_concurrent_requests
        self._message_handlers: list[dict[str, Any]] = []
        self._edited_message_handlers: list[dict[str, Any]] = []
        self._startup_handlers: list[Any] = []
        self._shutdown_handlers: list[Any] = []
        self._error_handlers: list[Any] = []
        self._callback_handlers: list[dict[str, Any]] = []
        self._inline_query_handlers: list[dict[str, Any]] = []
        self._event_handlers: list[dict[str, Any]] = []
        self.middleware = MiddlewareManager()
        self._routers: list[Router] = []
        self.conversations = ConversationManager(self)
        self.plugins = PluginManager(self)
        if state_store is not None and state_db is not None:
            raise ValueError('pass either state_store or state_db, not both')
        self.state = (
            state_store
            if state_store is not None
            else (SQLiteStateStore(state_db) if state_db else MemoryStateStore())
        )
        for required_method in ("get", "set", "delete", "clear", "ttl"):
            if not callable(getattr(self.state, required_method, None)):
                raise TypeError(f"state_store must implement {required_method}()")
        self._running = False
        self._stop_event: asyncio.Event | None = None
        self._created_at = time.monotonic()
        self._started_at: float | None = None
        self._ready_event = asyncio.Event()
        self._background_tasks: set[asyncio.Task] = set()
        self._offset_id: str | None = None
        if not isinstance(offset_key, str) or not offset_key.strip():
            raise ValueError("offset_key must be a non-empty string")
        self.persist_offset = bool(persist_offset)
        self.offset_key = offset_key

        self.api = _APIProxy(self)
        self._client = NativeClient(
            token=token,
            base_url=base_url,
            timeout_seconds=timeout,
            max_concurrent_requests=max_concurrent_requests,
            max_requests_per_second=max_requests_per_second,
            max_response_bytes=max_response_bytes,
            max_upload_bytes=max_upload_bytes,
        )

    async def api_call(self, method: str, **params: Any) -> dict[str, Any]:
        """Call any Rubika Bot API method, including methods added in the future."""
        try:
            return await self._client.call(method, params)
        except RuntimeError as exc:
            raise translate_native_error(exc) from exc

    async def call(self, method: str, **params: Any) -> dict[str, Any]:
        """Backward-compatible alias for api_call."""
        return await self.api_call(method, **params)

    async def get_me(self) -> dict[str, Any]:
        return await self.api_call("getMe")

    async def get_bot_chat_id(self) -> dict[str, Any]:
        return await self.api.get_bot_chat_id()

    async def get_bot_username(self) -> dict[str, Any]:
        return await self.api.get_bot_username()

    async def get_bot_description(self) -> dict[str, Any]:
        return await self.api.get_bot_description()

    async def get_bot_start_message(self) -> dict[str, Any]:
        return await self.api.get_bot_start_message()

    async def get_bot_share_url(self) -> dict[str, Any]:
        return await self.api.get_bot_share_url()

    async def get_avatar_me(self, **params: Any) -> dict[str, Any]:
        return await self.api.get_avatar_me(**params)

    async def get_updates(
        self, *, offset_id: str | None = None, limit: int | None = None
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if offset_id is not None:
            params["offset_id"] = offset_id
        if limit is not None:
            params["limit"] = limit
        return await self.api_call("getUpdates", **params)

    async def send_message(self, chat_id: str, text: str, **options: Any) -> dict[str, Any]:
        return await self.api_call("sendMessage", chat_id=chat_id, text=text, **options)

    async def send_button_join(
        self, chat_id: str, text: str, button_text: str, username: str,
        *, button_id: str = "join", ask_join: bool = False, **options: Any
    ) -> dict[str, Any]:
        button = InlineBuilder.button_join_channel(
            button_id, button_text, username, ask_join=ask_join
        )
        keyboard = InlineBuilder().row(button).build()
        return await self.send_message(chat_id, text, inline_keypad=keyboard, **options)

    async def send_button_link(
        self, chat_id: str, text: str, button_text: str, url: str,
        *, button_id: str = "link", **options: Any
    ) -> dict[str, Any]:
        button = InlineBuilder.button_url_link(button_id, button_text, url)
        keyboard = InlineBuilder().row(button).build()
        return await self.send_message(chat_id, text, inline_keypad=keyboard, **options)

    send_button_url = send_button_link

    async def send_poll(self, chat_id: str, question: str, options: list[str], **params: Any) -> dict[str, Any]:
        return await self.api_call(
            "sendPoll", chat_id=chat_id, question=question, options=options, **params
        )

    async def send_quiz(
        self, chat_id: str, question: str, options: list[str],
        correct_option_index: int, hint: str | None = None, **params: Any
    ) -> dict[str, Any]:
        if isinstance(correct_option_index, bool) or not isinstance(correct_option_index, int):
            raise ValueError("correct_option_index must be an integer")
        if not 0 <= correct_option_index < len(options):
            raise ValueError("correct_option_index is outside the options list")
        if hint is not None:
            params["hint"] = hint
        return await self.send_poll(
            chat_id, question, options, type="Quiz",
            correct_option_index=correct_option_index, **params
        )

    async def close_poll(self, chat_id: str, message_id: str) -> dict[str, Any]:
        return await self.api_call(
            "closePoll", chat_id=chat_id, message_id=message_id
        )

    async def translate_message(self, **params: Any) -> dict[str, Any]:
        return await self.api.translate_message(**params)

    async def send_location(self, chat_id: str, latitude: float, longitude: float, **params: Any) -> dict[str, Any]:
        return await self.api_call(
            "sendLocation", chat_id=chat_id, latitude=latitude, longitude=longitude, **params
        )

    async def send_contact(
        self, chat_id: str, first_name: str, last_name: str, phone_number: str, **params: Any
    ) -> dict[str, Any]:
        return await self.api_call(
            "sendContact",
            chat_id=chat_id,
            first_name=first_name,
            last_name=last_name,
            phone_number=phone_number,
            **params,
        )

    async def get_chat(self, chat_id: str) -> dict[str, Any]:
        return await self.api_call("getChat", chat_id=chat_id)

    async def get_chat_info(self, **params: Any) -> dict[str, Any]:
        return await self.api.get_chat_info(**params)

    async def get_chat_type(self, **params: Any) -> dict[str, Any]:
        return await self.api.get_chat_type(**params)

    async def get_chat_members(self, **params: Any) -> dict[str, Any]:
        return await self.api.get_chat_members(**params)

    async def get_chat_member_count(self, **params: Any) -> dict[str, Any]:
        return await self.api.get_chat_member_count(**params)

    async def get_chat_admins(self, **params: Any) -> dict[str, Any]:
        return await self.api.get_chat_admins(**params)

    async def get_admin_chat(self, **params: Any) -> dict[str, Any]:
        return await self.api.get_admin_chat(**params)

    async def get_chat_member(self, **params: Any) -> dict[str, Any]:
        return await self.api.get_chat_member(**params)

    async def is_joined(self, chat_id: str, user_id: str) -> bool:
        if not chat_id or not user_id:
            raise ValueError("chat_id and user_id must be non-empty strings")
        response = await self.get_chat_member(chat_id=chat_id, user_id=user_id)
        data = response.get("data", response) if isinstance(response, dict) else {}
        member = data.get("chat_member") or data.get("member") if isinstance(data, dict) else None
        return isinstance(member, dict) and bool(member)

    async def check_join(self, chat_id: str, user_id: str) -> bool:
        return await self.is_joined(chat_id, user_id)

    async def member_is_joined(self, chat_id: str, user_id: str) -> bool:
        return await self.is_joined(chat_id, user_id)

    async def member_is_admin(self, chat_id: str, user_id: str) -> bool:
        member = await self.get_chat_member(chat_id=chat_id, user_id=user_id)
        data = member.get("data", member) if isinstance(member, dict) else {}
        payload = (data.get("chat_member") or data.get("member")) if isinstance(data, dict) else None
        status = str(payload.get("status", "")).casefold() if isinstance(payload, dict) else ""
        return status in {"admin", "administrator", "creator", "owner"}

    async def member_is_owner(self, chat_id: str, user_id: str) -> bool:
        member = await self.get_chat_member(chat_id=chat_id, user_id=user_id)
        data = member.get("data", member) if isinstance(member, dict) else {}
        payload = (data.get("chat_member") or data.get("member")) if isinstance(data, dict) else None
        status = str(payload.get("status", "")).casefold() if isinstance(payload, dict) else ""
        return status in {"creator", "owner"}

    async def get_admin_permissions(self, **params: Any) -> dict[str, Any]:
        return await self.api.get_admin_permissions(**params)

    async def get_name(self, **params: Any) -> dict[str, Any]:
        return await self.api.get_name(**params)

    async def get_username(self, **params: Any) -> dict[str, Any]:
        return await self.api.get_username(**params)

    async def set_chat_title(self, **params: Any) -> dict[str, Any]:
        return await self.api.set_chat_title(**params)

    async def set_chat_description(self, **params: Any) -> dict[str, Any]:
        return await self.api.set_chat_description(**params)

    async def set_chat_photo(self, **params: Any) -> dict[str, Any]:
        return await self.api.set_chat_photo(**params)

    async def remove_chat_photo(self, **params: Any) -> dict[str, Any]:
        return await self.api.remove_chat_photo(**params)

    async def add_member_chat(self, **params: Any) -> dict[str, Any]:
        return await self.api.add_member_chat(**params)

    async def ban_members_chat(self, **params: Any) -> dict[str, Any]:
        return await self.api.ban_members_chat(**params)

    async def unban_chat_members(self, **params: Any) -> dict[str, Any]:
        return await self.api.unban_chat_members(**params)

    async def restrict_chat_member(self, **params: Any) -> dict[str, Any]:
        return await self.api.restrict_chat_member(**params)

    async def promote_chat_member(self, **params: Any) -> dict[str, Any]:
        return await self.api.promote_chat_member(**params)

    async def demote_chat_member(self, **params: Any) -> dict[str, Any]:
        return await self.api.demote_chat_member(**params)

    async def pin_chat_message(self, **params: Any) -> dict[str, Any]:
        return await self.api.pin_chat_message(**params)

    async def unpin_chat_message(self, **params: Any) -> dict[str, Any]:
        return await self.api.unpin_chat_message(**params)

    async def export_chat_invite_link(self, **params: Any) -> dict[str, Any]:
        return await self.api.export_chat_invite_link(**params)

    async def revoke_chat_invite_link(self, **params: Any) -> dict[str, Any]:
        return await self.api.revoke_chat_invite_link(**params)

    async def create_group(self, **params: Any) -> dict[str, Any]:
        return await self.api.create_group(**params)

    async def create_channel(self, **params: Any) -> dict[str, Any]:
        return await self.api.create_channel(**params)

    async def leave_chat(self, **params: Any) -> dict[str, Any]:
        return await self.api.leave_chat(**params)

    async def forward_message(
        self, from_chat_id: str, message_id: str, to_chat_id: str, **params: Any
    ) -> dict[str, Any]:
        return await self.api_call(
            "forwardMessage",
            from_chat_id=from_chat_id,
            message_id=message_id,
            to_chat_id=to_chat_id,
            **params,
        )

    async def edit_message_text(
        self, chat_id: str, message_id: str, text: str, **params: Any
    ) -> dict[str, Any]:
        return await self.api_call(
            "editMessageText",
            chat_id=chat_id,
            message_id=message_id,
            text=text,
            **params,
        )

    async def edit_message_keypad(
        self, chat_id: str, message_id: str, inline_keypad: dict[str, Any]
    ) -> dict[str, Any]:
        return await self.api_call(
            "editMessageKeypad",
            chat_id=chat_id,
            message_id=message_id,
            inline_keypad=inline_keypad,
        )

    async def delete_message(self, chat_id: str, message_id: str) -> dict[str, Any]:
        return await self.api_call(
            "deleteMessage", chat_id=chat_id, message_id=message_id
        )

    async def set_commands(self, commands: list[dict[str, Any]]) -> dict[str, Any]:
        """Replace the bot command list using Rubika's bot_commands field."""
        return await self.api_call("setCommands", bot_commands=commands)

    async def update_bot_endpoints(self, url: str, endpoint_type: str) -> dict[str, Any]:
        return await self.api_call("updateBotEndpoints", url=url, type=endpoint_type)

    async def update_bot_endpoint(
        self, url: str, endpoint_type: str | None = None, **params: Any
    ) -> dict[str, Any]:
        """Singular compatibility alias for documented updateBotEndpoints."""
        if endpoint_type is None:
            endpoint_type = params.pop("type", None)
        if params:
            unexpected = ", ".join(sorted(params))
            raise TypeError(f"unexpected endpoint options: {unexpected}")
        if endpoint_type is None:
            raise TypeError("endpoint_type (or type) is required")
        return await self.update_bot_endpoints(url, endpoint_type)

    async def update_webhook(
        self, url: str, endpoint_type: str = "ReceiveUpdate"
    ) -> dict[str, Any]:
        """Configure a webhook endpoint; defaults to receiving regular updates."""
        return await self.update_bot_endpoints(url, endpoint_type)

    async def set_webhook(
        self, url: str, endpoint_type: str = "ReceiveUpdate"
    ) -> dict[str, Any]:
        """Alias for update_webhook using the official endpoint method."""
        return await self.update_bot_endpoints(url, endpoint_type)

    async def edit_chat_keypad(
        self, chat_id: str, chat_keypad: dict[str, Any] | None
    ) -> dict[str, Any]:
        """Set a chat keypad, or remove it when chat_keypad is None."""
        if chat_keypad is None:
            return await self.api_call(
                "editChatKeypad", chat_id=chat_id, chat_keypad_type="Remove"
            )
        return await self.api_call(
            "editChatKeypad",
            chat_id=chat_id,
            chat_keypad_type="New",
            chat_keypad=chat_keypad,
        )

    async def edit_inline_keypad(
        self, chat_id: str, message_id: str, inline_keypad: dict[str, Any]
    ) -> dict[str, Any]:
        """Rubka-compatible alias for editing a message's inline keypad."""
        return await self.edit_message_keypad(chat_id, message_id, inline_keypad)

    async def remove_keypad(self, chat_id: str) -> dict[str, Any]:
        """Remove the persistent chat keypad."""
        return await self.edit_chat_keypad(chat_id, None)

    async def request_send_file(self, media_type: str = "File") -> dict[str, Any]:
        allowed = {"File", "Image", "Voice", "Music", "Gif", "Video"}
        if media_type not in allowed:
            raise ValueError(f"media_type must be one of: {', '.join(sorted(allowed))}")
        return await self.api_call("requestSendFile", type=media_type)

    async def get_upload_url(self, media_type: str = "File") -> str:
        """Return the upload URL for a supported media type."""
        result = await self.request_send_file(media_type)
        data = result.get("data", result)
        upload_url = data.get("upload_url") if isinstance(data, dict) else None
        if not isinstance(upload_url, str) or not upload_url:
            raise ProtocolError("requestSendFile response did not contain data.upload_url")
        return upload_url

    async def upload_media_file(
        self, upload_url: str, path: str, *, file_name: str | None = None,
        content_type: str | None = None,
    ) -> dict[str, Any]:
        mime = content_type or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        try:
            return await self._client.upload_file(upload_url, str(path), file_name, mime)
        except RuntimeError as exc:
            raise translate_native_error(exc) from exc

    async def send_media(
        self, chat_id: str, path: str, *, media_type: str = "File",
        text: str | None = None, file_name: str | None = None,
        content_type: str | None = None, **options: Any,
    ) -> dict[str, Any]:
        requested = await self.request_send_file(media_type)
        data = requested.get("data", requested)
        upload_url = data.get("upload_url") if isinstance(data, dict) else None
        if not isinstance(upload_url, str) or not upload_url:
            raise ProtocolError("requestSendFile response did not contain data.upload_url")
        uploaded = await self.upload_media_file(
            upload_url, path, file_name=file_name, content_type=content_type
        )
        uploaded_data = uploaded.get("data", uploaded)
        file_id = uploaded_data.get("file_id") if isinstance(uploaded_data, dict) else None
        if not isinstance(file_id, str) or not file_id:
            raise ProtocolError("Upload response did not contain file_id")
        if text is not None:
            options["text"] = text
        return await self.send_file(chat_id, file_id, type=media_type, **options)

    async def send_image(self, chat_id: str, path: str, **options: Any) -> dict[str, Any]:
        return await self.send_media(chat_id, path, media_type="Image", **options)

    async def send_photo(self, chat_id: str, path: str, **options: Any) -> dict[str, Any]:
        return await self.send_image(chat_id, path, **options)

    async def send_video(self, chat_id: str, path: str, **options: Any) -> dict[str, Any]:
        return await self.send_media(chat_id, path, media_type="Video", **options)

    async def send_document(self, chat_id: str, path: str, **options: Any) -> dict[str, Any]:
        return await self.send_media(chat_id, path, media_type="File", **options)

    async def send_music(self, chat_id: str, path: str, **options: Any) -> dict[str, Any]:
        return await self.send_media(chat_id, path, media_type="Music", **options)

    async def send_voice(self, chat_id: str, path: str, **options: Any) -> dict[str, Any]:
        return await self.send_media(chat_id, path, media_type="Voice", **options)

    async def send_gif(self, chat_id: str, path: str, **options: Any) -> dict[str, Any]:
        return await self.send_media(chat_id, path, media_type="Gif", **options)

    @staticmethod
    def _extract_download_url(result: Any) -> str:
        data = result.get("data", result) if isinstance(result, dict) else None
        if not isinstance(data, dict):
            raise ProtocolError("getFile response data must be an object")
        file_info = data.get("file") or {}
        if not isinstance(file_info, dict):
            raise ProtocolError("getFile response data.file must be an object")
        url = data.get("download_url") or file_info.get("download_url")
        if not isinstance(url, str) or not url:
            raise ProtocolError("getFile response did not contain a download_url")
        return url

    async def download(self, file_id: str, save_as: str, *, max_bytes: int | None = None) -> str:
        download_url = self._extract_download_url(await self.get_file(file_id))
        try:
            return await self._client.download_file(download_url, str(save_as), max_bytes)
        except RuntimeError as exc:
            raise translate_native_error(exc) from exc

    async def get_url_file(self, file_id: str) -> str:
        return self._extract_download_url(await self.get_file(file_id))

    async def get_file(self, file_id: str) -> dict[str, Any]:
        return await self.api_call("getFile", file_id=file_id)

    async def send_file(self, chat_id: str, file_id: str, **params: Any) -> dict[str, Any]:
        return await self.api_call(
            "sendFile", chat_id=chat_id, file_id=file_id, **params
        )

    async def send_sticker(self, chat_id: str, sticker_id: str, **params: Any) -> dict[str, Any]:
        """Send a sticker by its sticker ID using the dedicated API method."""
        return await self.api_call("sendSticker", chat_id=chat_id, sticker_id=sticker_id, **params)

    async def ban_chat_member(self, chat_id: str, user_id: str, **params: Any) -> dict[str, Any]:
        return await self.api_call(
            "banChatMember", chat_id=chat_id, user_id=user_id, **params
        )

    async def unban_chat_member(self, chat_id: str, user_id: str, **params: Any) -> dict[str, Any]:
        return await self.api_call(
            "unbanChatMember", chat_id=chat_id, user_id=user_id, **params
        )

    def on_message(self, filters: Any = None, commands: Any = None):
        """Register a NewMessage handler. Supports commands and composable callables."""
        normalized = None if not commands else (
            {commands.lstrip('/')} if isinstance(commands, str) else {str(item).lstrip('/') for item in commands}
        )
        if filters is not None and not callable(filters):
            raise TypeError("filters must be a callable predicate")
        def decorator(function):
            self._message_handlers.append({
                "function": function, "filters": filters, "commands": normalized
            })
            return function
        return decorator


    def _and_filters(self, *predicates):
        async def combined(message):
            for predicate in predicates:
                if predicate is None:
                    continue
                result = predicate(message)
                if inspect.isawaitable(result):
                    result = await result
                if not result:
                    return False
            return True
        return combined

    def on_message_text(self, filters: Any = None, commands: Any = None):
        return self.on_message(filters=self._and_filters(filters, lambda m: m.is_text), commands=commands)

    def on_message_file(self, filters: Any = None, commands: Any = None):
        return self.on_message(filters=self._and_filters(filters, lambda m: m.has_file), commands=commands)

    def on_message_media(self, filters: Any = None, commands: Any = None):
        return self.on_message(filters=self._and_filters(filters, lambda m: m.is_media), commands=commands)

    def on_message_sticker(self, filters: Any = None, commands: Any = None):
        return self.on_message(filters=self._and_filters(filters, lambda m: m.is_sticker), commands=commands)

    def on_message_contact(self, filters: Any = None, commands: Any = None):
        return self.on_message(filters=self._and_filters(filters, lambda m: m.is_contact), commands=commands)

    def on_message_location(self, filters: Any = None, commands: Any = None):
        return self.on_message(filters=self._and_filters(filters, lambda m: m.is_location), commands=commands)

    def on_message_poll(self, filters: Any = None, commands: Any = None):
        return self.on_message(filters=self._and_filters(filters, lambda m: m.is_poll), commands=commands)

    def on_message_forwarded(self, filters: Any = None, commands: Any = None):
        return self.on_message(filters=self._and_filters(filters, lambda m: m.is_forwarded), commands=commands)

    def on_message_reply(self, filters: Any = None, commands: Any = None):
        return self.on_message(filters=self._and_filters(filters, lambda m: m.is_reply), commands=commands)

    def on_message_private(self, filters: Any = None, commands: Any = None):
        return self.on_message(filters=self._and_filters(filters, lambda m: m.is_private), commands=commands)

    def on_message_group(self, filters: Any = None, commands: Any = None):
        return self.on_message(filters=self._and_filters(filters, lambda m: m.is_group), commands=commands)

    def on_message_channel(self, filters: Any = None, commands: Any = None):
        return self.on_message(filters=self._and_filters(filters, lambda m: m.is_channel), commands=commands)

    def remove_handler(self, function) -> bool:
        removed = False
        for registry in (
            self._message_handlers, self._edited_message_handlers,
            self._callback_handlers, self._inline_query_handlers,
            self._event_handlers, self._startup_handlers, self._shutdown_handlers,
            self._error_handlers,
        ):
            old_size = len(registry)
            if registry and isinstance(registry[0], dict):
                registry[:] = [entry for entry in registry if entry.get("function") != function]
            else:
                registry[:] = [entry for entry in registry if entry != function]
            removed = removed or len(registry) != old_size
        return removed

    def add_event_handler(self, function, event_type=None):
        allowed = None if event_type is None else (
            {event_type} if isinstance(event_type, str) else set(event_type)
        )
        self._event_handlers.append({"function": function, "event_types": allowed})
        return function

    def remove_event_handler(self, function) -> bool:
        old_size = len(self._event_handlers)
        self._event_handlers[:] = [
            entry for entry in self._event_handlers if entry["function"] is not function
        ]
        return len(self._event_handlers) != old_size

    async def dispatch_event(self, event_type: str, **payload: Any) -> None:
        await self._dispatch_update({"type": event_type, **payload})

    async def save_offset_id(self) -> bool:
        """Save the current polling offset through the configured state backend."""
        if self._offset_id is None:
            return False
        await self.state.set(
            self.offset_key, self._offset_id, namespace="webuka.runtime"
        )
        return True

    async def load_offset_id(self) -> str | None:
        """Restore the last saved polling offset from the configured state backend."""
        saved = await self.state.get(
            self.offset_key, namespace="webuka.runtime", default=None
        )
        self._offset_id = None if saved is None else str(saved)
        return self._offset_id

    async def wait_until_ready(self, timeout: float | None = None) -> None:
        if timeout is None:
            await self._ready_event.wait()
        else:
            await asyncio.wait_for(self._ready_event.wait(), timeout)

    def add_task(self, awaitable):
        if not inspect.isawaitable(awaitable):
            raise TypeError("add_task expects an awaitable object")
        loop = asyncio.get_running_loop()
        if len(self._background_tasks) >= self.max_background_tasks:
            if inspect.iscoroutine(awaitable):
                awaitable.close()
            raise CapacityError(
                f"Background task capacity reached ({self.max_background_tasks} tasks)"
            )
        try:
            task = loop.create_task(awaitable)
        except BaseException:
            if inspect.iscoroutine(awaitable):
                awaitable.close()
            raise
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return task

    def get_uptime(self) -> float:
        if self._started_at is None:
            return 0.0
        return max(0.0, time.monotonic() - self._started_at)

    def get_stats(self) -> dict[str, Any]:
        return {
            "is_running": self._running,
            "uptime_seconds": self.get_uptime(),
            "available_request_slots": self.available_request_slots,
            "max_concurrent_handlers": self.max_concurrent_handlers,
            "pending_conversations": len(self.get_pending_asks()),
            "background_tasks": len(self._background_tasks),
            "max_background_tasks": self.max_background_tasks,
            "message_handlers": len(self._message_handlers),
            "edited_message_handlers": len(self._edited_message_handlers),
            "callback_handlers": len(self._callback_handlers),
            "event_handlers": len(self._event_handlers),
            "routers": len(self._routers),
        }

    async def _bounded_map(self, items, operation, concurrency: int):
        if isinstance(concurrency, bool) or not isinstance(concurrency, int) or concurrency < 1:
            raise ValueError("concurrency must be a positive integer")
        values = list(items)
        if not values:
            return []
        concurrency = min(concurrency, self.max_concurrent_handlers, self.max_concurrent_requests, len(values))
        results: list[Any] = [None] * len(values)
        iterator = iter(enumerate(values))

        async def worker():
            while True:
                try:
                    index, item = next(iterator)
                except StopIteration:
                    return
                try:
                    results[index] = await operation(item)
                except Exception as error:
                    results[index] = error

        await asyncio.gather(*(asyncio.create_task(worker()) for _ in range(concurrency)))
        return results

    async def send_bulk_message(
        self, chat_ids: Iterable[str], text: str, *,
        concurrency: int = 5, delay_between: float = 0.0, **options: Any,
    ) -> list[Any]:
        if isinstance(chat_ids, (str, bytes)):
            raise TypeError("chat_ids must be an iterable of chat ID strings, not a single string")
        if isinstance(delay_between, bool) or not math.isfinite(delay_between) or delay_between < 0:
            raise ValueError("delay_between must be a finite non-negative number")
        recipients = []
        for chat_id in chat_ids:
            if not isinstance(chat_id, str) or not chat_id:
                raise ValueError("every chat_id must be a non-empty string")
            if len(recipients) >= 1000:
                raise ValueError("send_bulk_message is limited to 1000 recipients per call")
            recipients.append(chat_id)
        async def send(chat_id):
            if delay_between:
                await asyncio.sleep(delay_between)
            return await self.send_message(chat_id, text, **options)
        return await self._bounded_map(recipients, send, concurrency)

    async def edit_bulk_message(self, chat_id: str, messages: dict[str, str], *, concurrency: int = 5) -> list[Any]:
        if not isinstance(messages, dict):
            raise TypeError("messages must be a dictionary mapping message IDs to text")
        if len(messages) > 1000:
            raise ValueError("edit_bulk_message is limited to 1000 messages per call")
        items = list(messages.items())
        async def edit(item):
            message_id, text = item
            return await self.edit_message_text(chat_id, message_id, text)
        return await self._bounded_map(items, edit, concurrency)

    async def delete_bulk_message(self, chat_id: str, message_ids: Iterable[str], *, concurrency: int = 5) -> list[Any]:
        if isinstance(message_ids, (str, bytes)):
            raise TypeError("message_ids must be an iterable of message ID strings, not a single string")
        ids = []
        for message_id in message_ids:
            if not isinstance(message_id, str) or not message_id:
                raise ValueError("every message_id must be a non-empty string")
            if len(ids) >= 1000:
                raise ValueError("delete_bulk_message is limited to 1000 messages per call")
            ids.append(message_id)
        async def delete(message_id):
            return await self.delete_message(chat_id, message_id)
        return await self._bounded_map(ids, delete, concurrency)

    def send_scheduled_message(self, chat_id: str, text: str, *, delay: float, **options: Any):
        if not math.isfinite(delay) or delay < 0:
            raise ValueError("delay must be a finite non-negative number")
        async def scheduled():
            await asyncio.sleep(delay)
            return await self.send_message(chat_id, text, **options)
        return self.add_task(scheduled())

    async def delete_after(self, chat_id: str, message_id: str, *, delay: float):
        if not math.isfinite(delay) or delay < 0:
            raise ValueError("delay must be a finite non-negative number")
        await asyncio.sleep(delay)
        return await self.delete_message(chat_id, message_id)

    async def edit_after(self, chat_id: str, message_id: str, text: str, *, delay: float):
        if not math.isfinite(delay) or delay < 0:
            raise ValueError("delay must be a finite non-negative number")
        await asyncio.sleep(delay)
        return await self.edit_message_text(chat_id, message_id, text)

    def on_edited_message(self, filters: Any = None, commands: Any = None):
        """Register an UpdatedMessage handler."""
        normalized = None if not commands else (
            {commands.lstrip('/')} if isinstance(commands, str) else {str(item).lstrip('/') for item in commands}
        )
        if filters is not None and not callable(filters):
            raise TypeError("filters must be a callable predicate")
        def decorator(function):
            self._edited_message_handlers.append({
                "function": function, "filters": filters, "commands": normalized
            })
            return function
        return decorator

    def on_startup(self):
        def decorator(function):
            self._startup_handlers.append(function)
            return function
        return decorator

    def on_shutdown(self):
        def decorator(function):
            self._shutdown_handlers.append(function)
            return function
        return decorator

    def on_error(self):
        def decorator(function):
            self._error_handlers.append(function)
            return function
        return decorator

    def on_callback(self, button_id: str | None = None):
        """Register a callback handler, optionally for one inline button ID."""
        def decorator(function):
            self._callback_handlers.append({"function": function, "button_id": button_id})
            return function
        return decorator

    on_callback_query = on_callback
    callback_query_handler = on_callback
    callback_query = on_callback

    def on_inline_query(self, button_id: str | None = None):
        """Register a handler for Rubika inline interaction updates."""
        def decorator(function):
            self._inline_query_handlers.append({"function": function, "button_id": button_id})
            return function
        return decorator

    def on_inline_query_prefix(
        self, prefix: str, button_id: str | None = None
    ):
        """Register an inline-query handler only when its text starts with prefix."""
        if not isinstance(prefix, str) or not prefix:
            raise ValueError("prefix must be a non-empty string")
        normalized_prefix = prefix if prefix.startswith("/") else f"/{prefix}"

        def decorator(function):
            async def dispatch(bot, inline_message):
                if not inline_message.text.startswith(normalized_prefix):
                    return
                return await self._invoke(function, bot, inline_message)

            self.on_inline_query(button_id)(dispatch)
            return function
        return decorator

    def on_event(self, event_type: Any = None):
        """Register a handler for non-message update events."""
        allowed = None if event_type is None else (
            {event_type} if isinstance(event_type, str) else set(event_type)
        )
        def decorator(function):
            self._event_handlers.append({"function": function, "event_types": allowed})
            return function
        return decorator

    def on_update(self, event_type: Any = None):
        return self.on_event(event_type)

    async def load_plugin(self, plugin: Any, *, name: str | None = None) -> str:
        return await self.plugins.load(plugin, name=name)

    async def unload_plugin(self, name: str) -> bool:
        return await self.plugins.unload(name)

    def get_plugins(self) -> list[str]:
        return self.plugins.list_plugins()

    def webhook_app(
        self, *, path: str = "/webhook", secret_token: str | None = None,
        max_body_bytes: int = 1024 * 1024, max_concurrent_updates: int = 32,
        deduplicate_updates: int = 4096,
    ) -> WebhookApp:
        """Create an ASGI webhook app; mount it in your ASGI server."""
        return WebhookApp(
            self, path=path, secret_token=secret_token,
            max_body_bytes=max_body_bytes,
            max_concurrent_updates=max_concurrent_updates,
            deduplicate_updates=deduplicate_updates,
        )

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def is_ready(self) -> bool:
        return self._ready_event.is_set()

    def include_router(self, router: Router) -> Router:
        if not isinstance(router, Router):
            raise TypeError("include_router expects a Router instance")
        if router not in self._routers:
            self._routers.append(router)
        return router

    async def _run_registered_handler(self, function, message, *args):
        return await self.middleware.run(self, message, function, *args)

    async def _dispatch_routers(self, update: dict[str, Any]) -> None:
        for router in tuple(self._routers):
            await router.dispatch(self, update)

    async def get_state(self, key: str, *, namespace: str = "default", default: Any = None):
        return await self.state.get(key, namespace=namespace, default=default)

    async def set_state(self, key: str, value: Any, *, namespace: str = "default", ttl: float | None = None):
        await self.state.set(key, value, namespace=namespace, ttl=ttl)

    async def delete_state(self, key: str, *, namespace: str = "default") -> bool:
        return await self.state.delete(key, namespace=namespace)

    async def clear_state(self, *, namespace: str | None = None) -> int:
        return await self.state.clear(namespace=namespace)

    async def wait_for_message(self, chat_id: str, **options: Any):
        return await self.conversations.wait_for_message(chat_id, **options)

    async def ask(self, chat_id: str, text: str, **options: Any):
        return await self.conversations.ask(chat_id, text, **options)

    async def ask_choice(self, chat_id: str, text: str, choices: list[str], **options: Any):
        return await self.conversations.ask_choice(chat_id, text, choices, **options)

    async def ask_confirm(self, chat_id: str, text: str, **options: Any):
        return await self.conversations.ask_confirm(chat_id, text, **options)

    async def wait_for_callback(self, chat_id: str, **options: Any):
        return await self.conversations.wait_for_callback(chat_id, **options)

    def cancel_ask(self, chat_id: str, **options: Any) -> int:
        return self.conversations.cancel_ask(chat_id, **options)

    def get_pending_asks(self) -> list[dict[str, Any]]:
        return self.conversations.get_pending_asks()

    def clear_pending_asks(self) -> int:
        return self.conversations.clear_pending_asks()

    def conversation(self, chat_id: str, **options: Any) -> Conversation:
        return self.conversations.conversation(chat_id, **options)

    async def _report_handler_error(self, error: BaseException) -> None:
        if not self._error_handlers:
            raise error
        for error_handler in tuple(self._error_handlers):
            await self._invoke(error_handler, self, error)

    async def _invoke(self, function, *args):
        result = function(*args)
        if inspect.isawaitable(result):
            return await result
        return result

    async def _dispatch_update(self, update: dict[str, Any]) -> None:
        if not isinstance(update, dict):
            raise ProtocolError("getUpdates returned an update that is not an object")
        update_type = update.get("type")
        if update_type == "ReceiveQuery":
            inline_message = InlineMessage(self, update.get("inline_message") or {})
            self.conversations.resolve_callback(inline_message)
            for registry in (self._callback_handlers, self._inline_query_handlers):
                for entry in tuple(registry):
                    button_id = entry["button_id"]
                    if button_id is not None and button_id != inline_message.button_id:
                        continue
                    try:
                        await self._run_registered_handler(entry["function"], inline_message, self, inline_message)
                    except Exception as exc:
                        await self._report_handler_error(exc)
            await self._dispatch_routers(update)
            return
        if update_type not in {"NewMessage", "UpdatedMessage"}:
            for entry in tuple(self._event_handlers):
                event_types = entry["event_types"]
                if event_types is not None and update_type not in event_types:
                    continue
                try:
                    await self._run_registered_handler(entry["function"], update, self, update)
                except Exception as exc:
                    await self._report_handler_error(exc)
            await self._dispatch_routers(update)
            return
        if update_type == "NewMessage":
            message = Message(self, update)
            handlers = self._message_handlers
        elif update_type == "UpdatedMessage":
            message = Message(self, update)
            handlers = self._edited_message_handlers
        else:
            return

        if update_type == "NewMessage":
            self.conversations.resolve_message(message)

        for entry in tuple(handlers):
            try:
                if entry["commands"] is not None:
                    command_text = message.text.lstrip()
                    if not command_text.startswith("/"):
                        continue
                    parts = command_text[1:].split(maxsplit=1)
                    command = parts[0].split("@", 1)[0] if parts else ""
                    if command not in entry["commands"]:
                        continue
                    message.args = command_text.split()[1:]
                predicate = entry["filters"]
                if predicate is not None:
                    passed = predicate(message)
                    if inspect.isawaitable(passed):
                        passed = await passed
                    if not passed:
                        continue
                await self._run_registered_handler(entry["function"], message, self, message)
            except Exception as exc:
                await self._report_handler_error(exc)
        await self._dispatch_routers(update)

    async def start(
        self, *, poll_interval: float = 1.0, update_limit: int = 100,
        retry_initial_delay: float = 0.5, retry_max_delay: float = 30.0,
    ) -> None:
        """Poll updates with bounded exponential retry for transient network failures."""
        if isinstance(poll_interval, bool) or not isinstance(poll_interval, (int, float)) or not math.isfinite(poll_interval) or poll_interval <= 0:
            raise ValueError("poll_interval must be a finite number greater than zero")
        if isinstance(update_limit, bool) or not isinstance(update_limit, int) or not 1 <= update_limit <= 100:
            raise ValueError("update_limit must be between 1 and 100")
        if isinstance(retry_initial_delay, bool) or not isinstance(retry_initial_delay, (int, float)) or not math.isfinite(retry_initial_delay) or retry_initial_delay <= 0:
            raise ValueError("retry_initial_delay must be a finite number greater than zero")
        if isinstance(retry_max_delay, bool) or not isinstance(retry_max_delay, (int, float)) or not math.isfinite(retry_max_delay) or retry_max_delay < retry_initial_delay:
            raise ValueError("retry_max_delay must be finite and at least retry_initial_delay")
        if self._running:
            raise RuntimeError("This Webot instance is already running")
        self._stop_event = asyncio.Event()
        stop_event = self._stop_event
        self._running = True
        self._started_at = time.monotonic()
        retry_delay = retry_initial_delay
        try:
            if self.persist_offset and self._offset_id is None:
                await self.load_offset_id()
            await self.plugins.setup_all()
            for handler in tuple(self._startup_handlers):
                await self._invoke(handler)
            self._ready_event.set()
            semaphore = asyncio.Semaphore(self.max_concurrent_handlers)
            while self._running:
                request_task = asyncio.create_task(
                    self.get_updates(offset_id=self._offset_id, limit=update_limit)
                )
                stop_task = asyncio.create_task(stop_event.wait())
                try:
                    done, _ = await asyncio.wait(
                        (request_task, stop_task),
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                except BaseException:
                    request_task.cancel()
                    stop_task.cancel()
                    await asyncio.gather(
                        request_task, stop_task, return_exceptions=True
                    )
                    raise
                if request_task not in done:
                    request_task.cancel()
                    await asyncio.gather(request_task, return_exceptions=True)
                    break
                stop_task.cancel()
                await asyncio.gather(stop_task, return_exceptions=True)
                try:
                    response = request_task.result()
                except (TransportError, HTTPError) as exc:
                    retryable = isinstance(exc, TransportError) or (
                        isinstance(exc, HTTPError)
                        and exc.status_code is not None
                        and (exc.status_code in {408, 425, 429} or exc.status_code >= 500)
                    )
                    if not retryable:
                        raise
                    try:
                        await asyncio.wait_for(stop_event.wait(), timeout=retry_delay)
                        break
                    except TimeoutError:
                        pass
                    retry_delay = min(retry_delay * 2, retry_max_delay)
                    continue
                retry_delay = retry_initial_delay
                data = response.get("data", response)
                updates = data.get("updates", []) if isinstance(data, dict) else []
                if not isinstance(updates, list):
                    raise ProtocolError("getUpdates returned a non-list 'updates' field")
                async def dispatch_group(group):
                    # Preserve FIFO for one chat while keeping unrelated chats concurrent.
                    for update in group:
                        async with semaphore:
                            await self._dispatch_update(update)

                if updates:
                    groups: dict[tuple[str, str], list[Any]] = {}
                    for index, update in enumerate(updates):
                        if isinstance(update, dict):
                            nested = (
                                update.get("inline_message")
                                or update.get("new_message")
                                or update.get("updated_message")
                                or {}
                            )
                            chat_id = update.get("chat_id") or (
                                nested.get("chat_id") if isinstance(nested, dict) else None
                            )
                            key = ("chat", str(chat_id)) if chat_id is not None else ("update", str(index))
                        else:
                            key = ("update", str(index))
                        groups.setdefault(key, []).append(update)
                    dispatch_tasks = [
                        asyncio.create_task(dispatch_group(group))
                        for group in groups.values()
                    ]
                    try:
                        await asyncio.gather(*dispatch_tasks)
                    except BaseException:
                        # gather() propagates the first exception but does not
                        # cancel its siblings. Explicitly drain every group so
                        # no handler survives a failed update batch.
                        for task in dispatch_tasks:
                            if not task.done():
                                task.cancel()
                        await asyncio.gather(*dispatch_tasks, return_exceptions=True)
                        raise
                    next_offset = data.get("next_offset_id")
                    if next_offset is not None:
                        self._offset_id = str(next_offset)
                        if self.persist_offset:
                            await self.save_offset_id()
                else:
                    try:
                        await asyncio.wait_for(stop_event.wait(), timeout=poll_interval)
                    except TimeoutError:
                        pass
        finally:
            self._running = False
            self._ready_event.clear()
            pending_tasks = tuple(self._background_tasks)
            for task in pending_tasks:
                task.cancel()
            if pending_tasks:
                await asyncio.gather(*pending_tasks, return_exceptions=True)
            shutdown_error: BaseException | None = None
            for handler in tuple(self._shutdown_handlers):
                try:
                    await self._invoke(handler)
                except BaseException as exc:
                    if shutdown_error is None:
                        shutdown_error = exc
            try:
                await self.plugins.shutdown_all()
            except BaseException as exc:
                if shutdown_error is None:
                    shutdown_error = exc
            finally:
                self._stop_event = None
            if shutdown_error is not None:
                raise shutdown_error

    def _request_stop(self) -> None:
        self._running = False
        if self._stop_event is not None:
            self._stop_event.set()

    async def stop(self) -> None:
        """Request a graceful stop and interrupt an idle/in-flight poll."""
        self._request_stop()

    def run(
        self, *, poll_interval: float = 1.0, update_limit: int = 100,
        retry_initial_delay: float = 0.5, retry_max_delay: float = 30.0,
    ):
        """Start polling; return a Task inside asyncio or block outside it."""
        options = {
            "poll_interval": poll_interval,
            "update_limit": update_limit,
            "retry_initial_delay": retry_initial_delay,
            "retry_max_delay": retry_max_delay,
        }
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.start(**options))
        return loop.create_task(self.start(**options))

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def available_request_slots(self) -> int:
        """Number of immediately available native request slots."""
        return self._client.available_request_slots()


# Robot remains as a compatibility alias; Webot is the canonical public name.
Robot = Webot
from .sync import Bot, SyncScheduledTask

__all__ = [
    "APIError", "Bot", "SyncScheduledTask", "ChatKeypadBuilder", "CapacityError", "HTTPError", "NativeClient",
    "ProtocolError", "ResponseLimitError", "Robot", "TransportError", "TransferError", "TransferLimitError",
    "InlineBuilder", "InlineMessage", "JoinResult", "Message", "Webot", "WebukaError", "Router", "MiddlewareManager", "MiddlewarePriority", "Conversation", "ConversationManager", "WebhookApp", "PluginManager", "MemoryStateStore", "SQLiteStateStore", "StateCapacityError", "__version__", "filters", "version",
]
