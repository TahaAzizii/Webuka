import asyncio

from webuka import InlineMessage


class MetadataBot:
    async def get_chat(self, chat_id):
        return {"data": {"id": chat_id}}

    async def get_name(self, chat_id):
        return {"data": {"first_name": "Ada", "last_name": "Lovelace"}}

    async def get_username(self, chat_id):
        return {"data": {"username": "@ada"}}


def test_inline_message_exposes_safe_context_and_sender_metadata():
    message = InlineMessage(MetadataBot(), {
        "chat_id": "g-chat",
        "message_id": "m-1",
        "sender_id": "u-1",
        "text": "See https://example.com",
        "reply_to_message_id": "m-0",
        "forwarded_from": {"from_sender_id": "u-2"},
        "time": 123,
        "is_edited": True,
        "edited_text": "edited",
        "sender_type": "User",
        "sender": {"first_name": "Ada", "last_name": "Lovelace", "username": "@ada"},
    })
    assert message.is_group and not message.is_private
    assert message.is_reply and message.reply_to_message_id == "m-0"
    assert message.is_forwarded and message.has_link
    assert message.is_edited and message.edited_text == "edited"
    assert message.time == "123"
    assert message.sender_type == "User"
    assert message.sender_name == "Ada Lovelace"
    assert message.sender_username == "ada"

    async def run():
        assert (await message.author_name) == "Ada Lovelace"
        assert (await message.name) == "Ada Lovelace"
        assert (await message.username) == "@ada"
        assert (await message.author_info)["data"]["id"] == "u-1"

    asyncio.run(run())


def test_inline_message_exposes_media_contact_and_message_categories():
    photo = InlineMessage(None, {
        "chat_id": "b-user",
        "file": {"file_name": "picture.jpg", "mime_type": "image/jpeg"},
        "sticker": {"sticker_id": "st-1"},
        "contact_message": {"phone_number": "123"},
    })
    assert photo.is_private and photo.is_user
    assert photo.is_photo and photo.is_media and photo.has_any_media
    assert photo.is_sticker and photo.sticker["sticker_id"] == "st-1"
    assert photo.is_contact and photo.contact_message["phone_number"] == "123"

    voice = InlineMessage(None, {"file": {"type": "Voice", "mime_type": "audio/ogg"}})
    assert voice.is_voice and voice.is_audio

    video = InlineMessage(None, {"file": {"type": "Video"}})
    assert video.is_video

    gif = InlineMessage(None, {"file": {"file_name": "animation.gif", "mime_type": "image/gif"}})
    assert gif.is_gif and not gif.is_photo

    document = InlineMessage(None, {"file": {"type": "Document", "file_name": "file.bin"}})
    assert document.is_document


def test_inline_message_metadata_handles_malformed_optional_values():
    message = InlineMessage(None, {
        "chat_id": "c-channel",
        "text": "/start",
        "file": "bad",
        "sticker": [],
        "contact_message": "bad",
        "forwarded_from": [],
        "sender": [],
        "time": None,
        "is_edited": True,
        "edited_text": 123,
    })
    assert message.is_channel and message.is_command
    assert not message.has_file and not message.is_media
    assert not message.is_sticker and not message.is_contact
    assert not message.is_forwarded and message.sender_info == {}
    assert message.sender_name == "" and message.sender_username == ""
    assert message.time is None and message.edited_text is None
