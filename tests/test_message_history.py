import asyncio

import pytest

from webuka import Message, Webot


def make_message(bot, chat_id, message_id, text="hello"):
    return Message(bot, {
        "type": "NewMessage",
        "chat_id": chat_id,
        "new_message": {
            "message_id": message_id,
            "sender_id": "user-1",
            "text": text,
            "time": "2026-12-21T00:00:00Z",
        },
    })


def test_save_and_get_message_round_trip():
    bot = Webot("test-token")
    message = make_message(bot, "chat-1", "message-1", "hello")

    async def run():
        await bot.save_message(message)
        saved = await bot.get_message("chat-1", "message-1")
        assert saved == {
            "chat_id": "chat-1",
            "message_id": "message-1",
            "sender_id": "user-1",
            "text": "hello",
            "raw_data": message.raw_data,
            "time": "2026-12-21T00:00:00Z",
            "saved_at": saved["saved_at"],
        }
        assert await bot.get_message("chat-1", "missing") is None

    asyncio.run(run())


def test_message_history_is_bounded_and_keeps_newest_records():
    bot = Webot("test-token")

    async def run():
        bot.start_save_message(max_messages=2)
        await bot.save_message(make_message(bot, "chat-1", "m-1"))
        await bot.save_message(make_message(bot, "chat-1", "m-2"))
        await bot.save_message(make_message(bot, "chat-2", "m-3"))
        assert await bot.get_message("chat-1", "m-1") is None
        assert await bot.get_message("chat-1", "m-2") is not None
        assert await bot.get_message("chat-2", "m-3") is not None

    asyncio.run(run())


def test_start_save_message_captures_incoming_updates():
    bot = Webot("test-token")
    bot.start_save_message(max_messages=3)

    asyncio.run(bot._dispatch_update({
        "type": "NewMessage",
        "chat_id": "chat-1",
        "new_message": {
            "message_id": "m-1",
            "sender_id": "user-1",
            "text": "automatic",
        },
    }))

    saved = asyncio.run(bot.get_message("chat-1", "m-1"))
    assert saved is not None
    assert saved["text"] == "automatic"


def test_start_save_message_validates_limit():
    bot = Webot("test-token")
    with pytest.raises(ValueError):
        bot.start_save_message(0)
    with pytest.raises(TypeError):
        bot.start_save_message(True)


def test_save_message_rejects_non_message_objects():
    bot = Webot("test-token")
    with pytest.raises(TypeError):
        asyncio.run(bot.save_message({"chat_id": "chat-1"}))


def test_message_history_persists_with_sqlite_state_backend(tmp_path):
    database = str(tmp_path / "message-history.sqlite3")
    first = Webot("test-token", state_db=database)
    asyncio.run(first.save_message(make_message(first, "chat-1", "m-persist", "durable")))

    second = Webot("test-token", state_db=database)
    saved = asyncio.run(second.get_message("chat-1", "m-persist"))
    assert saved is not None
    assert saved["text"] == "durable"
    assert saved["raw_data"]["message_id"] == "m-persist"
