import asyncio

from webuka import Webot


def test_wait_for_message_resolves_matching_chat_and_user():
    bot = Webot("test-token")
    async def run():
        task = asyncio.create_task(bot.wait_for_message("chat", user_id="user", timeout=1))
        await asyncio.sleep(0)
        from webuka.models import Message
        message = Message(bot, {
            "type": "NewMessage", "chat_id": "chat",
            "new_message": {"message_id": "m", "sender_id": "user", "text": "answer"},
        })
        assert bot.conversations.resolve_message(message)
        assert (await task).text == "answer"
    asyncio.run(run())


def test_waiter_timeout_is_cleaned_up():
    bot = Webot("test-token")
    async def run():
        try:
            await bot.wait_for_message("chat", timeout=0.01)
        except TimeoutError:
            pass
        assert bot.get_pending_asks() == []
    asyncio.run(run())


def test_cancel_pending_waiter():
    bot = Webot("test-token")
    async def run():
        task = asyncio.create_task(bot.wait_for_message("chat", user_id="u", timeout=10))
        await asyncio.sleep(0)
        assert bot.cancel_ask("chat", user_id="u") == 1
        try:
            await task
        except asyncio.CancelledError:
            pass
        assert bot.get_pending_asks() == []
    asyncio.run(run())


def test_ask_registers_before_sending_and_returns_response():
    bot = Webot("test-token")
    sent = []
    async def fake_send(chat_id, text, **options):
        sent.append((chat_id, text))
        from webuka.models import Message
        message = Message(bot, {
            "type": "NewMessage", "chat_id": chat_id,
            "new_message": {"message_id": "m", "sender_id": "u", "text": "answer"},
        })
        bot.conversations.resolve_message(message)
        return {"ok": True}
    bot.send_message = fake_send
    async def run():
        result = await bot.ask("chat", "Question?", user_id="u", timeout=1)
        assert result.text == "answer"
        assert sent == [("chat", "Question?")]
    asyncio.run(run())
