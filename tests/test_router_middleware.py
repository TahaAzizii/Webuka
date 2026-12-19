import asyncio

import pytest

from webuka import MiddlewarePriority, Router, Webot, filters


def test_router_dispatches_nested_message_handlers_and_filters():
    bot = Webot("test-token")
    root = Router(name="root")
    child = Router(name="commands")
    seen = []

    @child.message(filters.command("start"), filters.is_text)
    def start(instance, message):
        seen.append((message.text, message.args))

    root.include_router(child)

    async def run():
        await root.dispatch(bot, {
            "type": "NewMessage",
            "chat_id": "c",
            "new_message": {"message_id": "m", "sender_id": "u", "text": "/start now"},
        })
        await root.dispatch(bot, {
            "type": "NewMessage",
            "chat_id": "c",
            "new_message": {"message_id": "m2", "sender_id": "u", "text": "ordinary"},
        })
    asyncio.run(run())
    assert seen == [("/start now", ["now"])]


def test_router_rejects_cycles():
    first, second = Router(), Router()
    first.include_router(second)
    with pytest.raises(ValueError, match="cycle"):
        second.include_router(first)


def test_router_dispatches_callbacks():
    bot = Webot("test-token")
    router = Router()
    seen = []
    router.callback("ok")(lambda instance, message: seen.append(message.button_id))
    asyncio.run(router.dispatch(bot, {
        "type": "ReceiveQuery",
        "inline_message": {"chat_id": "c", "aux_data": {"button_id": "ok"}},
    }))
    assert seen == ["ok"]


def test_middleware_priority_short_circuit_and_after():
    bot = Webot("test-token")
    order = []
    bot.middleware.add_before_middleware(
        lambda b, m, c: order.append("low"), MiddlewarePriority.LOW
    )
    bot.middleware.add_before_middleware(
        lambda b, m, c: order.append("high"), MiddlewarePriority.HIGH
    )
    bot.middleware.add_after_middleware(
        lambda b, m, c, result: order.append(("after", result))
    )

    async def handler(instance, message):
        return "done"

    async def run():
        await bot._run_registered_handler(handler, object(), bot, object())
    asyncio.run(run())
    assert order == ["high", "low", ("after", "done")]


def test_middleware_can_stop_handler():
    bot = Webot("test-token")
    seen = []
    bot.middleware.add_before_middleware(lambda b, m, c: False)
    async def handler(instance, message):
        seen.append(True)
    asyncio.run(bot._run_registered_handler(handler, object(), bot, object()))
    assert not seen


def test_middleware_error_handler_can_consume_exception():
    bot = Webot("test-token")
    seen = []
    bot.middleware.add_error_middleware(
        lambda b, m, c, error: seen.append(str(error)) or True
    )
    async def handler(instance, message):
        raise ValueError("expected")
    asyncio.run(bot._run_registered_handler(handler, object(), bot, object()))
    assert seen == ["expected"]


def test_error_middleware_handles_before_and_after_failures():
    from webuka.middleware import MiddlewareManager

    async def run():
        manager = MiddlewareManager()
        seen = []

        async def broken_before(bot, message, context):
            raise RuntimeError("before failed")

        async def broken_after(bot, message, context, result):
            raise RuntimeError("after failed")

        async def recover(bot, message, context, error):
            seen.append(str(error))
            return True

        manager.add_error_middleware(recover)
        manager.add_before_middleware(broken_before)
        assert await manager.run(None, None, lambda: "unused") is None

        manager = MiddlewareManager()
        manager.add_error_middleware(recover)
        manager.add_after_middleware(broken_after)
        assert await manager.run(None, None, lambda: "result") is None
        assert seen == ["before failed", "after failed"]

    asyncio.run(run())


def test_middleware_remove_supports_bound_methods():
    from webuka.middleware import MiddlewareManager

    class Hooks:
        async def before(self, bot, message, context):
            return True

    hooks = Hooks()
    manager = MiddlewareManager()
    manager.add_before_middleware(hooks.before)
    assert manager.remove(hooks.before)
    assert not manager.remove(hooks.before)
