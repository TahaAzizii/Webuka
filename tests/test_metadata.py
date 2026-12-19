import pytest

from webuka import MessageMetadataBuilder


def test_metadata_builder_converts_python_indexes_to_utf16_units():
    metadata = MessageMetadataBuilder("A😀BC").bold(1, 2).build()
    assert metadata == {
        "meta_data_parts": [{"type": "Bold", "from_index": 1, "length": 2}]
    }


def test_metadata_builder_supports_all_documented_types_and_special_fields():
    builder = MessageMetadataBuilder("bold italic mono underline strike spoiler link mention pre quote")
    builder.bold(0, 4).italic(5, 11).mono(12, 16).underline(17, 26)
    builder.strike(27, 33).spoiler(34, 41).link(42, 46, "https://example.com")
    builder.mention(47, 54, "user-1").pre(55, 58).quote(59, 64)
    parts = builder.build()["meta_data_parts"]
    assert [part["type"] for part in parts] == [
        "Bold", "Italic", "Mono", "Underline", "Strike",
        "Spoiler", "Link", "MentionText", "Pre", "Quote",
    ]
    assert parts[6]["link_url"] == "https://example.com"
    assert parts[7]["mention_text_user_id"] == "user-1"


@pytest.mark.parametrize("start,end", [(-1, 1), (0, 0), (2, 1), (0, 99)])
def test_metadata_builder_rejects_invalid_ranges(start, end):
    with pytest.raises(ValueError, match="metadata range"):
        MessageMetadataBuilder("hello").bold(start, end)


def test_metadata_builder_rejects_bool_indexes_and_unknown_types():
    with pytest.raises(TypeError, match="start"):
        MessageMetadataBuilder("hello").bold(True, 2)
    with pytest.raises(ValueError, match="unsupported metadata type"):
        MessageMetadataBuilder("hello").add("Unknown", 0, 1)


def test_metadata_builder_requires_type_specific_fields():
    with pytest.raises(ValueError, match="link_url"):
        MessageMetadataBuilder("hello").link(0, 2, " ")
    with pytest.raises(ValueError, match="mention_text_user_id"):
        MessageMetadataBuilder("hello").mention(0, 2, " ")
    with pytest.raises(ValueError, match="extra metadata"):
        MessageMetadataBuilder("hello").add("Bold", 0, 2, link_url="https://example.com")


def test_metadata_builder_caps_parts_and_build_returns_independent_data():
    builder = MessageMetadataBuilder("x")
    for _ in range(30):
        builder.bold(0, 1)
    first = builder.build()
    first["meta_data_parts"][0]["type"] = "changed"
    assert builder.build()["meta_data_parts"][0]["type"] == "Bold"
    with pytest.raises(ValueError, match="at most 30"):
        builder.bold(0, 1)


def test_metadata_builder_rejects_unpaired_surrogates():
    with pytest.raises(ValueError, match="invalid Unicode"):
        MessageMetadataBuilder("\ud800").bold(0, 1)



def test_metadata_payload_can_be_passed_to_send_message():
    from webuka import Webot
    import asyncio

    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"status": "OK", "data": {"message_id": "m1"}}

    bot.api_call = api_call
    metadata = MessageMetadataBuilder("Hello 😀").bold(0, 5).build()
    result = asyncio.run(bot.send_message("chat-1", "Hello 😀", metadata=metadata))

    assert result["status"] == "OK"
    assert calls == [("sendMessage", {
        "chat_id": "chat-1",
        "text": "Hello 😀",
        "metadata": {"meta_data_parts": [{"type": "Bold", "from_index": 0, "length": 5}]},
    })]
