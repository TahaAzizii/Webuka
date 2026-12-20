from webuka import Message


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
    class FakeBot:
        max_message_sessions = 2
        message_session_ttl = 60.0

        def __init__(self):
            import time
            self._message_sessions = {}
            self._now = time.monotonic

        def _get_message_session(self, chat_id):
            now = self._now()
            for key, (_, expiry) in tuple(self._message_sessions.items()):
                if expiry <= now:
                    self._message_sessions.pop(key, None)
            current = self._message_sessions.pop(chat_id, None)
            data = current[0] if current is not None and current[1] > now else {}
            if len(self._message_sessions) >= self.max_message_sessions:
                self._message_sessions.pop(next(iter(self._message_sessions)), None)
            self._message_sessions[chat_id] = (data, now + self.message_session_ttl)
            return data

    bot = FakeBot()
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


def test_message_session_requires_webot_and_chat_id():
    message = Message(None, {"type": "NewMessage", "chat_id": "chat",
                             "new_message": {"message_id": "1", "text": "hello"}})
    try:
        _ = message.session
    except RuntimeError as error:
        assert "Webot" in str(error)
    else:
        raise AssertionError("message.session without Webot must fail")
