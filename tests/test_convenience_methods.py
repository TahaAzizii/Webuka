import asyncio

import pytest

from webuka import ProtocolError, Webot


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


def test_keypad_helpers_delegate_to_existing_api_methods():
    bot = Webot("test-token")
    calls = []

    async def edit_chat_keypad(chat_id, keypad=None, *, chat_keypad_type=None):
        calls.append(("chat", chat_id, keypad, chat_keypad_type))
        return {"ok": True}

    async def edit_message_keypad(chat_id, message_id, keypad):
        calls.append(("inline", chat_id, message_id, keypad))
        return {"ok": True}

    bot.edit_chat_keypad = edit_chat_keypad
    bot.edit_message_keypad = edit_message_keypad

    assert asyncio.run(bot.remove_keypad("chat-1")) == {"ok": True}
    assert asyncio.run(bot.edit_inline_keypad("chat-1", "m-1", {"rows": []})) == {"ok": True}
    assert calls == [
        ("chat", "chat-1", None, "Remove"),
        ("inline", "chat-1", "m-1", {"rows": []}),
    ]


def test_edit_inline_keypad_accepts_rubka_optional_text_argument():
    bot = Webot("test-token")
    calls = []

    async def edit_message_text(chat_id, message_id, text):
        calls.append(("text", chat_id, message_id, text))
        return {"text": True}

    async def edit_message_keypad(chat_id, message_id, keypad):
        calls.append(("keypad", chat_id, message_id, keypad))
        return {"keypad": True}

    bot.edit_message_text = edit_message_text
    bot.edit_message_keypad = edit_message_keypad
    result = asyncio.run(
        bot.edit_inline_keypad("chat-1", "message-1", {}, text="Updated")
    )
    assert result == {"keypad": True}
    assert calls == [
        ("text", "chat-1", "message-1", "Updated"),
        ("keypad", "chat-1", "message-1", {}),
    ]


def test_disable_inline_keyboard_uses_rubka_text_then_keypad_sequence():
    bot = Webot("test-token")
    calls = []

    async def edit_inline_keypad(chat_id, message_id, keypad, text=None):
        calls.append((chat_id, message_id, keypad, text))
        return {"step": len(calls)}

    bot.edit_inline_keypad = edit_inline_keypad
    result = asyncio.run(
        bot.disable_inline_keyboard("chat-1", "message-1", text="Done", delay=0)
    )
    assert result == {"step": 2}
    assert calls == [
        ("chat-1", "message-1", {}, "Done"),
        ("chat-1", "message-1", {}, None),
    ]


def test_chat_management_methods_delegate_to_dynamic_api_proxy():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"method": method}

    bot.api_call = api_call

    async def run():
        await bot.get_chat_info(chat_id="c")
        await bot.get_chat_members(chat_id="c", start_id="m")
        await bot.get_chat_admins(chat_id="c")
        await bot.get_chat_member(chat_id="c", user_id="u")
        await bot.set_chat_title(chat_id="c", title="New")
        await bot.promote_chat_member(chat_id="c", user_id="u")
        await bot.pin_chat_message(chat_id="c", message_id="m")
        await bot.export_chat_invite_link(chat_id="c")
        await bot.create_group(title="Group")
        await bot.leave_chat(chat_id="c")

    asyncio.run(run())
    assert calls == [
        ("getChat", {"chat_id": "c"}),
        ("getChatMembers", {"chat_id": "c", "start_id": "m"}),
        ("getChatAdmins", {"chat_id": "c"}),
        ("getChatMember", {"chat_id": "c", "user_id": "u"}),
        ("setChatTitle", {"chat_id": "c", "title": "New"}),
        ("promoteChatMember", {"chat_id": "c", "user_id": "u"}),
        ("pinChatMessage", {"chat_id": "c", "message_id": "m"}),
        ("exportChatInviteLink", {"chat_id": "c"}),
        ("createGroup", {"title": "Group"}),
        ("leaveChat", {"chat_id": "c"}),
    ]


def test_bot_identity_and_webhook_helpers_use_api_proxy():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"method": method}

    bot.api_call = api_call

    async def run():
        await bot.get_bot_username()
        await bot.get_bot_description()
        await bot.get_avatar_me(size="small")
        await bot.update_webhook(url="https://example.test/hook")
        await bot.set_webhook(url="https://example.test/hook", endpoint_type="ReceiveInlineMessage")
        await bot.update_bot_endpoint(url="https://example.test/hook", type="GetSelectionItem")

    asyncio.run(run())
    assert calls == [
        ("getBotUsername", {}),
        ("getBotDescription", {}),
        ("getAvatarMe", {"size": "small"}),
        ("updateBotEndpoints", {"url": "https://example.test/hook", "type": "ReceiveUpdate"}),
        ("updateBotEndpoints", {"url": "https://example.test/hook", "type": "ReceiveInlineMessage"}),
        ("updateBotEndpoints", {"url": "https://example.test/hook", "type": "GetSelectionItem"}),
    ]


def test_chat_member_helpers_match_rubka_positional_signatures_and_endpoints():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"method": method, "params": params}

    bot.api_call = api_call

    async def run():
        await bot.get_chat_members("chat-1", "member-2")
        await bot.get_chat_members("chat-1")
        await bot.get_chat_member_count("chat-1")
        await bot.get_chat_admins("chat-1")
        await bot.get_admin_chat("chat-1")
        await bot.get_chat_member("chat-1", "user-1")

    asyncio.run(run())
    assert calls == [
        ("getChatMembers", {"chat_id": "chat-1", "start_id": "member-2"}),
        ("getChatMembers", {"chat_id": "chat-1", "start_id": ""}),
        ("getChatMemberCount", {"chat_id": "chat-1"}),
        ("getChatAdmins", {"chat_id": "chat-1"}),
        ("getChatAdministrators", {"chat_id": "chat-1"}),
        ("getChatMember", {"chat_id": "chat-1", "user_id": "user-1"}),
    ]


def test_chat_member_mutation_helpers_match_rubka_positional_signatures():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"method": method, "params": params}

    bot.api_call = api_call

    async def run():
        await bot.add_member_chat("chat-1", ["user-1", "user-2"])
        await bot.restrict_chat_member("chat-1", "user-1", 123456)
        await bot.restrict_chat_member("chat-1", "user-2")
        await bot.promote_chat_member("chat-1", "user-1", {"change_info": True})
        await bot.demote_chat_member("chat-1", "user-1")

    asyncio.run(run())
    assert calls == [
        ("addChatMembers", {"chat_id": "chat-1", "user_id": ["user-1", "user-2"]}),
        ("restrictChatMember", {"chat_id": "chat-1", "user_id": "user-1", "until_date": 123456}),
        ("restrictChatMember", {"chat_id": "chat-1", "user_id": "user-2", "until_date": 0}),
        ("promoteChatMember", {"chat_id": "chat-1", "user_id": "user-1", "rights": {"change_info": True}}),
        ("promoteChatMember", {"chat_id": "chat-1", "user_id": "user-1", "rights": {}}),
    ]


def test_chat_settings_pin_invite_and_creation_methods_match_rubka():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"method": method, "params": params}

    bot.api_call = api_call

    async def run():
        await bot.set_chat_title("c", "Title")
        await bot.set_chat_description("c", "Description")
        await bot.set_chat_photo("c", "file-1")
        await bot.remove_chat_photo("c")
        await bot.pin_chat_message("c", "m")
        await bot.unpin_chat_message("c")
        await bot.unpin_chat_message("c", "m")
        await bot.export_chat_invite_link("c")
        await bot.revoke_chat_invite_link("c", "https://invite.test/x")
        await bot.create_group("Group", ["u1", "u2"])
        await bot.create_channel("Channel")
        await bot.create_channel("Channel", "About")
        await bot.leave_chat("c")

    asyncio.run(run())
    assert calls == [
        ("editChatTitle", {"chat_id": "c", "title": "Title"}),
        ("editChatDescription", {"chat_id": "c", "description": "Description"}),
        ("editChatPhoto", {"chat_id": "c", "file_id": "file-1"}),
        ("editChatPhoto", {"chat_id": "c", "file_id": "Remove"}),
        ("pinChatMessage", {"chat_id": "c", "message_id": "m"}),
        ("unpinChatMessage", {"chat_id": "c", "message_id": ""}),
        ("unpinChatMessage", {"chat_id": "c", "message_id": "m"}),
        ("exportChatInviteLink", {"chat_id": "c"}),
        ("revokeChatInviteLink", {"chat_id": "c", "invite_link": "https://invite.test/x"}),
        ("createGroup", {"title": "Group", "user_ids": ["u1", "u2"]}),
        ("createChannel", {"title": "Channel", "description": ""}),
        ("createChannel", {"title": "Channel", "description": "About"}),
        ("leaveChat", {"chat_id": "c"}),
    ]


def test_media_shortcuts_preserve_rubka_file_id_and_caption_arguments():
    bot = Webot("test-token")
    calls = []

    async def send_media(chat_id, path=None, **kwargs):
        calls.append((chat_id, path, kwargs))
        return {"ok": True}

    bot.send_media = send_media

    async def run():
        await bot.send_photo("c", photo="photo.jpg", caption="Photo caption", file_name="p.jpg")
        await bot.send_photo("c", file_id="photo-id", caption="Existing photo")
        await bot.send_photo("c", path="alias.jpg")
        await bot.send_video("c", "video.mp4", text="Video caption", file_name="v.mp4")
        await bot.send_video("c", file_id="video-id", text="Existing video")
        await bot.send_document("c", file_id="doc-id", text="Document")
        await bot.send_music("c", file_id="music-id")
        await bot.send_voice("c", file_id="voice-id")

    asyncio.run(run())
    assert calls == [
        ("c", "photo.jpg", {"file_id": None, "media_type": "Image", "file_name": "p.jpg", "text": "Photo caption"}),
        ("c", None, {"file_id": "photo-id", "media_type": "Image", "file_name": None, "text": "Existing photo"}),
        ("c", "alias.jpg", {"file_id": None, "media_type": "Image", "file_name": None}),
        ("c", "video.mp4", {"file_id": None, "media_type": "Video", "text": "Video caption", "file_name": "v.mp4"}),
        ("c", None, {"file_id": "video-id", "media_type": "Video", "text": "Existing video", "file_name": None}),
        ("c", None, {"file_id": "doc-id", "media_type": "File", "text": "Document", "file_name": None}),
        ("c", None, {"file_id": "music-id", "media_type": "Music", "text": None, "file_name": None}),
        ("c", None, {"file_id": "voice-id", "media_type": "Voice", "text": None, "file_name": None}),
    ]


def test_bot_membership_and_permission_helpers():
    bot = Webot("test-token")

    async def get_chat_member(*, chat_id, user_id):
        status = {"joined": "Member", "admin": "Admin", "owner": "Owner"}.get(chat_id)
        member = {"user_id": user_id, "status": status} if status else {}
        return {"data": {"chat_member": member}}

    bot.get_chat_member = get_chat_member

    async def run():
        assert await bot.is_joined("joined", "u") is True
        assert await bot.check_join("missing", "u") is False
        assert await bot.member_is_joined("joined", "u") is True
        assert await bot.member_is_admin("admin", "u") is True
        assert await bot.member_is_owner("owner", "u") is True

    asyncio.run(run())


def test_quiz_close_poll_and_translation_helpers():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"ok": True}

    bot.api_call = api_call

    async def run():
        await bot.send_quiz("chat", "Question?", ["A", "B"], 1, hint="Why")
        await bot.close_poll("chat", "poll-message")
        await bot.translate_message(message_id="m1", target_language="en")

    asyncio.run(run())
    assert calls == [
        ("sendPoll", {
            "chat_id": "chat", "question": "Question?", "options": ["A", "B"],
            "type": "Quiz", "correct_option_index": 1, "hint": "Why",
        }),
        ("closePoll", {"chat_id": "chat", "message_id": "poll-message"}),
        ("translateMessage", {"message_id": "m1", "target_language": "en"}),
    ]


def test_send_quiz_rejects_invalid_correct_option_index():
    bot = Webot("test-token")
    try:
        asyncio.run(bot.send_quiz("chat", "Q", ["A"], 2))
    except ValueError as exc:
        assert "outside the options list" in str(exc)
    else:
        raise AssertionError("invalid quiz answer index must be rejected")


def test_send_button_helpers_build_inline_keypads():
    bot = Webot("test-token")
    calls = []

    async def send_message(chat_id, text, **options):
        calls.append((chat_id, text, options))
        return {"ok": True}

    bot.send_message = send_message

    async def run():
        await bot.send_button_join(
            "chat", "Join our channel", "Join", "@news", ask_join=True
        )
        await bot.send_button_link(
            "chat", "Visit our site", "Open", "https://example.com"
        )

    asyncio.run(run())
    assert calls[0][2]["inline_keypad"]["rows"][0]["buttons"][0]["button_link"]["type"] == "joinchannel"
    assert calls[1][2]["inline_keypad"]["rows"][0]["buttons"][0]["button_link"] == {
        "type": "url", "link_url": "https://example.com"
    }

def test_webot_membership_helpers_reject_inactive_and_unknown_statuses():
    bot = Webot("test-token")
    members = {
        "member": {"status": "Member"},
        "admin": {"status": "Administrator"},
        "owner": {"status": "Creator"},
        "left": {"status": "Left"},
        "banned": {"status": "Banned"},
        "unknown": {"role": "guest"},
        "explicit": {"is_member": True},
    }

    async def get_chat_member(*, chat_id, user_id):
        assert user_id == "user-1"
        return {"data": {"chat_member": members.get(chat_id, {})}}

    bot.get_chat_member = get_chat_member

    async def run():
        assert await bot.is_joined("member", "user-1")
        assert await bot.is_joined("admin", "user-1")
        assert await bot.is_joined("owner", "user-1")
        assert await bot.is_joined("explicit", "user-1")
        assert not await bot.is_joined("left", "user-1")
        assert not await bot.is_joined("banned", "user-1")
        assert not await bot.is_joined("unknown", "user-1")
        assert await bot.member_is_admin("admin", "user-1")
        assert not await bot.member_is_admin("member", "user-1")
        assert await bot.member_is_owner("owner", "user-1")
        assert not await bot.member_is_owner("admin", "user-1")

    asyncio.run(run())




def test_set_commands_uses_official_bot_commands_parameter():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"ok": True}

    bot.api_call = api_call
    commands = [{"command": "start", "description": "Start"}]
    assert asyncio.run(bot.set_commands(commands)) == {"ok": True}
    assert calls == [("setCommands", {"bot_commands": commands})]


def test_edit_chat_keypad_uses_official_new_and_remove_enum():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"ok": True}

    bot.api_call = api_call
    keypad = {"rows": [{"buttons": []}]}

    async def run():
        await bot.edit_chat_keypad("chat-1", keypad)
        await bot.remove_keypad("chat-1")

    asyncio.run(run())
    assert calls == [
        ("editChatKeypad", {
            "chat_id": "chat-1",
            "chat_keypad_type": "New",
            "chat_keypad": keypad,
        }),
        ("editChatKeypad", {
            "chat_id": "chat-1",
            "chat_keypad_type": "Remove",
        }),
    ]


def test_edit_chat_keypad_rejects_invalid_enum_and_payload_combinations():
    bot = Webot("test-token")
    keypad = {"rows": []}

    async def run():
        for args, kwargs in (
            (("chat-1", None), {"chat_keypad_type": "New"}),
            (("chat-1", keypad), {"chat_keypad_type": "Remove"}),
            (("chat-1", keypad), {"chat_keypad_type": "Invalid"}),
        ):
            try:
                await bot.edit_chat_keypad(*args, **kwargs)
            except ValueError:
                pass
            else:
                raise AssertionError("invalid keypad contract must be rejected")

    asyncio.run(run())


def test_send_media_does_not_send_upload_type_to_send_file():
    bot = Webot("test-token")
    calls = []

    async def request_send_file(media_type):
        assert media_type == "Image"
        return {"data": {"upload_url": "https://upload.example/file"}}

    async def upload_media_file(*args, **kwargs):
        return {"data": {"file_id": "file-1"}}

    async def send_file(chat_id, file_id, **params):
        calls.append((chat_id, file_id, params))
        return {"ok": True}

    bot.request_send_file = request_send_file
    bot.upload_media_file = upload_media_file
    bot.send_file = send_file

    result = asyncio.run(bot.send_media(
        "chat-1", "image.png", media_type="Image", text="caption"
    ))
    assert result == {"ok": True}
    assert calls == [("chat-1", "file-1", {"text": "caption"})]



def test_send_location_serializes_coordinates_as_official_strings():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"ok": True}

    bot.api_call = api_call

    async def run():
        await bot.send_location("chat-1", 35.7, 51.4)
        await bot.send_location("chat-1", "35.700", "51.400")

    asyncio.run(run())
    assert calls == [
        ("sendLocation", {
            "chat_id": "chat-1", "latitude": "35.7", "longitude": "51.4",
        }),
        ("sendLocation", {
            "chat_id": "chat-1", "latitude": "35.700", "longitude": "51.400",
        }),
    ]


def test_send_location_rubka_positional_options_are_forwarded():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"ok": True}

    bot.api_call = api_call

    async def run():
        await bot.send_location(
            "chat-1", 35.7, 51.4, True, {"rows": []}, "message-1", "New"
        )

    asyncio.run(run())
    assert calls == [("sendLocation", {
        "chat_id": "chat-1", "latitude": "35.7", "longitude": "51.4",
        "disable_notification": True, "inline_keypad": {"rows": []},
        "reply_to_message_id": "message-1", "chat_keypad_type": "New",
    })]


def test_send_contact_rubka_positional_options_are_forwarded():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"ok": True}

    bot.api_call = api_call

    async def run():
        await bot.send_contact(
            "chat-1", "Ada", "Lovelace", "+10000000000",
            {"rows": []}, {"buttons": []}, "New",
        )

    asyncio.run(run())
    assert calls == [("sendContact", {
        "chat_id": "chat-1", "first_name": "Ada", "last_name": "Lovelace",
        "phone_number": "+10000000000", "inline_keypad": {"rows": []},
        "chat_keypad": {"buttons": []}, "chat_keypad_type": "New",
    })]


def test_forward_message_accepts_rubka_positional_notification_flag():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"ok": True}

    bot.api_call = api_call

    async def run():
        await bot.forward_message("from", "message", "to", True)

    asyncio.run(run())
    assert calls == [("forwardMessage", {
        "from_chat_id": "from", "message_id": "message",
        "to_chat_id": "to", "disable_notification": True,
    })]


def test_send_location_rejects_invalid_coordinates():
    bot = Webot("test-token")

    async def run():
        for latitude, longitude in (
            (True, 1), (91, 0), (0, 181), ("nan", 0), ("north", 0),
        ):
            try:
                await bot.send_location("chat-1", latitude, longitude)
            except ValueError:
                pass
            else:
                raise AssertionError("invalid coordinates must be rejected")

    asyncio.run(run())


def test_update_bot_endpoints_validates_official_endpoint_types():
    bot = Webot("test-token")

    async def run():
        for url, endpoint_type in (
            ("http://example.test/hook", "ReceiveUpdate"),
            ("https://example.test/hook", "Webhook"),
        ):
            try:
                await bot.update_bot_endpoints(url, endpoint_type)
            except ValueError:
                pass
            else:
                raise AssertionError("invalid endpoint contract must be rejected")

    asyncio.run(run())



def test_handler_registration_rejects_invalid_command_event_and_button_metadata():
    bot = Webot("test-token")
    for register in (
        lambda: bot.on_message(commands=[1]),
        lambda: bot.on_edited_message(commands=123),
        lambda: bot.on_callback(button_id=123),
        lambda: bot.on_inline_query(button_id=" "),
        lambda: bot.on_event(123),
        lambda: bot.on_event(["NewMessage", ""]),
    ):
        try:
            register()
        except (TypeError, ValueError):
            pass
        else:
            raise AssertionError("invalid handler metadata must be rejected")


def test_group_channel_and_member_helpers_route_through_native_api_proxy():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"method": method}

    bot.api_call = api_call
    cases = [
        ("get_chat_type", {"chat_id": "chat-1"}, "getChatType"),
        ("get_chat_members", {"chat_id": "chat-1", "start_id": "member-1"}, "getChatMembers"),
        ("get_chat_member_count", {"chat_id": "chat-1"}, "getChatMemberCount"),
        ("get_chat_admins", {"chat_id": "chat-1"}, "getChatAdmins"),
        ("get_admin_chat", {"chat_id": "chat-1"}, "getAdminChat"),
        ("get_chat_member", {"chat_id": "chat-1", "user_id": "user-1"}, "getChatMember"),
        ("get_admin_permissions", {"chat_id": "chat-1", "user_id": "user-1"}, "getAdminPermissions"),
        ("set_chat_title", {"chat_id": "chat-1", "title": "New title"}, "setChatTitle"),
        ("set_chat_description", {"chat_id": "chat-1", "description": "About"}, "setChatDescription"),
        ("set_chat_photo", {"chat_id": "chat-1", "file_id": "file-1"}, "setChatPhoto"),
        ("remove_chat_photo", {"chat_id": "chat-1"}, "removeChatPhoto"),
        ("add_member_chat", {"chat_id": "chat-1", "user_id": "user-1"}, "addMemberChat"),
        ("ban_chat_member", {"chat_id": "chat-1", "user_id": "user-1"}, "banChatMember"),
        ("unban_chat_member", {"chat_id": "chat-1", "user_id": "user-1"}, "unbanChatMember"),
        ("restrict_chat_member", {"chat_id": "chat-1", "user_id": "user-1"}, "restrictChatMember"),
        ("promote_chat_member", {"chat_id": "chat-1", "user_id": "user-1"}, "promoteChatMember"),
        ("demote_chat_member", {"chat_id": "chat-1", "user_id": "user-1"}, "demoteChatMember"),
        ("pin_chat_message", {"chat_id": "chat-1", "message_id": "message-1"}, "pinChatMessage"),
        ("unpin_chat_message", {"chat_id": "chat-1", "message_id": "message-1"}, "unpinChatMessage"),
        ("export_chat_invite_link", {"chat_id": "chat-1"}, "exportChatInviteLink"),
        ("revoke_chat_invite_link", {"chat_id": "chat-1", "link": "https://example.test/invite"}, "revokeChatInviteLink"),
        ("create_group", {"title": "Group"}, "createGroup"),
        ("create_channel", {"title": "Channel"}, "createChannel"),
        ("leave_chat", {"chat_id": "chat-1"}, "leaveChat"),
    ]

    async def run():
        for name, params, _expected_method in cases:
            result = await getattr(bot, name)(**params)
            assert result == {"method": _expected_method}

    asyncio.run(run())
    assert calls == [(method, params) for _name, params, method in cases]



def test_get_name_and_username_match_rubka_chat_response_helpers():
    bot = Webot("test-token")
    chats = {
        "user": {"chat_type": "User", "first_name": "Ada", "last_name": "Lovelace", "username": "ada"},
        "group": {"chat_type": "Group", "title": "Developers", "username": "devs"},
        "channel": {"chat_type": "Channel", "title": "News"},
        "unknown": {"chat_type": "Bot"},
        "empty": {},
        "null_username": {"chat_type": "User", "username": None},
    }

    async def get_chat(chat_id):
        return {"data": {"chat": chats[chat_id]}}

    bot.get_chat = get_chat

    async def run():
        assert await bot.get_name("user") == "Ada Lovelace"
        assert await bot.get_name("group") == "Developers"
        assert await bot.get_name("channel") == "News"
        assert await bot.get_name("unknown") == "null"
        assert await bot.get_name("empty") == "null"
        assert await bot.get_username("user") == "ada"
        assert await bot.get_username("group") == "devs"
        assert await bot.get_username("channel") == "None"
        assert await bot.get_username("empty") == "None"
        assert await bot.get_username("null_username") is None

    asyncio.run(run())


def test_send_bulk_message_matches_rubka_result_mapping_and_error_isolation():
    bot = Webot("test-token")
    calls = []

    async def send_message(chat_id, text, **options):
        calls.append((chat_id, text, options))
        if chat_id == "bad":
            raise RuntimeError("delivery failed")
        return {"chat_id": chat_id, "text": text}

    bot.send_message = send_message

    async def run():
        result = await bot.send_bulk_message(
            ["one", "bad", "two"], "hello", 2, 0, False, disable_notification=True
        )
        assert result == {
            "one": {"chat_id": "one", "text": "hello"},
            "bad": None,
            "two": {"chat_id": "two", "text": "hello"},
        }
        assert await bot.send_bulk_message([], "hello") == {}

    asyncio.run(run())
    assert calls == [
        ("one", "hello", {"disable_notification": True}),
        ("bad", "hello", {"disable_notification": True}),
        ("two", "hello", {"disable_notification": True}),
    ]


def test_send_bulk_message_rejects_non_boolean_log_errors():
    bot = Webot("test-token")

    async def run():
        try:
            await bot.send_bulk_message(["chat-1"], "hello", log_errors=1)
        except TypeError as exc:
            assert "log_errors" in str(exc)
        else:
            raise AssertionError("log_errors must be a boolean")

    asyncio.run(run())


def test_get_name_preserves_rubka_fallback_when_get_chat_fails():
    bot = Webot("test-token")

    async def broken_get_chat(_chat_id):
        raise RuntimeError("transport failed")

    bot.get_chat = broken_get_chat
    assert asyncio.run(bot.get_name("chat-1")) == "null"


def test_get_name_and_username_validate_chat_id():
    bot = Webot("test-token")

    async def run():
        for method in (bot.get_name, bot.get_username):
            try:
                await method(" ")
            except ValueError as exc:
                assert "chat_id" in str(exc)
            else:
                raise AssertionError("blank chat IDs must be rejected")

    asyncio.run(run())

def test_single_and_bulk_ban_member_helpers_use_documented_endpoints():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"method": method, **params}

    bot.api_call = api_call

    async def run():
        assert await bot.ban_chat_member(
            "chat-1", "single-ban"
        ) == {
            "method": "banChatMember",
            "chat_id": "chat-1",
            "user_id": "single-ban",
        }
        assert await bot.unban_chat_member(
            "chat-1", "single-unban"
        ) == {
            "method": "unbanChatMember",
            "chat_id": "chat-1",
            "user_id": "single-unban",
        }
        assert await bot.ban_members_chat(
            "chat-1", ["user-1", "user-2"]
        ) == [
            {"method": "banChatMember", "chat_id": "chat-1", "user_id": "user-1"},
            {"method": "banChatMember", "chat_id": "chat-1", "user_id": "user-2"},
        ]
        assert await bot.unban_chat_members(
            "chat-1", ["user-3", "user-4"]
        ) == [
            {"method": "unbanChatMember", "chat_id": "chat-1", "user_id": "user-3"},
            {"method": "unbanChatMember", "chat_id": "chat-1", "user_id": "user-4"},
        ]
        assert await bot.ban_members_chat("chat-1", []) == []
        assert await bot.unban_chat_members("chat-1", []) == []

    asyncio.run(run())
    assert calls == [
        ("banChatMember", {"chat_id": "chat-1", "user_id": "single-ban"}),
        ("unbanChatMember", {"chat_id": "chat-1", "user_id": "single-unban"}),
        ("banChatMember", {"chat_id": "chat-1", "user_id": "user-1"}),
        ("banChatMember", {"chat_id": "chat-1", "user_id": "user-2"}),
        ("unbanChatMember", {"chat_id": "chat-1", "user_id": "user-3"}),
        ("unbanChatMember", {"chat_id": "chat-1", "user_id": "user-4"}),
    ]



def test_bulk_member_actions_respect_request_limit_and_preserve_order():
    bot = Webot("test-token", max_concurrent_requests=2)
    active = 0
    peak = 0
    completed = []

    async def fake_ban(chat_id, user_id):
        nonlocal active, peak
        assert chat_id == "chat-1"
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0)
        completed.append(user_id)
        active -= 1
        return {"user_id": user_id}

    bot.ban_chat_member = fake_ban
    result = asyncio.run(
        bot.ban_members_chat(
            "chat-1", ["u1", "u2", "u3", "u4", "u5"]
        )
    )

    assert peak <= 2
    assert completed == ["u1", "u2", "u3", "u4", "u5"]
    assert result == [{"user_id": user_id} for user_id in completed]


def test_bulk_member_actions_validate_chat_and_user_ids():
    bot = Webot("test-token")

    async def run():
        for chat_id, user_ids, error in (
            (" ", ["u1"], ValueError),
            ("chat-1", "u1", TypeError),
            ("chat-1", ["u1", ""], ValueError),
            ("chat-1", ["u1", None], ValueError),
        ):
            try:
                await bot.ban_members_chat(chat_id, user_ids)
            except error:
                pass
            else:
                raise AssertionError("invalid bulk member arguments must fail")

    asyncio.run(run())


def test_send_message_parses_markdown_by_default_and_sends_metadata():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"ok": True}

    bot.api_call = api_call
    asyncio.run(bot.send_message("chat-1", "**Hello** 😀"))
    assert calls == [("sendMessage", {
        "chat_id": "chat-1", "text": "Hello 😀",
        "metadata": {"meta_data_parts": [
            {"type": "Bold", "from_index": 0, "length": 5},
        ]},
    })]


def test_send_message_allows_disabling_parse_mode_and_explicit_metadata():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"ok": True}

    bot.api_call = api_call
    asyncio.run(bot.send_message("chat-1", "**literal**", parse_mode=None))
    asyncio.run(bot.send_message("chat-1", "plain", meta_data={"meta_data_parts": []}))
    assert calls == [
        ("sendMessage", {"chat_id": "chat-1", "text": "**literal**"}),
        ("sendMessage", {"chat_id": "chat-1", "text": "plain"}),
    ]


def test_edit_message_text_uses_same_markdown_metadata_pipeline():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"ok": True}

    bot.api_call = api_call
    asyncio.run(bot.edit_message_text("chat-1", "msg-1", "__Edited__"))
    assert calls == [("editMessageText", {
        "chat_id": "chat-1", "message_id": "msg-1", "text": "Edited",
        "metadata": {"meta_data_parts": [
            {"type": "Italic", "from_index": 0, "length": 6},
        ]},
    })]


def test_delete_bulk_message_is_bounded_and_preserves_input_order_and_errors():
    bot = Webot("test-token", max_concurrent_requests=2)
    calls = []

    async def delete_message(chat_id, message_id):
        calls.append((chat_id, message_id))
        if message_id == "bad":
            raise RuntimeError("delete failed")
        return {"message_id": message_id}

    bot.delete_message = delete_message
    results = asyncio.run(bot.delete_bulk_message(
        "chat-1", ["m1", "bad", "m2"], concurrency=2
    ))
    assert [r["message_id"] if isinstance(r, dict) else str(r) for r in results] == [
        "m1", "delete failed", "m2"
    ]
    assert calls == [("chat-1", "m1"), ("chat-1", "bad"), ("chat-1", "m2")]


def test_edit_bulk_message_returns_gather_style_results_and_formats_text():
    bot = Webot("test-token", max_concurrent_requests=2)
    calls = []

    async def edit_message_text(chat_id, message_id, text):
        calls.append((chat_id, message_id, text))
        if message_id == "bad":
            raise RuntimeError("edit failed")
        return {"message_id": message_id, "text": text}

    bot.edit_message_text = edit_message_text
    results = asyncio.run(bot.edit_bulk_message(
        "chat-1", {"m1": "one", "bad": "two", "m2": "three"}, concurrency=2
    ))
    assert results[0] == {"message_id": "m1", "text": "one"}
    assert isinstance(results[1], RuntimeError)
    assert results[2] == {"message_id": "m2", "text": "three"}
    assert calls == [
        ("chat-1", "m1", "one"), ("chat-1", "bad", "two"),
        ("chat-1", "m2", "three"),
    ]


def test_edit_bulk_message_rejects_invalid_mapping_entries():
    bot = Webot("test-token")
    with pytest.raises(ValueError):
        asyncio.run(bot.edit_bulk_message("chat-1", {"": "text"}))
    with pytest.raises(TypeError):
        asyncio.run(bot.edit_bulk_message("chat-1", {"m1": 123}))



def test_delete_message_rejects_empty_identifiers_before_api_call():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"ok": True}

    bot.api_call = api_call

    async def run():
        for chat_id, message_id in [
            ("", "message-1"),
            ("chat-1", ""),
            ("   ", "message-1"),
            ("chat-1", "   "),
            (None, "message-1"),
            ("chat-1", None),
        ]:
            try:
                await bot.delete_message(chat_id, message_id)
            except ValueError:
                pass
            else:
                raise AssertionError("invalid identifiers must be rejected")

        result = await bot.delete_message("chat-1", "message-1")
        assert result == {"ok": True}

    asyncio.run(run())
    assert calls == [("deleteMessage", {"chat_id": "chat-1", "message_id": "message-1"})]



def test_get_file_validates_id_and_preserves_metadata_response():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"data": {"download_url": "https://files.example.test/file.bin"}}

    bot.api_call = api_call

    async def run():
        for invalid in ("", "   ", None, 123):
            try:
                await bot.get_file(invalid)
            except ValueError:
                pass
            else:
                raise AssertionError("invalid file_id must be rejected")

        metadata = await bot.get_file("file-1")
        assert metadata == {"data": {"download_url": "https://files.example.test/file.bin"}}
        assert await bot.get_url_file("file-1") == "https://files.example.test/file.bin"

    asyncio.run(run())
    assert calls == [
        ("getFile", {"file_id": "file-1"}),
        ("getFile", {"file_id": "file-1"}),
    ]


def test_get_file_rejects_non_object_provider_response():
    bot = Webot("test-token")

    async def api_call(method, **params):
        return ["not", "an", "object"]

    bot.api_call = api_call

    with pytest.raises(ProtocolError):
        asyncio.run(bot.get_file("file-1"))
