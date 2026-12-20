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
