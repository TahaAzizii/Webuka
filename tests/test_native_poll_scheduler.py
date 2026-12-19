import pytest

from webuka._native import NativePollScheduler


def test_scheduler_returns_idle_delay_only_for_empty_batches():
    scheduler = NativePollScheduler(1.25, 0.5, 4.0)

    assert scheduler.on_success(0) == 1.25
    assert scheduler.on_success(3) is None


def test_scheduler_resets_backoff_after_successful_response():
    scheduler = NativePollScheduler(1.0, 0.5, 4.0)

    assert scheduler.on_failure(True, None) == 0.5
    assert scheduler.current_retry_delay == 1.0
    assert scheduler.on_failure(True, None) == 1.0

    scheduler.on_success(1)

    assert scheduler.current_retry_delay == 0.5


def test_scheduler_retries_only_transient_failures():
    scheduler = NativePollScheduler()

    assert scheduler.on_failure(True, None) == 0.5
    assert scheduler.on_failure(False, 429) == 1.0
    assert scheduler.on_failure(False, 503) == 2.0

    assert scheduler.on_failure(False, 400) is None
    assert scheduler.on_failure(False, 401) is None


@pytest.mark.parametrize(
    ("poll_interval", "initial", "maximum"),
    [
        (0.0, 0.5, 2.0),
        (-1.0, 0.5, 2.0),
        (float("inf"), 0.5, 2.0),
        (1.0, 0.0, 2.0),
        (1.0, 1.0, 0.5),
    ],
)
def test_scheduler_rejects_invalid_timing_configuration(
    poll_interval, initial, maximum
):
    with pytest.raises(ValueError):
        NativePollScheduler(poll_interval, initial, maximum)
