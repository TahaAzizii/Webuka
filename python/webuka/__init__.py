"""Webuka: a Rust-powered SDK for the Rubika Bot API.

Keep this module deliberately thin: API payload construction belongs here,
while HTTP, concurrency control and serialization belong to the Rust core.
"""

from __future__ import annotations

import math
from typing import Any

from ._native import NativeClient, version
from .errors import (
    APIError,
    CapacityError,
    HTTPError,
    ProtocolError,
    ResponseLimitError,
    TransportError,
    WebukaError,
    translate_native_error,
)

__version__ = version()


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
    ) -> None:
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be a finite number greater than zero")
        if max_concurrent_requests < 1:
            raise ValueError("max_concurrent_requests must be at least one")
        if (
            not math.isfinite(max_requests_per_second)
            or max_requests_per_second < 0
            or max_requests_per_second > 1_000_000
            or (0 < max_requests_per_second < 1 / 86_400)
        ):
            raise ValueError(
                "max_requests_per_second must be zero or between 1/day and 1,000,000/second"
            )
        if max_response_bytes < 1:
            raise ValueError("max_response_bytes must be at least one")

        self._client = NativeClient(
            token=token,
            base_url=base_url,
            timeout_seconds=max(1, math.ceil(timeout)),
            max_concurrent_requests=max_concurrent_requests,
            max_requests_per_second=max_requests_per_second,
            max_response_bytes=max_response_bytes,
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

    async def send_poll(self, chat_id: str, question: str, options: list[str], **params: Any) -> dict[str, Any]:
        return await self.api_call(
            "sendPoll", chat_id=chat_id, question=question, options=options, **params
        )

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
        return await self.api_call("setCommands", commands=commands)

    async def update_bot_endpoints(self, url: str, endpoint_type: str) -> dict[str, Any]:
        return await self.api_call("updateBotEndpoints", url=url, type=endpoint_type)

    async def edit_chat_keypad(
        self, chat_id: str, chat_keypad: dict[str, Any] | None
    ) -> dict[str, Any]:
        return await self.api_call(
            "editChatKeypad", chat_id=chat_id, chat_keypad=chat_keypad
        )

    async def get_file(self, file_id: str) -> dict[str, Any]:
        return await self.api_call("getFile", file_id=file_id)

    async def send_file(self, chat_id: str, file_id: str, **params: Any) -> dict[str, Any]:
        return await self.api_call(
            "sendFile", chat_id=chat_id, file_id=file_id, **params
        )

    async def ban_chat_member(self, chat_id: str, user_id: str, **params: Any) -> dict[str, Any]:
        return await self.api_call(
            "banChatMember", chat_id=chat_id, user_id=user_id, **params
        )

    async def unban_chat_member(self, chat_id: str, user_id: str, **params: Any) -> dict[str, Any]:
        return await self.api_call(
            "unbanChatMember", chat_id=chat_id, user_id=user_id, **params
        )

    @property
    def available_request_slots(self) -> int:
        """Number of immediately available native request slots."""
        return self._client.available_request_slots()


# Robot remains as a compatibility alias; Webot is the canonical public name.
Robot = Webot
Bot = Webot

__all__ = [
    "APIError", "Bot", "CapacityError", "HTTPError", "NativeClient",
    "ProtocolError", "ResponseLimitError", "Robot", "TransportError",
    "Webot", "WebukaError", "__version__", "version",
]
