import asyncio

from webuka import Message, filters


def make_message(text="hello", chat_type="Group"):
    return Message(None, {
        "type": "NewMessage", "chat_id": "chat", "chat_type": chat_type,
        "new_message": {"message_id": "m", "sender_id": "user", "text": text},
    })


def test_chat_and_type_filters():
    message = make_message()
    assert filters.chat("chat")(message)
    assert filters.chat_type("group")(message)
    assert filters.group(message)
    assert not filters.private(message)


def test_command_filter_handles_empty_command():
    assert filters.command("start")(make_message("/start"))
    assert not filters.command("start")(make_message("/"))


def test_filter_composition_supports_async_predicates():
    message = make_message()
    async def delayed_true(value):
        await asyncio.sleep(0)
        return True
    async def run():
        assert await filters.all_of(filters.is_text, delayed_true)(message)
        assert await filters.any_of(lambda _: False, delayed_true)(message)
        assert await filters.not_(lambda _: False)(message)
    asyncio.run(run())
