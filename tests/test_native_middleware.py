import asyncio

import pytest

from webuka._native import NativeMiddlewareTable
from webuka.middleware import MiddlewareManager, MiddlewarePriority


def test_native_middleware_table_orders_by_priority_then_sequence():
    table = NativeMiddlewareTable([
        {"phase": "before", "priority": 2, "sequence": 1},
        {"phase": "before", "priority": 0, "sequence": 4},
        {"phase": "before", "priority": 0, "sequence": 2},
        {"phase": "after", "priority": 1, "sequence": 3},
    ])
    assert table.ordered_indices("before") == [2, 1, 0]
    assert table.ordered_indices("after") == [3]
    assert table.ordered_indices("error") == []


@pytest.mark.parametrize(
    "registration",
    [
        {"phase": "unknown", "priority": 1, "sequence": 1},
        {"phase": "before", "priority": 5, "sequence": 1},
        {"phase": "before", "priority": 1, "sequence": 0},
        {"phase": "before", "sequence": 1},
        {"priority": 1, "sequence": 1},
        ["before", 1, 1],
    ],
)
def test_native_middleware_table_rejects_invalid_metadata(registration):
    with pytest.raises(ValueError):
        NativeMiddlewareTable([registration])


def test_middleware_manager_preserves_priority_order_and_invalidates_cache():
    manager = MiddlewareManager()
    calls = []

    async def handler():
        calls.append("handler")
        return "ok"

    def normal(bot, message, context):
        calls.append("normal")

    def highest(bot, message, context):
        calls.append("highest")

    manager.add_before_middleware(normal, MiddlewarePriority.NORMAL)
    manager.add_before_middleware(highest, MiddlewarePriority.HIGHEST)
    assert asyncio.run(manager.run(None, None, handler)) == "ok"
    assert calls == ["highest", "normal", "handler"]

    calls.clear()
    manager.remove(highest)
    assert asyncio.run(manager.run(None, None, handler)) == "ok"
    assert calls == ["normal", "handler"]
