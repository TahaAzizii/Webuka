import asyncio

from webuka import Router, Webot


def _install_trace(bot, seen):
    bot.middleware.add_before_middleware(
        lambda instance, message, context: seen.append(("before", type(message).__name__))
    )
    bot.middleware.add_after_middleware(
        lambda instance, message, context, result: seen.append(("after", result))
    )


def test_global_middleware_wraps_message_handlers_during_dispatch():
    bot = Webot("test-token")
    seen = []
    _install_trace(bot, seen)

    @bot.on_message()
    async def handler(instance, message):
        seen.append(("handler", message.text))
        return "message-result"

    asyncio.run(bot._dispatch_update({
        "type": "NewMessage",
        "chat_id": "chat-1",
        "new_message": {"message_id": "m-1", "sender_id": "u-1", "text": "hello"},
    }))

    assert seen == [
        ("before", "Message"),
        ("handler", "hello"),
        ("after", "message-result"),
    ]


def test_global_middleware_wraps_callback_and_event_handlers():
    bot = Webot("test-token")
    seen = []
    _install_trace(bot, seen)

    @bot.on_callback("confirm")
    async def callback(instance, message):
        seen.append(("callback", message.button_id))
        return "callback-result"

    @bot.on_event("ChatUpdated")
    async def event(instance, update):
        seen.append(("event", update["type"]))
        return "event-result"

    async def run():
        await bot._dispatch_update({
            "type": "ReceiveQuery",
            "inline_message": {
                "chat_id": "chat-1",
                "aux_data": {"button_id": "confirm"},
            },
        })
        await bot._dispatch_update({"type": "ChatUpdated", "chat_id": "chat-1"})

    asyncio.run(run())

    assert seen == [
        ("before", "InlineMessage"),
        ("callback", "confirm"),
        ("after", "callback-result"),
        ("before", "dict"),
        ("event", "ChatUpdated"),
        ("after", "event-result"),
    ]


def test_global_middleware_wraps_router_handlers_during_dispatch():
    bot = Webot("test-token")
    router = Router()
    seen = []
    _install_trace(bot, seen)

    @router.message()
    async def handler(instance, message):
        seen.append(("router-handler", message.text))
        return "router-result"

    bot.include_router(router)

    asyncio.run(bot._dispatch_update({
        "type": "NewMessage",
        "chat_id": "chat-1",
        "new_message": {"message_id": "m-1", "sender_id": "u-1", "text": "from-router"},
    }))

    assert seen == [
        ("before", "Message"),
        ("router-handler", "from-router"),
        ("after", "router-result"),
    ]


def test_unhandled_middleware_error_reaches_registered_bot_error_handler():
    bot = Webot("test-token")
    errors = []
    original = ValueError("middleware pipeline failed")

    @bot.on_error()
    async def on_error(instance, error):
        errors.append(error)

    bot.middleware.add_before_middleware(
        lambda instance, message, context: (_ for _ in ()).throw(original)
    )

    @bot.on_message()
    async def handler(instance, message):
        raise AssertionError("handler must not run")

    asyncio.run(bot._dispatch_update({
        "type": "NewMessage",
        "chat_id": "chat-1",
        "new_message": {"message_id": "m-1", "sender_id": "u-1", "text": "hello"},
    }))

    assert errors == [original]


def test_router_middleware_errors_reach_registered_bot_error_handler():
    bot = Webot("test-token")
    router = Router()
    errors = []
    original = RuntimeError("router middleware failed")

    @bot.on_error()
    async def on_error(instance, error):
        errors.append(error)

    bot.middleware.add_before_middleware(
        lambda instance, message, context: (_ for _ in ()).throw(original)
    )

    @router.message()
    async def handler(instance, message):
        raise AssertionError("handler must not run")

    bot.include_router(router)

    asyncio.run(bot._dispatch_update({
        "type": "NewMessage",
        "chat_id": "chat-1",
        "new_message": {"message_id": "m-1", "sender_id": "u-1", "text": "hello"},
    }))

    assert errors == [original]
