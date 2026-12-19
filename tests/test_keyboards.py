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


def test_inline_builder_supports_documented_button_families():
    builders = [
        (InlineBuilder.button_open_chat, "OpenChat"),
        (InlineBuilder.button_join_channel, "JoinChannel"),
        (InlineBuilder.button_url_link, "Link"),
        (InlineBuilder.button_payment, "Payment"),
        (InlineBuilder.button_calendar, "Calendar"),
        (InlineBuilder.button_number_picker, "NumberPicker"),
        (InlineBuilder.button_string_picker, "StringPicker"),
        (InlineBuilder.button_selection, "Selection"),
        (InlineBuilder.button_location, "Location"),
        (InlineBuilder.button_textbox, "Textbox"),
        (InlineBuilder.button_camera_image, "CameraImage"),
        (InlineBuilder.button_camera_video, "CameraVideo"),
        (InlineBuilder.button_gallery_image, "GalleryImage"),
        (InlineBuilder.button_gallery_video, "GalleryVideo"),
        (InlineBuilder.button_file, "File"),
        (InlineBuilder.button_audio, "Audio"),
        (InlineBuilder.button_record_audio, "RecordAudio"),
        (InlineBuilder.button_my_phone_number, "MyPhoneNumber"),
        (InlineBuilder.button_my_location, "MyLocation"),
        (InlineBuilder.button_barcode, "Barcode"),
    ]

    for index, (builder, expected_type) in enumerate(builders):
        button = builder(f"b{index}", f"Button {index}", api_option=index)
        assert button == {
            "id": f"b{index}",
            "type": expected_type,
            "button_text": f"Button {index}",
            "api_option": index,
        }


def test_inline_builder_aliases_and_custom_fields_are_preserved():
    link = InlineBuilder.button_link("site", "Open", url="https://example.com")
    selection = InlineBuilder.button_selection_items("choice", "Choose", min_select=1)

    assert link["type"] == "Link"
    assert link["url"] == "https://example.com"
    assert selection["type"] == "Selection"
    assert selection["min_select"] == 1
