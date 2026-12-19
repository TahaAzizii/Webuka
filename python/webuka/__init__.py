"""Webuka: a Rust-powered SDK for the Rubika Bot API."""

from __future__ import annotations

from typing import Any

from ._native import NativeClient, version

__version__ = version()


class Robot:
    """Small Python entry point backed by the native Rust HTTP client."""

    def __init__(
        self,
        token: str,
        *,
        base_url: str = "https://botapi.rubika.ir/v3",
        timeout: float = 30,
    ) -> None:
        self._client = NativeClient(
            token=token,
            base_url=base_url,
            timeout_seconds=max(1, int(timeout)),
        )

    async def call(self, method: str, **payload: Any) -> dict[str, Any]:
        """Call any documented Rubika Bot API method."""
        return await self._client.call(method, payload)

    async def get_me(self) -> dict[str, Any]:
        return await self.call("getMe")

    async def get_updates(
        self, *, offset_id: str | None = None, limit: int | None = None
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if offset_id is not None:
            payload["offset_id"] = offset_id
        if limit is not None:
            payload["limit"] = limit
        return await self.call("getUpdates", **payload)

    async def send_message(self, chat_id: str, text: str, **options: Any) -> dict[str, Any]:
        return await self.call("sendMessage", chat_id=chat_id, text=text, **options)


Bot = Robot

__all__ = ["Bot", "NativeClient", "Robot", "__version__"]
