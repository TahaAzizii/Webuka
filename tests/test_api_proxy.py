import asyncio

from webuka import InlineBuilder, Webot


def test_dynamic_api_proxy_converts_snake_case_to_rubika_method():
    bot = Webot("test-token")
    seen = []
    async def fake_api_call(method, **params):
        seen.append((method, params))
        return {"ok": True}
    bot.api_call = fake_api_call

    async def run():
        result = await bot.api.get_chat_members(chat_id="chat")
        assert result == {"ok": True}
    asyncio.run(run())
    assert seen == [("getChatMembers", {"chat_id": "chat"})]


def test_custom_button_preserves_unrecognized_rubika_fields():
    button = InlineBuilder.button_custom(
        "Link", "website", "Open", url="https://example.com", extra={"x": 1}
    )
    assert button == {
        "id": "website", "type": "Link", "button_text": "Open",
        "url": "https://example.com", "extra": {"x": 1},
    }


def test_custom_button_cannot_override_reserved_fields():
    import pytest
    with pytest.raises(ValueError, match="reserved keys"):
        InlineBuilder.button_custom("Simple", "x", "X", id="override")
