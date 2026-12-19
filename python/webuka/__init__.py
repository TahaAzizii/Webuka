"""Webuka: a Rust-powered Python SDK for the Rubika Bot API."""

from __future__ import annotations

import json
from typing import Any

from ._native import Client as _NativeClient

__version__ = "0.1.0"


class Client:
    """Small Pythonic facade; networking and connection pooling live in Rust."""

    def __init__(
        self,
        token: str,
        *,
        base_url: str = "https://botapi.rubika.ir/v3/",
        timeout: int = 20,
        max_concurrency: int = 64,
    ) -> None:
        self._native = _NativeClient(
            token,
            base_url=base_url,
            timeout_secs=timeout,
            max_concurrency=max_concurrency,
        )

    async def call(self, method: str, payload: dict[str, Any] | None = None) -> Any:
        """Call a Rubika Bot API method asynchronously."""
        raw = await self._native.call_json(
            method,
            json.dumps(payload or {}, ensure_ascii=False, separators=(",", ":")),
        )
        return json.loads(raw)

    @property
    def available_request_slots(self) -> int:
        """Currently available native request permits."""
        return self._native.available_request_slots()


__all__ = ["Client", "__version__"]
