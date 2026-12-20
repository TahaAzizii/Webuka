import asyncio

from webuka import Router, Webot


def test_router_command_matching_normalizes_leading_whitespace_and_args():
    bot = Webot("test-token")
    router = Router()
    seen = []

    @router.message(commands=["start"])
    async def start(instance, message):
        seen.append((message.text, message.args))

    bot.include_router(router)
    asyncio.run(bot._dispatch_update({
        "type": "NewMessage",
        "chat_id": "chat",
        "new_message": {
            "message_id": "m1",
            "sender_id": "u1",
            "text": "   /start hello world",
        },
    }))

    assert seen == [("   /start hello world", ["hello", "world"])]


def test_router_filter_errors_are_reported_without_blocking_other_handlers():
    bot = Webot("test-token")
    router = Router()
    errors = []
    seen = []
    bot.on_error()(lambda instance, error: errors.append(str(error)))

    @router.message(lambda message: (_ for _ in ()).throw(ValueError("router filter failed")))
    async def broken(instance, message):
        raise AssertionError("handler must not run")

    @router.message()
    async def healthy(instance, message):
        seen.append(message.text)

    bot.include_router(router)
    asyncio.run(bot._dispatch_update({
        "type": "NewMessage",
        "chat_id": "chat",
        "new_message": {"message_id": "m1", "sender_id": "u1", "text": "hello"},
    }))

    assert errors == ["router filter failed"]
    assert seen == ["hello"]


def test_router_rejects_cycles_and_avoids_duplicate_inclusion():
    parent = Router(name="parent")
    child = Router(name="child")
    parent.include_router(child)
    parent.include_router(child)

    assert parent._routers == [child]

    try:
        child.include_router(parent)
    except ValueError as exc:
        assert "cycle" in str(exc)
    else:
        raise AssertionError("router cycle must be rejected")


def test_router_can_remove_bound_method_handler():
    router = Router()

    class Handlers:
        async def message(self, bot, message):
            return None

    handlers = Handlers()
    router.message()(handlers.message)
    assert router.remove_handler(handlers.message)
    assert not router.remove_handler(handlers.message)



def test_router_registration_rejects_invalid_metadata():
    router = Router()
    for register in (
        lambda: router.message(commands=[1]),
        lambda: router.callback(button_id=123),
        lambda: router.event(event_type=["EventData", ""]),
    ):
        try:
            register()
        except (TypeError, ValueError):
            pass
        else:
            raise AssertionError("invalid router metadata must be rejected")



def test_router_rejects_updates_without_type():
    router = Router()

    async def run():
        try:
            await router.dispatch(None, {})
        except ValueError as error:
            assert "type" in str(error)
        else:
            raise AssertionError("router must reject an update without type")

    asyncio.run(run())



def test_router_rejects_malformed_receive_query_payloads():
    import pytest
    from webuka import ProtocolError

    router = Router()
    for payload in ({}, {"inline_message": None}, {"inline_message": ""}, {"inline_message": []}):
        with pytest.raises(ProtocolError, match="inline_message object"):
            asyncio.run(router.dispatch(Webot("test-token"), {
                "type": "ReceiveQuery",
                **payload,
            }))


def test_direct_and_router_callback_handlers_both_run_once_in_defined_order():
    bot = Webot("test-token")
    router = Router()
    seen = []

    @bot.on_callback()
    async def direct(instance, message):
        seen.append(("direct", message.button_id))

    @router.callback()
    async def routed(instance, message):
        seen.append(("router", message.button_id))

    bot.include_router(router)
    asyncio.run(bot._dispatch_update({
        "type": "ReceiveQuery",
        "inline_message": {
            "chat_id": "chat",
            "aux_data": {"button_id": "ok"},
        },
    }))

    assert seen == [("direct", "ok"), ("router", "ok")]



def test_router_diamond_inclusion_dispatches_shared_child_only_once():
    bot = Webot("test-token")
    root = Router(name="root")
    left = Router(name="left")
    right = Router(name="right")
    shared = Router(name="shared")
    seen = []

    @shared.message()
    async def handler(instance, message):
        seen.append(message.text)

    left.include_router(shared)
    right.include_router(shared)
    root.include_router(left)
    root.include_router(right)
    bot.include_router(root)

    asyncio.run(bot._dispatch_update({
        "type": "NewMessage",
        "chat_id": "chat",
        "new_message": {"message_id": "m1", "sender_id": "u1", "text": "once"},
    }))

    assert seen == ["once"]


def test_router_rebuilds_native_match_table_after_remove_and_register():
    router = Router()
    bot = Webot("test-token")
    seen = []

    async def first(instance, message):
        seen.append("first")

    async def second(instance, message):
        seen.append("second")

    router.message()(first)
    update = {
        "type": "NewMessage",
        "chat_id": "chat",
        "new_message": {"message_id": "m1", "sender_id": "u1", "text": "hello"},
    }
    asyncio.run(router.dispatch(bot, update))
    assert seen == ["first"]

    assert router.remove_handler(first)
    router.message()(second)
    asyncio.run(router.dispatch(bot, update))

    assert seen == ["first", "second"]



def test_router_callback_matches_only_canonical_aux_data_button_id():
    bot = Webot("test-token")
    router = Router()
    seen = []

    @router.callback(button_id="canonical")
    async def canonical(instance, message):
        seen.append(("canonical", message.button_id))

    @router.callback(button_id="spoofed")
    async def spoofed(instance, message):
        seen.append(("spoofed", message.button_id))

    update = {
        "type": "ReceiveQuery",
        "button_id": "spoofed",
        "inline_message": {
            "chat_id": "chat",
            "aux_data": {"button_id": "canonical"},
        },
    }

    asyncio.run(router.dispatch(bot, update))

    assert seen == [("canonical", "canonical")]


def test_router_callback_does_not_match_top_level_button_id_without_aux_data():
    bot = Webot("test-token")
    router = Router()
    seen = []

    @router.callback(button_id="legacy-top-level")
    async def legacy(instance, message):
        seen.append(message.button_id)

    asyncio.run(router.dispatch(bot, {
        "type": "ReceiveQuery",
        "button_id": "legacy-top-level",
        "inline_message": {"chat_id": "chat"},
    }))

    assert seen == []



def test_nested_router_dispatch_preserves_parent_child_and_sibling_order():
    bot = Webot("test-token")
    root = Router(name="root")
    left = Router(name="left")
    right = Router(name="right")
    seen = []

    @root.message()
    async def root_handler(instance, message):
        seen.append("root")

    @left.message()
    async def left_handler(instance, message):
        seen.append("left")

    @right.message()
    async def right_handler(instance, message):
        seen.append("right")

    root.include_router(left)
    root.include_router(right)

    count = asyncio.run(root.dispatch(bot, {
        "type": "NewMessage",
        "chat_id": "chat",
        "new_message": {"message_id": "m1", "sender_id": "u1", "text": "hello"},
    }))

    assert seen == ["root", "left", "right"]
    assert count == 3


def test_router_awaits_async_filters_and_short_circuits_false_results():
    bot = Webot("test-token")
    router = Router()
    seen = []
    filter_calls = []

    async def reject(message):
        await asyncio.sleep(0)
        filter_calls.append("reject")
        return False

    async def accept(message):
        await asyncio.sleep(0)
        filter_calls.append("accept")
        return True

    @router.message(reject, accept)
    async def should_not_run(instance, message):
        seen.append("rejected")

    @router.message(accept)
    async def should_run(instance, message):
        seen.append("accepted")

    count = asyncio.run(router.dispatch(bot, {
        "type": "NewMessage",
        "chat_id": "chat",
        "new_message": {"message_id": "m2", "sender_id": "u2", "text": "hello"},
    }))

    assert filter_calls == ["reject", "accept"]
    assert seen == ["accepted"]
    assert count == 1



def test_router_command_matching_uses_nested_payload_over_outer_conflicts():
    bot = Webot("test-token")
    router = Router()
    seen = []

    @router.message(commands=["nested"])
    async def handler(instance, message):
        seen.append((message.chat_id, message.text, message.args))

    bot.include_router(router)
    asyncio.run(bot._dispatch_update({
        "type": "NewMessage",
        "chat_id": "outer-chat",
        "text": "/wrong outer",
        "new_message": {
            "chat_id": "nested-chat",
            "message_id": "nested-message",
            "sender_id": "nested-sender",
            "text": "/nested hello",
        },
    }))

    assert seen == [("nested-chat", "/nested hello", ["hello"])]
