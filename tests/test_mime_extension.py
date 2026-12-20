from webuka import Webot


def test_get_extension_returns_standard_mime_extension():
    assert Webot.get_extension("application/pdf") == ".pdf"
    assert Webot.get_extension("image/jpeg") in {".jpg", ".jpe", ".jpeg"}


def test_get_extension_returns_empty_string_for_unknown_mime_type():
    assert Webot.get_extension("application/x-webuka-unknown") == ""


def test_get_extension_rejects_non_string_values():
    try:
        Webot.get_extension(None)
    except TypeError as exc:
        assert "content_type" in str(exc)
    else:
        raise AssertionError("non-string MIME type must be rejected")
