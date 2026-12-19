from typing import Any

class NativeClient:
    def __init__(
        self,
        token: str,
        base_url: str = ...,
        timeout_seconds: int = ...,
        max_concurrent_requests: int = ...,
    ) -> None: ...
    async def call(self, method: str, payload: dict[str, Any]) -> dict[str, Any]: ...
    def available_request_slots(self) -> int: ...

def version() -> str: ...
