import asyncio

import pytest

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


def test_conversation_capacity_counter_stays_consistent():
    bot = Webot("test-token")
    async def run():
        manager = bot.conversations
        first = manager._add("chat", "u1", "message")
        second = manager._add("chat", "u2", "message")
        assert manager._pending_count == 2
        manager._remove(first)
        manager._remove(first)
        assert manager._pending_count == 1
        manager._remove(second)
        assert manager._pending_count == 0
        assert manager.get_pending_asks() == []
    asyncio.run(run())


def test_predicate_failure_does_not_block_other_conversation_waiters():
    bot = Webot("test-token")
    async def run():
        manager = bot.conversations
        broken = manager._add("chat", "u", "message", lambda value: 1 / 0)
        valid = manager._add("chat", None, "message")
        assert manager._resolve("message", "chat", "u", "answer")
        try:
            await broken.future
        except ZeroDivisionError:
            pass
        else:
            raise AssertionError("broken predicate error must reach its waiter")
        assert await valid.future == "answer"
        assert manager._pending_count == 0
    asyncio.run(run())


def test_invalid_timeout_is_rejected_before_waiter_registration():
    bot = Webot("test-token")
    async def run():
        for timeout in (0, -1, float("nan"), float("inf"), True, "1"):
            try:
                await bot.wait_for_message("chat", timeout=timeout)
            except ValueError:
                pass
            else:
                raise AssertionError(f"timeout {timeout!r} should be rejected")
            assert bot.get_pending_asks() == []
    asyncio.run(run())


def test_ask_invalid_timeout_does_not_send_or_register_waiter():
    bot = Webot("test-token")
    sent = []

    async def fake_send(*args, **kwargs):
        sent.append((args, kwargs))

    bot.send_message = fake_send

    async def run():
        try:
            await bot.ask("chat", "question", timeout=float("nan"))
        except ValueError:
            pass
        else:
            raise AssertionError("NaN timeout should be rejected")
        assert sent == []
        assert bot.get_pending_asks() == []
    asyncio.run(run())


def test_non_callable_predicate_is_rejected_without_leaking_waiter():
    bot = Webot("test-token")
    async def run():
        try:
            await bot.wait_for_message("chat", predicate=object())
        except TypeError:
            pass
        else:
            raise AssertionError("non-callable predicate should be rejected")
        assert bot.get_pending_asks() == []
    asyncio.run(run())


def test_conversation_context_validates_timeout_at_creation():
    bot = Webot("test-token")
    for timeout in (0, float("nan"), float("-inf"), True):
        try:
            bot.conversation("chat", timeout=timeout)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid conversation timeout should be rejected")


def test_native_registry_is_authoritative_for_capacity_and_matching_order():
    bot = Webot("test-token")
    async def run():
        manager = bot.conversations
        first = manager._add("chat", "user", "message")
        second = manager._add("chat", None, "message")
        third = manager._add("chat", "other", "message")
        assert manager._pending_count == 3
        assert manager._native.candidates("chat", "user", "message") == [
            first.native_id, second.native_id
        ]
        manager._remove(first)
        manager._remove(second)
        manager._remove(third)
        assert manager._pending_count == 0
        assert manager._native.remaining_capacity == 1024
    asyncio.run(run())


def test_native_registry_enforces_capacity():
    from webuka.conversations import ConversationManager

    async def run():
        manager = ConversationManager(Webot("test-token"), max_pending=1)
        first = manager._add("chat", None, "message")
        try:
            manager._add("chat", None, "message")
        except RuntimeError as error:
            assert "capacity reached" in str(error).lower()
        else:
            raise AssertionError("native registry must enforce its own capacity")
        manager._remove(first)
        assert len(manager._native) == 0

    asyncio.run(run())


def test_native_registry_separates_message_and_callback_candidates():
    bot = Webot("test-token")
    async def run():
        manager = bot.conversations
        message = manager._add("chat", "u", "message")
        callback = manager._add("chat", "u", "callback")
        assert manager._native.candidates("chat", "u", "message") == [message.native_id]
        assert manager._native.candidates("chat", "u", "callback") == [callback.native_id]
        manager._remove(message)
        manager._remove(callback)
    asyncio.run(run())


def test_native_registry_removal_preserves_remaining_waiter_order():
    from webuka._native import NativeConversationRegistry

    registry = NativeConversationRegistry(3)
    first = registry.register("chat", "user", "message")
    second = registry.register("chat", "user", "message")
    third = registry.register("chat", "user", "message")
    assert registry.candidates("chat", "user", "message") == [first, second, third]
    assert registry.remove(first) is True
    assert registry.candidates("chat", "user", "message") == [second, third]
    assert registry.remove(first) is False
    assert len(registry) == 2
    assert registry.remaining_capacity == 1


def test_native_registry_index_isolated_across_many_users_and_chats():
    from webuka._native import NativeConversationRegistry

    registry = NativeConversationRegistry(2000)
    expected = registry.register("target-chat", "target-user", "message")
    for index in range(999):
        registry.register(f"chat-{index}", f"user-{index}", "message")
    generic = registry.register("target-chat", None, "message")
    registry.register("target-chat", "another-user", "message")
    assert registry.candidates("target-chat", "target-user", "message") == [
        expected, generic
    ]
    assert registry.candidates("target-chat", "target-user", "callback") == []
    assert registry.candidates("missing-chat", "target-user", "message") == []
    assert len(registry) == 1002
    assert registry.remove(expected) is True
    assert registry.candidates("target-chat", "target-user", "message") == [generic]


def test_native_remove_chat_only_removes_selected_user():
    from webuka._native import NativeConversationRegistry

    registry = NativeConversationRegistry(10)
    a = registry.register("chat", "u1", "message")
    b = registry.register("chat", "u2", "message")
    c = registry.register("other-chat", "u1", "message")
    removed = registry.remove_chat("chat", "u1")
    assert removed == [a]
    assert registry.candidates("chat", "u1", "message") == []
    assert registry.candidates("chat", "u2", "message") == [b]
    assert registry.candidates("other-chat", "u1", "message") == [c]
    assert len(registry) == 2


def test_native_remove_chat_without_user_clears_all_chat_waiters():
    from webuka._native import NativeConversationRegistry

    registry = NativeConversationRegistry(10)
    ids = [
        registry.register("chat", "u1", "message"),
        registry.register("chat", "u2", "callback"),
        registry.register("other-chat", "u1", "message"),
    ]
    assert registry.remove_chat("chat", None) == ids[:2]
    assert len(registry) == 1
    assert registry.candidates("other-chat", "u1", "message") == [ids[2]]


def test_native_clear_returns_all_ids_and_resets_indexes():
    from webuka._native import NativeConversationRegistry

    registry = NativeConversationRegistry(10)
    ids = [
        registry.register("chat-a", "u1", "message"),
        registry.register("chat-b", None, "callback"),
    ]
    assert set(registry.clear()) == set(ids)
    assert len(registry) == 0
    assert registry.candidates("chat-a", "u1", "message") == []
    assert registry.remaining_capacity == 10


def test_cancel_and_clear_use_native_bulk_removal():
    bot = Webot("test-token")
    async def run():
        manager = bot.conversations
        first = manager._add("chat", "u1", "message")
        second = manager._add("chat", "u2", "message")
        third = manager._add("other", "u1", "message")
        assert manager.cancel_ask("chat", user_id="u1") == 1
        assert first.future.cancelled()
        assert not second.future.done()
        assert manager._pending_count == 2
        assert manager.clear_pending_asks() == 2
        assert second.future.cancelled()
        assert third.future.cancelled()
        assert manager._pending_count == 0
    asyncio.run(run())


def test_native_registry_deadline_expiration_removes_all_indexes():
    import time
    from webuka._native import NativeConversationRegistry

    registry = NativeConversationRegistry(5)
    waiter_id = registry.register("chat", "user", "message", 0.01)
    assert registry.remaining_time(waiter_id) is not None
    time.sleep(0.03)
    assert registry.expire_due() == [waiter_id]
    assert registry.remaining_time(waiter_id) is None
    assert registry.candidates("chat", "user", "message") == []
    assert len(registry) == 0
    assert registry.remaining_capacity == 5


def test_native_registry_deadline_can_be_set_and_cleared():
    from webuka._native import NativeConversationRegistry

    registry = NativeConversationRegistry(2)
    waiter_id = registry.register("chat", None, "message")
    assert registry.remaining_time(waiter_id) is None
    assert registry.set_deadline(waiter_id, 10.0) is True
    assert 0 < registry.remaining_time(waiter_id) <= 10.0
    assert registry.set_deadline(waiter_id, None) is True
    assert registry.remaining_time(waiter_id) is None


def test_native_registry_rejects_invalid_deadlines():
    from webuka._native import NativeConversationRegistry

    registry = NativeConversationRegistry(2)
    for invalid in (0, -1, float("nan"), float("inf")):
        try:
            registry.register("chat", None, "message", invalid)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid native deadline should be rejected")
    waiter_id = registry.register("chat", None, "message")
    for invalid in (0, -1, float("nan"), float("inf")):
        try:
            registry.set_deadline(waiter_id, invalid)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid native deadline update should be rejected")


def test_wait_for_message_expires_and_cleans_native_waiter():
    bot = Webot("test-token")
    async def run():
        manager = bot.conversations
        try:
            await manager.wait_for_message("chat", timeout=0.01)
        except asyncio.TimeoutError:
            pass
        else:
            raise AssertionError("conversation should time out")
        assert manager._pending_count == 0
        assert manager.get_pending_asks() == []
    asyncio.run(run())


def test_native_deadline_heap_ignores_stale_rescheduled_entries():
    import time
    from webuka._native import NativeConversationRegistry

    registry = NativeConversationRegistry(4)
    first = registry.register("chat", "u1", "message", 0.01)
    second = registry.register("chat", "u2", "message", 0.03)
    assert registry.set_deadline(first, 1.0) is True
    time.sleep(0.06)
    assert registry.expire_due() == [second]
    assert registry.remaining_time(first) is not None
    assert registry.candidates("chat", "u1", "message") == [first]
    assert len(registry) == 1
    assert registry.remove(first) is True
    assert registry.expire_due() == []


def test_native_deadline_heap_expires_large_batch_and_clears():
    import time
    from webuka._native import NativeConversationRegistry

    count = 1500
    registry = NativeConversationRegistry(count)
    ids = [
        registry.register(f"chat-{index % 25}", f"user-{index}", "message", 0.01)
        for index in range(count)
    ]
    time.sleep(0.04)
    expired = registry.expire_due()
    assert len(expired) == count
    assert set(expired) == set(ids)
    assert len(registry) == 0
    assert registry.remaining_capacity == count
    assert registry.clear() == []



def test_response_received_before_wait_does_not_turn_into_timeout():
    from types import SimpleNamespace

    bot = Webot("test-token")
    async def run():
        manager = bot.conversations
        waiter = manager._add("chat", "user", "message")
        message = SimpleNamespace(chat_id="chat", sender_id="user", text="early")
        assert manager.resolve_message(message) is True
        assert waiter.future.done()
        assert await manager._wait(waiter, 0.01) is message
        assert manager._pending_count == 0
    asyncio.run(run())


def test_wait_handles_native_waiter_removed_before_deadline_setup():
    from types import SimpleNamespace

    bot = Webot("test-token")
    async def run():
        manager = bot.conversations
        waiter = manager._add("chat", "user", "message")
        message = SimpleNamespace(chat_id="chat", sender_id="user", text="already received")
        manager.resolve_message(message)
        result = await manager._wait(waiter, 30)
        assert result.text == "already received"
        assert manager._pending_count == 0
    asyncio.run(run())


def test_native_bulk_removal_preserves_survivor_fifo_order():
    from webuka._native import NativeConversationRegistry

    registry = NativeConversationRegistry(2000)
    target_ids = [
        registry.register("shared-chat", "target", "message")
        for _ in range(1200)
    ]
    survivor_ids = [
        registry.register("shared-chat", "survivor", "message")
        for _ in range(300)
    ]
    assert registry.remove_chat("shared-chat", "target") == target_ids
    assert registry.candidates("shared-chat", "survivor", "message") == survivor_ids
    assert len(registry) == len(survivor_ids)


def test_native_bulk_expiry_handles_one_large_fifo_bucket():
    import time
    from webuka._native import NativeConversationRegistry

    count = 1200
    registry = NativeConversationRegistry(count)
    ids = [
        registry.register("one-chat", "one-user", "message", 0.01)
        for _ in range(count)
    ]
    time.sleep(0.04)
    expired = registry.expire_due()
    assert len(expired) == count
    assert set(expired) == set(ids)
    assert registry.candidates("one-chat", "one-user", "message") == []
    assert len(registry) == 0


def test_concurrent_conversations_resolve_one_waiter_per_update_in_fifo_order():
    from types import SimpleNamespace

    bot = Webot("test-token")
    async def run():
        count = 512
        tasks = [
            asyncio.create_task(
                bot.wait_for_message("shared-chat", user_id="same-user", timeout=10)
            )
            for _ in range(count)
        ]
        await asyncio.sleep(0)
        assert bot.conversations._pending_count == count

        for index in range(count):
            update = SimpleNamespace(
                chat_id="shared-chat", sender_id="same-user", text=str(index)
            )
            assert bot.conversations.resolve_message(update) is True
            assert bot.conversations._pending_count == count - index - 1

        results = await asyncio.gather(*tasks)
        assert [item.text for item in results] == [str(i) for i in range(count)]
        assert bot.conversations._pending_count == 0

    asyncio.run(run())



def test_async_conversation_predicate_is_rejected_without_leaking_waiter():
    bot = Webot("test-token")

    async def predicate(_value):
        return True

    async def run():
        try:
            await bot.wait_for_message("chat", predicate=predicate)
        except TypeError as error:
            assert "synchronous" in str(error)
        else:
            raise AssertionError("async conversation predicate must be rejected")
        assert bot.get_pending_asks() == []

    asyncio.run(run())


def test_awaitable_conversation_predicate_result_is_not_treated_as_true():
    from types import SimpleNamespace

    bot = Webot("test-token")

    class AwaitablePredicate:
        def __call__(self, _value):
            async def result():
                return True
            return result()

    async def run():
        manager = bot.conversations
        waiter = manager._add("chat", "user", "message", AwaitablePredicate())
        assert manager.resolve_message(
            SimpleNamespace(chat_id="chat", sender_id="user", text="answer")
        ) is False
        try:
            await waiter.future
        except TypeError as error:
            assert "synchronously" in str(error)
        else:
            raise AssertionError("awaitable predicate result must not resolve a waiter")
        assert manager._pending_count == 0

    asyncio.run(run())



def test_conversation_timeout_rejects_overflow_and_wrong_types():
    from webuka.conversations import _validate_timeout

    for timeout in ("1", True, 10**1000, 0, -1, float("nan"), float("inf")):
        try:
            _validate_timeout(timeout)
        except ValueError:
            pass
        else:
            raise AssertionError(f"invalid conversation timeout {timeout!r} must be rejected")



def test_wait_for_message_raises_asyncio_timeout_error_on_python_310():
    bot = Webot("test-token")

    async def run():
        with pytest.raises(asyncio.TimeoutError, match="conversation timed out"):
            await bot.conversations.wait_for_message("chat", timeout=0.01)
        assert bot.conversations._pending_count == 0

    asyncio.run(run())
