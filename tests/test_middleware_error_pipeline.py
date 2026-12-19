import asyncio

import pytest

from webuka.middleware import MiddlewareExecutionError, MiddlewareManager


def test_error_middleware_receives_original_error_and_chain_continues():
    manager = MiddlewareManager()
    calls = []
    original = ValueError("handler failed")

    async def broken(_bot, _message, context, error):
        calls.append("broken")
        assert context["error"] is original
        raise RuntimeError("observer failed")

    def recovery(_bot, _message, context, error):
        calls.append("recovery")
        assert context["error"] is error
        return True

    manager.add_error_middleware(broken)
    manager.add_error_middleware(recovery)

    async def handler():
        raise original

    with pytest.raises(MiddlewareExecutionError) as caught:
        asyncio.run(manager.run(None, None, handler))

    assert calls == ["broken", "recovery"]
    assert caught.value.original_error is original
    assert len(caught.value.middleware_errors) == 1
    assert isinstance(caught.value.__cause__, ValueError)


def test_unhandled_original_error_is_reraised_unchanged():
    manager = MiddlewareManager()
    original = LookupError("not handled")

    def observer(_bot, _message, _context, error):
        assert error is original
        return False

    manager.add_error_middleware(observer)

    async def handler():
        raise original

    with pytest.raises(LookupError) as caught:
        asyncio.run(manager.run(None, None, handler))
    assert caught.value is original


def test_handled_error_returns_none():
    manager = MiddlewareManager()
    seen = []

    def recover(_bot, _message, context, error):
        seen.append(context["error"])
        return True

    manager.add_error_middleware(recover)

    async def handler():
        raise ValueError("recoverable")

    assert asyncio.run(manager.run(None, None, handler)) is None
    assert isinstance(seen[0], ValueError)


def test_cancellation_is_not_swallowed_by_error_middleware():
    manager = MiddlewareManager()
    called = []

    def recover(*_args):
        called.append(True)
        return True

    manager.add_error_middleware(recover)

    async def handler():
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(manager.run(None, None, handler))
    assert called == []
