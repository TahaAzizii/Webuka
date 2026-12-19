import asyncio
import threading

import pytest

from webuka import Bot, Webot


def test_bot_is_a_real_sync_facade():
    assert Bot is not Webot
    bot = Bot("test-token")
    assert bot.available_request_slots == 16


def test_sync_message_handler_runs_off_event_loop_thread():
    bot = Bot("test-token")
    seen = []

    @bot.on_message(commands=["start"])
    def handler(instance, message):
        seen.append((instance is bot, message.text, message.args))

    asyncio.run(bot._webot._dispatch_update({
        "type": "NewMessage",
        "chat_id": "chat",
        "new_message": {"message_id": "1", "sender_id": "u", "text": "/start now"},
    }))
    assert seen == [(True, "/start now", ["now"])]


def test_sync_methods_fail_clearly_inside_running_loop():
    bot = Bot("test-token")
    async def run():
        with pytest.raises(RuntimeError, match="use Webot instead"):
            bot.get_me()
    asyncio.run(run())


def test_sync_callback_handler_receives_inline_button_id():
    bot = Bot("test-token")
    seen = []

    @bot.on_callback("open")
    def callback(instance, message):
        seen.append((instance is bot, message.button_id))

    asyncio.run(bot._webot._dispatch_update({
        "type": "ReceiveQuery",
        "inline_message": {
            "chat_id": "chat",
            "message_id": "m",
            "sender_id": "u",
            "aux_data": {"button_id": "open"},
        },
    }))
    assert seen == [(True, "open")]


def test_sync_scheduled_message_returns_result_and_runs_once(monkeypatch):
    bot = Bot("test-token")
    calls = []
    monkeypatch.setattr(Bot, "send_message", lambda self, chat_id, text, **options: calls.append(
        (chat_id, text, options)
    ) or {"ok": True}, raising=False)

    task = bot.send_scheduled_message("chat", "hello", delay=0.01, disable_notification=True)
    assert task.result(timeout=2) == {"ok": True}
    assert task.done()
    assert calls == [("chat", "hello", {"disable_notification": True})]


def test_sync_scheduled_message_can_be_cancelled(monkeypatch):
    bot = Bot("test-token")
    calls = []
    monkeypatch.setattr(Bot, "send_message", lambda self, *args, **kwargs: calls.append(args), raising=False)

    task = bot.send_scheduled_message("chat", "hello", delay=10)
    assert task.cancel()
    assert task.cancelled()
    assert calls == []


def test_sync_scheduled_message_validates_delay():
    bot = Bot("test-token")
    with pytest.raises(ValueError, match="finite non-negative"):
        bot.send_scheduled_message("chat", "hello", delay=float("nan"))


def test_sync_message_wraps_new_async_reply_helpers(monkeypatch):
    from webuka import Message
    bot = Bot("test-token")
    async def send_sticker(chat_id, sticker_id, **params):
        return {"chat_id": chat_id, "sticker_id": sticker_id, **params}
    monkeypatch.setattr(type(bot._webot), "send_sticker", lambda self, chat_id, sticker_id, **params: send_sticker(chat_id, sticker_id, **params))
    async_message = Message(bot._webot, {
        "type": "NewMessage",
        "chat_id": "chat-1",
        "new_message": {"message_id": "message-7", "sender_id": "user-1", "text": "hi"},
    })
    message = __import__("webuka.sync", fromlist=["SyncMessage"]).SyncMessage(bot, async_message)

    assert message.reply_sticker("sticker-42") == {
        "chat_id": "chat-1",
        "sticker_id": "sticker-42",
        "reply_to_message_id": "message-7",
    }
    bot.close()


def test_sync_facade_reuses_one_event_loop_and_closes_it(monkeypatch):
    bot = Bot("test-token")

    async def get_me(self):
        return id(asyncio.get_running_loop()), threading.get_ident()

    monkeypatch.setattr(type(bot._webot), "get_me", get_me)
    first = bot.get_me()
    second = bot.get_me()

    assert first == second
    loop_thread = bot._loop_thread
    assert loop_thread is not None and loop_thread.is_alive()

    bot.close()
    assert not loop_thread.is_alive()
    assert bot._loop is None
    with pytest.raises(RuntimeError, match="has been closed"):
        bot.get_me()


def test_sync_message_resolves_async_author_properties(monkeypatch):
    from webuka import Message
    from webuka.sync import SyncMessage

    bot = Bot("test-token")

    async def get_name(self, *, chat_id):
        return {"data": {"first_name": "Taha", "last_name": "Azizi"}}

    monkeypatch.setattr(type(bot._webot), "get_name", get_name)
    async_message = Message(bot._webot, {
        "type": "NewMessage",
        "chat_id": "chat-1",
        "new_message": {"message_id": "m1", "sender_id": "u1", "text": "hi"},
    })
    message = SyncMessage(bot, async_message)

    assert message.author_name == "Taha Azizi"
    bot.close()


def test_sync_add_task_uses_persistent_loop_and_returns_thread_safe_future():
    bot = Bot("test-token")
    future = bot.add_task(asyncio.sleep(0.01, result="finished"))
    assert future.result(timeout=2) == "finished"
    bot.close()


def test_sync_submission_rejects_stopped_loop_and_closes_coroutine():
    bot = Bot("test-token")
    loop = asyncio.new_event_loop()
    coroutine = asyncio.sleep(0)

    try:
        with pytest.raises(RuntimeError, match="not accepting work"):
            bot._submit_coroutine(coroutine, loop)
        assert coroutine.cr_frame is None
    finally:
        loop.close()
        bot.close()


def test_sync_close_is_safe_when_loop_start_races_with_shutdown(monkeypatch):
    bot = Bot("test-token")
    worker_entered = threading.Event()
    release_worker = threading.Event()
    outcomes = []

    original_worker = Bot._loop_worker

    def delayed_worker(self, ready):
        worker_entered.set()
        assert release_worker.wait(timeout=2)
        original_worker(self, ready)

    monkeypatch.setattr(Bot, "_loop_worker", delayed_worker)

    async def get_me(self):
        return "unexpected"

    monkeypatch.setattr(type(bot._webot), "get_me", get_me)

    def invoke():
        try:
            outcomes.append(bot.get_me())
        except RuntimeError as exc:
            outcomes.append(str(exc))

    caller = threading.Thread(target=invoke)
    caller.start()
    assert worker_entered.wait(timeout=2)

    closer = threading.Thread(target=bot.close, kwargs={"timeout": 2})
    closer.start()
    release_worker.set()

    caller.join(timeout=3)
    closer.join(timeout=3)

    assert not caller.is_alive()
    assert not closer.is_alive()
    assert outcomes and "closed" in outcomes[0].lower()
    assert bot._loop is None
    assert bot._loop_thread is None


def test_sync_close_rejects_boolean_timeout():
    bot = Bot("test-token")
    with pytest.raises(ValueError, match="finite number"):
        bot.close(timeout=True)
    bot.close()


def test_sync_close_is_safe_when_called_concurrently(monkeypatch):
    bot = Bot("test-token")

    async def get_me(self):
        return "ready"

    monkeypatch.setattr(type(bot._webot), "get_me", get_me)
    assert bot.get_me() == "ready"

    errors = []

    def close_bot():
        try:
            bot.close(timeout=2)
        except BaseException as exc:
            errors.append(exc)

    closers = [threading.Thread(target=close_bot) for _ in range(2)]
    for closer in closers:
        closer.start()
    for closer in closers:
        closer.join(timeout=3)

    assert all(not closer.is_alive() for closer in closers)
    assert errors == []
    assert bot._loop is None
    assert bot._loop_thread is None


def test_sync_run_closes_awaitable_when_submission_is_rejected(monkeypatch):
    bot = Bot("test-token")
    loop = asyncio.new_event_loop()
    coroutine = asyncio.sleep(0)
    monkeypatch.setattr(Bot, "_ensure_loop", lambda self: loop)

    try:
        with pytest.raises(RuntimeError, match="not accepting work"):
            bot._run(coroutine)
        assert coroutine.cr_frame is None
    finally:
        loop.close()
        bot.close()
