from webuka import ChatKeypadBuilder, InlineBuilder


def test_inline_builder_serializes_simple_buttons():
    keyboard = (
        InlineBuilder()
        .row(
            InlineBuilder.button_simple("about", "About"),
            InlineBuilder.button_simple("help", "Help"),
        )
        .build()
    )
    assert keyboard == {
        "rows": [{
            "buttons": [
                {"id": "about", "type": "Simple", "button_text": "About"},
                {"id": "help", "type": "Simple", "button_text": "Help"},
            ]
        }]
    }


def test_chat_keypad_builder_options():
    keyboard = (
        ChatKeypadBuilder()
        .row(ChatKeypadBuilder.button("profile", "Profile"))
        .build(resize_keyboard=False, on_time_keyboard=True)
    )
    assert keyboard["resize_keyboard"] is False
    assert keyboard["on_time_keyboard"] is True
    assert keyboard["rows"][0]["buttons"][0]["id"] == "profile"


def test_empty_keyboard_and_invalid_button_are_rejected():
    import pytest
    with pytest.raises(ValueError, match="empty inline keyboard"):
        InlineBuilder().build()
    with pytest.raises(ValueError, match="button id"):
        InlineBuilder.button_simple("", "Invalid")
