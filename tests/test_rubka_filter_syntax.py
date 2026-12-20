import asyncio

from webuka import Message, filters


def make_message(text="hello", chat_type="Group"):
    return Message(None, {
        "type": "NewMessage", "chat_id": "chat", "chat_type": chat_type,
        "new_message": {"message_id": "m", "sender_id": "user", "text": text},
    })


def test_rubka_attribute_command_shortcut():
    message = make_message("/start")
    assert filters.is_command(message)
    assert filters.is_command.start(message)
    assert not filters.is_command.help(message)


def test_rubka_exact_text_shortcut():
    message = make_message("hello")
    assert filters.is_text(message)
    assert filters.is_text("hello")(message)
    assert not filters.is_text("goodbye")(message)


def test_filters_support_boolean_operators_and_async_predicates():
    message = make_message("/start")
    async def delayed_true(value):
        await asyncio.sleep(0)
        return True
    async def run():
        assert await (filters.is_command.start & delayed_true)(message)
        assert await (filters.is_command.help | delayed_true)(message)
        assert not await (~filters.is_command.start)(message)
        assert await (filters.command("start") & filters.group)(message)
    asyncio.run(run())


def test_regex_filter_composes_with_shortcuts_and_async_predicates():
    message = make_message("hello /start")
    async def delayed_true(value):
        await asyncio.sleep(0)
        return True
    async def run():
        assert await (filters.regex(r"hello") & filters.group)(message)
        assert await (filters.regex(r"^/start") | delayed_true)(message)
        assert not await (~filters.regex(r"hello"))(message)
    asyncio.run(run())
