import pytest

from webuka._native import NativeHandlerTable


def test_native_handler_table_reuses_validated_registration_metadata():
    table = NativeHandlerTable(
        [
            {"kind": "message", "commands": ["hello"]},
            {"kind": "message", "commands": None},
            {"kind": "event", "event_types": ["ChatUpdated"]},
        ]
    )

    assert len(table) == 3
    assert table.match_indices(
        {
            "type": "NewMessage",
            "new_message": {"text": "/hello"},
        }
    ) == [0, 1]
    assert table.match_indices({"type": "ChatUpdated"}) == [2]


@pytest.mark.parametrize(
    "registration",
    [
        {"kind": "unsupported"},
        {"kind": "message", "commands": "not-a-list"},
        {"kind": "callback", "button_id": 7},
        {"kind": "event", "event_types": [None]},
    ],
)
def test_native_handler_table_rejects_bad_metadata_at_construction(registration):
    with pytest.raises(ValueError):
        NativeHandlerTable([registration])


def test_native_handler_table_does_not_mutate_registration_list():
    registrations = [{"kind": "message", "commands": ["hello"]}]
    table = NativeHandlerTable(registrations)
    registrations.clear()

    assert len(table) == 1
    assert table.match_indices(
        {"type": "NewMessage", "new_message": {"text": "/hello"}}
    ) == [0]
