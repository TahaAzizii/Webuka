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
    assert "one_time_keyboard" not in keyboard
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
    assert "button_link" not in legacy_url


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
        "location", "Picker",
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



def test_chat_keypad_uses_rubka_on_time_keyboard_field_and_accepts_legacy_alias():
    keypad = ChatKeypadBuilder().row(
        ChatKeypadBuilder.button("ok", "OK")
    ).build(True, True)
    assert keypad["on_time_keyboard"] is True
    assert "one_time_keyboard" not in keypad
    alias = ChatKeypadBuilder().row(
        ChatKeypadBuilder.button("ok", "OK")
    ).build(one_time_keyboard=True)
    assert alias["on_time_keyboard"] is True


def test_location_button_uses_only_documented_button_location_fields():
    button = InlineBuilder.button_location(
        "loc", "Picker",
        default_pointer_location={"latitude": "35.7", "longitude": "51.4"},
        title="Pick",
    )
    assert button["button_location"] == {
        "type": "Picker",
        "default_pointer_location": {"latitude": "35.7", "longitude": "51.4"},
        "title": "Pick",
    }


def test_phone_and_location_request_buttons_use_official_enum_values():
    assert InlineBuilder.button_my_phone_number("phone", "Phone")["type"] == "MyPhoneNumber"
    assert InlineBuilder.button_ask_my_phone_number("phone", "Phone")["type"] == "AskMyPhoneNumber"
    assert InlineBuilder.button_my_location("location", "Location")["type"] == "MyLocation"
    assert InlineBuilder.button_ask_location("location", "Location")["type"] == "AskLocation"



def test_boolean_keypad_options_require_actual_booleans():
    import pytest

    for value in (0, 1, "false", None):
        with pytest.raises(TypeError, match="ask_join"):
            InlineBuilder.button_join_channel("join", "Join", "news", ask_join=value)
        with pytest.raises(TypeError, match="is_multi_selection"):
            InlineBuilder.button_selection_items(
                "select", "Choose", "s1", "Title", [], is_multi_selection=value
            )
        with pytest.raises(TypeError, match="resize_keyboard"):
            ChatKeypadBuilder().row(
                ChatKeypadBuilder.button("ok", "OK")
            ).build(resize_keyboard=value)


def test_keypad_rows_reject_missing_or_invalid_button_fields():
    import pytest

    for button in (
        {"type": "Simple", "button_text": "OK"},
        {"id": "ok", "button_text": "OK"},
        {"id": "ok", "type": "Simple", "button_text": " "},
        {"id": 1, "type": "Simple", "button_text": "OK"},
    ):
        with pytest.raises((TypeError, ValueError)):
            InlineBuilder().row(button)


def test_selection_button_rejects_missing_protocol_identifiers():
    import pytest

    for selection_id, title in ((" ", "Title"), ("s1", "")):
        with pytest.raises(ValueError):
            InlineBuilder.button_selection_items(
                "select", "Choose", selection_id, title, []
            )


def test_create_simple_keyboard_matches_rubka_text_only_payload():
    from webuka import create_simple_keyboard

    assert create_simple_keyboard([["A", "B"], ["C"]]) == {
        "rows": [
            {"buttons": [{"text": "A"}, {"text": "B"}]},
            {"buttons": [{"text": "C"}]},
        ]
    }


def test_create_simple_keyboard_rejects_malformed_rows_and_labels():
    from webuka import create_simple_keyboard

    with pytest.raises(TypeError, match="list of rows"):
        create_simple_keyboard("not rows")
    with pytest.raises(TypeError, match=r"buttons\[0\]"):
        create_simple_keyboard(["not a row"])
    with pytest.raises(ValueError, match="non-empty string"):
        create_simple_keyboard([[""]])
    with pytest.raises(ValueError, match="at least one row"):
        create_simple_keyboard([])


def test_create_link_button_preserves_legacy_rubka_shape_and_validates_url():
    assert InlineBuilder.create_link_button("Website", "https://example.com") == {
        "type": "Link",
        "button_text": "Website",
        "url": "https://example.com",
    }
    with pytest.raises(ValueError, match="HTTP"):
        InlineBuilder.create_link_button("Website", "javascript:alert(1)")


def test_location_button_can_include_legacy_image_url_without_changing_default():
    with pytest.raises(ValueError, match="HTTP"):
        InlineBuilder.button_location(
            "loc", "Picker", location_image_url="javascript:alert(1)"
        )
    button = InlineBuilder.button_location(
        "loc", "Picker", "https://example.com/map.png"
    )
    assert button["button_location"]["location_image_url"] == "https://example.com/map.png"


def test_chat_keypad_inherits_inline_button_helpers_like_rubka():
    builder = ChatKeypadBuilder()
    keypad = builder.row(
        builder.button_simple("simple", "Simple"),
        builder.button_camera_image("camera", "Camera"),
        builder.button_ask_location("location", "Location"),
    ).build()
    assert [button["type"] for button in keypad["rows"][0]["buttons"]] == [
        "Simple", "CameraImage", "AskLocation"
    ]
    assert builder.rows == keypad["rows"]


def test_string_picker_preserves_rubka_nullable_id_and_calendar_positional_args():
    picker = InlineBuilder.button_string_picker(None, None, ["A", "B"], "A")
    assert picker == {
        "id": None,
        "type": "StringPicker",
        "button_text": "انتخاب",
        "button_string_picker": {"items": ["A", "B"], "default_value": "A"},
    }
    calendar = InlineBuilder.button_calendar(
        "date", "Date", "DatePersian", "1405/01/01", "1400", "1410"
    )
    assert calendar["button_calendar"] == {
        "title": "Date", "type": "DatePersian",
        "default_value": "1405/01/01", "min_year": "1400", "max_year": "1410",
    }
