import pytest

from webuka import Message, Webot


def test_message_exposes_rubka_context_aliases_and_poll_shortcuts():
    message = Message(None, {
        "type": "NewMessage",
        "chat_id": "private-chat",
        "chat_type": "User",
        "new_message": {
            "message_id": "m-1",
            "sender_id": "u-1",
            "text": "Hi @alice",
            "poll": {
                "question": "Choose",
                "options": ["A", "B"],
                "poll_status": {
                    "state": "Open",
                    "selection_index": 1,
                    "percent_vote_options": [40, 60],
                    "total_vote": 10,
                    "show_total_votes": True,
                },
            },
            "metadata": {
                "meta_data_parts": [
                    {"type": "MentionText", "from_index": 3, "length": 6},
                    {"type": "Link", "from_index": 10, "length": 4, "link_url": "https://example.com"},
                ]
            },
        },
    })

    assert message.object_guid == message.chat_id == "private-chat"
    assert message.author_guid == message.sender_id == "u-1"
    assert message.is_user and message.is_private
    assert message.has_any_media is message.has_media
    assert message.is_mention
    assert message.meta_parts[0]["type"] == "MentionText"
    assert message.meta_link_positions == [
        {"from": 10, "length": 4, "url": "https://example.com"}
    ]
    assert message.poll_question == "Choose"
    assert message.poll_options == ["A", "B"]
    assert message.poll_state == "Open"
    assert message.poll_selection_index == 1
    assert message.poll_percent_vote_options == [40, 60]
    assert message.poll_total_vote == 10
    assert message.poll_show_total_votes is True


def test_message_rubka_aliases_are_safe_for_missing_optional_data():
    message = Message(None, {
        "type": "NewMessage",
        "chat_id": "group-chat",
        "chat_type": "Group",
        "new_message": {"message_id": "m-2", "sender_id": "u-2", "text": "hello"},
    })
    assert message.object_guid == "group-chat"
    assert message.author_guid == "u-2"
    assert message.is_group and not message.is_user
    assert not message.is_live_location
    assert not message.has_any_media
    assert message.poll_data == {}
    assert message.poll_question == ""
    assert message.poll_options == []
    assert message.poll_status == {}
    assert message.poll_state is None
    assert message.poll_selection_index is None
    assert message.poll_percent_vote_options == []
    assert message.poll_total_vote is None
    assert message.poll_show_total_votes is None
    assert message.meta_parts == []
    assert message.meta_link_positions == []


def test_message_session_is_shared_per_chat_and_bounded_by_lru():
    bot = Webot("test-token", max_message_sessions=2, message_session_ttl=60)
    first = Message(bot, {"type": "NewMessage", "chat_id": "chat-a",
                          "new_message": {"message_id": "1", "text": "one"}})
    again = Message(bot, {"type": "NewMessage", "chat_id": "chat-a",
                          "new_message": {"message_id": "2", "text": "two"}})
    second = Message(bot, {"type": "NewMessage", "chat_id": "chat-b",
                           "new_message": {"message_id": "3", "text": "three"}})
    third = Message(bot, {"type": "NewMessage", "chat_id": "chat-c",
                          "new_message": {"message_id": "4", "text": "four"}})
    first.session["step"] = 2
    assert again.session["step"] == 2
    _ = second.session
    _ = third.session
    assert len(bot._message_sessions) == 2
    assert "chat-a" not in bot._message_sessions
    assert bot.clear_message_sessions("chat-c") == 1
    assert bot.clear_message_sessions() == 1
    assert bot.clear_message_sessions() == 0


def test_message_session_expires_after_inactivity():
    bot = Webot("test-token", message_session_ttl=60)
    message = Message(bot, {"type": "NewMessage", "chat_id": "chat-expire",
                            "new_message": {"message_id": "1", "text": "hello"}})
    message.session["step"] = "old"
    data, _ = bot._message_sessions["chat-expire"]
    bot._message_sessions["chat-expire"] = (data, 0.0)
    assert message.session == {}


def test_message_session_requires_webot_and_chat_id():
    message = Message(None, {"type": "NewMessage", "chat_id": "chat",
                             "new_message": {"message_id": "1", "text": "hello"}})
    try:
        _ = message.session
    except RuntimeError as error:
        assert "Webot" in str(error)
    else:
        raise AssertionError("message.session without Webot must fail")



def test_typed_update_accepts_official_update_envelope_and_preserves_metadata():
    from webuka import Update

    typed = Update.from_payload(Webot("test-token"), {
        "update_id": "delivery-7",
        "source": "webhook",
        "update": {
            "type": "NewMessage",
            "new_message": {
                "chat_id": "chat-7",
                "message_id": "message-7",
                "sender_id": "user-7",
                "text": "hello",
            },
        },
    })

    assert typed.type == "NewMessage"
    assert typed.chat_id == "chat-7"
    assert typed.message.text == "hello"
    assert typed.raw_data["update_id"] == "delivery-7"
    assert typed.raw_data["source"] == "webhook"


def test_typed_update_infers_receive_query_from_official_inline_envelope():
    from webuka import Update

    typed = Update.from_payload(Webot("test-token"), {
        "update_id": "callback-7",
        "inline_message": {
            "chat_id": "chat-7",
            "message_id": "message-7",
            "aux_data": {"button_id": "confirm"},
        },
    })

    assert typed.type == "ReceiveQuery"
    assert typed.chat_id == "chat-7"
    assert typed.inline_message.button_id == "confirm"
    assert typed.raw_data["update_id"] == "callback-7"



def test_message_uses_update_type_specific_payload_when_both_message_keys_exist():
    message = Message(Webot("test-token"), {
        "type": "UpdatedMessage",
        "new_message": {
            "chat_id": "wrong-chat",
            "message_id": "new-message",
            "text": "new payload",
        },
        "updated_message": {
            "chat_id": "edited-chat",
            "message_id": "edited-message",
            "text": "edited payload",
        },
    })

    assert message.chat_id == "edited-chat"
    assert message.message_id == "edited-message"
    assert message.text == "edited payload"


def test_typed_update_requires_payload_matching_its_exact_message_type():
    import pytest
    from webuka import ProtocolError, Update

    with pytest.raises(ProtocolError, match="UpdatedMessage"):
        Update.from_payload(Webot("test-token"), {
            "type": "UpdatedMessage",
            "new_message": {"message_id": "not-an-edit"},
        })



def test_typed_update_exposes_common_context_fields_for_generic_events():
    from webuka import Update

    typed = Update.from_payload(Webot("test-token"), {
        "type": "ChatMemberUpdated",
        "chat_id": "group-1",
        "chat_type": "Group",
        "sender_id": "user-1",
        "sender_type": "User",
        "message_id": "event-message-1",
        "text": "member joined",
        "time": "1700000000",
        "event_data": {"member": {"user_id": "user-1"}},
    })

    assert typed.is_event
    assert typed.context["event_data"]["member"]["user_id"] == "user-1"
    assert typed.chat_id == "group-1"
    assert typed.sender_id == "user-1"
    assert typed.message_id == "event-message-1"
    assert typed.chat_type == "Group"
    assert typed.sender_type == "User"
    assert typed.text == "member joined"
    assert typed.time == "1700000000"
    assert typed.event_data["member"]["user_id"] == "user-1"


def test_typed_update_context_uses_normalized_nested_message_for_common_fields():
    from webuka import Update

    typed = Update.from_payload(Webot("test-token"), {
        "type": "NewMessage",
        "chat_id": "outer-chat",
        "sender_id": "outer-user",
        "text": "outer text",
        "new_message": {
            "chat_id": "nested-chat",
            "sender_id": "nested-user",
            "message_id": "nested-message",
            "text": "nested text",
        },
    })

    assert typed.chat_id == "nested-chat"
    assert typed.sender_id == "nested-user"
    assert typed.message_id == "nested-message"
    assert typed.text == "nested text"



def test_generic_update_context_falls_back_to_event_data_fields():
    from webuka import Update

    typed = Update.from_payload(Webot("test-token"), {
        "type": "ChatMemberUpdated",
        "update_id": "event-9",
        "event_data": {
            "chat_id": "nested-group",
            "sender_id": "nested-user",
            "message_id": "nested-event-message",
            "chat_type": "Group",
            "sender_type": "User",
            "text": "member joined",
            "time": "1700000009",
            "member": {"user_id": "nested-user"},
        },
    })

    assert typed.chat_id == "nested-group"
    assert typed.sender_id == "nested-user"
    assert typed.message_id == "nested-event-message"
    assert typed.chat_type == "Group"
    assert typed.sender_type == "User"
    assert typed.text == "member joined"
    assert typed.time == "1700000009"
    assert typed.event_data["member"]["user_id"] == "nested-user"


def test_generic_update_envelope_values_override_event_data_fallbacks():
    from webuka import Update

    typed = Update.from_payload(Webot("test-token"), {
        "type": "ChatMemberUpdated",
        "chat_id": "outer-group",
        "sender_id": "outer-user",
        "event_data": {
            "chat_id": "nested-group",
            "sender_id": "nested-user",
        },
    })

    assert typed.chat_id == "outer-group"
    assert typed.sender_id == "outer-user"



def test_generic_update_exposes_event_specific_fields_as_attributes():
    from webuka import Update

    typed = Update.from_payload(Webot("test-token"), {
        "type": "ChatMemberUpdated",
        "chat_id": "group-1",
        "event_data": {
            "title": "Project room",
            "member": {"user_id": "user-7", "role": "member"},
            "permissions": {"can_send_messages": True},
        },
    })

    assert typed.title == "Project room"
    assert typed.member == {"user_id": "user-7", "role": "member"}
    assert typed.permissions == {"can_send_messages": True}
    assert typed.event_data["title"] == typed.title


def test_generic_update_unknown_attributes_raise_attribute_error():
    from webuka import Update

    typed = Update.from_payload(Webot("test-token"), {
        "type": "ChatUpdated",
        "event_data": {"title": "Updated"},
    })

    with pytest.raises(AttributeError, match="missing_field"):
        _ = typed.missing_field
