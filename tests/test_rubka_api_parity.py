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
