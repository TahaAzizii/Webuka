import pytest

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


def test_chat_keypad_builder_options_and_custom_type():
    keyboard = (
        ChatKeypadBuilder()
        .row(
            ChatKeypadBuilder.button("profile", "Profile"),
            ChatKeypadBuilder.button("photo", "Photo", type="CameraImage"),
        )
        .build(resize_keyboard=False, on_time_keyboard=True)
    )
    assert keyboard["resize_keyboard"] is False
    assert keyboard["on_time_keyboard"] is True
    assert keyboard["rows"][0]["buttons"][1]["type"] == "CameraImage"


def test_empty_keyboard_and_invalid_button_are_rejected():
    with pytest.raises(ValueError, match="empty inline keyboard"):
        InlineBuilder().build()
    with pytest.raises(ValueError, match="button id"):
        InlineBuilder.button_simple("", "Invalid")
    with pytest.raises(ValueError, match="at least one button"):
        InlineBuilder().row()


def test_inline_simple_typed_button_families():
    builders = [
        (InlineBuilder.button_camera_image, "CameraImage"),
        (InlineBuilder.button_camera_video, "CameraVideo"),
        (InlineBuilder.button_gallery_image, "GalleryImage"),
        (InlineBuilder.button_gallery_video, "GalleryVideo"),
        (InlineBuilder.button_file, "File"),
        (InlineBuilder.button_audio, "Audio"),
        (InlineBuilder.button_record_audio, "RecordAudio"),
        (InlineBuilder.button_my_phone_number, "MyPhoneNumber"),
        (InlineBuilder.button_ask_my_phone_number, "AskMyPhoneNumber"),
        (InlineBuilder.button_my_location, "MyLocation"),
        (InlineBuilder.button_ask_location, "AskLocation"),
        (InlineBuilder.button_barcode, "Barcode"),
    ]
    for index, (builder, expected_type) in enumerate(builders):
        assert builder(f"b{index}", f"Button {index}") == {
            "id": f"b{index}",
            "type": expected_type,
            "button_text": f"Button {index}",
        }


def test_link_button_payloads_are_distinct_and_well_formed():
    open_chat = InlineBuilder.button_open_chat("open", "Open", "u-guid", "User")
    join = InlineBuilder.button_join_channel("join", "Join", "@news", ask_join=True)
    url = InlineBuilder.button_url_link("url", "Website", "https://example.com")
    legacy_url = InlineBuilder.button_link("legacy", "Website", "https://example.com")

    assert open_chat["button_link"] == {
        "type": "openchat",
        "open_chat_data": {"object_guid": "u-guid", "object_type": "User"},
    }
    assert join["button_link"] == {
        "type": "joinchannel",
        "joinchannel_data": {"username": "news", "ask_join": True},
    }
    assert url["button_link"] == {"type": "url", "link_url": "https://example.com"}
    assert legacy_url["url"] == "https://example.com"


def test_payment_calendar_and_picker_payloads():
    payment = InlineBuilder.button_payment("pay", "Pay", 250, "Order")
    calendar = InlineBuilder.button_calendar(
        "date", "Date", "DateGregorian", default_value="2026-12-19", min_year="2020"
    )
    number = InlineBuilder.button_number_picker("number", "Age", "1", "99", "18")
    string = InlineBuilder.button_string_picker("choice", "Choose", ["A", "B"], "B")

    assert payment["button_payment"] == {
        "title": "Pay", "amount": 250, "description": "Order"
    }
    assert calendar["button_calendar"] == {
        "title": "Date", "type": "DateGregorian",
        "default_value": "2026-12-19", "min_year": "2020",
    }
    assert number["button_number_picker"] == {
        "title": "Age", "min_value": "1", "max_value": "99", "default_value": "18"
    }
    assert string["button_string_picker"] == {
        "items": ["A", "B"], "default_value": "B", "title": "Choose"
    }


def test_selection_location_and_textbox_payloads():
    selection = InlineBuilder.button_selection(
        "select", "Choose", {"selection_id": "s1", "items": [{"text": "A"}]}
    )
    selection_items = InlineBuilder.button_selection_items(
        "select2", "Choose", "s2", "Options", [{"text": "A"}],
        columns_count=2, is_multi_selection=True,
    )
    location = InlineBuilder.button_location(
        "location", "Picker", "https://example.com/map.png",
        default_pointer_location={"latitude": "1", "longitude": "2"},
        title="Pick location",
    )
    textbox = InlineBuilder.button_textbox(
        "text", "Your name", "SingleLine", "String",
        place_holder="Name", default_value="",
    )

    assert selection["button_selection"]["selection_id"] == "s1"
    assert selection_items["button_selection"]["columns_count"] == "2"
    assert selection_items["button_selection"]["is_multi_selection"] is True
    assert location["button_location"]["type"] == "Picker"
    assert location["button_location"]["default_pointer_location"]["latitude"] == "1"
    assert textbox["button_textbox"] == {
        "type_line": "SingleLine",
        "type_keypad": "String",
        "place_holder": "Name",
        "default_value": "",
        "title": "Your name",
    }


def test_typed_button_validation_and_custom_fields():
    with pytest.raises(ValueError, match="DatePersian or DateGregorian"):
        InlineBuilder.button_calendar("date", "Date", "Invalid")
    with pytest.raises(ValueError, match="non-negative integer"):
        InlineBuilder.button_payment("pay", "Pay", -1)
    custom = InlineBuilder.button_custom("FutureType", "future", "Future", extra={"x": 1})
    assert custom["extra"] == {"x": 1}


def test_link_button_helpers_reject_blank_destinations():
    with pytest.raises(ValueError, match="object_guid"):
        InlineBuilder.button_open_chat("open", "Open", " ")
    with pytest.raises(ValueError, match="channel username"):
        InlineBuilder.button_join_channel("join", "Join", " @ ")


def test_inline_keyboard_multi_row_contract_structure():
    keyboard = (
        InlineBuilder()
        .row(
            InlineBuilder.button_simple("a", "A"),
            InlineBuilder.button_simple("b", "B"),
        )
        .row(InlineBuilder.button_url_link("web", "Site", "https://example.com"))
        .build()
    )
    assert list(keyboard.keys()) == ["rows"]
    assert len(keyboard["rows"]) == 2
    assert len(keyboard["rows"][0]["buttons"]) == 2
    assert keyboard["rows"][1]["buttons"][0]["type"] == "Link"
    assert "button_link" in keyboard["rows"][1]["buttons"][0]


def test_chat_keypad_rejects_empty_and_invalid_buttons():
    with pytest.raises(ValueError, match="empty chat keypad"):
        ChatKeypadBuilder().build()
    with pytest.raises(ValueError, match="at least one button"):
        ChatKeypadBuilder().row()
    with pytest.raises(ValueError, match="valid button dictionary"):
        ChatKeypadBuilder().row({"id": "x"})  # missing type/button_text


def test_button_text_and_id_reject_whitespace_only():
    with pytest.raises(ValueError, match="button id"):
        InlineBuilder.button_simple("   ", "ok")
    with pytest.raises(ValueError, match="button text"):
        InlineBuilder.button_simple("ok", "   ")
    with pytest.raises(ValueError, match="button type"):
        InlineBuilder.button_custom("  ", "id", "text")


def test_reserved_keys_cannot_be_overridden_via_custom():
    with pytest.raises(ValueError, match="reserved keys"):
        InlineBuilder.button_custom("Simple", "id", "text", id="hijack")
    with pytest.raises(ValueError, match="reserved keys"):
        InlineBuilder.button_custom("Simple", "id", "text", type="Other")
    with pytest.raises(ValueError, match="reserved keys"):
        InlineBuilder.button_custom("Simple", "id", "text", button_text="Other")


def test_payment_amount_rejects_bool_and_float_like():
    with pytest.raises(ValueError, match="non-negative integer"):
        InlineBuilder.button_payment("pay", "Pay", True)
    with pytest.raises(ValueError, match="non-negative integer"):
        InlineBuilder.button_payment("pay", "Pay", 1.5)  # type: ignore[arg-type]


def test_builders_are_immutable_after_build():
    builder = InlineBuilder().row(InlineBuilder.button_simple("x", "X"))
    keyboard = builder.build()
    keyboard["rows"][0]["buttons"][0]["id"] = "mutated"
    # Building again should not see the mutation of the returned dict
    keyboard2 = builder.build()
    assert keyboard2["rows"][0]["buttons"][0]["id"] == "x"


def test_full_button_family_roundtrip_json_serializable():
    import json

    buttons = [
        InlineBuilder.button_simple("s", "Simple"),
        InlineBuilder.button_payment("p", "Pay", 100, "desc"),
        InlineBuilder.button_calendar("c", "Cal", "DatePersian"),
        InlineBuilder.button_number_picker("n", "Num", "0", "10"),
        InlineBuilder.button_string_picker("str", "Str", ["a", "b"]),
        InlineBuilder.button_location("loc", "Picker", "https://img.example/map.png", title="Loc"),
        InlineBuilder.button_textbox("tb", "Name", "SingleLine", "String"),
        InlineBuilder.button_camera_image("ci", "Cam"),
        InlineBuilder.button_file("f", "File"),
        InlineBuilder.button_url_link("u", "URL", "https://example.com"),
        InlineBuilder.button_join_channel("j", "Join", "@channel"),
        InlineBuilder.button_open_chat("o", "Open", "guid-1"),
        InlineBuilder.button_custom("Future", "fut", "Future", meta=1),
    ]
    kb = InlineBuilder()
    for b in buttons:
        kb = kb.row(b)
    payload = kb.build()
    # Must be JSON-serializable for the Bot API
    encoded = json.dumps(payload, ensure_ascii=False)
    decoded = json.loads(encoded)
    assert decoded["rows"][0]["buttons"][0]["type"] == "Simple"
    assert len(decoded["rows"]) == len(buttons)
