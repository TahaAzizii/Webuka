import pytest

from webuka._native import NativeRetryPolicy


def test_native_retry_policy_uses_capped_exponential_backoff():
    policy = NativeRetryPolicy(0.5, 2.0)

    assert policy.current_delay == 0.5
    assert policy.next_delay() == 0.5
    assert policy.current_delay == 1.0
    assert policy.next_delay() == 1.0
    assert policy.next_delay() == 2.0
    assert policy.next_delay() == 2.0
    assert policy.current_delay == 2.0


def test_native_retry_policy_resets_after_success():
    policy = NativeRetryPolicy(0.25, 4.0)
    assert policy.next_delay() == 0.25
    assert policy.next_delay() == 0.5

    policy.reset()

    assert policy.current_delay == 0.25
    assert policy.next_delay() == 0.25


@pytest.mark.parametrize("status", [408, 425, 429, 500, 502, 599])
def test_native_retry_policy_retries_transient_http_statuses(status):
    policy = NativeRetryPolicy(0.5, 10.0)
    assert policy.should_retry(False, status) is True


@pytest.mark.parametrize("status", [200, 301, 400, 401, 403, 404, 422])
def test_native_retry_policy_does_not_retry_permanent_http_statuses(status):
    policy = NativeRetryPolicy(0.5, 10.0)
    assert policy.should_retry(False, status) is False


def test_native_retry_policy_retries_transport_errors_without_http_status():
    policy = NativeRetryPolicy(0.5, 10.0)
    assert policy.should_retry(True, None) is True


def test_native_retry_policy_does_not_retry_without_failure_signal():
    policy = NativeRetryPolicy(0.5, 10.0)
    assert policy.should_retry(False, None) is False


@pytest.mark.parametrize(
    ("initial", "maximum"),
    [
        (0.0, 1.0),
        (-1.0, 1.0),
        (float("inf"), 1.0),
        (float("nan"), 1.0),
        (1.0, 0.5),
        (1.0, float("inf")),
        (1.0, float("nan")),
    ],
)
def test_native_retry_policy_rejects_invalid_delays(initial, maximum):
    with pytest.raises(ValueError):
        NativeRetryPolicy(initial, maximum)
