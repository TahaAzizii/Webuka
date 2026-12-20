import asyncio

from webuka import Webot, filters


def test_message_command_handler_dispatches_with_args():
    bot = Webot("test-token")
    seen = []

    @bot.on_message(commands=["start"])
    async def start_handler(instance, message):
        seen.append((instance, message.text, message.args, message.sender_id))

    asyncio.run(bot._dispatch_update({
        "type": "NewMessage",
        "chat_id": "chat-1",
        "new_message": {
            "message_id": "m-1",
            "sender_id": "user-1",
            "text": "/start hello world",
        },
    }))

    assert seen == [(bot, "/start hello world", ["hello", "world"], "user-1")]


def test_command_matching_accepts_leading_whitespace():
    bot = Webot("test-token")
    seen = []

    @bot.on_message(commands=["start"])
    async def handler(instance, message):
        seen.append(message.args)

    asyncio.run(bot._dispatch_update({
        "type": "NewMessage",
        "chat_id": "chat-1",
        "new_message": {
            "message_id": "m-1",
            "sender_id": "user-1",
            "text": "   /start hello",
        },
    }))

    assert seen == [["hello"]]


def test_filter_exception_uses_error_handlers_and_keeps_dispatch_alive():
    bot = Webot("test-token")
    errors = []
    seen = []
    bot.on_error()(lambda instance, error: errors.append(str(error)))

    @bot.on_message(filters=lambda message: (_ for _ in ()).throw(ValueError("bad filter")))
    async def broken(instance, message):
        raise AssertionError("handler must not run when its filter fails")

    @bot.on_message()
    async def healthy(instance, message):
        seen.append(message.text)

    asyncio.run(bot._dispatch_update({
        "type": "NewMessage",
        "chat_id": "chat-1",
        "new_message": {"message_id": "m-1", "sender_id": "user-1", "text": "hello"},
    }))

    assert errors == ["bad filter"]
    assert seen == ["hello"]


def test_message_filter_composition():
    bot = Webot("test-token")
    seen = []

    @bot.on_message(filters=filters.all_of(filters.is_text, filters.contains("hello")))
    async def handler(instance, message):
        seen.append(message.text)

    async def run():
        await bot._dispatch_update({
            "type": "NewMessage",
            "chat_id": "chat-1",
            "new_message": {"message_id": "1", "sender_id": "u", "text": "hello"},
        })
        await bot._dispatch_update({
            "type": "NewMessage",
            "chat_id": "chat-1",
            "new_message": {"message_id": "2", "sender_id": "u", "text": ""},
        })
    asyncio.run(run())
    assert seen == ["hello"]


def test_message_reply_requires_chat_context():
    from webuka import Message
    message = Message(Webot("test-token"), {"type": "NewMessage", "new_message": {}})
    async def run():
        try:
            await message.reply("hello")
        except ValueError as exc:
            assert "chat_id" in str(exc)
        else:
            raise AssertionError("reply should require a chat id")
    asyncio.run(run())

def test_message_type_properties_are_normalized():
    from webuka import Message
    message = Message(Webot("test-token"), {
        "type": "NewMessage",
        "chat_id": "chat",
        "new_message": {
            "message_id": "m",
            "sender_id": "u",
            "text": "/start",
            "reply_to_message_id": "parent",
            "forwarded_from": {"type_from": "User"},
            "file": {"file_id": "f", "type": "Image"},
        },
    })
    assert message.is_text
    assert message.is_command
    assert message.is_reply
    assert message.is_forwarded
    assert message.has_file
    assert message.is_media


def test_polling_preserves_fifo_for_updates_in_same_chat():
    bot = Webot("test-token")
    seen = []

    async def get_updates(**kwargs):
        return {
            "data": {
                "updates": [
                    {"type": "NewMessage", "chat_id": "chat-a",
                     "new_message": {"message_id": "1", "sender_id": "u", "text": "first"}},
                    {"type": "NewMessage", "chat_id": "chat-a",
                     "new_message": {"message_id": "2", "sender_id": "u", "text": "second"}},
                ],
                "next_offset_id": "next",
            }
        }

    bot.get_updates = get_updates

    @bot.on_message()
    async def handler(instance, message):
        if message.text == "first":
            await asyncio.sleep(0.03)
        seen.append(message.text)
        if message.text == "second":
            instance._running = False

    asyncio.run(bot.start(poll_interval=0.001))
    assert seen == ["first", "second"]
    assert bot._offset_id == "next"


def test_message_reply_sticker_uses_current_message_as_reply_target():
    bot = Webot("test-token")
    calls = []

    async def send_sticker(chat_id, sticker_id, **params):
        calls.append((chat_id, sticker_id, params))
        return {"ok": True}

    bot.send_sticker = send_sticker
    message = __import__("webuka").Message(bot, {
        "type": "NewMessage",
        "chat_id": "chat-1",
        "new_message": {"message_id": "message-7", "sender_id": "user-1", "text": "hi"},
    })

    result = asyncio.run(message.reply_sticker("sticker-42", disable_notification=True))

    assert result == {"ok": True}
    assert calls == [("chat-1", "sticker-42", {
        "reply_to_message_id": "message-7",
        "disable_notification": True,
    })]



def test_receive_query_rejects_missing_or_malformed_inline_message():
    from webuka import ProtocolError

    bot = Webot("test-token")
    for update in (
        {"type": "ReceiveQuery"},
        {"type": "ReceiveQuery", "inline_message": None},
        {"type": "ReceiveQuery", "inline_message": ""},
        {"type": "ReceiveQuery", "inline_message": []},
        {"type": "ReceiveQuery", "inline_message": "broken"},
    ):
        try:
            asyncio.run(bot._dispatch_update(update))
        except ProtocolError as error:
            assert "inline_message object" in str(error)
        else:
            raise AssertionError(f"malformed ReceiveQuery accepted: {update!r}")


def test_receive_query_dispatches_valid_inline_message_payload():
    bot = Webot("test-token")
    seen = []

    @bot.on_callback("confirm")
    async def callback(instance, message):
        seen.append((message.chat_id, message.button_id))

    asyncio.run(bot._dispatch_update({
        "type": "ReceiveQuery",
        "inline_message": {
            "chat_id": "chat-1",
            "message_id": "message-1",
            "sender_id": "user-1",
            "aux_data": {"button_id": "confirm"},
        },
    }))

    assert seen == [("chat-1", "confirm")]



def test_callback_routing_uses_same_button_id_as_inline_message_context():
    bot = Webot("test-token")
    seen = []

    @bot.on_callback("safe-action")
    async def expected(instance, message):
        seen.append(("expected", message.button_id))

    @bot.on_callback("other-action")
    async def wrong(instance, message):
        seen.append(("wrong", message.button_id))

    # A conflicting top-level value must not override aux_data.button_id.
    asyncio.run(bot._dispatch_update({
        "type": "ReceiveQuery",
        "inline_message": {
            "chat_id": "chat-1",
            "aux_data": {"button_id": "safe-action"},
            "button_id": "other-action",
        },
    }))

    assert seen == [("expected", "safe-action")]


def test_callback_routing_does_not_use_noncanonical_top_level_button_id():
    bot = Webot("test-token")
    seen = []

    @bot.on_callback("top-level-only")
    async def callback(instance, message):
        seen.append(message.button_id)

    asyncio.run(bot._dispatch_update({
        "type": "ReceiveQuery",
        "inline_message": {
            "chat_id": "chat-1",
            "button_id": "top-level-only",
        },
    }))

    assert seen == []



def test_callback_wildcard_and_specific_handlers_keep_registration_order():
    bot = Webot("test-token")
    seen = []

    @bot.on_callback()
    async def first_wildcard(instance, message):
        seen.append(("wildcard-first", message.button_id))

    @bot.on_callback("confirm")
    async def specific(instance, message):
        seen.append(("specific", message.button_id))

    @bot.on_callback()
    async def second_wildcard(instance, message):
        seen.append(("wildcard-second", message.button_id))

    asyncio.run(bot._dispatch_update({
        "type": "ReceiveQuery",
        "inline_message": {
            "chat_id": "chat-1",
            "aux_data": {"button_id": "confirm"},
        },
    }))

    assert seen == [
        ("wildcard-first", "confirm"),
        ("specific", "confirm"),
        ("wildcard-second", "confirm"),
    ]


def test_callback_specific_handler_does_not_run_for_different_button():
    bot = Webot("test-token")
    seen = []

    @bot.on_callback("confirm")
    async def callback(instance, message):
        seen.append(message.button_id)

    asyncio.run(bot._dispatch_update({
        "type": "ReceiveQuery",
        "inline_message": {
            "chat_id": "chat-1",
            "aux_data": {"button_id": "cancel"},
        },
    }))

    assert seen == []


def test_inline_query_prefix_handler_matches_prefix_and_button_id():
    bot = Webot("test-token")
    seen = []

    @bot.on_inline_query_prefix("help", button_id="help-button")
    async def help_query(instance, message):
        seen.append((message.raw_data["text"], message.button_id))

    async def run():
        await bot._dispatch_update({
            "type": "ReceiveQuery",
            "inline_message": {
                "chat_id": "chat-1",
                "text": "/help me",
                "aux_data": {"button_id": "help-button"},
            },
        })
        await bot._dispatch_update({
            "type": "ReceiveQuery",
            "inline_message": {
                "chat_id": "chat-1",
                "text": "/hello",
                "aux_data": {"button_id": "help-button"},
            },
        })
        await bot._dispatch_update({
            "type": "ReceiveQuery",
            "inline_message": {
                "chat_id": "chat-1",
                "text": "/help me",
                "aux_data": {"button_id": "other-button"},
            },
        })

    asyncio.run(run())
    assert seen == [("/help me", "help-button")]


def test_inline_query_prefix_accepts_explicit_slash_and_ignores_non_string_text():
    bot = Webot("test-token")
    seen = []

    @bot.on_inline_query_prefix("/search")
    def search_query(instance, message):
        seen.append(message.raw_data["text"])

    async def run():
        await bot._dispatch_update({
            "type": "ReceiveQuery",
            "inline_message": {"chat_id": "chat-1", "text": 123},
        })
        await bot._dispatch_update({
            "type": "ReceiveQuery",
            "inline_message": {"chat_id": "chat-1", "text": "/search cats"},
        })

    asyncio.run(run())
    assert seen == ["/search cats"]


def test_private_message_filters_match_rubka_style_options():
    bot = Webot("test-token")
    seen = []

    @bot.on_message_private(
        chat_id=["private-chat"],
        sender_id="user-7",
        sender_type="User",
        allow_forwarded=False,
        min_text_length=5,
        max_text_length=20,
        contains="HELLO",
        startswith="hello",
        endswith="WORLD",
        case_sensitive=False,
    )
    async def handler(instance, message):
        seen.append(message.text)

    async def run():
        await bot._dispatch_update({
            "type": "NewMessage", "chat_id": "private-chat", "chat_type": "User",
            "new_message": {"message_id": "1", "sender_id": "user-7",
                            "sender_type": "User", "text": "Hello World"},
        })
        await bot._dispatch_update({
            "type": "NewMessage", "chat_id": "other-chat", "chat_type": "User",
            "new_message": {"message_id": "2", "sender_id": "user-7",
                            "sender_type": "User", "text": "Hello World"},
        })
        await bot._dispatch_update({
            "type": "NewMessage", "chat_id": "private-chat", "chat_type": "User",
            "new_message": {"message_id": "3", "sender_id": "user-7",
                            "sender_type": "User", "text": "Hello World",
                            "forwarded_from": {"type_from": "User"}},
        })
    asyncio.run(run())
    assert seen == ["Hello World"]


def test_private_message_filters_reject_invalid_options():
    bot = Webot("test-token")
    import pytest
    with pytest.raises(ValueError, match="min_text_length"):
        bot.on_message_private(min_text_length=-1)
    with pytest.raises(ValueError, match="cannot exceed"):
        bot.on_message_private(min_text_length=5, max_text_length=2)
    with pytest.raises(TypeError, match="allow_files"):
        bot.on_message_private(allow_files=1)
    with pytest.raises(ValueError, match="sender_id"):
        bot.on_message_private(sender_id=["user", ""])


def test_private_message_filters_reject_empty_and_malformed_id_iterables():
    import pytest

    bot = Webot("test-token")
    for option in ("chat_id", "sender_id"):
        with pytest.raises(ValueError, match="empty iterable"):
            bot.on_message_private(**{option: []})
        with pytest.raises(ValueError, match="non-empty strings"):
            bot.on_message_private(**{option: ["user", "   "]})
        with pytest.raises(TypeError, match="iterable of strings"):
            bot.on_message_private(**{option: 123})
        with pytest.raises(TypeError, match="iterable of strings"):
            bot.on_message_private(**{option: {"user": "metadata"}})
        with pytest.raises(TypeError, match="iterable of strings"):
            bot.on_message_private(**{option: b"user"})


def test_group_message_filters_match_chat_sender_and_media_options():
    bot = Webot("test-token")
    seen = []

    @bot.on_message_group(
        chat_id=["group-1"],
        sender_id="user-7",
        sender_type="User",
        allow_forwarded=False,
        allow_files=False,
    )
    async def handler(instance, message):
        seen.append(message.text)

    async def run():
        await bot._dispatch_update({
            "type": "NewMessage", "chat_id": "group-1", "chat_type": "Group",
            "new_message": {"message_id": "1", "sender_id": "user-7",
                            "sender_type": "User", "text": "accepted"},
        })
        await bot._dispatch_update({
            "type": "NewMessage", "chat_id": "other-group", "chat_type": "Group",
            "new_message": {"message_id": "2", "sender_id": "user-7",
                            "sender_type": "User", "text": "wrong chat"},
        })
        await bot._dispatch_update({
            "type": "NewMessage", "chat_id": "group-1", "chat_type": "Group",
            "new_message": {"message_id": "3", "sender_id": "user-7",
                            "sender_type": "User", "text": "forwarded",
                            "forwarded_from": {"type_from": "User"}},
        })
        await bot._dispatch_update({
            "type": "NewMessage", "chat_id": "group-1", "chat_type": "Group",
            "new_message": {"message_id": "4", "sender_id": "other-user",
                            "sender_type": "User", "text": "wrong sender"},
        })

    asyncio.run(run())
    assert seen == ["accepted"]


def test_group_message_filters_reject_invalid_options():
    import pytest

    bot = Webot("test-token")
    with pytest.raises(ValueError, match="empty iterable"):
        bot.on_message_group(chat_id=[])
    with pytest.raises(ValueError, match="sender_id"):
        bot.on_message_group(sender_id=[""])
    with pytest.raises(TypeError, match="allow_files"):
        bot.on_message_group(allow_files=1)
    with pytest.raises(TypeError, match="iterable of strings"):
        bot.on_message_group(chat_id=123)


def test_group_handler_uses_identifiers_extracted_from_update_automatically():
    bot = Webot("test-token")
    received = []

    @bot.on_message_group()
    async def handler(instance, message):
        received.append((
            message.chat_id,
            message.sender_id,
            message.message_id,
            message.chat_type,
            message.text,
        ))

    async def run():
        await bot._dispatch_update({
            "type": "NewMessage",
            "chat_id": "auto-group-id",
            "chat_type": "Group",
            "new_message": {
                "message_id": "auto-message-id",
                "sender_id": "auto-sender-id",
                "text": "hello from update",
            },
        })

    asyncio.run(run())
    assert received == [(
        "auto-group-id",
        "auto-sender-id",
        "auto-message-id",
        "Group",
        "hello from update",
    )]


def test_updated_message_context_falls_back_to_update_level_fields():
    bot = Webot("test-token")
    received = []

    @bot.on_edited_message()
    async def edited(instance, message):
        received.append((
            message.chat_id,
            message.sender_id,
            message.message_id,
            message.chat_type,
            message.text,
        ))

    asyncio.run(bot._dispatch_update({
        "type": "UpdatedMessage",
        "chat_id": "outer-chat",
        "chat_type": "Group",
        "sender_id": "outer-sender",
        "message_id": "outer-message",
        "text": "edited text from update",
        "updated_message": {},
    }))

    assert received == [(
        "outer-chat",
        "outer-sender",
        "outer-message",
        "Group",
        "edited text from update",
    )]


def test_new_message_context_falls_back_to_update_level_fields():
    bot = Webot("test-token")
    received = []

    @bot.on_message()
    async def handler(instance, message):
        received.append((
            message.chat_id,
            message.sender_id,
            message.message_id,
            message.chat_type,
            message.text,
        ))

    asyncio.run(bot._dispatch_update({
        "type": "NewMessage",
        "chat_id": "outer-chat",
        "chat_type": "Private",
        "sender_id": "outer-sender",
        "message_id": "outer-message",
        "text": "hello from outer update",
        "new_message": {},
    }))

    assert received == [(
        "outer-chat",
        "outer-sender",
        "outer-message",
        "Private",
        "hello from outer update",
    )]


def test_message_context_prefers_nested_message_fields_when_present():
    bot = Webot("test-token")
    received = []

    @bot.on_message()
    async def handler(instance, message):
        received.append((
            message.chat_id,
            message.sender_id,
            message.message_id,
            message.chat_type,
            message.text,
        ))

    asyncio.run(bot._dispatch_update({
        "type": "NewMessage",
        "chat_id": "outer-chat",
        "chat_type": "Group",
        "sender_id": "outer-sender",
        "message_id": "outer-message",
        "text": "outer text",
        "new_message": {
            "sender_id": "nested-sender",
            "message_id": "nested-message",
            "text": "nested text",
            "chat_type": "Private",
        },
    }))

    assert received == [(
        "outer-chat",
        "nested-sender",
        "nested-message",
        "Private",
        "nested text",
    )]


def test_message_context_uses_nested_chat_id_when_update_omits_it():
    bot = Webot("test-token")
    received = []

    @bot.on_message()
    async def handler(instance, message):
        received.append(message.chat_id)

    asyncio.run(bot._dispatch_update({
        "type": "NewMessage",
        "new_message": {
            "chat_id": "nested-chat",
            "message_id": "nested-message",
            "sender_id": "nested-sender",
            "chat_type": "Group",
            "text": "hello",
        },
    }))

    assert received == ["nested-chat"]


def test_message_context_falls_back_to_update_level_sender_type_and_time():
    bot = Webot("test-token")
    received = []

    @bot.on_message()
    async def handler(instance, message):
        received.append((message.sender_type, message.time))

    asyncio.run(bot._dispatch_update({
        "type": "NewMessage",
        "sender_type": "User",
        "time": "1700000000",
        "new_message": {"text": "hello"},
    }))

    assert received == [("User", "1700000000")]


def test_inline_message_context_falls_back_to_outer_update_fields_by_default():
    bot = Webot("test-token")
    seen = []

    @bot.on_callback("outer-button")
    async def callback(instance, message):
        seen.append((
            message.chat_id, message.message_id, message.sender_id,
            message.text, message.sender_type, message.time,
            message.file_id, message.aux_data_info.button_id,
        ))

    asyncio.run(bot._dispatch_update({
        "type": "ReceiveQuery",
        "chat_id": "outer-chat",
        "message_id": "outer-message",
        "sender_id": "outer-sender",
        "text": "outer query",
        "sender_type": "User",
        "time": "1700000000",
        "file": {"file_id": "outer-file", "file_name": "photo.jpg"},
        "aux_data": {"button_id": "outer-button"},
        "inline_message": {},
    }))

    assert seen == [(
        "outer-chat", "outer-message", "outer-sender", "outer query",
        "User", "1700000000", "outer-file", "outer-button",
    )]


def test_inline_message_nested_fields_override_outer_update_fields():
    from webuka import InlineMessage

    message = InlineMessage(Webot("test-token"), {
        "chat_id": "nested-chat",
        "text": "nested text",
        "aux_data": {"button_id": "nested-button"},
    }, {
        "chat_id": "outer-chat",
        "text": "outer text",
        "aux_data": {"button_id": "outer-button"},
    })

    assert message.chat_id == "nested-chat"
    assert message.text == "nested text"
    assert message.button_id == "nested-button"


def test_nested_message_context_wins_over_conflicting_outer_update_fields():
    from webuka import Message

    message = Message(Webot("test-token"), {
        "type": "NewMessage",
        "chat_id": "outer-chat",
        "chat_type": "outer-type",
        "message_id": "outer-message",
        "sender_id": "outer-sender",
        "text": "outer text",
        "new_message": {
            "chat_id": "nested-chat",
            "chat_type": "nested-type",
            "message_id": "nested-message",
            "sender_id": "nested-sender",
            "text": "nested text",
            "file": {"file_id": "nested-file"},
            "aux_data": {"button_id": "nested-button"},
        },
    })

    assert message.chat_id == "nested-chat"
    assert message.chat_type == "nested-type"
    assert message.message_id == "nested-message"
    assert message.sender_id == "nested-sender"
    assert message.text == "nested text"
    assert message.file_id == "nested-file"
    assert message.aux_data_info.button_id == "nested-button"



def test_direct_message_command_matching_uses_nested_payload_by_default():
    bot = Webot("test-token")
    seen = []

    @bot.on_message(commands=["nested"])
    async def handler(instance, message):
        seen.append((message.text, message.args))

    asyncio.run(bot._dispatch_update({
        "type": "NewMessage",
        "chat_id": "outer-chat",
        "text": "/wrong outer",
        "new_message": {
            "chat_id": "nested-chat",
            "message_id": "nested-message",
            "sender_id": "nested-sender",
            "text": "/nested hello",
        },
    }))

    assert seen == [("/nested hello", ["hello"])]



def test_edited_message_command_matching_uses_nested_payload_by_default():
    bot = Webot("test-token")
    seen = []

    @bot.on_edited_message(commands=["edited"])
    async def handler(instance, message):
        seen.append((message.message_id, message.text, message.args))

    asyncio.run(bot._dispatch_update({
        "type": "UpdatedMessage",
        "chat_id": "outer-chat",
        "text": "/wrong outer",
        "updated_message": {
            "chat_id": "nested-chat",
            "message_id": "edited-message",
            "sender_id": "nested-sender",
            "text": "/edited corrected",
        },
    }))

    assert seen == [("edited-message", "/edited corrected", ["corrected"])]



def test_rubka_callback_decorator_aliases_share_callback_dispatch():
    bot = Webot("test-token")
    seen = []

    @bot.on_callback_query("legacy-on")
    async def on_callback_query(instance, message):
        seen.append(("on_callback_query", message.button_id))

    @bot.callback_query_handler("legacy-handler")
    async def callback_query_handler(instance, message):
        seen.append(("callback_query_handler", message.button_id))

    @bot.callback_query("legacy-call")
    async def callback_query(instance, message):
        seen.append(("callback_query", message.button_id))

    async def run():
        for button_id in ("legacy-on", "legacy-handler", "legacy-call"):
            await bot._dispatch_update({
                "type": "ReceiveQuery",
                "inline_message": {
                    "chat_id": "chat-1",
                    "message_id": f"message-{button_id}",
                    "sender_id": "user-1",
                    "aux_data": {"button_id": button_id},
                },
            })

    asyncio.run(run())
    assert seen == [
        ("on_callback_query", "legacy-on"),
        ("callback_query_handler", "legacy-handler"),
        ("callback_query", "legacy-call"),
    ]
