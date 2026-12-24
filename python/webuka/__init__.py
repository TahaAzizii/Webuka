"""Webuka: a Rust-powered SDK for the Rubika Bot API.

Keep this module deliberately thin: API payload construction belongs here,
while HTTP, concurrency control and serialization belong to the Rust core.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import logging
import math
import mimetypes
import sys
import time
import uuid
from collections import OrderedDict
from typing import Any, Iterable
from urllib.parse import urlsplit

_DEFAULT_PARSE_MODE = object()

from ._native import NativeClient, NativePollScheduler, NativePollingOffset, NativeRetryPolicy, NativeUpdateQueue, match_handler_indices, parse_poll_response, version
from .models import (
    AuxDataInfo, ContactInfo, FileInfo, ForwardedFromInfo, InlineMessage, JoinResult,
    LiveLocationInfo, LocationInfo, Message, PollInfo, PollStatusInfo, StickerInfo, Update,
    _is_active_member, _member_payload, _member_status,
)
from .keyboards import ChatKeypadBuilder, InlineBuilder, create_simple_keyboard
from .formatting import HTML, Markdown, GlyphWeaver, parse_text_metadata
from .router import Router
from .middleware import MiddlewareExecutionError, MiddlewareManager, MiddlewarePriority
from .conversations import Conversation, ConversationManager
from .webhook import WebhookApp
from .plugins import PluginManager
from .storage import MemoryStateStore, SQLiteStateStore, StateCapacityError
from . import filters
from .validation import (
    finite_number as _finite_number,
    normalize_commands as _normalize_commands,
    normalize_event_types as _normalize_event_types,
    optional_nonempty_string as _optional_nonempty_string,
)
from .errors import (
    APIError,
    CallbackError,
    AuthenticationError,
    CapacityError,
    ClientHTTPError,
    HTTPError,
    LocalFileError,
    NetworkConnectionError,
    NetworkDNSError,
    NetworkTLSError,
    NetworkTimeoutError,
    PermissionDeniedError,
    ProtocolError,
    RateLimitError,
    RequestTimeoutError,
    ResponseLimitError,
    ServerError,
    TransportError,
    TransferError,
    TransferHTTPError,
    TransferLimitError,
    TransferTimeoutError,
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
        max_concurrent_transfers: int = 4,
        api_max_retries: int = 3,
        api_retry_initial_delay: float = 0.5,
        api_retry_max_delay: float = 8.0,
        api_retry_max_after: float = 30.0,
        max_concurrent_handlers: int = 32,
        max_background_tasks: int = 1000,
        max_message_sessions: int = 10000,
        message_session_ttl: float = 86400,
        state_store: Any = None,
        state_db: str | None = None,
        persist_offset: bool = False,
        offset_key: str = "polling",
        polling_lease_ttl: float | None = None,
        parse_mode: str | None = "Markdown",
    ) -> None:
        timeout = _finite_number(timeout, "timeout")
        if timeout <= 0 or timeout > 31_536_000:
            raise ValueError("timeout must be finite and between zero and one year")
        for name, value in (
            ("max_concurrent_requests", max_concurrent_requests),
            ("max_response_bytes", max_response_bytes),
            ("max_upload_bytes", max_upload_bytes),
            ("max_concurrent_transfers", max_concurrent_transfers),
            ("max_concurrent_handlers", max_concurrent_handlers),
            ("max_background_tasks", max_background_tasks),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if max_concurrent_requests > 1024:
            raise ValueError("max_concurrent_requests must not exceed 1024")
        if max_response_bytes > 1024 * 1024 * 1024:
            raise ValueError("max_response_bytes must not exceed 1 GiB")
        if max_upload_bytes > 1024 * 1024 * 1024:
            raise ValueError("max_upload_bytes must not exceed 1 GiB")
        if max_concurrent_transfers > 1024:
            raise ValueError("max_concurrent_transfers must not exceed 1024")
        if isinstance(api_max_retries, bool) or not isinstance(api_max_retries, int) or not 0 <= api_max_retries <= 10:
            raise ValueError("api_max_retries must be an integer between 0 and 10")
        api_retry_initial_delay = _finite_number(api_retry_initial_delay, "api_retry_initial_delay")
        api_retry_max_delay = _finite_number(api_retry_max_delay, "api_retry_max_delay")
        api_retry_max_after = _finite_number(api_retry_max_after, "api_retry_max_after")
        if not 0 < api_retry_initial_delay <= 60:
            raise ValueError("api_retry_initial_delay must be between 0 and 60 seconds")
        if not api_retry_initial_delay <= api_retry_max_delay <= 300:
            raise ValueError("api_retry_max_delay must be at least api_retry_initial_delay and at most 300 seconds")
        if not 0 <= api_retry_max_after <= 300:
            raise ValueError("api_retry_max_after must be between 0 and 300 seconds")
        max_requests_per_second = _finite_number(
            max_requests_per_second, "max_requests_per_second"
        )
        if (
            max_requests_per_second < 0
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
        if isinstance(max_message_sessions, bool) or not isinstance(max_message_sessions, int) or not 1 <= max_message_sessions <= 1_000_000:
            raise ValueError("max_message_sessions must be between 1 and 1000000")
        message_session_ttl = _finite_number(message_session_ttl, "message_session_ttl")
        if not 1 <= message_session_ttl <= 2_592_000:
            raise ValueError("message_session_ttl must be between 1 second and 30 days")
        if parse_mode is not None and not isinstance(parse_mode, str):
            raise TypeError("parse_mode must be None or a string")
        if parse_mode is not None and parse_mode.upper() not in {"MARKDOWN", "HTML"}:
            raise ValueError("parse_mode must be None, 'Markdown', or 'HTML'")
        self.parse_mode = parse_mode
        self.max_message_sessions = max_message_sessions
        self.message_session_ttl = message_session_ttl
        self._message_sessions: dict[str, tuple[dict[str, Any], float]] = {}
        self._message_history_enabled = False
        self._message_history_limit = 1000
        self._message_history_lock = asyncio.Lock()
        self.max_concurrent_requests = max_concurrent_requests
        self._message_handlers: list[dict[str, Any]] = []
        self._edited_message_handlers: list[dict[str, Any]] = []
        self._startup_handlers: list[Any] = []
        self._shutdown_handlers: list[Any] = []
        self._error_handlers: list[Any] = []
        self._callback_handlers: list[dict[str, Any]] = []
        self._inline_query_handlers: list[dict[str, Any]] = []
        self._event_handlers: list[dict[str, Any]] = []
        self._update_handlers: list[dict[str, Any]] = []
        self.middleware = MiddlewareManager()
        self._routers: list[Router] = []
        self.conversations = ConversationManager(self)
        self.plugins = PluginManager(self)
        if state_store is not None and state_db is not None:
            raise ValueError("pass either state_store or state_db, not both")
        if state_db is not None and (
            not isinstance(state_db, str) or not state_db.strip()
        ):
            raise ValueError("state_db must be None or a non-empty path string")
        if not isinstance(persist_offset, bool):
            raise TypeError("persist_offset must be a boolean")
        self.state = (
            state_store
            if state_store is not None
            else (SQLiteStateStore(state_db) if state_db else MemoryStateStore())
        )
        # Polling deduplication is keyed only by provider-supplied stable update_id.
        # The local cache is bounded; SQLite additionally persists successful
        # dispatch markers so a replay after cursor persistence can be suppressed.
        self._polling_dedup_ttl = 86_400.0
        self._polling_seen_updates: OrderedDict[str, float] = OrderedDict()
        self._polling_inflight_updates: dict[str, asyncio.Event] = {}
        self._polling_dedup_lock = asyncio.Lock()
        self._polling_dedup_namespace = "webuka.polling.dedup"
        for required_method in ("get", "set", "delete", "clear", "ttl"):
            if not callable(getattr(self.state, required_method, None)):
                raise TypeError(f"state_store must implement {required_method}()")
        self._running = False
        self._polling_task: asyncio.Task[Any] | None = None
        self._stop_event: asyncio.Event | None = None
        self._created_at = time.monotonic()
        self._started_at: float | None = None
        self._ready_event = asyncio.Event()
        self._background_tasks: set[asyncio.Future[Any]] = set()
        self._background_tasks_closing = False
        self._native_offset = NativePollingOffset()
        if not isinstance(offset_key, str) or not offset_key.strip():
            raise ValueError("offset_key must be a non-empty string")
        self.persist_offset = persist_offset
        self.offset_key = offset_key.strip()
        self._polling_dedup_identity = hashlib.sha256(
            (base_url.rstrip("/") + "\0" + token + "\0" + self.offset_key).encode("utf-8")
        ).hexdigest()[:24]
        if polling_lease_ttl is not None:
            polling_lease_ttl = _finite_number(
                polling_lease_ttl, "polling_lease_ttl"
            )
            if polling_lease_ttl < 0.3 or polling_lease_ttl > 86_400:
                raise ValueError(
                    "polling_lease_ttl must be between 0.3 seconds and one day"
                )
            if not persist_offset:
                raise ValueError("polling_lease_ttl requires persist_offset=True")
            for required_method in (
                "acquire_lease", "renew_lease", "release_lease", "set_with_lease"
            ):
                if not callable(getattr(self.state, required_method, None)):
                    raise TypeError(
                        f"polling lease requires state_store.{required_method}()"
                    )
        self.polling_lease_ttl = polling_lease_ttl
        self._polling_lease_owner: str | None = None
        self._polling_lease_token: int | None = None
        self._polling_lease_lost = False

        self.api = _APIProxy(self)
        self._client = NativeClient(
            token=token,
            base_url=base_url,
            timeout_seconds=timeout,
            max_concurrent_requests=max_concurrent_requests,
            max_requests_per_second=max_requests_per_second,
            max_response_bytes=max_response_bytes,
            max_upload_bytes=max_upload_bytes,
            max_concurrent_transfers=max_concurrent_transfers,
            api_max_retries=api_max_retries,
            api_retry_initial_delay=api_retry_initial_delay,
            api_retry_max_delay=api_retry_max_delay,
            api_retry_max_after=api_retry_max_after,
        )

    def _get_message_session(self, chat_id: str) -> dict[str, Any]:
        """Return a bounded, TTL-managed in-process session for one chat."""
        if not isinstance(chat_id, str) or not chat_id:
            raise ValueError("chat_id must be a non-empty string")
        now = time.monotonic()
        # Sessions are kept in LRU order and every access refreshes both
        # their position and expiry. With one shared TTL, expiry order is
        # therefore identical to LRU order: inspect only the oldest entries.
        while self._message_sessions:
            oldest_key = next(iter(self._message_sessions))
            _, expires_at = self._message_sessions[oldest_key]
            if expires_at > now:
                break
            self._message_sessions.pop(oldest_key, None)
        current = self._message_sessions.pop(chat_id, None)
        if current is not None and current[1] > now:
            data = current[0]
        else:
            if len(self._message_sessions) >= self.max_message_sessions:
                oldest_key = next(iter(self._message_sessions))
                self._message_sessions.pop(oldest_key, None)
            data = {}
        self._message_sessions[chat_id] = (data, now + self.message_session_ttl)
        return data

    def clear_message_sessions(self, chat_id: str | None = None) -> int:
        """Clear all message sessions or one chat's session; return entries removed."""
        if chat_id is None:
            removed = len(self._message_sessions)
            self._message_sessions.clear()
            return removed
        if not isinstance(chat_id, str) or not chat_id:
            raise ValueError("chat_id must be a non-empty string")
        return int(self._message_sessions.pop(chat_id, None) is not None)

    @staticmethod
    def _message_history_key(chat_id: str, message_id: str) -> str:
        return json.dumps([chat_id, message_id], ensure_ascii=False, separators=(",", ":"))

    async def save_message(self, message: Message) -> None:
        """Save a message snapshot in the configured bounded state store."""
        # The synchronous facade passes SyncMessage wrappers to user handlers.
        # Accept those wrappers without weakening validation of arbitrary objects.
        wrapped_message = getattr(message, "_message", None)
        if isinstance(wrapped_message, Message):
            message = wrapped_message
        if not isinstance(message, Message):
            raise TypeError("message must be a Webuka Message or SyncMessage instance")
        if not message.chat_id or not message.message_id:
            raise ValueError("message must have non-empty chat_id and message_id")
        record = {
            "chat_id": message.chat_id,
            "message_id": message.message_id,
            "sender_id": message.sender_id,
            "text": message.text,
            "raw_data": message.raw_data,
            "time": message.time,
            "saved_at": time.time(),
        }
        record_key = self._message_history_key(message.chat_id, message.message_id)
        async with self._message_history_lock:
            index = await self.state.get(
                "index", namespace="webuka.message_history", default=[]
            )
            if not isinstance(index, list):
                index = []
            index = [
                item for item in index
                if isinstance(item, dict)
                and (item.get("chat_id"), item.get("message_id"))
                != (message.chat_id, message.message_id)
            ]
            index.append({
                "chat_id": message.chat_id,
                "message_id": message.message_id,
            })
            overflow = max(0, len(index) - self._message_history_limit)
            removed = index[:overflow]
            index = index[overflow:]
            await self.state.set(
                record_key, record, namespace="webuka.message_history"
            )
            for item in removed:
                old_chat = item.get("chat_id")
                old_message = item.get("message_id")
                if isinstance(old_chat, str) and isinstance(old_message, str):
                    await self.state.delete(
                        self._message_history_key(old_chat, old_message),
                        namespace="webuka.message_history",
                    )
            await self.state.set(
                "index", index, namespace="webuka.message_history"
            )

    async def get_message(self, chat_id: str, message_id: str) -> dict[str, Any] | None:
        """Retrieve a saved message snapshot, or None when it is absent."""
        if not isinstance(chat_id, str) or not chat_id:
            raise ValueError("chat_id must be a non-empty string")
        if not isinstance(message_id, str) or not message_id:
            raise ValueError("message_id must be a non-empty string")
        return await self.state.get(
            self._message_history_key(chat_id, message_id),
            namespace="webuka.message_history",
        )

    def start_save_message(self, max_messages: int = 1000) -> None:
        """Automatically save incoming and edited messages, keeping only the newest N."""
        if isinstance(max_messages, bool) or not isinstance(max_messages, int):
            raise TypeError("max_messages must be an integer")
        if not 1 <= max_messages <= 1_000_000:
            raise ValueError("max_messages must be between 1 and 1000000")
        self._message_history_limit = max_messages
        self._message_history_enabled = True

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

    async def get_avatar_me(
        self, save_as: str | None = None, *, max_bytes: int | None = None,
        progress_callback: Any = None,
    ) -> str | None:
        """Return the bot avatar URL and optionally stream it to a local file."""
        if progress_callback is not None and (
            not callable(progress_callback) or inspect.iscoroutinefunction(progress_callback)
        ):
            raise TypeError("progress_callback must be a synchronous callable")
        me = await self.get_me()
        data = me.get("data", {}) if isinstance(me, dict) else {}
        bot_info = data.get("bot", {}) if isinstance(data, dict) else {}
        avatar = bot_info.get("avatar", {}) if isinstance(bot_info, dict) else {}
        file_id = avatar.get("file_id") if isinstance(avatar, dict) else None
        if not isinstance(file_id, str) or not file_id.strip():
            return None
        file_info = await self.get_file(file_id.strip())
        download_url = self._extract_download_url(file_info)
        if save_as is not None:
            await self._download_url(
                download_url, save_as, max_bytes=max_bytes,
                progress_callback=progress_callback,
            )
        return download_url

    async def get_updates(
        self, *, offset_id: str | None = None, limit: int | None = None
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if offset_id is not None:
            params["offset_id"] = offset_id
        if limit is not None:
            params["limit"] = limit
        return await self.api_call("getUpdates", **params)

    async def _format_message_text(
        self, text: str, *, parse_mode: str | None = None,
        meta_data: dict[str, Any] | None = None,
    ) -> tuple[str, dict[str, Any] | None]:
        if meta_data:
            if not isinstance(meta_data, dict):
                raise TypeError("meta_data must be a dictionary or None")
            return text, meta_data
        if meta_data is not None and not isinstance(meta_data, dict):
            raise TypeError("meta_data must be a dictionary or None")
        mode = parse_mode
        if mode is None:
            return text, None
        from .formatting import parse_text_metadata
        parsed = parse_text_metadata(text, mode)
        return parsed["text"], parsed.get("metadata")

    async def send_message(
        self,
        chat_id: str,
        text: str,
        chat_keypad: dict[str, Any] | None = None,
        inline_keypad: dict[str, Any] | None = None,
        disable_notification: bool = False,
        reply_to_message_id: str | None = None,
        chat_keypad_type: str | None = None,
        delete_after: int | float | None = None,
        parse_mode: str | None | object = _DEFAULT_PARSE_MODE,
        meta_data: dict[str, Any] | None = None,
        **options: Any,
    ) -> dict[str, Any]:
        """Send a message with Rubka-compatible positional options and formatting."""
        if not isinstance(chat_id, str) or not chat_id:
            raise ValueError("chat_id must be a non-empty string")
        if not isinstance(text, str):
            raise TypeError("text must be a string")
        if not isinstance(disable_notification, bool):
            raise TypeError("disable_notification must be a boolean")
        if delete_after is not None:
            delete_after = _finite_number(delete_after, "delete_after")
            if delete_after < 0:
                raise ValueError("delete_after must be non-negative")
        selected_parse_mode = self.parse_mode if parse_mode is _DEFAULT_PARSE_MODE else parse_mode
        text, metadata = await self._format_message_text(
            text, parse_mode=selected_parse_mode, meta_data=meta_data
        )
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "disable_notification": disable_notification,
        }
        if metadata is not None:
            payload["metadata"] = metadata
        if chat_keypad:
            payload["chat_keypad"] = chat_keypad
            payload["chat_keypad_type"] = chat_keypad_type or "New"
        if inline_keypad:
            payload["inline_keypad"] = inline_keypad
        if reply_to_message_id:
            payload["reply_to_message_id"] = reply_to_message_id
        payload.update(options)
        result = await self.api_call("sendMessage", **payload)
        if delete_after:
            data = result.get("data") if isinstance(result, dict) else None
            message_id = (
                data.get("message_id") if isinstance(data, dict)
                else result.get("message_id") if isinstance(result, dict)
                else None
            )
            if message_id:
                self.add_task(
                    self.delete_after(chat_id, str(message_id), delay=delete_after)
                )
        return result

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

    async def send_location(
        self, chat_id: str, latitude: str | float, longitude: str | float,
        disable_notification: bool = False, inline_keypad: dict[str, Any] | None = None,
        reply_to_message_id: str | None = None,
        chat_keypad_type: str | None = None, **params: Any,
    ) -> dict[str, Any]:
        """Send coordinates using Rubika's string-valued wire fields."""
        def coordinate(value: str | float, name: str, minimum: float, maximum: float) -> str:
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                raise ValueError(f"{name} must be a numeric coordinate")
            result = value.strip() if isinstance(value, str) else str(value)
            try:
                number = float(result)
            except ValueError:
                raise ValueError(f"{name} must be a numeric coordinate") from None
            if not math.isfinite(number) or not minimum <= number <= maximum:
                raise ValueError(f"{name} must be between {minimum} and {maximum}")
            return result

        latitude_value = coordinate(latitude, "latitude", -90.0, 90.0)
        longitude_value = coordinate(longitude, "longitude", -180.0, 180.0)
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "latitude": latitude_value,
            "longitude": longitude_value,
            "disable_notification": disable_notification,
        }
        if inline_keypad:
            payload["inline_keypad"] = inline_keypad
        if reply_to_message_id:
            payload["reply_to_message_id"] = reply_to_message_id
        if chat_keypad_type:
            payload["chat_keypad_type"] = chat_keypad_type
        payload.update(params)
        return await self.api_call("sendLocation", **payload)

    async def send_contact(
        self, chat_id: str, first_name: str, last_name: str, phone_number: str,
        inline_keypad: dict[str, Any] | None = None,
        chat_keypad: dict[str, Any] | None = None,
        chat_keypad_type: str | None = None, **params: Any,
    ) -> dict[str, Any]:
        return await self.api_call(
            "sendContact",
            chat_id=chat_id,
            first_name=first_name,
            last_name=last_name,
            phone_number=phone_number,
            inline_keypad=inline_keypad,
            chat_keypad=chat_keypad,
            chat_keypad_type=chat_keypad_type,
            **params,
        )

    async def get_chat(self, chat_id: str) -> dict[str, Any]:
        return await self.api_call("getChat", chat_id=chat_id)

    async def get_chat_info(self, chat_id: str) -> dict[str, Any]:
        """Alias for the documented getChat endpoint."""
        return await self.get_chat(chat_id)

    async def get_chat_type(self, **params: Any) -> dict[str, Any]:
        return await self.api.get_chat_type(**params)

    async def get_all_member(
        self,
        channel_guid: str,
        search_text: str | None = None,
        start_id: str | None = None,
        just_get_guids: bool = False,
    ) -> dict[str, Any]:
        """Return channel members using Rubka's getChatAllMembers API."""
        if not isinstance(channel_guid, str) or not channel_guid.strip():
            raise ValueError("channel_guid must be a non-empty string")
        if search_text is not None and not isinstance(search_text, str):
            raise TypeError("search_text must be a string or None")
        if start_id is not None and not isinstance(start_id, str):
            raise TypeError("start_id must be a string or None")
        if not isinstance(just_get_guids, bool):
            raise TypeError("just_get_guids must be a boolean")
        params: dict[str, Any] = {
            "objectGuid": channel_guid,
            "justGetGuids": just_get_guids,
        }
        if search_text is not None:
            params["searchText"] = search_text
        if start_id is not None:
            params["startId"] = start_id
        return await self.api_call("getChatAllMembers", **params)

    async def get_chat_members(
        self, chat_id: str, start_id: str = ""
    ) -> dict[str, Any]:
        """Get chat members; positional arguments match Rubka."""
        return await self.api_call(
            "getChatMembers", chat_id=chat_id, start_id=start_id
        )

    async def get_chat_member_count(self, chat_id: str) -> dict[str, Any]:
        return await self.api_call("getChatMemberCount", chat_id=chat_id)

    async def get_chat_admins(self, chat_id: str) -> dict[str, Any]:
        return await self.api_call("getChatAdmins", chat_id=chat_id)

    async def get_admin_chat(self, chat_id: str) -> dict[str, Any]:
        return await self.api_call("getChatAdministrators", chat_id=chat_id)

    async def get_chat_member(self, chat_id: str, user_id: str) -> dict[str, Any]:
        return await self.api_call(
            "getChatMember", chat_id=chat_id, user_id=user_id
        )

    async def is_joined(self, chat_id: str, user_id: str) -> bool:
        if not isinstance(chat_id, str) or not chat_id.strip():
            raise ValueError("chat_id must be a non-empty string")
        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("user_id must be a non-empty string")
        response = await self.get_chat_member(chat_id=chat_id, user_id=user_id)
        return _is_active_member(_member_payload(response))

    async def check_join(self, chat_id: str, user_id: str) -> bool:
        return await self.is_joined(chat_id, user_id)

    async def member_is_joined(self, chat_id: str, user_id: str) -> bool:
        return await self.is_joined(chat_id, user_id)

    async def member_is_admin(self, chat_id: str, user_id: str) -> bool:
        if not isinstance(chat_id, str) or not chat_id.strip():
            raise ValueError("chat_id must be a non-empty string")
        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("user_id must be a non-empty string")
        response = await self.get_chat_member(chat_id=chat_id, user_id=user_id)
        member = _member_payload(response)
        return _member_status(member) in {"admin", "administrator", "creator", "owner"}

    async def member_is_owner(self, chat_id: str, user_id: str) -> bool:
        if not isinstance(chat_id, str) or not chat_id.strip():
            raise ValueError("chat_id must be a non-empty string")
        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("user_id must be a non-empty string")
        response = await self.get_chat_member(chat_id=chat_id, user_id=user_id)
        member = _member_payload(response)
        return _member_status(member) in {"creator", "owner"}

    async def get_admin_permissions(self, **params: Any) -> dict[str, Any]:
        return await self.api.get_admin_permissions(**params)

    async def get_name(self, chat_id: str) -> str:
        """Return a display name; preserve Rubka's 'null' fallback on errors."""
        try:
            chat = await self.get_chat(chat_id)
            chat_info = chat.get("data", {}).get("chat", {})
            chat_type = chat_info.get("chat_type", "").lower()
            if chat_type == "user":
                first_name = chat_info.get("first_name", "")
                last_name = chat_info.get("last_name", "")
                full_name = f"{first_name} {last_name}".strip()
                return full_name if full_name else "null"
            if chat_type in {"group", "channel"}:
                title = chat_info.get("title", "")
                return title if title else "null"
            return "null"
        except Exception:
            return "null"

    async def get_username(self, chat_id: str) -> str | None:
        """Return the username, preserving Rubka's missing-key fallback."""
        chat_info = await self.get_chat(chat_id)
        return chat_info.get("data", {}).get("chat", {}).get("username", "None")

    async def set_chat_title(
        self, chat_id: str, title: str
    ) -> dict[str, Any]:
        return await self.api_call("editChatTitle", chat_id=chat_id, title=title)

    async def set_chat_description(
        self, chat_id: str, description: str
    ) -> dict[str, Any]:
        return await self.api_call(
            "editChatDescription", chat_id=chat_id, description=description
        )

    async def set_chat_photo(
        self, chat_id: str, file_id: str
    ) -> dict[str, Any]:
        return await self.api_call(
            "editChatPhoto", chat_id=chat_id, file_id=file_id
        )

    async def remove_chat_photo(self, chat_id: str) -> dict[str, Any]:
        return await self.api_call(
            "editChatPhoto", chat_id=chat_id, file_id="Remove"
        )

    async def add_member_chat(
        self, chat_id: str, user_ids: list[str]
    ) -> dict[str, Any]:
        """Add one or more members using Rubka's positional argument order."""
        return await self.api_call(
            "addChatMembers", chat_id=chat_id, user_id=user_ids
        )

    async def _run_bounded_member_actions(
        self,
        action: Any,
        chat_id: str,
        user_ids: list[str],
    ) -> list[dict[str, Any]]:
        """Run member actions in bounded batches while preserving input order."""
        if not isinstance(chat_id, str) or not chat_id.strip():
            raise ValueError("chat_id must be a non-empty string")
        if not isinstance(user_ids, list):
            raise TypeError("user_ids must be a list of user ID strings")
        if any(
            not isinstance(user_id, str) or not user_id.strip()
            for user_id in user_ids
        ):
            raise ValueError("user_ids must contain only non-empty strings")

        results: list[dict[str, Any]] = []
        batch_size = self.max_concurrent_requests
        for start in range(0, len(user_ids), batch_size):
            batch = user_ids[start : start + batch_size]
            results.extend(
                await asyncio.gather(
                    *(action(chat_id, user_id) for user_id in batch)
                )
            )
        return results

    async def ban_members_chat(
        self, chat_id: str, user_ids: list[str]
    ) -> list[dict[str, Any]]:
        """Ban users through bounded calls to the single-member endpoint."""
        return await self._run_bounded_member_actions(
            self.ban_chat_member, chat_id, user_ids
        )

    async def unban_chat_members(
        self, chat_id: str, user_ids: list[str]
    ) -> list[dict[str, Any]]:
        """Unban users through bounded calls to the single-member endpoint."""
        return await self._run_bounded_member_actions(
            self.unban_chat_member, chat_id, user_ids
        )

    async def restrict_chat_member(
        self, chat_id: str, user_id: str, until: int = 0
    ) -> dict[str, Any]:
        return await self.api_call(
            "restrictChatMember",
            chat_id=chat_id,
            user_id=user_id,
            until_date=until,
        )

    async def promote_chat_member(
        self, chat_id: str, user_id: str, rights: dict[str, Any]
    ) -> dict[str, Any]:
        return await self.api_call(
            "promoteChatMember",
            chat_id=chat_id,
            user_id=user_id,
            rights=rights,
        )

    async def demote_chat_member(
        self, chat_id: str, user_id: str
    ) -> dict[str, Any]:
        return await self.api_call(
            "promoteChatMember", chat_id=chat_id, user_id=user_id, rights={}
        )

    async def pin_chat_message(
        self, chat_id: str, message_id: str
    ) -> dict[str, Any]:
        return await self.api_call(
            "pinChatMessage", chat_id=chat_id, message_id=message_id
        )

    async def unpin_chat_message(
        self, chat_id: str, message_id: str = ""
    ) -> dict[str, Any]:
        return await self.api_call(
            "unpinChatMessage", chat_id=chat_id, message_id=message_id
        )

    async def export_chat_invite_link(self, chat_id: str) -> dict[str, Any]:
        return await self.api_call("exportChatInviteLink", chat_id=chat_id)

    async def revoke_chat_invite_link(
        self, chat_id: str, link: str
    ) -> dict[str, Any]:
        return await self.api_call(
            "revokeChatInviteLink", chat_id=chat_id, invite_link=link
        )

    async def create_group(
        self, title: str, user_ids: list[str]
    ) -> dict[str, Any]:
        return await self.api_call(
            "createGroup", title=title, user_ids=user_ids
        )

    async def create_channel(
        self, title: str, description: str = ""
    ) -> dict[str, Any]:
        return await self.api_call(
            "createChannel", title=title, description=description
        )

    async def leave_chat(self, chat_id: str) -> dict[str, Any]:
        return await self.api_call("leaveChat", chat_id=chat_id)

    async def forward_message(
        self, from_chat_id: str, message_id: str, to_chat_id: str,
        disable_notification: bool = False, **params: Any,
    ) -> dict[str, Any]:
        return await self.api_call(
            "forwardMessage",
            from_chat_id=from_chat_id,
            message_id=message_id,
            to_chat_id=to_chat_id,
            disable_notification=disable_notification,
            **params,
        )

    async def edit_message_text(
        self,
        chat_id: str,
        message_id: str,
        text: str,
        parse_mode: str | None = None,
        meta_data: dict[str, Any] | None = None,
        **params: Any,
    ) -> dict[str, Any]:
        """Edit message text with Rubka-compatible positional formatting options."""
        parse_mode = parse_mode or self.parse_mode
        text, metadata = await self._format_message_text(
            text, parse_mode=parse_mode, meta_data=meta_data
        )
        if metadata:
            params["metadata"] = metadata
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
        """Delete one message after validating its required identifiers."""
        if not isinstance(chat_id, str) or not chat_id.strip():
            raise ValueError("chat_id must be a non-empty string")
        if not isinstance(message_id, str) or not message_id.strip():
            raise ValueError("message_id must be a non-empty string")
        return await self.api_call(
            "deleteMessage", chat_id=chat_id, message_id=message_id
        )

    async def set_commands(self, commands: list[dict[str, Any]]) -> dict[str, Any]:
        return await self.api_call("setCommands", bot_commands=commands)

    async def update_bot_endpoints(self, url: str, endpoint_type: str) -> dict[str, Any]:
        """Register one of Rubika's five webhook endpoint event types."""
        allowed_types = {
            "ReceiveUpdate",
            "ReceiveInlineMessage",
            "ReceiveQuery",
            "GetSelectionItem",
            "SearchSelectionItems",
        }
        if not isinstance(url, str) or not url or url != url.strip():
            raise ValueError("url must be a non-empty HTTPS endpoint URL")
        try:
            parsed_url = urlsplit(url)
            hostname = parsed_url.hostname
        except ValueError:
            parsed_url = None
            hostname = None
        if (
            parsed_url is None
            or parsed_url.scheme.lower() != "https"
            or not hostname
            or parsed_url.username is not None
            or parsed_url.password is not None
            or parsed_url.fragment
        ):
            raise ValueError(
                "url must be a valid HTTPS endpoint URL without credentials or a fragment"
            )
        if not isinstance(endpoint_type, str) or endpoint_type not in allowed_types:
            raise ValueError(
                "endpoint_type must be one of: " + ", ".join(sorted(allowed_types))
            )
        return await self.api_call("updateBotEndpoints", url=url, type=endpoint_type)

    async def update_bot_endpoint(self, **params: Any) -> dict[str, Any]:
        """Compatibility alias routed to the documented updateBotEndpoints method."""
        url = params.pop("url", None)
        endpoint_type = params.pop("endpoint_type", params.pop("type", "ReceiveUpdate"))
        if params:
            raise TypeError(f"unexpected endpoint parameters: {', '.join(sorted(params))}")
        if url is None:
            raise TypeError("url is required")
        return await self.update_bot_endpoints(url, endpoint_type)

    async def update_webhook(
        self, url: str, *, endpoint_type: str = "ReceiveUpdate"
    ) -> dict[str, Any]:
        """Compatibility helper for configuring a receiveUpdate endpoint."""
        return await self.update_bot_endpoints(url, endpoint_type)

    async def set_webhook(
        self, url: str, *, endpoint_type: str = "ReceiveUpdate"
    ) -> dict[str, Any]:
        """Alias for update_webhook; uses the official updateBotEndpoints API."""
        return await self.update_webhook(url, endpoint_type=endpoint_type)

    async def edit_chat_keypad(
        self,
        chat_id: str,
        chat_keypad: dict[str, Any] | None = None,
        *,
        chat_keypad_type: str | None = None,
    ) -> dict[str, Any]:
        """Create/update a chat keypad or remove it using Rubika's enum."""
        if chat_keypad_type is None:
            chat_keypad_type = "New" if chat_keypad is not None else "Remove"
        if chat_keypad_type not in {"New", "Remove"}:
            raise ValueError("chat_keypad_type must be 'New' or 'Remove'")
        if chat_keypad_type == "New" and chat_keypad is None:
            raise ValueError("chat_keypad is required when chat_keypad_type is 'New'")
        if chat_keypad_type == "Remove" and chat_keypad is not None:
            raise ValueError("chat_keypad must be None when chat_keypad_type is 'Remove'")
        params: dict[str, Any] = {
            "chat_id": chat_id,
            "chat_keypad_type": chat_keypad_type,
        }
        if chat_keypad is not None:
            params["chat_keypad"] = chat_keypad
        return await self.api_call("editChatKeypad", **params)

    async def edit_inline_keypad(
        self,
        chat_id: str,
        message_id: str,
        inline_keypad: dict[str, Any],
        text: str | None = None,
    ) -> dict[str, Any]:
        """Edit an inline keypad and optionally update its message text first."""
        if text is not None:
            await self.edit_message_text(chat_id, message_id, text)
        return await self.edit_message_keypad(chat_id, message_id, inline_keypad)

    async def disable_inline_keyboard(
        self,
        chat_id: str,
        message_id: str,
        text: str | None = "~",
        delay: float = 5.0,
    ) -> dict[str, Any]:
        """Remove an inline keyboard, optionally updating text before a delay."""
        if not isinstance(chat_id, str) or not chat_id:
            raise ValueError("chat_id must be a non-empty string")
        if not isinstance(message_id, str) or not message_id:
            raise ValueError("message_id must be a non-empty string")
        if text is not None and not isinstance(text, str):
            raise TypeError("text must be a string or None")
        delay = _finite_number(delay, "delay")
        if delay < 0:
            raise ValueError("delay must be non-negative")
        if delay > 0 and text is not None:
            await self.edit_inline_keypad(chat_id, message_id, {}, text=text)
            await asyncio.sleep(delay)
            return await self.edit_inline_keypad(chat_id, message_id, {})
        if text is not None:
            return await self.edit_inline_keypad(chat_id, message_id, {}, text=text)
        if delay > 0:
            await asyncio.sleep(delay)
        return await self.edit_inline_keypad(chat_id, message_id, {})

    async def remove_keypad(self, chat_id: str) -> dict[str, Any]:
        """Remove the persistent chat keypad."""
        return await self.edit_chat_keypad(
            chat_id, None, chat_keypad_type="Remove"
        )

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
        content_type: str | None = None, progress_callback: Any = None,
    ) -> dict[str, Any]:
        if progress_callback is not None and (
            not callable(progress_callback) or inspect.iscoroutinefunction(progress_callback)
        ):
            raise TypeError("progress_callback must be a synchronous callable")
        try:
            return await self._client.upload_file(
                upload_url, str(path), file_name, content_type, progress_callback
            )
        except RuntimeError as exc:
            raise translate_native_error(exc) from exc

    async def send_media(
        self, chat_id: str, path: str | None = None, *, file_id: str | None = None,
        media_type: str = "File", text: str | None = None,
        file_name: str | None = None, content_type: str | None = None,
        progress_callback: Any = None, **options: Any,
    ) -> dict[str, Any]:
        """Send a local file or reuse an existing Rubika file ID.

        progress_callback, when provided, is called synchronously with
        (transferred_bytes, total_bytes) during a local file upload.
        """
        allowed = {"File", "Image", "Voice", "Music", "Gif", "Video"}
        if media_type not in allowed:
            raise ValueError(f"media_type must be one of: {', '.join(sorted(allowed))}")
        if (path is None) == (file_id is None):
            raise ValueError("provide exactly one of path or file_id")
        if file_id is not None:
            if not isinstance(file_id, str) or not file_id.strip():
                raise ValueError("file_id must be a non-empty string")
            resolved_file_id = file_id.strip()
        else:
            requested = await self.request_send_file(media_type)
            data = requested.get("data", requested)
            upload_url = data.get("upload_url") if isinstance(data, dict) else None
            if not isinstance(upload_url, str) or not upload_url:
                raise ProtocolError("requestSendFile response did not contain data.upload_url")
            uploaded = await self.upload_media_file(
                upload_url, str(path), file_name=file_name, content_type=content_type,
                progress_callback=progress_callback,
            )
            uploaded_data = uploaded.get("data", uploaded)
            resolved_file_id = (
                uploaded_data.get("file_id") if isinstance(uploaded_data, dict) else None
            )
            if not isinstance(resolved_file_id, str) or not resolved_file_id:
                raise ProtocolError("Upload response did not contain file_id")
        if text is not None:
            parse_mode = options.pop("parse_mode", None) or self.parse_mode
            meta_data = options.pop("meta_data", None)
            formatted_text, metadata = await self._format_message_text(
                text, parse_mode=parse_mode, meta_data=meta_data
            )
            options["text"] = formatted_text
            if metadata is not None:
                options["metadata"] = metadata
        else:
            options.pop("parse_mode", None)
            options.pop("meta_data", None)
        return await self._send_uploaded_file(chat_id, resolved_file_id, **options)

    async def re_send(
        self, chat_id: str, path: str | None = None, file_id: str | None = None,
        caption: str | None = None, file_name: str | None = None,
        inline_keypad: dict[str, Any] | None = None,
        chat_keypad: dict[str, Any] | None = None,
        reply_to_message_id: str | None = None,
        disable_notification: bool = False,
        chat_keypad_type: str | None = "None",
        parse_mode: str | None = None,
        meta_data: dict[str, Any] | None = None, **options: Any,
    ) -> dict[str, Any]:
        """Resend a file with Rubka-compatible positional arguments."""
        media_options = {
            "inline_keypad": inline_keypad,
            "chat_keypad": chat_keypad,
            "reply_to_message_id": reply_to_message_id,
            "disable_notification": disable_notification,
            "chat_keypad_type": chat_keypad_type,
            "parse_mode": parse_mode,
            "meta_data": meta_data,
        }
        media_options.update(options)
        if path:
            file_id = None
        return await self.send_media(
            chat_id, path, file_id=file_id, text=caption,
            file_name=file_name, media_type="File", **media_options
        )

    async def resend_media(
        self, chat_id: str, *, file_id: str, text: str | None = None,
        media_type: str = "File", **options: Any,
    ) -> dict[str, Any]:
        """Descriptive alias for sending media again by its existing file ID."""
        return await self.send_media(
            chat_id, file_id=file_id, media_type=media_type, text=text, **options
        )

    async def send_image(self, chat_id: str, path: str | None = None, **options: Any) -> dict[str, Any]:
        return await self.send_media(chat_id, path, media_type="Image", **options)

    async def send_photo(
        self, chat_id: str, photo: str | None = None, file_id: str | None = None,
        caption: str | None = None, file_name: str | None = None,
        inline_keypad: dict[str, Any] | None = None,
        chat_keypad: dict[str, Any] | None = None,
        reply_to_message_id: str | None = None,
        disable_notification: bool = False,
        chat_keypad_type: str | None = "None",
        parse_mode: str | None = None,
        meta_data: dict[str, Any] | None = None, **options: Any,
    ) -> dict[str, Any]:
        """Send image using Rubka-compatible positional options."""
        path = options.pop("path", photo)
        if path:
            file_id = None
        media_options = {
            "inline_keypad": inline_keypad,
            "chat_keypad": chat_keypad,
            "reply_to_message_id": reply_to_message_id,
            "disable_notification": disable_notification,
            "chat_keypad_type": chat_keypad_type,
            "parse_mode": parse_mode,
            "meta_data": meta_data,
        }
        media_options.update(options)
        return await self.send_media(
            chat_id, path, file_id=file_id,
            media_type="Image", text=caption, file_name=file_name,
            **media_options,
        )

    async def send_video(
        self, chat_id: str, path: str | None = None, file_id: str | None = None,
        text: str | None = None, file_name: str | None = None,
        inline_keypad: dict[str, Any] | None = None,
        chat_keypad: dict[str, Any] | None = None,
        reply_to_message_id: str | None = None,
        disable_notification: bool = False,
        chat_keypad_type: str | None = "None",
        parse_mode: str | None = None,
        meta_data: dict[str, Any] | None = None, **options: Any,
    ) -> dict[str, Any]:
        """Send video using Rubka-compatible positional options."""
        if path:
            file_id = None
        
        media_options = {
            "inline_keypad": inline_keypad,
            "chat_keypad": chat_keypad,
            "reply_to_message_id": reply_to_message_id,
            "disable_notification": disable_notification,
            "chat_keypad_type": chat_keypad_type,
            "parse_mode": parse_mode,
            "meta_data": meta_data,
        }
        media_options.update(options)
        return await self.send_media(
            chat_id, path, file_id=file_id,
            media_type="Video", text=text, file_name=file_name,
            **media_options,
        )

    async def send_document(
        self, chat_id: str, path: str | None = None, file_id: str | None = None,
        text: str | None = None, file_name: str | None = None,
        inline_keypad: dict[str, Any] | None = None,
        chat_keypad: dict[str, Any] | None = None,
        reply_to_message_id: str | None = None,
        disable_notification: bool = False,
        chat_keypad_type: str | None = "None",
        parse_mode: str | None = None,
        meta_data: dict[str, Any] | None = None, **options: Any,
    ) -> dict[str, Any]:
        """Send file using Rubka-compatible positional options."""
        if path:
            file_id = None
        
        media_options = {
            "inline_keypad": inline_keypad,
            "chat_keypad": chat_keypad,
            "reply_to_message_id": reply_to_message_id,
            "disable_notification": disable_notification,
            "chat_keypad_type": chat_keypad_type,
            "parse_mode": parse_mode,
            "meta_data": meta_data,
        }
        media_options.update(options)
        return await self.send_media(
            chat_id, path, file_id=file_id,
            media_type="File", text=text, file_name=file_name,
            **media_options,
        )

    async def send_music(
        self, chat_id: str, path: str | None = None, file_id: str | None = None,
        text: str | None = None, file_name: str | None = None,
        inline_keypad: dict[str, Any] | None = None,
        chat_keypad: dict[str, Any] | None = None,
        reply_to_message_id: str | None = None,
        disable_notification: bool = False,
        chat_keypad_type: str | None = "None",
        parse_mode: str | None = None,
        meta_data: dict[str, Any] | None = None, **options: Any,
    ) -> dict[str, Any]:
        """Send music using Rubka-compatible file naming and positional options."""
        if path:
            file_id = None
        valid_extensions = {"ogg", "oga", "opus", "flac"}
        extension = "flac"
        if path:
            source_name = str(path).replace("\\", "/").rsplit("/", 1)[-1]
            stem, suffix = source_name.rsplit(".", 1) if "." in source_name else (source_name, "")
            if file_name is None or not file_name.strip():
                file_name = stem or "music"
            if suffix.lower() in valid_extensions:
                extension = suffix.lower()
            file_id = None
        elif file_name is None:
            file_name = "music"
        file_name = f"{file_name}.{extension}"
        media_options = {
            "inline_keypad": inline_keypad,
            "chat_keypad": chat_keypad,
            "reply_to_message_id": reply_to_message_id,
            "disable_notification": disable_notification,
            "chat_keypad_type": chat_keypad_type,
            "parse_mode": parse_mode,
            "meta_data": meta_data,
        }
        media_options.update(options)
        return await self.send_media(
            chat_id, path, file_id=file_id,
            media_type="File", text=text, file_name=file_name,
            **media_options,
        )

    async def send_voice(
        self, chat_id: str, path: str | None = None, file_id: str | None = None,
        text: str | None = None, file_name: str | None = None,
        inline_keypad: dict[str, Any] | None = None,
        chat_keypad: dict[str, Any] | None = None,
        reply_to_message_id: str | None = None,
        disable_notification: bool = False,
        chat_keypad_type: str | None = "None",
        parse_mode: str | None = None,
        meta_data: dict[str, Any] | None = None, **options: Any,
    ) -> dict[str, Any]:
        """Send voice using Rubka-compatible positional options."""
        if path:
            file_id = None
        
        media_options = {
            "inline_keypad": inline_keypad,
            "chat_keypad": chat_keypad,
            "reply_to_message_id": reply_to_message_id,
            "disable_notification": disable_notification,
            "chat_keypad_type": chat_keypad_type,
            "parse_mode": parse_mode,
            "meta_data": meta_data,
        }
        media_options.update(options)
        return await self.send_media(
            chat_id, path, file_id=file_id,
            media_type="Voice", text=text, file_name=file_name,
            **media_options,
        )

    async def send_gif(
        self, chat_id: str, path: str | None = None, file_id: str | None = None,
        text: str | None = None, file_name: str | None = None,
        inline_keypad: dict[str, Any] | None = None,
        chat_keypad: dict[str, Any] | None = None,
        reply_to_message_id: str | None = None,
        disable_notification: bool = False,
        chat_keypad_type: str | None = "None",
        parse_mode: str | None = None,
        meta_data: dict[str, Any] | None = None, **options: Any,
    ) -> dict[str, Any]:
        """Send a GIF with Rubka-compatible positional options."""
        if path:
            source_name = str(path).replace("\\", "/").rsplit("/", 1)[-1]
            stem, suffix = (source_name.rsplit(".", 1) if "." in source_name else (source_name, ""))
            file_name = file_name or stem or "gif"
            file_id = None
            if suffix.lower() != "gif" and not str(file_name).lower().endswith(".gif"):
                file_name = f"{file_name}.gif"
            elif not str(file_name).lower().endswith(".gif"):
                file_name = f"{file_name}.gif"
        else:
            file_name = file_name or "gif"
            file_name = f"{file_name}.gif"
        media_options = {
            "inline_keypad": inline_keypad, "chat_keypad": chat_keypad,
            "reply_to_message_id": reply_to_message_id,
            "disable_notification": disable_notification,
            "chat_keypad_type": chat_keypad_type,
            "parse_mode": parse_mode, "meta_data": meta_data,
        }
        media_options.update(options)
        return await self.send_media(
            chat_id, path, file_id=file_id, media_type="File",
            text=text, file_name=file_name, **media_options
        )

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

    @staticmethod
    def _validate_download_options(
        save_as: Any, max_bytes: int | None, progress_callback: Any,
    ) -> str:
        destination = str(save_as) if save_as is not None else ""
        if not destination.strip():
            raise ValueError("save_as must be a non-empty path")
        if max_bytes is not None and (
            isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0
        ):
            raise ValueError("max_bytes must be a positive integer")
        if progress_callback is not None and (
            not callable(progress_callback) or inspect.iscoroutinefunction(progress_callback)
        ):
            raise TypeError("progress_callback must be a synchronous callable")
        return destination

    async def _download_url(
        self, download_url: str, save_as: str, *, max_bytes: int | None = None,
        progress_callback: Any = None,
    ) -> str:
        destination = self._validate_download_options(save_as, max_bytes, progress_callback)
        try:
            return await self._client.download_file(
                download_url, destination, max_bytes, progress_callback
            )
        except RuntimeError as exc:
            raise translate_native_error(exc) from exc

    async def download(
        self, file_id: str, save_as: str, *, max_bytes: int | None = None,
        progress_callback: Any = None,
    ) -> str:
        self._validate_download_options(save_as, max_bytes, progress_callback)
        download_url = self._extract_download_url(await self.get_file(file_id))
        return await self._download_url(
            download_url, save_as, max_bytes=max_bytes,
            progress_callback=progress_callback,
        )

    async def get_url_file(self, file_id: str) -> str:
        return self._extract_download_url(await self.get_file(file_id))

    @staticmethod
    def get_extension(content_type: str) -> str:
        """Return a filename extension for a MIME content type, or an empty string."""
        if not isinstance(content_type, str):
            raise TypeError("content_type must be a string")
        extension = mimetypes.guess_extension(content_type.strip().lower())
        return extension or ""

    async def get_file(self, file_id: str) -> dict[str, Any]:
        """Return provider file metadata; use get_url_file() for its download URL."""
        if not isinstance(file_id, str) or not file_id.strip():
            raise ValueError("file_id must be a non-empty string")
        result = await self.api_call("getFile", file_id=file_id)
        if not isinstance(result, dict):
            raise ProtocolError("getFile response must be an object")
        return result

    async def _send_uploaded_file(
        self, chat_id: str, file_id: str, **params: Any
    ) -> dict[str, Any]:
        return await self.api_call(
            "sendFile", chat_id=chat_id, file_id=file_id, **params
        )

    async def send_file(
        self, chat_id: str, path: str | None = None, file_id: str | None = None,
        caption: str | None = None, file_name: str | None = None,
        inline_keypad: dict[str, Any] | None = None,
        chat_keypad: dict[str, Any] | None = None,
        reply_to_message_id: str | None = None,
        disable_notification: bool = False,
        chat_keypad_type: str | None = "None",
        parse_mode: str | None = None,
        meta_data: dict[str, Any] | None = None, **options: Any,
    ) -> dict[str, Any]:
        """Upload and send a file using Rubka-compatible arguments."""
        media_options = {
            "inline_keypad": inline_keypad,
            "chat_keypad": chat_keypad,
            "reply_to_message_id": reply_to_message_id,
            "disable_notification": disable_notification,
            "chat_keypad_type": chat_keypad_type,
            "parse_mode": parse_mode,
            "meta_data": meta_data,
        }
        media_options.update(options)
        if path:
            file_id = None
        return await self.send_media(
            chat_id, path, file_id=file_id, text=caption,
            file_name=file_name, media_type="File", **media_options
        )

    async def send_sticker(
        self,
        chat_id: str,
        sticker_id: str,
        chat_keypad: dict[str, Any] | None = None,
        disable_notification: bool = False,
        inline_keypad: dict[str, Any] | None = None,
        reply_to_message_id: str | None = None,
        chat_keypad_type: str | None = None,
        **params: Any,
    ) -> dict[str, Any]:
        """Send a sticker with Rubka-compatible positional options."""
        if not isinstance(chat_id, str) or not chat_id:
            raise ValueError("chat_id must be a non-empty string")
        if not isinstance(sticker_id, str) or not sticker_id:
            raise ValueError("sticker_id must be a non-empty string")
        if not isinstance(disable_notification, bool):
            raise TypeError("disable_notification must be a boolean")
        payload = {
            "chat_id": chat_id,
            "sticker_id": sticker_id,
            "chat_keypad": chat_keypad,
            "disable_notification": disable_notification,
            "inline_keypad": inline_keypad,
            "reply_to_message_id": reply_to_message_id,
            "chat_keypad_type": chat_keypad_type,
        }
        payload.update(params)
        return await self.api_call("sendSticker", **payload)

    async def ban_chat_member(self, chat_id: str, user_id: str, **params: Any) -> dict[str, Any]:
        return await self.api_call(
            "banChatMember", chat_id=chat_id, user_id=user_id, **params
        )

    async def ban_member_chat(self, chat_id: str, user_id: str, **params: Any) -> dict[str, Any]:
        """Rubka-compatible alias for :meth:`ban_chat_member`."""
        return await self.ban_chat_member(chat_id, user_id, **params)

    async def unban_chat_member(self, chat_id: str, user_id: str, **params: Any) -> dict[str, Any]:
        return await self.api_call(
            "unbanChatMember", chat_id=chat_id, user_id=user_id, **params
        )

    def on_message(self, filters: Any = None, commands: Any = None):
        """Register a NewMessage handler. Supports commands and composable callables."""
        normalized = _normalize_commands(commands)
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

    def on_message_private(
        self,
        filters: Any = None,
        commands: Any = None,
        *,
        chat_id: str | Iterable[str] | None = None,
        sender_id: str | Iterable[str] | None = None,
        sender_type: str | None = None,
        allow_forwarded: bool = True,
        allow_files: bool = True,
        allow_stickers: bool = True,
        allow_polls: bool = True,
        allow_contacts: bool = True,
        allow_locations: bool = True,
        min_text_length: int | None = None,
        max_text_length: int | None = None,
        contains: str | None = None,
        startswith: str | None = None,
        endswith: str | None = None,
        case_sensitive: bool = False,
    ):
        """Register a private-message handler with Rubka-style built-in filters."""
        def normalize_ids(value: str | Iterable[str] | None, name: str):
            if value is None:
                return None
            if isinstance(value, str):
                values = [value]
            else:
                if isinstance(value, (bytes, bytearray, dict)):
                    raise TypeError(f"{name} must be a string or an iterable of strings")
                try:
                    values = list(value)
                except TypeError as exc:
                    raise TypeError(
                        f"{name} must be a string or an iterable of strings"
                    ) from exc
            if not values:
                raise ValueError(f"{name} cannot be an empty iterable")
            if any(not isinstance(item, str) or not item.strip() for item in values):
                raise ValueError(f"{name} must contain non-empty strings")
            return frozenset(item.strip() for item in values)

        chat_ids = normalize_ids(chat_id, "chat_id")
        sender_ids = normalize_ids(sender_id, "sender_id")
        if sender_type is not None and (not isinstance(sender_type, str) or not sender_type):
            raise ValueError("sender_type must be a non-empty string or None")
        for name, value in (
            ("allow_forwarded", allow_forwarded),
            ("allow_files", allow_files),
            ("allow_stickers", allow_stickers),
            ("allow_polls", allow_polls),
            ("allow_contacts", allow_contacts),
            ("allow_locations", allow_locations),
            ("case_sensitive", case_sensitive),
        ):
            if not isinstance(value, bool):
                raise TypeError(f"{name} must be a boolean")
        for name, value in (("min_text_length", min_text_length), ("max_text_length", max_text_length)):
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
                raise ValueError(f"{name} must be a non-negative integer or None")
        if min_text_length is not None and max_text_length is not None and min_text_length > max_text_length:
            raise ValueError("min_text_length cannot exceed max_text_length")
        for name, value in (("contains", contains), ("startswith", startswith), ("endswith", endswith)):
            if value is not None and not isinstance(value, str):
                raise TypeError(f"{name} must be a string or None")

        def matches(message):
            if not message.is_private:
                return False
            if chat_ids is not None and message.chat_id not in chat_ids:
                return False
            if sender_ids is not None and message.sender_id not in sender_ids:
                return False
            if sender_type is not None and message.sender_type != sender_type:
                return False
            if not allow_forwarded and message.is_forwarded:
                return False
            if not allow_stickers and message.is_sticker:
                return False
            if not allow_files and message.has_file and not message.is_sticker:
                return False
            if not allow_polls and message.is_poll:
                return False
            if not allow_contacts and message.is_contact:
                return False
            if not allow_locations and message.is_location:
                return False
            text = message.text if isinstance(message.text, str) else ""
            candidate = text if case_sensitive else text.casefold()
            expected = (contains, startswith, endswith)
            expected = tuple(value if case_sensitive or value is None else value.casefold() for value in expected)
            if min_text_length is not None and len(text) < min_text_length:
                return False
            if max_text_length is not None and len(text) > max_text_length:
                return False
            if expected[0] is not None and expected[0] not in candidate:
                return False
            if expected[1] is not None and not candidate.startswith(expected[1]):
                return False
            if expected[2] is not None and not candidate.endswith(expected[2]):
                return False
            return True

        return self.on_message(filters=self._and_filters(filters, matches), commands=commands)

    def on_message_group(
        self,
        filters: Any = None,
        commands: Any = None,
        *,
        chat_id: str | Iterable[str] | None = None,
        sender_id: str | Iterable[str] | None = None,
        sender_type: str | None = None,
        allow_forwarded: bool = True,
        allow_files: bool = True,
        allow_stickers: bool = True,
        allow_polls: bool = True,
        allow_contacts: bool = True,
        allow_locations: bool = True,
    ):
        """Register a group-message handler with concise built-in filters."""
        def normalize_ids(value: str | Iterable[str] | None, name: str):
            if value is None:
                return None
            if isinstance(value, str):
                values = [value]
            else:
                if isinstance(value, (bytes, bytearray, dict)):
                    raise TypeError(f"{name} must be a string or an iterable of strings")
                try:
                    values = list(value)
                except TypeError as exc:
                    raise TypeError(
                        f"{name} must be a string or an iterable of strings"
                    ) from exc
            if not values:
                raise ValueError(f"{name} cannot be an empty iterable")
            if any(not isinstance(item, str) or not item.strip() for item in values):
                raise ValueError(f"{name} must contain non-empty strings")
            return frozenset(item.strip() for item in values)

        chat_ids = normalize_ids(chat_id, "chat_id")
        sender_ids = normalize_ids(sender_id, "sender_id")
        if sender_type is not None and (
            not isinstance(sender_type, str) or not sender_type.strip()
        ):
            raise ValueError("sender_type must be a non-empty string or None")
        for name, value in (
            ("allow_forwarded", allow_forwarded),
            ("allow_files", allow_files),
            ("allow_stickers", allow_stickers),
            ("allow_polls", allow_polls),
            ("allow_contacts", allow_contacts),
            ("allow_locations", allow_locations),
        ):
            if not isinstance(value, bool):
                raise TypeError(f"{name} must be a boolean")

        def matches(message):
            if not message.is_group:
                return False
            if chat_ids is not None and message.chat_id not in chat_ids:
                return False
            if sender_ids is not None and message.sender_id not in sender_ids:
                return False
            if sender_type is not None and message.sender_type != sender_type:
                return False
            if not allow_forwarded and message.is_forwarded:
                return False
            if not allow_stickers and message.is_sticker:
                return False
            if not allow_files and message.has_file and not message.is_sticker:
                return False
            if not allow_polls and message.is_poll:
                return False
            if not allow_contacts and message.is_contact:
                return False
            if not allow_locations and message.is_location:
                return False
            return True

        return self.on_message(
            filters=self._and_filters(filters, matches), commands=commands
        )

    def on_message_channel(self, filters: Any = None, commands: Any = None):
        return self.on_message(filters=self._and_filters(filters, lambda m: m.is_channel), commands=commands)

    def remove_handler(self, function) -> bool:
        removed = False
        for registry in (
            self._message_handlers, self._edited_message_handlers,
            self._callback_handlers, self._inline_query_handlers,
            self._event_handlers, self._update_handlers,
            self._startup_handlers, self._shutdown_handlers,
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
        allowed = _normalize_event_types(event_type)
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

    async def save_offset_id(self, offset_id: str | None = None) -> bool:
        """Save the current or explicitly supplied polling offset."""
        value = self._offset_id if offset_id is None else offset_id
        if value is None:
            return False
        if not isinstance(value, str) or not value:
            raise ValueError("offset_id must be a non-empty string")
        if (
            self.polling_lease_ttl is not None
            and self._polling_lease_token is None
        ):
            raise RuntimeError(
                "polling offsets can only be saved while this Webot holds its lease"
            )
        if self._polling_lease_token is not None:
            saved = await self.state.set_with_lease(
                self.offset_key, value, self.offset_key,
                self._polling_lease_owner, self._polling_lease_token,
                namespace="webuka.runtime", lease_namespace="webuka.polling",
            )
            if not saved:
                self._polling_lease_lost = True
                self._request_stop()
                raise RuntimeError("polling lease was lost; offset was not committed")
        else:
            await self.state.set(
                self.offset_key, value, namespace="webuka.runtime"
            )
        return True

    async def load_offset_id(self) -> str | None:
        """Restore the last saved polling offset from the configured state backend."""
        saved = await self.state.get(
            self.offset_key, namespace="webuka.runtime", default=None
        )
        if saved is not None and (
            not isinstance(saved, str) or not saved.strip()
        ):
            raise ValueError(
                "stored polling offset must be a non-empty string or None"
            )
        # Do not coerce corrupted values (for example integers) into cursors:
        # a fabricated string could silently skip or replay server updates.
        self._offset_id = saved
        return self._offset_id

    async def wait_until_ready(self, timeout: float | None = None) -> None:
        if timeout is None:
            await self._ready_event.wait()
        else:
            timeout = _finite_number(timeout, "timeout")
            if timeout < 0:
                raise ValueError("timeout must be non-negative")
            try:
                await asyncio.wait_for(self._ready_event.wait(), timeout)
            except asyncio.TimeoutError as exc:
                raise TimeoutError("Webot did not become ready before the timeout") from exc

    def add_task(self, awaitable):
        if not inspect.isawaitable(awaitable):
            raise TypeError("add_task expects an awaitable object")

        def close_unsubmitted() -> None:
            close = getattr(awaitable, "close", None)
            if callable(close):
                close()

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            close_unsubmitted()
            raise RuntimeError("Webot.add_task() must be called from a running event loop") from None
        if self._background_tasks_closing:
            close_unsubmitted()
            raise RuntimeError("Webot is shutting down and cannot accept new background tasks")
        if len(self._background_tasks) >= self.max_background_tasks:
            close_unsubmitted()
            raise CapacityError(
                f"Background task capacity reached ({self.max_background_tasks} tasks)"
            )
        try:
            task = asyncio.ensure_future(awaitable, loop=loop)
        except BaseException:
            close_unsubmitted()
            raise
        self._background_tasks.add(task)
        task.add_done_callback(self._background_task_done)
        return task

    def _background_task_done(self, task: asyncio.Task) -> None:
        self._background_tasks.discard(task)
        if task.cancelled():
            return
        error = task.exception()
        if error is None:
            return
        loop = task.get_loop()
        if self._background_tasks_closing or not self._error_handlers:
            loop.call_exception_handler({
                "message": (
                    "Webot background task failed during shutdown"
                    if self._background_tasks_closing
                    else "Webot background task failed"
                ),
                "exception": error,
                "task": task,
            })
            return
        report_task = loop.create_task(self._report_handler_error(error))
        self._background_tasks.add(report_task)

        def finish_error_report(completed: asyncio.Task) -> None:
            self._background_tasks.discard(completed)
            self._background_error_report_done(completed)

        report_task.add_done_callback(finish_error_report)

    @staticmethod
    def _background_error_report_done(task: asyncio.Task) -> None:
        if task.cancelled():
            return
        error = task.exception()
        if error is not None:
            task.get_loop().call_exception_handler({
                "message": "Webot background task error handler failed",
                "exception": error,
                "task": task,
            })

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
            "update_handlers": len(self._update_handlers),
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
        self,
        chat_ids: Iterable[str],
        text: str,
        concurrency: int = 5,
        delay_between: float = 0.0,
        log_errors: bool = True,
        **options: Any,
    ) -> dict[str, Any | None]:
        """Send to many chats with Rubka-compatible result mapping.

        Requests remain bounded; failed recipients map to None rather than
        aborting the whole batch. Delay spaces request start times.
        """
        if isinstance(chat_ids, (str, bytes)):
            raise TypeError("chat_ids must be an iterable of chat ID strings, not a single string")
        if not isinstance(log_errors, bool):
            raise TypeError("log_errors must be a boolean")
        delay_between = _finite_number(delay_between, "delay_between")
        if delay_between < 0:
            raise ValueError("delay_between must be a finite non-negative number")
        recipients = []
        for chat_id in chat_ids:
            if not isinstance(chat_id, str) or not chat_id:
                raise ValueError("every chat_id must be a non-empty string")
            if len(recipients) >= 1000:
                raise ValueError("send_bulk_message is limited to 1000 recipients per call")
            recipients.append(chat_id)
        if not recipients:
            return {}
        loop = asyncio.get_running_loop()
        next_start = loop.time()
        schedule_lock = asyncio.Lock()

        async def send(chat_id):
            nonlocal next_start
            if delay_between:
                async with schedule_lock:
                    while True:
                        wait = next_start - loop.time()
                        if wait <= 0:
                            break
                        await asyncio.sleep(wait)
                    next_start = loop.time() + delay_between
            try:
                return await self.send_message(chat_id, text, **options)
            except Exception:
                if log_errors:
                    logging.getLogger(__name__).exception(
                        "send_bulk_message failed for chat_id=%s", chat_id
                    )
                return None

        values = await self._bounded_map(recipients, send, concurrency)
        return dict(zip(recipients, values))

    async def edit_bulk_message(self, chat_id: str, messages: dict[str, str], *, concurrency: int = 5) -> list[Any]:
        if not isinstance(messages, dict):
            raise TypeError("messages must be a dictionary mapping message IDs to text")
        if len(messages) > 1000:
            raise ValueError("edit_bulk_message is limited to 1000 messages per call")
        items = list(messages.items())
        for message_id, message_text in items:
            if not isinstance(message_id, str) or not message_id:
                raise ValueError("every message ID must be a non-empty string")
            if not isinstance(message_text, str):
                raise TypeError("every message text must be a string")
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
        delay = _finite_number(delay, "delay")
        if delay < 0:
            raise ValueError("delay must be a finite non-negative number")
        async def scheduled():
            await asyncio.sleep(delay)
            return await self.send_message(chat_id, text, **options)
        return self.add_task(scheduled())

    async def delete_after(self, chat_id: str, message_id: str, *, delay: float):
        delay = _finite_number(delay, "delay")
        if delay < 0:
            raise ValueError("delay must be a finite non-negative number")
        await asyncio.sleep(delay)
        return await self.delete_message(chat_id, message_id)

    async def edit_after(self, chat_id: str, message_id: str, text: str, *, delay: float):
        delay = _finite_number(delay, "delay")
        if delay < 0:
            raise ValueError("delay must be a finite non-negative number")
        await asyncio.sleep(delay)
        return await self.edit_message_text(chat_id, message_id, text)

    def on_edited_message(self, filters: Any = None, commands: Any = None):
        """Register an UpdatedMessage handler."""
        normalized = _normalize_commands(commands)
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
        button_id = _optional_nonempty_string(button_id, "button_id")
        def decorator(function):
            self._callback_handlers.append({"function": function, "button_id": button_id})
            return function
        return decorator

    on_callback_query = on_callback
    callback_query_handler = on_callback
    callback_query = on_callback

    def on_inline_query(self, button_id: str | None = None):
        """Register a handler for Rubika inline interaction updates."""
        button_id = _optional_nonempty_string(button_id, "button_id")
        def decorator(function):
            self._inline_query_handlers.append({"function": function, "button_id": button_id})
            return function
        return decorator

    def on_inline_query_prefix(
        self, prefix: str, button_id: str | None = None
    ):
        """Register an inline-query handler only when its text starts with prefix.

        For Rubka compatibility, a leading slash is added when omitted.
        """
        prefix = _optional_nonempty_string(prefix, "prefix")
        if not prefix.startswith("/"):
            prefix = "/" + prefix
        button_id = _optional_nonempty_string(button_id, "button_id")

        def decorator(function):
            async def prefix_handler(bot, message):
                query_text = message.raw_data.get("text")
                if isinstance(query_text, str) and query_text.startswith(prefix):
                    return await bot._invoke(function, bot, message)
                return None

            self._inline_query_handlers.append({
                "function": prefix_handler,
                "button_id": button_id,
            })
            return function

        return decorator

    def on_event(self, event_type: Any = None):
        """Register a handler for non-message update events."""
        allowed = _normalize_event_types(event_type)
        def decorator(function):
            self._event_handlers.append({"function": function, "event_types": allowed})
            return function
        return decorator

    def on_update(self, event_type: Any = None):
        """Register a legacy raw-dictionary handler for non-message events."""
        return self.on_event(event_type)

    def on_typed_update(self, event_type: Any = None):
        """Register a handler that receives a typed Update for every update family."""
        allowed = _normalize_event_types(event_type)

        def decorator(function):
            self._update_handlers.append({
                "function": function,
                "event_types": allowed,
            })
            return function

        return decorator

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

    async def _dispatch_polling_update(self, update: dict[str, Any]) -> None:
        """Dispatch once per stable provider update_id, with bounded local and optional durable dedup."""
        raw_update_id = update.get("update_id")
        if raw_update_id is None or isinstance(raw_update_id, bool) or not isinstance(raw_update_id, (str, int)):
            await self._dispatch_update(update)
            return
        update_id = str(raw_update_id)
        if not update_id:
            await self._dispatch_update(update)
            return

        digest = hashlib.sha256(update_id.encode("utf-8")).hexdigest()
        state_key = f"{self._polling_dedup_identity}:{digest}"
        while True:
            now = time.monotonic()
            async with self._polling_dedup_lock:
                seen_at = self._polling_seen_updates.get(state_key)
                if seen_at is not None:
                    if now - seen_at < self._polling_dedup_ttl:
                        self._polling_seen_updates.move_to_end(state_key)
                        return
                    # LRU order is not chronological after hits; check this
                    # update's timestamp rather than expiring a prefix.
                    self._polling_seen_updates.pop(state_key, None)
                event = self._polling_inflight_updates.get(state_key)
                if event is None:
                    event = asyncio.Event()
                    self._polling_inflight_updates[state_key] = event
                    leader = True
                else:
                    leader = False

            if not leader:
                # A failed/cancelled leader leaves no success marker. Loop and
                # compete to retry without recursive calls or stack growth.
                await event.wait()
                continue

            try:
                if isinstance(self.state, SQLiteStateStore):
                    if await self.state.get(
                        state_key, namespace=self._polling_dedup_namespace, default=False
                    ):
                        async with self._polling_dedup_lock:
                            self._polling_seen_updates[state_key] = time.monotonic()
                            self._polling_seen_updates.move_to_end(state_key)
                            while len(self._polling_seen_updates) > 10_000:
                                self._polling_seen_updates.popitem(last=False)
                        return

                await self._dispatch_update(update)
                if isinstance(self.state, SQLiteStateStore):
                    await self.state.set(
                        state_key, True, namespace=self._polling_dedup_namespace,
                        ttl=self._polling_dedup_ttl,
                    )
                async with self._polling_dedup_lock:
                    self._polling_seen_updates[state_key] = time.monotonic()
                    self._polling_seen_updates.move_to_end(state_key)
                    while len(self._polling_seen_updates) > 10_000:
                        self._polling_seen_updates.popitem(last=False)
                return
            finally:
                async with self._polling_dedup_lock:
                    self._polling_inflight_updates.pop(state_key, None)
                    event.set()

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

    async def _dispatch_typed_update_handlers(
        self, update: dict[str, Any]
    ) -> None:
        handlers = tuple(self._update_handlers)
        if not handlers:
            return
        typed_update = Update.from_payload(self, update)
        registrations = [
            {
                "kind": "event",
                "event_types": (
                    sorted(entry["event_types"], key=str)
                    if entry["event_types"] is not None else None
                ),
            }
            for entry in handlers
        ]
        for index in match_handler_indices(update, registrations):
            entry = handlers[index]
            try:
                await self._run_registered_handler(
                    entry["function"], typed_update, self, typed_update
                )
            except Exception as exc:
                await self._report_handler_error(exc)

    async def _dispatch_update(self, update: dict[str, Any]) -> None:
        if not isinstance(update, dict):
            raise ProtocolError("getUpdates returned an update that is not an object")
        update_type = update.get("type")
        if not isinstance(update_type, str) or not update_type.strip():
            raise ProtocolError("update is missing a non-empty type field")

        if update_type == "ReceiveQuery":
            if "inline_message" not in update or not isinstance(update["inline_message"], dict):
                raise ProtocolError("ReceiveQuery update must contain an inline_message object")
            inline_message = InlineMessage(self, update["inline_message"], update)
            self.conversations.resolve_callback(inline_message)
            await self._dispatch_typed_update_handlers(update)
            registrations = [
                {"kind": "callback", "button_id": entry["button_id"]}
                for entry in self._callback_handlers
            ] + [
                {"kind": "inline_query", "button_id": entry["button_id"]}
                for entry in self._inline_query_handlers
            ]
            routing_update = dict(update)
            routing_update["inline_message"] = inline_message.raw_data
            selected = match_handler_indices(routing_update, registrations)
            combined = [
                ("callback", entry) for entry in tuple(self._callback_handlers)
            ] + [
                ("inline_query", entry) for entry in tuple(self._inline_query_handlers)
            ]
            for index in selected:
                _, entry = combined[index]
                try:
                    await self._run_registered_handler(
                        entry["function"], inline_message, self, inline_message
                    )
                except Exception as exc:
                    await self._report_handler_error(exc)
            await self._dispatch_routers(update)
            return
        if update_type not in {"NewMessage", "UpdatedMessage"}:
            await self._dispatch_typed_update_handlers(update)
            handlers = tuple(self._event_handlers)
            registrations = [
                {
                    "kind": "event",
                    "event_types": sorted(entry["event_types"], key=str) if entry["event_types"] is not None else None,
                }
                for entry in handlers
            ]
            for index in match_handler_indices(update, registrations):
                entry = handlers[index]
                try:
                    await self._run_registered_handler(entry["function"], update, self, update)
                except Exception as exc:
                    await self._report_handler_error(exc)
            await self._dispatch_routers(update)
            return
        if update_type == "NewMessage":
            message = Message(self, update)
            handlers = tuple(self._message_handlers)
            kind = "message"
        else:
            message = Message(self, update)
            handlers = tuple(self._edited_message_handlers)
            kind = "edited_message"

        if self._message_history_enabled:
            try:
                await self.save_message(message)
            except Exception as exc:
                await self._report_handler_error(exc)

        if update_type == "NewMessage":
            self.conversations.resolve_message(message)
        await self._dispatch_typed_update_handlers(update)

        message_key = "new_message" if update_type == "NewMessage" else "updated_message"
        routing_update = dict(update)
        routing_update[message_key] = message.raw_data
        registrations = [
            {
                "kind": kind,
                "commands": sorted(entry["commands"]) if entry["commands"] is not None else None,
            }
            for entry in handlers
        ]
        for index in match_handler_indices(routing_update, registrations):
            entry = handlers[index]
            try:
                if entry["commands"] is not None:
                    command_text = message.text.lstrip()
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
        await self._dispatch_routers(routing_update)


    async def _renew_polling_lease(self, stop_event: asyncio.Event) -> None:
        ttl = self.polling_lease_ttl
        owner = self._polling_lease_owner
        token = self._polling_lease_token
        if ttl is None or owner is None or token is None:
            return
        try:
            while not stop_event.is_set():
                await asyncio.sleep(ttl / 3)
                if stop_event.is_set():
                    return
                renewed = await self.state.renew_lease(
                    self.offset_key, owner, token,
                    namespace="webuka.polling", ttl=ttl,
                )
                if not renewed:
                    self._polling_lease_lost = True
                    self._request_stop()
                    return
        except asyncio.CancelledError:
            raise
        except Exception:
            self._polling_lease_lost = True
            self._request_stop()

    async def start(
        self, *, poll_interval: float = 1.0, update_limit: int = 100,
        retry_initial_delay: float = 0.5, retry_max_delay: float = 30.0,
    ) -> None:
        """Poll updates with bounded exponential retry for transient network failures."""
        poll_interval = _finite_number(poll_interval, "poll_interval")
        if poll_interval <= 0:
            raise ValueError("poll_interval must be a finite number greater than zero")
        if isinstance(update_limit, bool) or not isinstance(update_limit, int) or not 1 <= update_limit <= 100:
            raise ValueError("update_limit must be between 1 and 100")
        retry_initial_delay = _finite_number(
            retry_initial_delay, "retry_initial_delay"
        )
        retry_max_delay = _finite_number(retry_max_delay, "retry_max_delay")
        if retry_initial_delay <= 0:
            raise ValueError("retry_initial_delay must be a finite number greater than zero")
        if retry_max_delay < retry_initial_delay:
            raise ValueError("retry_max_delay must be finite and at least retry_initial_delay")
        if self._running:
            raise RuntimeError("This Webot instance is already running")
        self._background_tasks_closing = False
        self._stop_event = asyncio.Event()
        stop_event = self._stop_event
        # Native bounded FIFO ingress buffer. The public handler API remains Python.
        update_queue = NativeUpdateQueue(capacity=max(1024, update_limit))
        self._running = True
        current_task = asyncio.current_task()
        self._polling_task = current_task
        self._started_at = time.monotonic()
        poll_scheduler = NativePollScheduler(
            poll_interval, retry_initial_delay, retry_max_delay
        )
        lease_task: asyncio.Task | None = None
        try:
            self._polling_lease_lost = False
            if self.polling_lease_ttl is not None:
                self._polling_lease_owner = uuid.uuid4().hex
                acquire_task = asyncio.create_task(
                    self.state.acquire_lease(
                        self.offset_key, self._polling_lease_owner,
                        namespace="webuka.polling", ttl=self.polling_lease_ttl,
                    )
                )
                try:
                    self._polling_lease_token = await asyncio.shield(acquire_task)
                except asyncio.CancelledError:
                    # shield() keeps the storage transaction alive. If it wins
                    # the race with cancellation, release its token before
                    # propagating cancellation so startup cannot orphan a lease.
                    try:
                        acquired_token = await acquire_task
                    except BaseException:
                        acquired_token = None
                    if acquired_token is not None:
                        cleanup_task = asyncio.create_task(
                            self.state.release_lease(
                                self.offset_key, self._polling_lease_owner,
                                acquired_token, namespace="webuka.polling",
                            )
                        )
                        try:
                            await asyncio.shield(cleanup_task)
                        except asyncio.CancelledError:
                            await asyncio.gather(cleanup_task, return_exceptions=True)
                        except BaseException:
                            # Preserve the cancellation that interrupted startup;
                            # an unreleased lease will expire through its TTL.
                            pass
                    self._polling_lease_owner = None
                    raise
                except BaseException:
                    # Storage failures (for example SQLITE_BUSY or disk errors)
                    # must not leave a phantom owner on this Webot instance.
                    self._polling_lease_owner = None
                    raise
                if self._polling_lease_token is None:
                    self._polling_lease_owner = None
                    raise RuntimeError(
                        f"another Webot currently owns polling key {self.offset_key!r}"
                    )
                lease_task = asyncio.create_task(
                    self._renew_polling_lease(stop_event),
                    name=f"webuka-lease-{self.offset_key}",
                )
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
                except (TransportError, HTTPError, APIError) as exc:
                    # getUpdates is read-only. Retry API-level failures only when
                    # the structured error taxonomy explicitly marks them transient.
                    if isinstance(exc, APIError) and not exc.retryable:
                        raise
                    retry_delay = poll_scheduler.on_failure(
                        isinstance(exc, (TransportError, APIError)),
                        exc.status_code if isinstance(exc, HTTPError) else None,
                    )
                    if retry_delay is None:
                        raise
                    try:
                        await asyncio.wait_for(
                            stop_event.wait(), timeout=retry_delay
                        )
                        break
                    except asyncio.TimeoutError:
                        pass
                    continue
                try:
                    updates, next_offset = parse_poll_response(response)
                except ValueError as exc:
                    raise ProtocolError(str(exc)) from exc
                # Rust validates the response envelope and update objects before
                # the bounded native queue accepts the batch.
                idle_delay = poll_scheduler.on_success(len(updates))
                # Atomically enqueue the complete response batch in Rust. Capacity
                # failure cannot leave a partially accepted batch behind.
                if not update_queue.try_push_many(updates):
                    raise CapacityError("Native update queue capacity reached")
                # Rust drains and partitions by chat in one native operation.
                # FIFO is retained within each chat; unrelated chats remain concurrent.
                groups = update_queue.drain_grouped()

                async def dispatch_group(group):
                    for update in group:
                        async with semaphore:
                            await self._dispatch_polling_update(update)

                if groups:
                    dispatch_tasks = [
                        asyncio.create_task(dispatch_group(group))
                        for group in groups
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
                # Commit the server cursor only after every update in this
                # response has been dispatched successfully. Empty batches may
                # still carry a newer cursor and must not pin polling in place.
                if next_offset is not None:
                    # Persist the candidate before advancing the in-memory
                    # cursor. A failed state write must not skip updates on retry.
                    if self.persist_offset:
                        await self.save_offset_id(next_offset)
                    if self._polling_lease_lost:
                        raise RuntimeError(
                            "polling lease was lost; refusing to advance the polling cursor"
                        )
                    self._native_offset.advance(next_offset)
                if idle_delay is not None:
                    try:
                        await asyncio.wait_for(stop_event.wait(), timeout=idle_delay)
                    except asyncio.TimeoutError:
                        pass
            if self._polling_lease_lost:
                raise RuntimeError(
                    "polling lease was lost; Webot stopped without committing a stale cursor"
                )
        finally:
            # A shutdown-hook failure must never replace the exception that
            # caused polling to exit. It is still propagated on normal shutdown.
            active_exception = sys.exc_info()[0] is not None
            self._background_tasks_closing = True
            self._running = False
            self._ready_event.clear()
            shutdown_error: BaseException | None = None
            if lease_task is not None:
                lease_task.cancel()
                await asyncio.gather(lease_task, return_exceptions=True)
            # Release ownership before user shutdown hooks: hooks may block, and
            # the lease must not expire naturally while this Webot is exiting.
            if (
                self._polling_lease_token is not None
                and self._polling_lease_owner is not None
            ):
                try:
                    await self.state.release_lease(
                        self.offset_key, self._polling_lease_owner,
                        self._polling_lease_token, namespace="webuka.polling",
                    )
                except BaseException as exc:
                    if shutdown_error is None:
                        shutdown_error = exc
                finally:
                    self._polling_lease_token = None
                    self._polling_lease_owner = None
            pending_tasks = tuple(self._background_tasks)
            for task in pending_tasks:
                task.cancel()
            if pending_tasks:
                await asyncio.gather(*pending_tasks, return_exceptions=True)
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
            if self._polling_task is current_task:
                self._polling_task = None
            if shutdown_error is not None and not active_exception:
                raise shutdown_error

    def _request_stop(self) -> None:
        self._running = False
        if self._stop_event is not None:
            self._stop_event.set()

    async def stop(self) -> None:
        """Request a graceful stop and interrupt an idle/in-flight poll."""
        self._request_stop()

    async def close(self) -> None:
        """Request shutdown and wait for the active polling lifecycle to finish.

        When called from a handler/startup/shutdown callback running inside the
        polling task, this behaves as a stop request to avoid self-await deadlock.
        """
        self._request_stop()
        task = self._polling_task
        if task is not None and task is not asyncio.current_task():
            await asyncio.shield(task)

    async def geteToken(self) -> dict[str, Any]:
        """Compatibility spelling for checking the configured bot token."""
        return await self.get_me()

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
    def _offset_id(self) -> str | None:
        """Compatibility view of the Rust-owned polling offset."""
        return self._native_offset.get()

    @_offset_id.setter
    def _offset_id(self, value: str | None) -> None:
        self._native_offset.set(value)

    @property
    def available_request_slots(self) -> int:
        """Number of immediately available native request slots."""
        return self._client.available_request_slots()


from .sync import Bot, SyncInlineMessage, SyncScheduledTask

# Rubka-compatible async client name; Bot remains the blocking facade.
Robot = Webot

__all__ = [
    "APIError", "AuthenticationError", "CallbackError", "Bot", "Robot", "SyncInlineMessage", "SyncScheduledTask", "ChatKeypadBuilder", "create_simple_keyboard", "CapacityError", "ClientHTTPError", "HTTPError", "LocalFileError", "NetworkConnectionError", "NetworkDNSError", "NetworkTLSError", "NetworkTimeoutError", "PermissionDeniedError", "RateLimitError", "RequestTimeoutError", "ServerError", "NativeClient",
    "ProtocolError", "ResponseLimitError", "TransportError", "TransferError", "TransferHTTPError", "TransferLimitError", "TransferTimeoutError",
    "HTML", "Markdown", "GlyphWeaver", "parse_text_metadata", "InlineBuilder", "InlineMessage", "JoinResult", "Message", "AuxDataInfo", "ContactInfo", "FileInfo", "ForwardedFromInfo", "LiveLocationInfo", "LocationInfo", "PollInfo", "PollStatusInfo", "StickerInfo", "Update", "Webot", "WebukaError", "Router", "MiddlewareManager", "MiddlewarePriority", "MiddlewareExecutionError", "Conversation", "ConversationManager", "WebhookApp", "PluginManager", "MemoryStateStore", "SQLiteStateStore", "StateCapacityError", "__version__", "filters", "version",
]
