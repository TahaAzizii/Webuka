from typing import Any

class NativeClient:
    def __init__(
        self,
        token: str,
        base_url: str = ...,
        timeout_seconds: int = ...,
        max_concurrent_requests: int = ...,
        max_requests_per_second: float = ...,
        max_response_bytes: int = ...,
    ) -> None: ...
    async def call(self, method: str, payload: dict[str, Any]) -> dict[str, Any]: ...
    def available_request_slots(self) -> int: ...

def version() -> str: ...

class Webot:
    def __init__(
        self,
        token: str,
        *,
        base_url: str = ...,
        timeout: float = ...,
        max_concurrent_requests: int = ...,
        max_requests_per_second: float = ...,
        max_response_bytes: int = ...,
    ) -> None: ...
    async def api_call(self, method: str, **params: Any) -> dict[str, Any]: ...
    async def call(self, method: str, **params: Any) -> dict[str, Any]: ...
    async def get_me(self) -> dict[str, Any]: ...
    async def get_updates(self, *, offset_id: str | None = ..., limit: int | None = ...) -> dict[str, Any]: ...
    async def send_message(self, chat_id: str, text: str, **options: Any) -> dict[str, Any]: ...
    @property
    def available_request_slots(self) -> int: ...

Robot = Webot
Bot = Webot
