import asyncio

import pytest

from webuka import Webot


def test_get_all_member_uses_rubka_api_and_parameter_names():
    bot = Webot("test-token")
    captured = {}

    async def fake_api_call(method, **params):
        captured["method"] = method
        captured["params"] = params
        return {"status": "OK", "data": {"in_chat_members": []}}

    bot.api_call = fake_api_call
    result = asyncio.run(
        bot.get_all_member(
            "channel-guid",
            search_text="alice",
            start_id="cursor-1",
            just_get_guids=True,
        )
    )

    assert result["status"] == "OK"
    assert captured == {
        "method": "getChatAllMembers",
        "params": {
            "objectGuid": "channel-guid",
            "searchText": "alice",
            "startId": "cursor-1",
            "justGetGuids": True,
        },
    }


def test_get_all_member_omits_optional_parameters_when_missing():
    bot = Webot("test-token")
    captured = {}

    async def fake_api_call(method, **params):
        captured["method"] = method
        captured["params"] = params
        return {"status": "OK"}

    bot.api_call = fake_api_call
    asyncio.run(bot.get_all_member("channel-guid"))

    assert captured == {
        "method": "getChatAllMembers",
        "params": {"objectGuid": "channel-guid", "justGetGuids": False},
    }


def test_get_all_member_validates_simple_arguments():
    bot = Webot("test-token")

    with pytest.raises(ValueError):
        asyncio.run(bot.get_all_member(""))
    with pytest.raises(TypeError):
        asyncio.run(bot.get_all_member("channel-guid", just_get_guids=1))


def test_rubka_ban_member_alias_uses_existing_webuka_method():
    bot = Webot("test-token")
    captured = {}

    async def fake_ban(chat_id, user_id, **params):
        captured.update(chat_id=chat_id, user_id=user_id, params=params)
        return {"status": "OK"}

    bot.ban_chat_member = fake_ban
    result = asyncio.run(bot.ban_member_chat("chat-1", "user-1"))
    assert result == {"status": "OK"}
    assert captured == {"chat_id": "chat-1", "user_id": "user-1", "params": {}}


def test_disable_inline_keyboard_updates_text_then_removes_keyboard():
    bot = Webot("test-token")
    calls = []

    async def edit_text(chat_id, message_id, text, **params):
        calls.append(("text", chat_id, message_id, text))
        return {"status": "OK"}

    async def edit_keypad(chat_id, message_id, keypad):
        calls.append(("keypad", chat_id, message_id, keypad))
        return {"status": "OK"}

    bot.edit_message_text = edit_text
    bot.edit_inline_keypad = edit_keypad
    result = asyncio.run(bot.disable_inline_keyboard(
        "chat-1", "message-1", text="Closed", delay=0
    ))
    assert result == {"status": "OK"}
    assert calls == [
        ("text", "chat-1", "message-1", "Closed"),
        ("keypad", "chat-1", "message-1", {}),
    ]


def test_disable_inline_keyboard_can_remove_without_editing_text():
    bot = Webot("test-token")
    calls = []

    async def edit_keypad(chat_id, message_id, keypad):
        calls.append((chat_id, message_id, keypad))
        return {"status": "OK"}

    bot.edit_inline_keypad = edit_keypad
    asyncio.run(bot.disable_inline_keyboard(
        "chat-1", "message-1", text=None, delay=0
    ))
    assert calls == [("chat-1", "message-1", {})]
