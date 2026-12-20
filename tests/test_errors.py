import pytest

from webuka.errors import (
    APIError,
    CapacityError,
    HTTPError,
    ProtocolError,
    TransferError,
    TransferLimitError,
    TransportError,
    translate_native_error,
)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Rubika download transport error: connection reset", TransportError),
        ("Upload response stream failed: connection reset", TransportError),
        ("Upload server returned invalid JSON: malformed", ProtocolError),
        ("Rubika API returned invalid JSON: malformed", ProtocolError),
        ("Upload file is 20 bytes; configured maximum is 10 bytes", TransferLimitError),
        ("Could not open upload file: permission denied", TransferError),
        ("Rubika API error (INVALID_INPUT): bad argument", APIError),
        ("Rubika API HTTP error: 429 Too Many Requests", HTTPError),
        ("Webuka request capacity reached", CapacityError),
    ],
)
def test_native_error_translation_prefers_specific_failure_category(message, expected):
    error = translate_native_error(RuntimeError(message))
    assert isinstance(error, expected)


def test_http_error_translation_preserves_status_code():
    error = translate_native_error(RuntimeError("Upload server HTTP error: 413"))
    assert isinstance(error, HTTPError)
    assert error.status_code == 413
