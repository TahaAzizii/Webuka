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
