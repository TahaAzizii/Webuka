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


def test_bulk_helpers_reject_string_as_recipient_iterable_and_invalid_concurrency():
    bot = Webot("test-token")

    async def run():
        for call in (
            lambda: bot.send_bulk_message("single-chat", "hello"),
            lambda: bot.delete_bulk_message("chat", "single-message"),
            lambda: bot.send_bulk_message([], "hello", concurrency=True),
            lambda: bot.edit_bulk_message("chat", {}, concurrency=1.5),
        ):
            try:
                await call()
            except (TypeError, ValueError):
                pass
            else:
                raise AssertionError("invalid bulk arguments must be rejected")

    asyncio.run(run())


def test_bulk_helpers_reject_empty_or_non_string_identifiers():
    bot = Webot("test-token")

    async def run():
        for call in (
            lambda: bot.send_bulk_message(["ok", ""], "hello"),
            lambda: bot.delete_bulk_message("chat", ["m1", None]),
        ):
            try:
                await call()
            except ValueError:
                pass
            else:
                raise AssertionError("invalid identifiers must be rejected")

    asyncio.run(run())


def test_background_tasks_are_bounded_and_reject_without_leaking():
    from webuka import CapacityError

    bot = Webot("test-token", max_background_tasks=1)

    async def run():
        gate = asyncio.Event()
        first = bot.add_task(gate.wait())
        try:
            bot.add_task(asyncio.sleep(0))
        except CapacityError:
            pass
        else:
            raise AssertionError("background task capacity must be enforced")
        assert len(bot._background_tasks) == 1
        gate.set()
        await first
        await asyncio.sleep(0)
        assert not bot._background_tasks

    asyncio.run(run())



def test_bulk_message_delay_between_spaces_global_send_starts():
    bot = Webot("test-token")
    starts = []

    async def fake_send(chat_id, text, **options):
        starts.append(asyncio.get_running_loop().time())
        return {"chat_id": chat_id}

    bot.send_message = fake_send

    async def run():
        result = await bot.send_bulk_message(
            ["a", "b", "c"], "hello", concurrency=3, delay_between=0.02
        )
        assert result == [{"chat_id": "a"}, {"chat_id": "b"}, {"chat_id": "c"}]

    asyncio.run(run())
    assert len(starts) == 3
    assert starts[1] - starts[0] >= 0.015
    assert starts[2] - starts[1] >= 0.015



def test_add_task_closes_coroutine_when_called_without_running_loop():
    bot = Webot("test-token")

    async def work():
        return "done"

    coroutine = work()
    try:
        bot.add_task(coroutine)
    except RuntimeError as error:
        assert "running event loop" in str(error)
    else:
        raise AssertionError("add_task outside an event loop must fail")
    assert coroutine.cr_frame is None


def test_add_task_accepts_existing_future():
    bot = Webot("test-token")

    async def run():
        future = asyncio.get_running_loop().create_future()
        scheduled = bot.add_task(future)
        assert scheduled is future
        future.set_result("done")
        assert await scheduled == "done"
        await asyncio.sleep(0)
        assert bot.get_stats()["background_tasks"] == 0

    asyncio.run(run())
