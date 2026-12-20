import asyncio

from webuka import JoinResult, Message, Webot


def make_message(bot):
    return Message(bot, {
        "type": "NewMessage",
        "chat_id": "current-chat",
        "new_message": {
            "message_id": "message-9",
            "sender_id": "user-7",
            "text": "hello",
        },
    })


def test_message_membership_checks_and_mixed_join_result():
    bot = Webot("test-token")

    async def get_chat_member(*, chat_id, user_id):
        assert user_id == "user-7"
        if chat_id == "joined-chat":
            return {"data": {"chat_member": {"user_id": user_id, "status": "Admin"}}}
        if chat_id == "owner-chat":
            return {"data": {"chat_member": {"user_id": user_id, "status": "Owner"}}}
        return {"data": {"chat_member": {}}}

    bot.get_chat_member = get_chat_member
    message = make_message(bot)

    async def run():
        result = await message.is_member(["joined-chat", "missing-chat"])
        assert isinstance(result, JoinResult)
        assert result.joined == ["joined-chat"]
        assert result.not_joined == ["missing-chat"]
        assert not result.all_joined
        assert await message.is_admin("joined-chat") is True
        assert await message.is_creator("owner-chat") is True
        assert await message.is_join("joined-chat") is True
        assert await message.check_join("missing-chat") is False

    asyncio.run(run())


def test_message_author_properties_use_chat_helpers():
    bot = Webot("test-token")

    async def get_name(*, chat_id):
        assert chat_id == "user-7"
        return {"data": {"first_name": "Taha", "last_name": "Azizi"}}

    async def get_username(*, chat_id):
        assert chat_id == "user-7"
        return {"data": {"username": "taha"}}

    async def get_chat(chat_id):
        return {"data": {"chat_id": chat_id, "first_name": "Taha"}}

    bot.get_name = get_name
    bot.get_username = get_username
    bot.get_chat = get_chat
    message = make_message(bot)

    async def run():
        assert await message.author_name == "Taha Azizi"
        assert await message.name == "Taha Azizi"
        assert await message.username == "taha"
        assert (await message.author_info)["data"]["chat_id"] == "user-7"

    asyncio.run(run())


def test_message_copy_uses_current_source_context():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"ok": True}

    bot.api_call = api_call
    message = make_message(bot)

    assert asyncio.run(message.copy_message("target-chat")) == {"ok": True}
    assert calls == [("copyMessage", {
        "from_chat_id": "current-chat",
        "message_id": "message-9",
        "to_chat_id": "target-chat",
    })]


def test_message_forward_uses_current_source_context():
    bot = Webot("test-token")
    calls = []

    async def forward_message(from_chat_id, message_id, to_chat_id, **params):
        calls.append((from_chat_id, message_id, to_chat_id, params))
        return {"ok": True}

    bot.forward_message = forward_message
    message = make_message(bot)

    assert asyncio.run(message.forward("target-chat", disable_notification=True)) == {"ok": True}
    assert calls == [("current-chat", "message-9", "target-chat", {"disable_notification": True})]


def test_membership_checks_reject_left_banned_and_unknown_statuses():
    from webuka import Message

    class FakeBot:
        max_concurrent_requests = 4

        async def get_chat_member(self, *, chat_id, user_id):
            statuses = {
                "member": {"status": "Member"},
                "admin": {"status": "Administrator"},
                "left": {"status": "Left"},
                "banned": {"status": "Banned"},
                "unknown": {"role": "guest"},
                "explicit": {"is_member": True},
            }
            return {"data": {"chat_member": statuses[chat_id]}}

    bot = FakeBot()
    message = Message(bot, {
        "type": "NewMessage", "chat_id": "chat",
        "new_message": {"message_id": "m", "sender_id": "u", "text": "hi"},
    })

    async def run():
        assert await message.is_member("member")
        assert await message.is_member("admin")
        assert not await message.is_member("left")
        assert not await message.is_member("banned")
        assert not await message.is_member("unknown")
        assert await message.is_member("explicit")
        assert await message.is_admin("admin")
        assert not await message.is_admin("member")
        assert not await message.is_creator("admin")
    asyncio.run(run())


def test_message_models_raise_protocol_error_for_non_object_payloads():
    from webuka import InlineMessage, ProtocolError

    for constructor, payload in (
        (Message, {"type": "NewMessage", "new_message": "broken"}),
        (InlineMessage, ["not", "an", "object"]),
    ):
        try:
            constructor(None, payload)
        except ProtocolError:
            pass
        else:
            raise AssertionError("malformed payload must raise ProtocolError")



def test_private_chat_type_includes_rubika_bot_chat_enum():
    message = Message(None, {
        "type": "NewMessage",
        "chat_id": "chat",
        "chat_type": "Bot",
        "new_message": {"message_id": "m", "sender_id": "u", "text": "hello"},
    })
    assert message.is_private



def test_membership_helpers_reject_non_string_identifiers():
    message = Message(None, {
        "type": "NewMessage",
        "chat_id": "chat",
        "new_message": {"message_id": "m", "sender_id": "user", "text": "hi"},
    })

    async def run():
        for call in (
            lambda: message.is_member(chat_id=123),
            lambda: message.is_member(user_id=123),
            lambda: message.is_admin(chat_id=123),
            lambda: message.is_creator(user_id=123),
        ):
            try:
                await call()
            except ValueError:
                pass
            else:
                raise AssertionError("membership helpers must reject non-string identifiers")

    asyncio.run(run())


def test_membership_batch_cancels_sibling_requests_on_failure():
    message = Message(None, {
        "type": "NewMessage",
        "chat_id": "chat",
        "new_message": {"message_id": "m", "sender_id": "user", "text": "hi"},
    })
    started = asyncio.Event()
    cancelled = asyncio.Event()

    class Bot:
        max_concurrent_requests = 2

        async def get_chat_member(self, *, chat_id, user_id):
            if chat_id == "bad":
                await asyncio.sleep(0)
                raise RuntimeError("membership request failed")
            started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.set()
                raise

    message.bot = Bot()

    async def run():
        try:
            await message.is_member(["bad", "slow"])
        except RuntimeError as error:
            assert "membership request failed" in str(error)
        else:
            raise AssertionError("membership failure must propagate")
        assert started.is_set()
        assert cancelled.is_set()

    asyncio.run(run())



def test_message_model_rejects_empty_non_object_nested_payloads():
    from webuka import Message, ProtocolError

    for key, payload in (
        ("new_message", []),
        ("new_message", ""),
        ("new_message", None),
        ("updated_message", []),
        ("updated_message", "broken"),
    ):
        update = {"type": "NewMessage", "chat_id": "chat", key: payload}
        try:
            Message(None, update)
        except ProtocolError as error:
            assert "message payload must be an object" in str(error)
        else:
            raise AssertionError(f"invalid {key} payload must raise ProtocolError")


def test_message_model_prefers_new_message_when_both_payload_keys_exist():
    message = Message(None, {
        "type": "NewMessage",
        "chat_id": "chat",
        "new_message": {"message_id": "new", "text": "new payload"},
        "updated_message": {"message_id": "old", "text": "old payload"},
    })
    assert message.message_id == "new"
    assert message.text == "new payload"



def test_inline_message_normalizes_optional_button_id():
    from webuka import InlineMessage

    assert InlineMessage(None, {}).button_id is None
    assert InlineMessage(None, {"aux_data": {}}).button_id is None
    message = InlineMessage(None, {"aux_data": {"button_id": "choice-1"}})
    assert message.button_id == "choice-1"


def test_inline_message_rejects_malformed_aux_data_and_button_id():
    from webuka import InlineMessage, ProtocolError

    for payload in (
        {"aux_data": "not-an-object"},
        {"aux_data": []},
        {"aux_data": {"button_id": 123}},
        {"aux_data": {"button_id": ""}},
        {"aux_data": {"button_id": "   "}},
    ):
        try:
            InlineMessage(None, payload)
        except ProtocolError:
            pass
        else:
            raise AssertionError(f"malformed inline payload accepted: {payload!r}")


def test_inline_message_reply_media_edit_and_delete_helpers():
    from webuka import InlineMessage

    calls = []

    class FakeBot:
        async def send_image(self, chat_id, path, **params):
            calls.append(("send_image", chat_id, path, params))
            return {"ok": True}

        async def edit_message_text(self, chat_id, message_id, text, **params):
            calls.append(("edit", chat_id, message_id, text, params))
            return {"ok": True}

        async def delete_message(self, chat_id, message_id):
            calls.append(("delete", chat_id, message_id))
            return {"ok": True}

    message = InlineMessage(FakeBot(), {
        "chat_id": "chat-1",
        "message_id": "message-7",
        "text": "query",
        "file": {"file_id": "file-1"},
    })

    async def run():
        assert message.is_text
        assert message.has_file
        assert message.is_media
        assert await message.reply_image("photo.png", disable_notification=True) == {"ok": True}
        assert await message.edit("updated") == {"ok": True}
        assert await message.delete() == {"ok": True}

    asyncio.run(run())
    assert calls == [
        ("send_image", "chat-1", "photo.png", {
            "reply_to_message_id": "message-7",
            "disable_notification": True,
        }),
        ("edit", "chat-1", "message-7", "updated", {}),
        ("delete", "chat-1", "message-7"),
    ]


def test_inline_message_edit_and_delete_require_message_context():
    from webuka import InlineMessage

    message = InlineMessage(object(), {"chat_id": "chat-1"})
    async def run():
        for operation in (message.edit("text"), message.delete()):
            try:
                await operation
            except ValueError:
                pass
            else:
                raise AssertionError("edit/delete without message_id must fail")

    asyncio.run(run())


def test_message_exposes_safe_file_metadata_and_media_categories():
    message = Message(None, {
        "type": "NewMessage",
        "chat_id": "chat",
        "new_message": {
            "message_id": "m",
            "text": "caption",
            "file": {
                "file_id": "f-1",
                "file_name": "report.PDF",
                "size": "2048",
                "mime_type": "application/pdf",
                "type": "Document",
            },
        },
    })
    assert message.has_file
    assert message.has_media
    assert message.file_id == "f-1"
    assert message.file_name == "report.PDF"
    assert message.file_size == "2048"
    assert message.mime_type == "application/pdf"
    assert message.media_type == "Document"
    assert message.is_document
    assert not message.is_photo


def test_message_metadata_properties_handle_valid_and_malformed_parts():
    message = Message(None, {
        "type": "NewMessage",
        "new_message": {
            "text": "formatted https://example.com",
            "metadata": {
                "meta_data_parts": [
                    {"type": "Bold", "from_index": 0, "length": 9},
                    {"type": "Link", "link_url": "https://example.com"},
                    "invalid-entry",
                    {"type": 42},
                ],
            },
        },
    })
    assert message.has_metadata
    assert message.meta_types == ["Bold", "Link"]
    assert message.is_bold
    assert message.is_link_meta
    assert message.has_link
    assert message.meta_links == ["https://example.com"]
    assert message.is_formatted


def test_message_metadata_and_file_properties_are_safe_for_malformed_payloads():
    message = Message(None, {
        "type": "NewMessage",
        "new_message": {
            "file": "not-an-object",
            "metadata": "not-an-object",
            "location": [],
            "poll": [],
            "sticker": "bad",
        },
    })
    assert message.file_id is None
    assert message.file_name is None
    assert message.file_size is None
    assert message.mime_type is None
    assert message.metadata == {}
    assert message.meta_types == []
    assert message.meta_links == []
    assert message.sticker is None
    assert message.poll is None
    assert message.has_media is False
    assert message.location is None
    assert not message.has_file
    assert not message.is_media
    assert not message.is_sticker
    assert not message.is_poll
    assert not message.is_contact
    assert not message.is_location


def test_message_exposes_text_link_and_update_predicates():
    message = Message(None, {
        "type": "UpdatedMessage",
        "chat_id": "chat",
        "new_message": {
            "message_id": "m",
            "text": "visit https://example.com #webuka @webuka 42",
            "is_edited": True,
            "edited_text": "updated",
            "sender_type": "User",
            "time": "123456",
            "buttons": [{"text": "Open"}],
        },
    })
    assert message.is_text
    assert message.has_link and message.is_link
    assert message.is_hashtag
    assert message.is_number
    assert message.is_username and message.is_id
    assert message.is_edited
    assert message.edited_text == "updated"
    assert message.sender_type == "User"
    assert message.time == "123456"
    assert message.has_buttons


def test_message_with_media_caption_still_exposes_text_content():
    message = Message(None, {
        "type": "NewMessage",
        "new_message": {
            "text": "caption",
            "file": {"file_id": "f", "file_name": "photo.jpg"},
        },
    })
    assert message.has_media
    assert message.is_text
    assert message.is_photo


def test_message_reads_sender_profile_fields_from_update_without_network():
    message = Message(None, {
        "type": "NewMessage",
        "new_message": {
            "message_id": "m",
            "sender_id": "user-1",
            "sender": {
                "first_name": "Taha",
                "last_name": "Azizi",
                "username": "@taha",
            },
            "text": "hello",
        },
    })
    assert message.sender_info["first_name"] == "Taha"
    assert message.sender_first_name == "Taha"
    assert message.sender_last_name == "Azizi"
    assert message.sender_name == "Taha Azizi"
    assert message.sender_username == "taha"


def test_message_media_detection_uses_mime_and_explicit_type():
    image = Message(None, {
        "type": "NewMessage",
        "new_message": {"file": {"mime_type": "image/png"}},
    })
    video = Message(None, {
        "type": "NewMessage",
        "new_message": {"file": {"mime_type": "video/mp4"}},
    })
    audio = Message(None, {
        "type": "NewMessage",
        "new_message": {"file": {"type": "Voice"}},
    })
    gif = Message(None, {
        "type": "NewMessage",
        "new_message": {"file": {"mime_type": "image/gif"}},
    })
    assert image.is_photo
    assert video.is_video
    assert audio.is_audio and audio.is_voice
    assert gif.is_gif and not gif.is_photo


def test_message_exposes_typed_media_and_auxiliary_models():
    from webuka import (
        AuxDataInfo, ContactInfo, FileInfo, ForwardedFromInfo,
        LiveLocationInfo, LocationInfo, PollInfo, StickerInfo,
    )

    message = Message(None, {
        "type": "NewMessage",
        "chat_id": "chat",
        "new_message": {
            "file": {"file_id": "file-1", "file_name": "photo.png", "size": 123, "mime_type": "image/png"},
            "sticker": {"sticker_id": "sticker-1", "emoji_character": "🙂", "file": {"file_id": "sticker-file"}},
            "poll": {"question": "Choose", "options": ["A", "B"], "poll_status": {
                "state": "Open", "selection_index": 1, "percent_vote_options": [40, 60],
                "total_vote": 10, "show_total_votes": True,
            }},
            "location": {"latitude": "35.7", "longitude": "51.4"},
            "live_location": {"start_time": "1", "live_period": 60,
                              "current_location": {"latitude": "35.7", "longitude": "51.4"},
                              "user_id": "u1", "status": "active", "last_update_time": "2"},
            "contact_message": {"phone_number": "000", "first_name": "A", "last_name": "B"},
            "forwarded_from": {"type_from": "User", "message_id": "m1",
                               "from_chat_id": "c1", "from_sender_id": "u2"},
            "aux_data": {"start_id": "s1", "button_id": "b1"},
        },
    })
    assert isinstance(message.file_info, FileInfo)
    assert message.file_info.file_id == "file-1"
    assert isinstance(message.sticker_info, StickerInfo)
    assert message.sticker_info.file.file_id == "sticker-file"
    assert isinstance(message.poll_info, PollInfo)
    assert message.poll_info.options == ("A", "B")
    assert message.poll_info.poll_status.percent_vote_options == (40, 60)
    assert isinstance(message.location_info, LocationInfo)
    assert isinstance(message.live_location_info, LiveLocationInfo)
    assert message.live_location_info.current_location.latitude == "35.7"
    assert isinstance(message.contact_info, ContactInfo)
    assert isinstance(message.forwarded_from_info, ForwardedFromInfo)
    assert isinstance(message.aux_data_info, AuxDataInfo)


def test_typed_message_models_ignore_malformed_nested_values():
    message = Message(None, {
        "type": "NewMessage",
        "new_message": {
            "file": [],
            "sticker": "bad",
            "poll": {"options": "not-a-list", "poll_status": {"percent_vote_options": "bad"}},
            "location": None,
            "live_location": {"current_location": []},
            "contact_message": [],
            "forwarded_from": "bad",
            "aux_data": [],
        },
    })
    assert message.file_info is None
    assert message.sticker_info is None
    assert message.poll_info.options == ()
    assert message.poll_info.poll_status.percent_vote_options == ()
    assert message.location_info is None
    assert message.live_location_info.current_location is None
    assert message.contact_info is None
    assert message.forwarded_from_info is None
    assert message.aux_data_info is None


def test_typed_update_envelope_normalizes_message_inline_and_unknown_events():
    from webuka import InlineMessage, Update

    bot = Webot("test-token")
    message_update = Update.from_payload(bot, {
        "type": "NewMessage",
        "chat_id": "chat-1",
        "new_message": {"message_id": "m1", "sender_id": "u1", "text": "hello"},
    })
    assert message_update.is_message
    assert not message_update.is_inline_query
    assert message_update.chat_id == "chat-1"
    assert message_update.message.message_id == "m1"

    inline_update = Update.from_payload(bot, {
        "type": "ReceiveQuery",
        "inline_message": {"chat_id": "chat-2", "aux_data": {"button_id": "ok"}},
    })
    assert inline_update.is_inline_query
    assert isinstance(inline_update.inline_message, InlineMessage)
    assert inline_update.inline_message.button_id == "ok"

    event_update = Update.from_payload(bot, {
        "type": "ChatUpdated",
        "chat_id": "chat-3",
        "chat": {"title": "Example"},
    })
    assert event_update.is_event
    assert event_update.raw_data["chat"]["title"] == "Example"


def test_typed_update_envelope_rejects_invalid_known_update_shapes():
    from webuka import ProtocolError, Update

    for payload in (
        None,
        {},
        {"type": ""},
        {"type": "NewMessage"},
        {"type": "ReceiveQuery", "inline_message": []},
    ):
        try:
            Update.from_payload(None, payload)
        except ProtocolError:
            pass
        else:
            raise AssertionError(f"invalid update payload accepted: {payload!r}")
