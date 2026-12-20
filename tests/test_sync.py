import asyncio
import threading

import pytest

from webuka import Bot, SyncInlineMessage, Webot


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


def test_sync_callback_handler_receives_inline_wrapper_and_can_reply(monkeypatch):

    bot = Bot("test-token")
    seen = []

    async def send_message(self, chat_id, text, **options):
        return {"chat_id": chat_id, "text": text, **options}

    monkeypatch.setattr(type(bot._webot), "send_message", send_message)

    @bot.on_callback("open")
    def callback(instance, message):
        seen.append((
            instance is bot,
            isinstance(message, SyncInlineMessage),
            message.button_id,
            hasattr(message, "edit"),
            hasattr(message, "delete"),
            message.reply("received"),
        ))

    asyncio.run(bot._webot._dispatch_update({
        "type": "ReceiveQuery",
        "inline_message": {
            "chat_id": "chat",
            "message_id": "m",
            "sender_id": "u",
            "aux_data": {"button_id": "open"},
        },
    }))
    assert seen == [(True, True, "open", False, False, {"chat_id": "chat", "text": "received", "reply_to_message_id": "m"})]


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
    with pytest.raises(ValueError, match="finite number"):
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



def test_sync_scheduled_delay_and_close_reject_wrong_numeric_types():
    bot = Bot("test-token")
    for delay in ("1", True, 10**1000):
        with pytest.raises(ValueError):
            bot.send_scheduled_message("chat", "hello", delay=delay)
    with pytest.raises(ValueError):
        bot.close(timeout="1")
    bot.close()



def test_sync_message_handler_rejects_returned_coroutine():
    bot = Bot("test-token")

    @bot.on_message()
    def handler(instance, message):
        async def later():
            return "not allowed"
        return later()

    async def run():
        with pytest.raises(TypeError, match="return synchronously"):
            await bot._webot._dispatch_update({
                "type": "NewMessage",
                "chat_id": "chat",
                "new_message": {"message_id": "m1", "sender_id": "u1", "text": "hello"},
            })

    asyncio.run(run())
    bot.close()



def test_sync_scheduled_task_timeout_uses_builtin_timeout_error():
    from webuka import SyncScheduledTask

    task = SyncScheduledTask(10, lambda: "done")
    with pytest.raises(TimeoutError, match="scheduled task"):
        task.result(timeout=0.001)
    with pytest.raises(TimeoutError, match="scheduled task"):
        task.exception(timeout=0.001)
    assert task.cancel()



def test_sync_run_and_close_are_rejected_inside_handlers_without_deadlock():
    bot = Bot("test-token")

    async def run():
        for operation in (bot.run, bot.close):
            try:
                await bot._invoke_sync_handler(operation)
            except RuntimeError as error:
                assert "inside a synchronous handler" in str(error)
            else:
                raise AssertionError("blocking lifecycle operations must be rejected")

    asyncio.run(run())
    bot.close()



def test_sync_conversation_manager_wraps_async_waiters(monkeypatch):
    from webuka import Message

    bot = Bot("test-token")
    async def wait_for_message(chat_id, **options):
        return Message(bot._webot, {
            "type": "NewMessage", "chat_id": chat_id,
            "new_message": {"message_id": "m2", "sender_id": "u2", "text": "answer"},
        })
    monkeypatch.setattr(type(bot._webot.conversations), "wait_for_message", lambda self, chat_id, **options: wait_for_message(chat_id, **options))
    message = bot.conversations.wait_for_message("chat-2", user_id="u2", timeout=5)
    assert isinstance(message, __import__("webuka.sync", fromlist=["SyncMessage"]).SyncMessage)
    assert (message.chat_id, message.text) == ("chat-2", "answer")
    bot.close()


def test_sync_conversation_context_manager_wraps_send_and_response(monkeypatch):
    from webuka import Message
    bot = Bot("test-token")
    sent = []
    async def send(self, text, **options):
        sent.append((text, options))
        return {"ok": True}
    async def get_response(self, *, timeout=None, predicate=None):
        return Message(bot._webot, {
            "type": "NewMessage", "chat_id": "chat-3",
            "new_message": {"message_id": "m3", "sender_id": "u3", "text": "done"},
        })
    monkeypatch.setattr("webuka.conversations.Conversation.send", send)
    monkeypatch.setattr("webuka.conversations.Conversation.get_response", get_response)
    with bot.conversation("chat-3", user_id="u3", timeout=4) as conversation:
        assert conversation.send("question") == {"ok": True}
        response = conversation.get_response()
        assert response.text == "done"
    assert sent == [("question", {})]
    bot.close()


def test_sync_conversation_clear_cancels_waiters():
    bot = Bot("test-token")
    assert bot.conversations.clear_pending_asks() == 0
    bot.close()


@pytest.mark.parametrize("handler_name,update", [
    ("on_edited_message", {
        "type": "UpdatedMessage", "chat_id": "chat",
        "updated_message": {"message_id": "m1", "sender_id": "u1", "text": "edited"},
    }),
    ("on_callback", {
        "type": "ReceiveQuery", "inline_message": {
            "chat_id": "chat", "message_id": "m1", "sender_id": "u1",
            "aux_data": {"button_id": "ok"},
        },
    }),
    ("on_inline_query", {
        "type": "ReceiveQuery", "inline_message": {
            "chat_id": "chat", "message_id": "m1", "sender_id": "u1",
            "aux_data": {"button_id": "ok"},
        },
    }),
])
def test_sync_non_message_handlers_reject_returned_coroutines(handler_name, update):
    bot = Bot("test-token")
    decorator = getattr(bot, handler_name)
    @decorator()
    def handler(instance, message):
        async def later():
            return None
        return later()
    async def run():
        with pytest.raises(TypeError, match="return synchronously"):
            await bot._webot._dispatch_update(update)
    asyncio.run(run())
    bot.close()



def test_sync_conversation_cancel_and_snapshot_run_on_bot_loop(monkeypatch):
    bot = Bot("test-token")
    observed = {}
    manager = bot._webot.conversations

    def cancel(chat_id, **options):
        observed["cancel_thread"] = threading.current_thread().name
        return 2

    def pending():
        observed["pending_thread"] = threading.current_thread().name
        return [{"chat_id": "chat"}]

    monkeypatch.setattr(type(manager), "cancel_ask", lambda self, chat_id, **options: cancel(chat_id, **options))
    monkeypatch.setattr(type(manager), "get_pending_asks", lambda self: pending())

    assert bot.conversations.cancel_ask("chat", user_id="u1") == 2
    assert bot.conversations.get_pending_asks() == [{"chat_id": "chat"}]
    assert observed["cancel_thread"] == observed["pending_thread"]
    assert observed["cancel_thread"] == bot._loop_thread.name
    bot.close()



def test_sync_inline_query_handler_receives_wrapper_and_can_answer(monkeypatch):
    bot = Bot("test-token")
    seen = []

    async def send_message(self, chat_id, text, **options):
        return {"chat_id": chat_id, "text": text, **options}

    monkeypatch.setattr(type(bot._webot), "send_message", send_message)

    @bot.on_inline_query("open")
    def inline_query(instance, message):
        seen.append((
            instance is bot,
            isinstance(message, SyncInlineMessage),
            message.button_id,
            message.answer("answered"),
        ))

    asyncio.run(bot._webot._dispatch_update({
        "type": "ReceiveQuery",
        "inline_message": {
            "chat_id": "chat",
            "message_id": "inline-1",
            "sender_id": "user-1",
            "aux_data": {"button_id": "open"},
        },
    }))

    assert seen == [(
        True,
        True,
        "open",
        {"chat_id": "chat", "text": "answered", "reply_to_message_id": "inline-1"},
    )]
    bot.close()


def test_sync_wait_for_callback_returns_inline_wrapper(monkeypatch):
    from webuka import InlineMessage

    bot = Bot("test-token")

    async def wait_for_callback(chat_id, **options):
        return InlineMessage(bot._webot, {
            "chat_id": chat_id,
            "message_id": "m-callback",
            "sender_id": "user-7",
            "aux_data": {"button_id": "confirm"},
        })

    monkeypatch.setattr(
        type(bot._webot.conversations),
        "wait_for_callback",
        lambda self, chat_id, **options: wait_for_callback(chat_id, **options),
    )
    message = bot.conversations.wait_for_callback("chat-7", button_id="confirm")
    assert isinstance(message, SyncInlineMessage)
    assert (message.chat_id, message.button_id) == ("chat-7", "confirm")
    assert not hasattr(message, "edit")
    assert not hasattr(message, "delete")
    bot.close()


def test_sync_message_wrapper_can_be_saved_and_retrieved():
    from webuka import Message
    from webuka.sync import SyncMessage

    bot = Bot("test-token")
    message = Message(bot._webot, {
        "type": "NewMessage",
        "chat_id": "sync-chat",
        "new_message": {
            "message_id": "sync-message",
            "sender_id": "sync-user",
            "text": "from sync facade",
        },
    })
    wrapped = SyncMessage(bot, message)
    bot.save_message(wrapped)
    saved = bot.get_message("sync-chat", "sync-message")
    assert saved is not None
    assert saved["text"] == "from sync facade"
    bot.close()
