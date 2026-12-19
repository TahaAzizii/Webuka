import asyncio

from webuka import Bot, Webot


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

    async def edit_chat_keypad(chat_id, keypad):
        calls.append(("chat", chat_id, keypad))
        return {"ok": True}

    async def edit_message_keypad(chat_id, message_id, keypad):
        calls.append(("inline", chat_id, message_id, keypad))
        return {"ok": True}

    bot.edit_chat_keypad = edit_chat_keypad
    bot.edit_message_keypad = edit_message_keypad

    assert asyncio.run(bot.remove_keypad("chat-1")) == {"ok": True}
    assert asyncio.run(bot.edit_inline_keypad("chat-1", "m-1", {"rows": []})) == {"ok": True}
    assert calls == [
        ("chat", "chat-1", None),
        ("inline", "chat-1", "m-1", {"rows": []}),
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
        ("getChatInfo", {"chat_id": "c"}),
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
        await bot.update_bot_endpoint(url="https://example.test/hook", type="ReceiveQuery")

    asyncio.run(run())
    assert calls == [
        ("getBotUsername", {}),
        ("getBotDescription", {}),
        ("getAvatarMe", {"size": "small"}),
        ("updateBotEndpoints", {"url": "https://example.test/hook", "type": "ReceiveUpdate"}),
        ("updateBotEndpoints", {"url": "https://example.test/hook", "type": "ReceiveInlineMessage"}),
        ("updateBotEndpoints", {"url": "https://example.test/hook", "type": "ReceiveQuery"}),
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


def test_set_commands_uses_official_bot_commands_parameter():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"status": "OK"}

    bot.api_call = api_call
    commands = [{"command": "start", "description": "Start"}]
    assert asyncio.run(bot.set_commands(commands)) == {"status": "OK"}
    assert calls == [("setCommands", {"bot_commands": commands})]


def test_chat_keypad_edit_and_remove_use_documented_payloads():
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"status": "OK"}

    bot.api_call = api_call
    keypad = {"rows": [{"buttons": [{"id": "a", "type": "Simple", "button_text": "A"}]}]}

    async def run():
        await bot.edit_chat_keypad("chat-1", keypad)
        await bot.remove_keypad("chat-1")

    asyncio.run(run())
    assert calls == [
        ("editChatKeypad", {"chat_id": "chat-1", "chat_keypad_type": "New", "chat_keypad": keypad}),
        ("editChatKeypad", {"chat_id": "chat-1", "chat_keypad_type": "Remove"}),
    ]


def test_singular_webhook_alias_rejects_missing_endpoint_type():
    bot = Webot("test-token")
    try:
        asyncio.run(bot.update_bot_endpoint(url="https://example.test/hook"))
    except TypeError as exc:
        assert "endpoint_type" in str(exc)
    else:
        raise AssertionError("endpoint type must be explicit for update_bot_endpoint")


def test_sync_bot_preserves_corrected_api_payloads():
    bot = Bot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"status": "OK"}

    bot._webot.api_call = api_call
    commands = [{"command": "start", "description": "Start"}]
    keypad = {"rows": []}
    try:
        assert bot.set_commands(commands) == {"status": "OK"}
        assert bot.update_webhook("https://example.test/hook") == {"status": "OK"}
        assert bot.edit_chat_keypad("chat-1", keypad) == {"status": "OK"}
        assert bot.remove_keypad("chat-1") == {"status": "OK"}
    finally:
        bot.close()

    assert calls == [
        ("setCommands", {"bot_commands": commands}),
        ("updateBotEndpoints", {
            "url": "https://example.test/hook",
            "type": "ReceiveUpdate",
        }),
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
