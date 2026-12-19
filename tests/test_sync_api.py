import pytest

from webuka import Bot


def test_sync_api_proxy_is_blocking_and_maps_method_names():
    bot = Bot("test-token")
    seen = []
    async def fake_api_call(method, **params):
        seen.append((method, params))
        return {"ok": True}
    bot._webot.api_call = fake_api_call
    assert bot.api.get_chat_members(chat_id="chat") == {"ok": True}
    assert seen == [("getChatMembers", {"chat_id": "chat"})]


def test_sync_lifecycle_rejects_async_handlers():
    bot = Bot("test-token")
    with pytest.raises(TypeError, match="regular def"):
        @bot.on_startup()
        async def startup():
            pass
