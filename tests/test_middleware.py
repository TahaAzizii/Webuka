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
