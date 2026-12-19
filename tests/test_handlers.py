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
