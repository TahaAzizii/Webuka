import asyncio

from webuka import InlineMessage, Message, Webot


class RecordingBot:
    def __init__(self):
        self.calls = []

    async def _record(self, method, *args, **kwargs):
        self.calls.append((method, args, kwargs))
        return {"ok": True, "method": method}

    async def send_message(self, *args, **kwargs):
        return await self._record("send_message", *args, **kwargs)

    async def send_poll(self, *args, **kwargs):
        return await self._record("send_poll", *args, **kwargs)

    async def send_file(self, *args, **kwargs):
        return await self._record("send_file", *args, **kwargs)

    async def send_image(self, *args, **kwargs):
        return await self._record("send_image", *args, **kwargs)

    async def send_video(self, *args, **kwargs):
        return await self._record("send_video", *args, **kwargs)

    async def send_document(self, *args, **kwargs):
        return await self._record("send_document", *args, **kwargs)

    async def send_music(self, *args, **kwargs):
        return await self._record("send_music", *args, **kwargs)

    async def send_voice(self, *args, **kwargs):
        return await self._record("send_voice", *args, **kwargs)

    async def send_gif(self, *args, **kwargs):
        return await self._record("send_gif", *args, **kwargs)

    async def send_sticker(self, *args, **kwargs):
        return await self._record("send_sticker", *args, **kwargs)

    async def send_location(self, *args, **kwargs):
        return await self._record("send_location", *args, **kwargs)

    async def send_contact(self, *args, **kwargs):
        return await self._record("send_contact", *args, **kwargs)


def test_inline_message_reply_helpers_cover_message_api_and_preserve_context():
    bot = RecordingBot()
    message = InlineMessage(bot, {
        "chat_id": "chat-1",
        "message_id": "message-9",
        "sender_id": "user-2",
        "aux_data": {"button_id": "open"},
    })

    async def run():
        await message.reply_poll("Question", ["A", "B"])
        await message.reply_music(file_id="music-1", text="Track")
        await message.reply_voice(file_id="voice-1")
        await message.reply_location(35.7, 51.4)
        await message.reply_contact("Ada", "Lovelace", "+100000")
        await message.reply_keypad("Choose", {"rows": []})
        await message.reply_inline("Open", {"rows": []})
        await message.reply_image(file_id="image-1")

    asyncio.run(run())

    assert [call[0] for call in bot.calls] == [
        "send_poll", "send_music", "send_voice", "send_location",
        "send_contact", "send_message", "send_message", "send_image",
    ]
    for _, args, kwargs in bot.calls:
        assert args[0] == "chat-1"
        assert kwargs["reply_to_message_id"] == "message-9"

    assert bot.calls[0][1][1:] == ("Question", ["A", "B"])
    assert bot.calls[1][1][1] is None
    assert bot.calls[1][2]["file_id"] == "music-1"
    assert bot.calls[5][2]["chat_keypad_type"] == "New"
    assert bot.calls[5][2]["chat_keypad"] == {"rows": []}
    assert bot.calls[6][2]["inline_keypad"] == {"rows": []}
    assert bot.calls[7][2]["file_id"] == "image-1"


def test_inline_message_reply_helpers_allow_explicit_reply_target_override():
    bot = RecordingBot()
    message = InlineMessage(bot, {
        "chat_id": "chat-1",
        "message_id": "message-9",
    })

    asyncio.run(message.reply_music(
        file_id="music-1",
        reply_to_message_id="message-custom",
    ))

    assert bot.calls[0][2]["reply_to_message_id"] == "message-custom"


def test_inline_message_reply_requires_chat_context():
    message = InlineMessage(RecordingBot(), {"message_id": "message-9"})

    try:
        asyncio.run(message.reply_poll("Question", ["A", "B"]))
    except ValueError as exc:
        assert "chat_id" in str(exc)
    else:
        raise AssertionError("reply without chat_id should fail")



def test_inline_message_session_is_shared_with_message_for_same_chat():
    bot = Webot("test-token")
    message = Message(bot, {
        "type": "NewMessage",
        "new_message": {
            "chat_id": "chat-session",
            "message_id": "message-1",
            "sender_id": "user-1",
            "text": "hello",
        },
    })
    inline = InlineMessage(bot, {
        "chat_id": "chat-session",
        "message_id": "message-2",
        "sender_id": "user-2",
    })

    message.session["step"] = "confirmed"

    assert inline.session is message.session
    assert inline.session["step"] == "confirmed"


def test_inline_message_session_requires_chat_context():
    inline = InlineMessage(Webot("test-token"), {"message_id": "message-1"})

    try:
        _ = inline.session
    except RuntimeError as exc:
        assert "chat_id" in str(exc)
    else:
        raise AssertionError("session without chat_id should fail")



def test_inline_message_answer_is_reply_alias_and_keeps_reply_context():
    bot = RecordingBot()
    message = InlineMessage(bot, {
        "chat_id": "chat-answer",
        "message_id": "message-answer",
    })

    result = asyncio.run(message.answer("Answer through alias"))

    assert result == {"ok": True, "method": "send_message"}
    assert bot.calls == [(
        "send_message",
        ("chat-answer", "Answer through alias"),
        {"reply_to_message_id": "message-answer"},
    )]
