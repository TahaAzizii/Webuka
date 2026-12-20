import asyncio

import pytest

from webuka import MiddlewareExecutionError, MiddlewareManager, MiddlewarePriority


def test_middleware_priority_is_stable_for_equal_priorities():
    manager = MiddlewareManager()
    seen = []

    manager.add_before_middleware(
        lambda bot, message, context: seen.append("normal-1"),
        MiddlewarePriority.NORMAL,
    )
    manager.add_before_middleware(
        lambda bot, message, context: seen.append("high"),
        MiddlewarePriority.HIGH,
    )
    manager.add_before_middleware(
        lambda bot, message, context: seen.append("normal-2"),
        MiddlewarePriority.NORMAL,
    )

    async def handler():
        seen.append("handler")
        return "result"

    result = asyncio.run(manager.run(None, object(), handler))

    assert result == "result"
    assert seen == ["high", "normal-1", "normal-2", "handler"]


def test_before_middleware_false_stops_handler_and_after_chain():
    manager = MiddlewareManager()
    seen = []

    manager.add_before_middleware(
        lambda bot, message, context: seen.append("before-1")
    )
    manager.add_before_middleware(
        lambda bot, message, context: False
    )
    manager.add_before_middleware(
        lambda bot, message, context: seen.append("before-3")
    )
    manager.add_after_middleware(
        lambda bot, message, context, result: seen.append("after")
    )

    async def handler():
        seen.append("handler")

    result = asyncio.run(manager.run(None, object(), handler))

    assert result is None
    assert seen == ["before-1"]


def test_after_middleware_receives_handler_result_and_shared_context():
    manager = MiddlewareManager()
    seen = []
    marker = object()

    def before(bot, message, context):
        context["marker"] = marker

    def after(bot, message, context, result):
        seen.append((context["marker"], result))

    manager.add_before_middleware(before)
    manager.add_after_middleware(after)

    async def handler():
        return {"ok": True}

    result = asyncio.run(manager.run(None, object(), handler))

    assert result == {"ok": True}
    assert seen == [(marker, {"ok": True})]


def test_error_middleware_chain_continues_and_reports_secondary_failures():
    manager = MiddlewareManager()
    seen = []
    original = ValueError("handler failed")

    def broken_observer(bot, message, context, error):
        seen.append(("broken", context["error"]))
        raise RuntimeError("observer failed")

    def recovery(bot, message, context, error):
        seen.append(("recovery", context["error"]))
        return True

    manager.add_error_middleware(broken_observer)
    manager.add_error_middleware(recovery)

    async def handler():
        raise original

    with pytest.raises(MiddlewareExecutionError) as caught:
        asyncio.run(manager.run(None, object(), handler))

    assert caught.value.original_error is original
    assert len(caught.value.middleware_errors) == 1
    assert isinstance(caught.value.middleware_errors[0], RuntimeError)
    assert seen == [("broken", original), ("recovery", original)]



def test_task_cancellation_propagates_without_running_error_middleware():
    manager = MiddlewareManager()
    seen = []

    async def handler():
        raise asyncio.CancelledError()

    manager.add_error_middleware(
        lambda bot, message, context, error: seen.append(type(error).__name__)
    )

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(manager.run(None, object(), handler))

    assert seen == []


def test_removing_middleware_invalidates_order_cache_and_is_idempotent():
    manager = MiddlewareManager()
    seen = []

    def first(bot, message, context):
        seen.append("first")

    def second(bot, message, context):
        seen.append("second")

    manager.add_before_middleware(first, MiddlewarePriority.HIGH)
    manager.add_before_middleware(second, MiddlewarePriority.NORMAL)

    async def handler():
        return None

    asyncio.run(manager.run(None, object(), handler))
    assert seen == ["first", "second"]

    assert manager.remove(first) is True
    assert manager.remove(first) is False

    seen.clear()
    asyncio.run(manager.run(None, object(), handler))
    assert seen == ["second"]


def test_removing_bound_method_middleware_uses_method_equality():
    manager = MiddlewareManager()

    class Hooks:
        def before(self, bot, message, context):
            return None

    hooks = Hooks()
    manager.add_before_middleware(hooks.before)

    assert manager.remove(hooks.before) is True
    assert manager.remove(hooks.before) is False


@pytest.mark.parametrize("priority", [True, False, 1.0, 2.5, "1", None, -1, 5])
def test_priority_rejects_non_integer_and_out_of_range_values(priority):
    manager = MiddlewareManager()

    with pytest.raises(ValueError, match="priority"):
        manager.add_before_middleware(lambda bot, message, context: None, priority)


def test_priority_accepts_integer_and_enum_values():
    manager = MiddlewareManager()
    callback = lambda bot, message, context: None

    assert manager.add_before_middleware(callback, 0) is callback
    assert manager.add_after_middleware(callback, MiddlewarePriority.LOW) is callback



def test_middleware_manager_is_callable_with_rubka_decorator_syntax():
    manager = MiddlewareManager()
    seen = []

    @manager()
    async def middleware(bot, message):
        seen.append((bot, message))

    async def handler():
        assert seen[0] == ("bot", "message")
        return "handled"

    result = asyncio.run(manager.run("bot", "message", handler))

    assert result == "handled"
    assert seen == [("bot", "message")]
    assert manager.remove(middleware) is True
    assert manager.remove(middleware) is False


def test_callable_middleware_also_supports_webuka_context_argument():
    manager = MiddlewareManager()
    seen = []

    @manager()
    async def middleware(bot, message, context):
        context["entered"] = True
        seen.append((bot, message, context["entered"]))

    async def handler():
        return "handled"

    result = asyncio.run(manager.run("bot", "message", handler))

    assert result == "handled"
    assert seen == [("bot", "message", True)]



def test_callable_middleware_supports_sync_rubka_callback():
    manager = MiddlewareManager()
    seen = []

    @manager()
    def middleware(bot, message):
        seen.append((bot, message))

    async def handler():
        return "handled"

    assert asyncio.run(manager.run("bot", "message", handler)) == "handled"
    assert seen == [("bot", "message")]


def test_callable_middleware_rejects_unsupported_signature_at_registration():
    manager = MiddlewareManager()

    with pytest.raises(TypeError, match="middleware must accept"):
        @manager()
        async def middleware(bot):
            return None


def test_callable_middleware_does_not_swallow_callback_type_error():
    manager = MiddlewareManager()

    @manager()
    async def middleware(bot, message):
        raise TypeError("raised inside middleware")

    async def handler():
        return "unreachable"

    with pytest.raises(TypeError, match="raised inside middleware"):
        asyncio.run(manager.run("bot", "message", handler))
