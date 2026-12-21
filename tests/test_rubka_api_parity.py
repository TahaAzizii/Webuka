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



def test_update_bot_endpoints_accepts_all_five_rubka_endpoint_types():
    bot = Webot("test-token")
    calls = []

    async def fake_api_call(method, **params):
        calls.append((method, params))
        return {"status": "OK"}

    bot.api_call = fake_api_call
    endpoint_types = (
        "ReceiveUpdate",
        "ReceiveInlineMessage",
        "ReceiveQuery",
        "GetSelectionItem",
        "SearchSelectionItems",
    )

    async def run():
        for endpoint_type in endpoint_types:
            result = await bot.update_bot_endpoints(
                "https://example.com/rubika/webhook", endpoint_type
            )
            assert result == {"status": "OK"}

    asyncio.run(run())
    assert calls == [
        (
            "updateBotEndpoints",
            {"url": "https://example.com/rubika/webhook", "type": endpoint_type},
        )
        for endpoint_type in endpoint_types
    ]


def test_update_bot_endpoint_alias_accepts_receive_query_and_legacy_type_keyword():
    bot = Webot("test-token")
    captured = {}

    async def fake_api_call(method, **params):
        captured.update(method=method, params=params)
        return {"status": "OK"}

    bot.api_call = fake_api_call
    result = asyncio.run(
        bot.update_bot_endpoint(
            url="https://example.com/webhook", type="ReceiveQuery"
        )
    )
    assert result == {"status": "OK"}
    assert captured == {
        "method": "updateBotEndpoints",
        "params": {"url": "https://example.com/webhook", "type": "ReceiveQuery"},
    }


@pytest.mark.parametrize(
    "endpoint_type",
    [None, "", "Unknown", [], {}],
)
def test_update_bot_endpoints_rejects_invalid_endpoint_types(endpoint_type):
    bot = Webot("test-token")

    async def run():
        with pytest.raises(ValueError, match="endpoint_type"):
            await bot.update_bot_endpoints(
                "https://example.com/webhook", endpoint_type
            )

    asyncio.run(run())


@pytest.mark.parametrize(
    "url",
    [
        "",
        " http://example.com/webhook",
        "http://example.com/webhook",
        "https://",
        "https:///missing-host",
        "https://user:pass@example.com/webhook",
        "https://example.com/webhook#fragment",
        "https://[invalid-ipv6/webhook",
    ],
)
def test_update_bot_endpoints_rejects_invalid_or_unsafe_urls(url):
    bot = Webot("test-token")

    async def run():
        with pytest.raises(ValueError, match="url"):
            await bot.update_bot_endpoints(url, "ReceiveUpdate")

    asyncio.run(run())


def test_close_is_a_graceful_stop_alias():
    bot = Webot("test-token")
    calls = []

    async def stop():
        calls.append("stop")

    bot.stop = stop
    asyncio.run(bot.close())
    assert calls == ["stop"]


def test_rubka_getetoken_compatibility_method_returns_get_me_response():
    bot = Webot("test-token")
    calls = []

    async def get_me():
        calls.append(True)
        return {"status": "OK", "data": {"user_id": "bot-1"}}

    bot.get_me = get_me
    assert asyncio.run(bot.geteToken()) == {
        "status": "OK", "data": {"user_id": "bot-1"}
    }
    assert calls == [True]



def test_send_message_accepts_rubka_positional_arguments_and_schedules_delete():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"data": {"message_id": "sent-1"}}

    async def delete_after(chat_id, message_id, *, delay):
        calls.append(("delete_after", (chat_id, message_id, delay)))
        return {"ok": True}

    bot.api_call = api_call
    bot.delete_after = delete_after
    bot.add_task = lambda awaitable: asyncio.create_task(awaitable)

    async def run():
        await bot.send_message(
            "chat-1", "**hello**", {"rows": []}, {"buttons": []},
            True, "reply-1", "New", 5, "Markdown", None,
        )
        await asyncio.sleep(0)

    asyncio.run(run())
    assert calls[0] == ("sendMessage", {
        "chat_id": "chat-1", "text": "hello", "disable_notification": True,
        "metadata": {"meta_data_parts": [{"type": "Bold", "from_index": 0, "length": 5}]},
        "chat_keypad": {"rows": []}, "chat_keypad_type": "New",
        "inline_keypad": {"buttons": []}, "reply_to_message_id": "reply-1",
    })
    assert calls[1] == ("delete_after", ("chat-1", "sent-1", 5))


def test_send_message_empty_explicit_metadata_uses_default_parser_like_rubka():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append(params)
        return {"ok": True}

    bot.api_call = api_call
    asyncio.run(bot.send_message("chat-1", "**hello**", meta_data={}))
    assert calls[0]["text"] == "hello"
    assert calls[0]["metadata"]["meta_data_parts"][0]["type"] == "Bold"


def test_send_sticker_accepts_rubka_positional_options():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"ok": True}

    bot.api_call = api_call
    asyncio.run(bot.send_sticker(
        "chat-1", "sticker-1", {"rows": []}, True,
        {"buttons": []}, "reply-1", "New",
    ))
    assert calls == [("sendSticker", {
        "chat_id": "chat-1",
        "sticker_id": "sticker-1",
        "chat_keypad": {"rows": []},
        "disable_notification": True,
        "inline_keypad": {"buttons": []},
        "reply_to_message_id": "reply-1",
        "chat_keypad_type": "New",
    })]


def test_send_sticker_preserves_rubka_optional_none_fields():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append(params)
        return {"ok": True}

    bot.api_call = api_call
    asyncio.run(bot.send_sticker("chat-1", "sticker-1"))
    assert calls[0] == {
        "chat_id": "chat-1",
        "sticker_id": "sticker-1",
        "chat_keypad": None,
        "disable_notification": False,
        "inline_keypad": None,
        "reply_to_message_id": None,
        "chat_keypad_type": None,
    }


@pytest.mark.parametrize("method,media_type", [
    ("send_video", "Video"),
    ("send_document", "File"),
    ("send_music", "Music"),
    ("send_voice", "Voice"),
])
def test_media_shortcuts_accept_rubka_positional_options(method, media_type):
    bot = Webot("test-token")
    captured = {}

    async def send_media(chat_id, path, **kwargs):
        captured.update(chat_id=chat_id, path=path, **kwargs)
        return {"ok": True}

    bot.send_media = send_media
    asyncio.run(getattr(bot, method)(
        "chat-1", "media.bin", "file-1", "caption",
        "upload.bin", {"inline": []}, {"chat": []},
        "reply-1", True, "New", "Markdown", None,
    ))
    assert captured == {
        "chat_id": "chat-1",
        "path": "media.bin",
        "file_id": "file-1",
        "media_type": media_type,
        "text": "caption",
        "file_name": "upload.bin",
        "inline_keypad": {"inline": []},
        "chat_keypad": {"chat": []},
        "reply_to_message_id": "reply-1",
        "disable_notification": True,
        "chat_keypad_type": "New",
        "parse_mode": "Markdown",
        "meta_data": None,
    }


def test_send_photo_accepts_rubka_positional_options_and_path_alias():
    bot = Webot("test-token")
    captured = {}

    async def send_media(chat_id, path, **kwargs):
        captured.update(chat_id=chat_id, path=path, **kwargs)
        return {"ok": True}

    bot.send_media = send_media
    asyncio.run(bot.send_photo(
        "chat-1", "photo.jpg", "file-1", "caption",
        "photo.jpg", {"inline": []}, {"chat": []},
        "reply-1", True, "New", "HTML", None,
    ))
    assert captured["path"] == "photo.jpg"
    assert captured["media_type"] == "Image"
    assert captured["text"] == "caption"
    assert captured["parse_mode"] == "HTML"


def test_send_file_shortcut_uses_path_before_file_id():
    bot = Webot("test-token")
    captured = {}

    async def send_media(chat_id, path, **kwargs):
        captured.update(chat_id=chat_id, path=path, **kwargs)
        return {"status": "OK"}

    bot.send_media = send_media
    asyncio.run(bot.send_file("chat-1", "file.bin", "existing-id", "caption"))
    assert captured["path"] == "file.bin"
    assert captured["file_id"] is None
    assert captured["text"] == "caption"


def test_edit_message_text_accepts_rubka_positional_formatting_arguments():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"status": "OK"}

    bot.api_call = api_call
    result = asyncio.run(
        bot.edit_message_text(
            "chat-1", "message-1", "**hello**", "Markdown", None,
            extra_field="preserved",
        )
    )

    assert result == {"status": "OK"}
    assert calls == [("editMessageText", {
        "chat_id": "chat-1",
        "message_id": "message-1",
        "text": "hello",
        "metadata": {
            "meta_data_parts": [
                {"type": "Bold", "from_index": 0, "length": 5}
            ]
        },
        "extra_field": "preserved",
    })]


def test_edit_message_text_empty_metadata_falls_back_to_parser():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append(params)
        return {"status": "OK"}

    bot.api_call = api_call
    asyncio.run(
        bot.edit_message_text(
            "chat-1", "message-1", "**hello**", "Markdown", {}
        )
    )

    assert calls[0]["text"] == "hello"
    assert calls[0]["metadata"]["meta_data_parts"][0]["type"] == "Bold"


def test_edit_message_text_explicit_metadata_takes_precedence():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append(params)
        return {"status": "OK"}

    bot.api_call = api_call
    metadata = {
        "meta_data_parts": [
            {"type": "Italic", "from_index": 0, "length": 5}
        ]
    }
    asyncio.run(
        bot.edit_message_text(
            "chat-1", "message-1", "**hello**", "Markdown", metadata
        )
    )

    assert calls[0]["text"] == "**hello**"
    assert calls[0]["metadata"] == metadata



def test_bulk_edit_and_delete_preserve_order_and_individual_exceptions():
    bot = Webot("test-token")

    async def edit(chat_id, message_id, text):
        await asyncio.sleep({"first": 0.02, "bad": 0.01, "last": 0}[message_id])
        if message_id == "bad":
            raise RuntimeError("edit failed")
        return f"{message_id}:{text}"

    async def delete(chat_id, message_id):
        await asyncio.sleep({"first": 0.02, "bad": 0.01, "last": 0}[message_id])
        if message_id == "bad":
            raise ValueError("delete failed")
        return f"deleted:{message_id}"

    bot.edit_message_text = edit
    bot.delete_message = delete

    edited = asyncio.run(bot.edit_bulk_message(
        "chat-1", {"first": "A", "bad": "B", "last": "C"}, concurrency=3
    ))
    deleted = asyncio.run(bot.delete_bulk_message(
        "chat-1", ["first", "bad", "last"], concurrency=3
    ))

    assert edited[0] == "first:A"
    assert isinstance(edited[1], RuntimeError)
    assert str(edited[1]) == "edit failed"
    assert edited[2] == "last:C"

    assert deleted[0] == "deleted:first"
    assert isinstance(deleted[1], ValueError)
    assert str(deleted[1]) == "delete failed"
    assert deleted[2] == "deleted:last"


def test_bulk_operations_respect_configured_concurrency_bound():
    bot = Webot("test-token")
    bot.max_concurrent_handlers = 2
    bot.max_concurrent_requests = 2
    active = 0
    peak = 0

    async def delete(chat_id, message_id):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.005)
        active -= 1
        return message_id

    bot.delete_message = delete
    result = asyncio.run(bot.delete_bulk_message(
        "chat-1", [f"message-{index}" for index in range(8)], concurrency=8
    ))

    assert len(result) == 8
    assert peak == 2
    assert result == [f"message-{index}" for index in range(8)]


def test_bulk_operations_reject_invalid_concurrency():
    bot = Webot("test-token")

    with pytest.raises(ValueError, match="concurrency"):
        asyncio.run(bot.delete_bulk_message("chat-1", ["message-1"], concurrency=0))
