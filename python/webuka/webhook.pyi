from typing import Any

class WebhookApp:
    def __init__(
        self, bot: Any, *, path: str = ..., secret_token: str | None = ...,
        max_body_bytes: int = ..., max_concurrent_updates: int = ...,
        deduplicate_updates: int = ...,
    ) -> None: ...
    async def __call__(self, scope: Any, receive: Any, send: Any) -> None: ...
