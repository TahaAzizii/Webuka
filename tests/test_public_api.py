import asyncio

import pytest

import webuka


def test_package_exports_native_version():
    assert webuka.__version__
    assert webuka.version() == webuka.__version__


def test_robot_rejects_empty_token():
    with pytest.raises(ValueError):
        webuka.Robot("")


def test_robot_rejects_invalid_concurrency():
    with pytest.raises(ValueError):
        webuka.Robot("test-token", max_concurrent_requests=0)


def test_robot_rejects_invalid_timeout():
    with pytest.raises(ValueError):
        webuka.Robot("test-token", timeout=float("inf"))


def test_robot_rejects_invalid_rate_limit():
    with pytest.raises(ValueError):
        webuka.Robot("test-token", max_requests_per_second=-1)


def test_robot_rejects_zero_response_limit():
    with pytest.raises(ValueError):
        webuka.Robot("test-token", max_response_bytes=0)


def test_bot_alias_points_to_robot():
    assert webuka.Bot is webuka.Robot


def test_native_request_capacity_is_configured():
    bot = webuka.Robot("test-token", max_concurrent_requests=3)
    assert bot.available_request_slots == 3


def test_invalid_api_method_is_rejected_before_network_io():
    bot = webuka.Robot("test-token")

    async def run():
        with pytest.raises(ValueError):
            await bot.api_call("invalid-method!")

    asyncio.run(run())
