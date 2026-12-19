import asyncio

from webuka import Webot


def test_send_sticker_uses_dedicated_api_endpoint():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"ok": True}

    bot.api_call = api_call
    result = asyncio.run(bot.send_sticker(
        "chat-1", "sticker-7", reply_to_message_id="message-3"
    ))

    assert result == {"ok": True}
    assert calls == [("sendSticker", {
        "chat_id": "chat-1",
        "sticker_id": "sticker-7",
        "reply_to_message_id": "message-3",
    })]


def test_get_upload_url_normalizes_api_response():
    bot = Webot("test-token")

    async def request_send_file(media_type):
        assert media_type == "Image"
        return {"status": "OK", "data": {"upload_url": "https://upload.example/test"}}

    bot.request_send_file = request_send_file
    assert asyncio.run(bot.get_upload_url("Image")) == "https://upload.example/test"


def test_get_upload_url_rejects_malformed_api_response():
    bot = Webot("test-token")

    async def request_send_file(media_type):
        return {"status": "OK", "data": {}}

    bot.request_send_file = request_send_file
    try:
        asyncio.run(bot.get_upload_url())
    except Exception as exc:
        assert "upload_url" in str(exc)
    else:
        raise AssertionError("malformed upload response must be rejected")
