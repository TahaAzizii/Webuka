from typing import Any

class Message:
    bot: Any
    raw_data: dict[str, Any]
    chat_id: str
    message_id: str
    sender_id: str
    text: str
    args: list[str]
    type: str
    file: Any
    aux_data: Any
    def __init__(self, bot: Any, update: dict[str, Any]) -> None: ...
    async def reply(self, text: str, **options: Any) -> dict[str, Any]: ...
    async def edit(self, text: str, **options: Any) -> dict[str, Any]: ...
    async def delete(self) -> dict[str, Any]: ...
