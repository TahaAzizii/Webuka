from typing import Any

class NativeClient:
    def __init__(
        self,
        token: str,
        base_url: str = ...,
        timeout_seconds: int = ...,
    ) -> None: ...
    async def call(self, method: str, payload: dict[str, Any]) -> dict[str, Any]: ...

def version() -> str: ...
