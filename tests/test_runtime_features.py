import asyncio

from webuka import Message, Webot


def test_message_type_decorator_and_removal():
    bot = Webot("test-token")
    seen = []
    @bot.on_message_text()
    async def text_handler(instance, message):
        seen.append(message.text)

    async def run():
        await bot._dispatch_update({
            "type": "NewMessage", "chat_id": "c",
            "new_message": {"message_id": "1", "sender_id": "u", "text": "hello"},
        })
        await bot._dispatch_update({
            "type": "NewMessage", "chat_id": "c",
            "new_message": {"message_id": "2", "sender_id": "u", "file": {"type": "Image"}},
        })
    asyncio.run(run())
    assert seen == ["hello"]
    assert bot.remove_handler(text_handler)


def test_bulk_message_uses_bounded_workers_and_keeps_per_item_errors():
    bot = Webot("test-token", max_concurrent_handlers=2)
    active = 0
    peak = 0
    async def fake_send(chat_id, text, **options):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        if chat_id == "bad":
            raise ValueError("failed")
        return {"chat_id": chat_id}
    bot.send_message = fake_send
    async def run():
        results = await bot.send_bulk_message(["a", "bad", "c"], "hello", concurrency=2)
        assert results[0] == {"chat_id": "a"}
        assert isinstance(results[1], ValueError)
        assert results[2] == {"chat_id": "c"}
    asyncio.run(run())
    assert peak <= 2


def test_stats_and_uptime_shape():
    bot = Webot("test-token")
    stats = bot.get_stats()
    assert stats["is_running"] is False
    assert stats["available_request_slots"] == 16
    assert stats["pending_conversations"] == 0


def test_private_message_property():
    message = Message(None, {
        "type": "NewMessage", "chat_id": "c", "chat_type": "User",
        "new_message": {"message_id": "m", "sender_id": "u", "text": "hi"},
    })
    assert message.is_private
