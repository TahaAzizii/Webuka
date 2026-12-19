import pytest

from webuka._native import match_handler_indices


def test_native_matcher_selects_commands_and_preserves_registration_order():
    update = {
        "type": "NewMessage",
        "new_message": {"text": "  /hello@sample_bot one two"},
    }
    handlers = [
        {"kind": "message", "commands": ["start"]},
        {"kind": "message", "commands": ["hello"]},
        {"kind": "edited_message", "commands": None},
        {"kind": "event", "event_types": None},
        {"kind": "message", "commands": None},
    ]
    assert match_handler_indices(update, handlers) == [1, 4]


def test_native_matcher_selects_callback_by_button_id():
    update = {
        "type": "ReceiveQuery",
        "inline_message": {"aux_data": {"button_id": "confirm"}},
    }
    handlers = [
        {"kind": "callback", "button_id": "cancel"},
        {"kind": "callback", "button_id": "confirm"},
        {"kind": "inline_query", "button_id": None},
    ]
    assert match_handler_indices(update, handlers) == [1, 2]


def test_native_matcher_selects_event_types_and_wildcard_events():
    update = {"type": "ChatUpdated"}
    handlers = [
        {"kind": "event", "event_types": ["NewMessage"]},
        {"kind": "event", "event_types": ["ChatUpdated", "ChatCreated"]},
        {"kind": "event", "event_types": None},
        {"kind": "message", "commands": None},
    ]
    assert match_handler_indices(update, handlers) == [1, 2]


def test_native_matcher_rejects_non_json_metadata():
    import pytest

    with pytest.raises(ValueError, match="JSON-compatible"):
        match_handler_indices({"type": "NewMessage"}, [{"kind": "message", "commands": [object()]}])


@pytest.mark.parametrize(
    "registration",
    [
        {"kind": "message", "commands": "hello"},
        {"kind": "message", "commands": [1]},
        {"kind": "callback", "button_id": 1},
        {"kind": "event", "event_types": "ChatUpdated"},
        {"kind": "event", "event_types": ["ChatUpdated", None]},
        {"kind": "unknown"},
        {"commands": []},
        ["not", "an", "object"],
    ],
)
def test_native_matcher_rejects_malformed_handler_metadata(registration):
    with pytest.raises(ValueError, match="handler registration"):
        match_handler_indices({"type": "NewMessage"}, [registration])

@pytest.mark.parametrize("update", [{}, {"type": ""}, {"type": 42}])
def test_native_matcher_rejects_missing_or_invalid_update_type(update):
    with pytest.raises(ValueError, match="update requires a non-empty string"):
        match_handler_indices(update, [{"kind": "event", "event_types": None}])



def test_native_event_matcher_uses_nested_event_data_type():
    from webuka._native import match_handler_indices

    handlers = [
        {"kind": "event", "event_types": ["BotJoined"]},
        {"kind": "event", "event_types": ["BotRemoved"]},
        {"kind": "event", "event_types": ["EventData"]},
    ]
    update = {
        "type": "EventData",
        "event_data": {"type": "BotJoined", "join_type": "Admin"},
    }
    assert match_handler_indices(update, handlers) == [0, 2]
