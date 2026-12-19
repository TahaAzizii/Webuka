from types import SimpleNamespace

import pytest

from webuka._native import evaluate_message_filter
from webuka import filters


def message(**overrides):
    values = {
        "text": "  /hello@sample_bot there",
        "sender_id": "user-1",
        "chat_id": "chat-1",
        "chat_type": "User",
        "is_private": True,
        "is_group": False,
        "is_channel": False,
        "has_file": False,
        "is_media": False,
        "is_sticker": False,
        "is_poll": False,
        "is_contact": False,
        "is_location": False,
        "is_reply": False,
        "is_forwarded": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_native_text_and_command_filters():
    item = message()
    assert filters.is_text(item)
    assert filters.is_command(item)
    assert filters.command("hello")(item)
    assert not filters.command("start")(item)


def test_native_contains_sender_chat_and_chat_type_filters():
    item = message(text="Hello Webuka")
    assert filters.contains("webuka")(item)
    assert filters.contains("Hello", case_sensitive=True)(item)
    assert filters.sender("user-1")(item)
    assert filters.chat("chat-1")(item)
    assert filters.chat_type("user")(item)


@pytest.mark.parametrize(
    ("filter_name", "attribute"),
    [
        ("private", "is_private"),
        ("group", "is_group"),
        ("channel", "is_channel"),
        ("has_file", "has_file"),
        ("is_media", "is_media"),
        ("is_sticker", "is_sticker"),
        ("is_poll", "is_poll"),
        ("is_contact", "is_contact"),
        ("is_location", "is_location"),
        ("is_reply", "is_reply"),
        ("is_forwarded", "is_forwarded"),
    ],
)
def test_native_boolean_filters(filter_name, attribute):
    item = message(**{attribute: True})
    assert getattr(filters, filter_name)(item)


def test_native_filter_rejects_unknown_kind():
    with pytest.raises(ValueError, match="unsupported native message filter"):
        evaluate_message_filter(message(), "unknown", [])


def test_native_filter_rejects_invalid_command_value_type():
    with pytest.raises(TypeError):
        filters.contains(42)

def test_regex_filter_uses_native_rust_engine():
    import re

    item = message(text="Hello\\nWebuka")
    assert filters.regex(r"^hello", re.IGNORECASE)(item)
    assert filters.regex(r"Webuka$")(item)
    assert filters.regex(r"Hello.*Webuka", re.DOTALL)(item)


def test_native_regex_rejects_unsupported_python_constructs_and_flags():
    import re

    with pytest.raises(ValueError, match="invalid native regex pattern"):
        filters.regex(r"(?=hello)hello")
    with pytest.raises(ValueError, match="supports IGNORECASE"):
        filters.regex("hello", re.ASCII)
