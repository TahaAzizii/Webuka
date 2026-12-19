from webuka._native import NativePollingOffset


def test_native_polling_offset_starts_empty_and_can_be_set():
    offset = NativePollingOffset()

    assert offset.get() is None

    offset.set("saved-offset")
    assert offset.get() == "saved-offset"


def test_native_polling_offset_advances_and_can_be_cleared():
    offset = NativePollingOffset()
    offset.advance("next-offset")
    assert offset.get() == "next-offset"

    offset.set(None)
    assert offset.get() is None


def test_native_polling_offset_returns_an_independent_string_value():
    offset = NativePollingOffset()
    offset.set("offset-1")

    first = offset.get()
    offset.advance("offset-2")

    assert first == "offset-1"
    assert offset.get() == "offset-2"



def test_native_poll_response_parser_accepts_nested_data_and_offset():
    from webuka._native import parse_poll_response

    updates, offset = parse_poll_response(
        {
            "ok": True,
            "data": {
                "updates": [{"type": "NewMessage", "chat_id": "chat-1"}],
                "next_offset_id": "cursor-2",
            },
        }
    )

    assert updates == [{"type": "NewMessage", "chat_id": "chat-1"}]
    assert offset == "cursor-2"


def test_native_poll_response_parser_accepts_empty_batch_with_offset():
    from webuka._native import parse_poll_response

    updates, offset = parse_poll_response(
        {"data": {"updates": [], "next_offset_id": "cursor-empty"}}
    )

    assert updates == []
    assert offset == "cursor-empty"


def test_native_poll_response_parser_accepts_missing_updates_as_empty():
    from webuka._native import parse_poll_response

    updates, offset = parse_poll_response({"data": {}})

    assert updates == []
    assert offset is None


def test_native_poll_response_parser_rejects_non_object_response():
    import pytest
    from webuka._native import parse_poll_response

    with pytest.raises(ValueError, match="JSON object"):
        parse_poll_response([])


def test_native_poll_response_parser_rejects_non_object_data():
    import pytest
    from webuka._native import parse_poll_response

    with pytest.raises(ValueError, match="data must be a JSON object"):
        parse_poll_response({"data": []})


def test_native_poll_response_parser_rejects_non_list_updates():
    import pytest
    from webuka._native import parse_poll_response

    with pytest.raises(ValueError, match="non-list"):
        parse_poll_response({"data": {"updates": {}}})


def test_native_poll_response_parser_rejects_non_object_update():
    import pytest
    from webuka._native import parse_poll_response

    with pytest.raises(ValueError, match="not an object"):
        parse_poll_response({"data": {"updates": [None]}})


def test_native_poll_response_parser_rejects_non_string_offset():
    import pytest
    from webuka._native import parse_poll_response

    with pytest.raises(ValueError, match="must be a string or null"):
        parse_poll_response({"data": {"updates": [], "next_offset_id": 42}})



def test_native_poll_response_rejects_updates_without_type():
    from webuka._native import parse_poll_response

    for updates in ([{}], [{"type": ""}], [{"type": None}]):
        try:
            parse_poll_response({"data": {"updates": updates}})
        except ValueError as error:
            assert "non-empty type" in str(error)
        else:
            raise AssertionError("updates without a type must be rejected")
