import pytest

from webuka.errors import (
    APIError,
    AuthenticationError,
    CallbackError,
    CapacityError,
    ClientHTTPError,
    HTTPError,
    LocalFileError,
    NetworkConnectionError,
    NetworkDNSError,
    NetworkTimeoutError,
    NetworkTLSError,
    PermissionDeniedError,
    ProtocolError,
    RateLimitError,
    RequestTimeoutError,
    ServerError,
    TransferError,
    TransferHTTPError,
    TransferLimitError,
    TransferTimeoutError,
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
        ("Could not open upload file: permission denied", LocalFileError),
        ("Could not inspect upload file signature: I/O error", LocalFileError),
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


@pytest.mark.parametrize(
    ("status", "expected", "retryable"),
    [
        (401, AuthenticationError, False),
        (403, PermissionDeniedError, False),
        (408, RequestTimeoutError, False),
        (425, RequestTimeoutError, False),
        (429, RateLimitError, False),
        (500, ServerError, False),
        (502, ServerError, False),
        (503, ServerError, False),
        (504, ServerError, False),
        (599, ServerError, False),
        (400, ClientHTTPError, False),
        (404, ClientHTTPError, False),
    ],
)
def test_http_status_maps_to_actionable_error_subclass(status, expected, retryable):
    error = translate_native_error(RuntimeError(f"Rubika API HTTP error: {status}"))
    assert isinstance(error, expected)
    assert error.status_code == status
    assert error.retryable is retryable
    assert error.to_dict()["status_code"] == status


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (429, RateLimitError),
        (503, ServerError),
    ],
)
def test_http_error_preserves_server_retry_after_seconds(status, expected):
    error = translate_native_error(
        RuntimeError(
            f"Rubika API HTTP error: {status}; Retry-After-Seconds: 12.500"
        )
    )
    assert isinstance(error, expected)
    assert error.retry_after == 12.5
    assert error.to_dict()["retry_after"] == 12.5
    assert "12.5 seconds" in str(error)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (
            "Rubika API transport error: error trying to connect: dns error: no such host",
            NetworkDNSError,
        ),
        (
            "Rubika API transport error: error trying to connect: invalid peer certificate: certificate verify failed",
            NetworkTLSError,
        ),
        (
            "Rubika API response stream failed: error decoding response body",
            NetworkConnectionError,
        ),
    ],
)
def test_api_transport_failures_are_classified_without_assuming_retry_safety(
    message, expected
):
    error = translate_native_error(RuntimeError(message))
    assert isinstance(error, expected)
    assert error.retryable is False
    assert error.to_dict()["type"] == expected.__name__
    assert error.hint


def test_transport_errors_distinguish_timeout_from_connection_failure():
    timeout = translate_native_error(RuntimeError("request timed out"))
    connection = translate_native_error(RuntimeError("Rubika API transport error: connection reset"))
    assert isinstance(timeout, NetworkTimeoutError)
    assert isinstance(connection, NetworkConnectionError)
    assert timeout.retryable is False
    assert connection.retryable is False




@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("DNS error: failed to lookup address", NetworkDNSError),
        ("TLS handshake failed: certificate verify failed", NetworkTLSError),
        (
            "Rubika download transport error: error trying to connect: dns error: no such host",
            NetworkDNSError,
        ),
        (
            "Rubika download transport error: error trying to connect: invalid peer certificate: certificate verify failed",
            NetworkTLSError,
        ),
    ],
)
def test_dns_and_tls_failures_are_not_marked_retry_safe(message, expected):
    error = translate_native_error(RuntimeError(message))
    assert isinstance(error, expected)
    assert error.retryable is False


@pytest.mark.parametrize(
    ("message", "retryable"),
    [
        ("Rubika download transport error: connection reset", True),
        ("Download response stream failed: connection reset", True),
        ("Upload response stream failed: connection reset", False),
        ("Rubika API transport error: connection reset", False),
    ],
)
def test_network_connection_retry_safety_depends_on_operation(message, retryable):
    error = translate_native_error(RuntimeError(message))
    assert isinstance(error, NetworkConnectionError)
    assert error.retryable is retryable


def test_transfer_capacity_maps_to_capacity_error():
    error = translate_native_error(
        RuntimeError("Webuka transfer capacity reached; retry after an active transfer completes")
    )
    assert isinstance(error, CapacityError)
    assert error.retryable is False
    assert "max_concurrent_transfers" in error.hint


@pytest.mark.parametrize(
    "message",
    [
        "Rubika API error (INVALID_INPUT): bad argument",
        "Rubika API error (TEMPORARY_UNAVAILABLE): service busy",
        "Rubika API error (RATE_LIMITED): slow down",
    ],
)
def test_api_error_does_not_assume_repeating_operation_is_safe(message):
    error = translate_native_error(RuntimeError(message))
    assert error.retryable is False


def test_error_format_is_structured_readable_and_does_not_require_color():
    error = translate_native_error(RuntimeError("Rubika API HTTP error: 502 Bad Gateway"))
    rendered = str(error)
    assert "[REMOTE_SERVER_ERROR]" in rendered
    assert "HTTP status: 502" in rendered
    assert "Hint:" in rendered
    assert "operation outcome may be unknown" in rendered
    payload = error.to_dict()
    assert payload["type"] == "ServerError"
    assert payload["retryable"] is False



@pytest.mark.parametrize(
    ("message", "expected", "retryable"),
    [
        (
            "Rubika download transport error: error trying to connect: dns error: no such host",
            NetworkDNSError,
            False,
        ),
        (
            "Rubika download transport error: error trying to connect: invalid peer certificate: certificate verify failed",
            NetworkTLSError,
            False,
        ),
        (
            "Rubika download transport error: connection reset",
            NetworkConnectionError,
            True,
        ),
        (
            "Rubika upload transport error: connection reset",
            NetworkConnectionError,
            False,
        ),
        (
            "Upload response stream failed: connection reset",
            NetworkConnectionError,
            False,
        ),
        (
            "Rubika upload transport error: dns error: no such host",
            NetworkDNSError,
            False,
        ),
        (
            "Rubika upload transport error: certificate verify failed",
            NetworkTLSError,
            False,
        ),
        (
            "Rubika download transport error: dns error: no such host",
            NetworkDNSError,
            False,
        ),
        (
            "Rubika download transport error: certificate verify failed",
            NetworkTLSError,
            False,
        ),
        ("DNS error: failed to lookup address", NetworkDNSError, False),
        ("TLS handshake failed: certificate verify failed", NetworkTLSError, False),
    ],
)
def test_transfer_network_errors_have_specific_retry_policy(message, expected, retryable):
    error = translate_native_error(RuntimeError(message))
    assert isinstance(error, expected)
    assert error.retryable is retryable
    assert error.to_dict()["type"] == expected.__name__
    assert error.hint

@pytest.mark.parametrize(
    ("message", "expected", "retryable"),
    [
        (
            "Download response stream timed out while waiting for the next chunk",
            TransferTimeoutError,
            True,
        ),
        (
            "Rubika upload transport error: request timed out",
            TransferTimeoutError,
            False,
        ),
        (
            "Could not write download file: disk is full",
            LocalFileError,
            False,
        ),
        (
            "Upload progress callback failed: callback raised ValueError",
            CallbackError,
            False,
        ),
    ],
)
def test_transfer_deadlines_local_io_and_callback_failures_are_distinct(
    message, expected, retryable
):
    error = translate_native_error(RuntimeError(message))
    assert isinstance(error, expected)
    assert error.retryable is retryable
    assert error.to_dict()["type"] == expected.__name__
    assert error.to_dict()["code"] == expected.code
    assert error.hint


@pytest.mark.parametrize(
    ("message", "expected_retryable"),
    [
        ("Upload server HTTP error: 429 Too Many Requests", False),
        ("Upload server HTTP error: 503 Service Unavailable", False),
        ("Download server HTTP error: 429 Too Many Requests", True),
        ("Download server HTTP error: 503 Service Unavailable", True),
        ("Download server HTTP error: 404 Not Found", False),
        ("Upload server HTTP error: 413 Content Too Large", False),
    ],
)
def test_transfer_http_errors_never_mark_uploads_for_automatic_retry(
    message, expected_retryable
):
    error = translate_native_error(RuntimeError(message))
    assert isinstance(error, TransferHTTPError)
    assert error.retryable is expected_retryable
    assert error.status_code == int(message.split("HTTP error: ")[1][:3])
    assert error.to_dict()["status_code"] == error.status_code
    assert error.hint


@pytest.mark.parametrize(
    "message",
    [
        "Could not create download directory: permission denied",
        "Could not inspect download destination: access denied",
        "Could not create temporary download file: disk is full",
        "Could not write download file: disk is full",
        "Could not flush download file: I/O error",
        "Could not sync download file: I/O error",
        "Could not finalize download without replacing an existing file: operation unsupported",
    ],
)
def test_download_local_filesystem_failures_are_local_file_errors(message):
    error = translate_native_error(RuntimeError(message))
    assert isinstance(error, LocalFileError)
    assert error.retryable is False
    assert error.code == "LOCAL_FILE_ERROR"
