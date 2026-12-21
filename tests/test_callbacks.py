import asyncio

from webuka import Webot


def test_callback_handler_filters_by_button_id():
    bot = Webot("test-token")
    seen = []

    @bot.on_callback("help")
    async def help_handler(instance, message):
        seen.append((message.button_id, message.chat_id, message.sender_id))

    async def run():
        await bot._dispatch_update({
            "type": "ReceiveQuery",
            "inline_message": {
                "chat_id": "chat",
                "message_id": "m",
                "sender_id": "u",
                "aux_data": {"button_id": "other"},
            },
        })
        await bot._dispatch_update({
            "type": "ReceiveQuery",
            "inline_message": {
                "chat_id": "chat",
                "message_id": "m2",
                "sender_id": "u2",
                "aux_data": {"button_id": "help"},
            },
        })
    asyncio.run(run())
    assert seen == [("help", "chat", "u2")]


def test_generic_event_handler_matches_event_type():
    bot = Webot("test-token")
    seen = []

    @bot.on_event("StartedBot")
    async def started(instance, event):
        seen.append(event["type"])

    async def run():
        await bot._dispatch_update({"type": "StoppedBot"})
        await bot._dispatch_update({"type": "StartedBot", "chat_id": "c"})
    asyncio.run(run())
    assert seen == ["StartedBot"]



def test_generic_event_handler_receives_full_update_payload_without_manual_extraction():
    bot = Webot("test-token")
    seen = []

    @bot.on_event("ChatUpdated")
    async def on_chat_updated(instance, update):
        seen.append((
            update["type"],
            update["chat_id"],
            update["event_data"]["title"],
            update["event_data"]["member"]["user_id"],
        ))

    asyncio.run(bot._dispatch_update({
        "type": "ChatUpdated",
        "chat_id": "group-1",
        "event_data": {
            "title": "New title",
            "member": {"user_id": "user-7"},
        },
    }))

    assert seen == [("ChatUpdated", "group-1", "New title", "user-7")]



def test_on_update_receives_typed_generic_event_context_by_default():
    from webuka import Update

    bot = Webot("test-token")
    seen = []

    @bot.on_typed_update("ChatUpdated")
    async def on_chat_updated(instance, update):
        assert isinstance(update, Update)
        seen.append((
            update.type,
            update.chat_id,
            update.sender_id,
            update.event_data["title"],
            update.context["member"]["user_id"],
        ))

    asyncio.run(bot._dispatch_update({
        "type": "ChatUpdated",
        "chat_id": "group-1",
        "sender_id": "user-2",
        "event_data": {
            "title": "New title",
            "member": {"user_id": "user-7"},
        },
    }))

    assert seen == [("ChatUpdated", "group-1", "user-2", "New title", "user-7")]


def test_on_update_receives_typed_message_and_inline_query_models():
    from webuka import Update

    bot = Webot("test-token")
    seen = []

    @bot.on_typed_update(["NewMessage", "ReceiveQuery"])
    async def on_any_update(instance, update):
        assert isinstance(update, Update)
        seen.append((update.type, update.chat_id, update.is_message, update.is_inline_query))

    async def run():
        await bot._dispatch_update({
            "type": "NewMessage",
            "new_message": {
                "chat_id": "chat-1",
                "message_id": "message-1",
                "sender_id": "user-1",
                "text": "hello",
            },
        })
        await bot._dispatch_update({
            "type": "UpdatedMessage",
            "updated_message": {
                "chat_id": "chat-1",
                "message_id": "message-1",
                "sender_id": "user-1",
                "text": "edited",
            },
        })
        await bot._dispatch_update({
            "type": "ReceiveQuery",
            "inline_message": {
                "chat_id": "chat-2",
                "message_id": "message-2",
                "sender_id": "user-2",
                "aux_data": {"button_id": "b1"},
            },
        })

    asyncio.run(run())
    assert seen == [
        ("NewMessage", "chat-1", True, False),
        ("UpdatedMessage", "chat-1", True, False),
        ("ReceiveQuery", "chat-2", False, True),
    ]


def test_on_event_keeps_legacy_raw_dictionary_callback_contract():
    bot = Webot("test-token")
    seen = []

    @bot.on_event("ChatUpdated")
    async def legacy_event(instance, update):
        seen.append(type(update) is dict and update["chat_id"])

    asyncio.run(bot._dispatch_update({
        "type": "ChatUpdated",
        "chat_id": "group-1",
        "event_data": {"title": "New title"},
    }))

    assert seen == ["group-1"]


def test_remove_handler_removes_typed_update_handlers():
    bot = Webot("test-token")

    @bot.on_typed_update("ChatUpdated")
    async def handler(instance, update):
        pass

    assert bot.remove_handler(handler)
    assert bot.get_stats()["update_handlers"] == 0


def test_on_update_preserves_legacy_raw_dictionary_alias():
    bot = Webot("test-token")
    seen = []

    @bot.on_update("ChatUpdated")
    async def on_chat_updated(instance, update):
        seen.append((type(update) is dict, update["chat_id"]))

    asyncio.run(bot._dispatch_update({
        "type": "ChatUpdated",
        "chat_id": "group-legacy",
        "event_data": {"title": "Legacy"},
    }))

    assert seen == [(True, "group-legacy")]



def test_on_typed_update_without_filter_receives_generic_event_types():
    bot = Webot("test-token")
    seen = []

    @bot.on_typed_update()
    async def on_any(instance, update):
        seen.append(update.type)

    async def run():
        await bot._dispatch_update({"type": "ChatUpdated", "chat_id": "g1"})
        await bot._dispatch_update({"type": "UserStatusChanged", "user_id": "u1"})

    asyncio.run(run())
    assert seen == ["ChatUpdated", "UserStatusChanged"]
