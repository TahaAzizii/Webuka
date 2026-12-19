from webuka import Message


class DummyBot:
    pass


def make_message(payload, update_type="NewMessage"):
    return Message(DummyBot(), {
        "type": update_type,
        "chat_id": "chat-1",
        "new_message": payload,
    })


def test_media_kind_predicates_cover_documented_message_types():
    cases = [
        ({"file": {"type": "Image"}}, "is_photo"),
        ({"file": {"file_type": "Video"}}, "is_video"),
        ({"file": {"type": "Music"}}, "is_music"),
        ({"file": {"type": "Voice"}}, "is_voice"),
        ({"file": {"type": "File"}}, "is_document"),
        ({"file": {"type": "Gif"}}, "is_gif"),
        ({"sticker": {"file_id": "sticker-1"}}, "is_sticker"),
    ]
    for payload, predicate in cases:
        message = make_message(payload)
        assert getattr(message, predicate), (payload, predicate)
        assert message.is_media
        assert message.has_media
        assert message.has_any_media


def test_media_predicates_accept_top_level_payload_variants():
    assert make_message({"image": {"file_id": "i"}}).is_photo
    assert make_message({"photo": {"file_id": "p"}}).is_photo
    assert make_message({"video": {"file_id": "v"}}).is_video
    assert make_message({"audio": {"file_id": "a"}}).is_audio
    assert make_message({"music": {"file_id": "m"}}).is_audio
    assert make_message({"voice": {"file_id": "v"}}).is_audio
    assert make_message({"gif": {"file_id": "g"}}).is_gif
    assert make_message({"mini_gif": {"file_id": "g"}}).is_gif
    assert not make_message({"text": "hello"}).is_media


def test_message_metadata_and_update_predicates():
    message = make_message({
        "text": "Visit https://example.com",
        "reply_to_message_id": 42,
        "forwarded_from": {"chat_id": "source"},
        "sender_type": "User",
        "metadata": {"text_link": []},
        "poll": {"question": "Q"},
        "location": {"latitude": 1, "longitude": 2},
        "live_location": {"latitude": 3, "longitude": 4},
        "contact_message": {"phone_number": "123"},
        "aux_data": {"button_id": "ok"},
    }, update_type="UpdatedMessage")
    assert message.has_link
    assert message.is_edited
    assert message.is_reply
    assert message.reply_to_message_id == "42"
    assert message.is_forwarded
    assert message.forwarded_from == {"chat_id": "source"}
    assert message.sender_type == "User"
    assert message.is_formatted
    assert message.metadata == {"text_link": []}
    assert message.is_poll and message.poll["question"] == "Q"
    assert message.is_location and message.location["latitude"] == 1
    assert message.is_live_location and message.live_location["latitude"] == 3
    assert message.is_contact and message.contact_message["phone_number"] == "123"
    assert message.has_buttons


def test_message_link_detection_does_not_match_plain_text():
    assert not make_message({"text": "hello world"}).has_link
    assert make_message({"text": "www.example.com"}).has_link
