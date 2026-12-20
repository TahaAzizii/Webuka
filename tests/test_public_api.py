from webuka import Webot

import asyncio

import pytest

import webuka


def test_package_exports_native_version():
    assert webuka.__version__
    assert webuka.version() == webuka.__version__


def test_webot_rejects_empty_token():
    with pytest.raises(ValueError):
        webuka.Webot("")


def test_webot_rejects_invalid_concurrency():
    with pytest.raises(ValueError):
        webuka.Webot("test-token", max_concurrent_requests=0)


def test_webot_rejects_invalid_timeout():
    with pytest.raises(ValueError):
        webuka.Webot("test-token", timeout=float("inf"))


def test_webot_rejects_invalid_rate_limit():
    with pytest.raises(ValueError):
        webuka.Webot("test-token", max_requests_per_second=-1)


def test_webot_rejects_zero_response_limit():
    with pytest.raises(ValueError):
        webuka.Webot("test-token", max_response_bytes=0)


def test_robot_is_rubka_compatible_async_alias_and_bot_is_sync_facade():
    assert webuka.Robot is webuka.Webot
    assert webuka.Bot is not webuka.Webot


def test_native_request_capacity_is_configured():
    bot = webuka.Webot("test-token", max_concurrent_requests=3)
    assert bot.available_request_slots == 3


def test_invalid_api_method_is_rejected_before_network_io():
    bot = webuka.Webot("test-token")

    async def run():
        with pytest.raises(ValueError):
            await bot.api_call("invalid-method!")

    asyncio.run(run())

def test_robot_and_webot_share_the_same_async_implementation():
    assert webuka.Robot is webuka.Webot
    assert webuka.Bot is not webuka.Webot


def test_native_errors_are_exposed_as_clear_categories():
    from webuka.errors import APIError, translate_native_error
    error = translate_native_error(RuntimeError("Rubika API error (INVALID): bad request"))
    assert isinstance(error, APIError)
    assert "[RUBIKA_API_ERROR]" in str(error)



def test_transfer_errors_are_categorized():
    from webuka.errors import TransferError, TransferLimitError, translate_native_error
    assert isinstance(
        translate_native_error(RuntimeError("Could not open upload file: missing")),
        TransferError,
    )
    assert isinstance(
        translate_native_error(RuntimeError("Upload file is 100 bytes; configured maximum is 10 bytes")),
        TransferLimitError,
    )


def test_webot_rejects_timeout_above_one_year():
    with pytest.raises(ValueError, match="one year"):
        webuka.Webot("test-token", timeout=31_536_001)


def test_response_limit_error_is_not_misclassified_as_transfer_limit():
    from webuka.errors import ResponseLimitError, TransferLimitError, translate_native_error

    response_error = translate_native_error(
        RuntimeError("Rubika API response exceeded configured limit of 512 bytes")
    )
    assert isinstance(response_error, ResponseLimitError)
    assert not isinstance(response_error, TransferLimitError)

    upload_error = translate_native_error(
        RuntimeError("Upload file is 100 bytes; configured maximum is 10 bytes")
    )
    assert isinstance(upload_error, TransferLimitError)


def test_configuration_rejects_booleans_and_non_integer_limits():
    for options in (
        {"timeout": True},
        {"max_concurrent_requests": 1.5},
        {"max_response_bytes": True},
        {"max_upload_bytes": 1.5},
        {"max_concurrent_handlers": False},
        {"max_requests_per_second": True},
    ):
        with pytest.raises(ValueError):
            webuka.Webot("test-token", **options)



def test_client_rejects_unbounded_resource_configuration():
    for options in (
        {"max_concurrent_requests": 1025},
        {"max_response_bytes": 1024 * 1024 * 1024 + 1},
        {"max_upload_bytes": 1024 * 1024 * 1024 + 1},
        {"state_db": ""},
        {"persist_offset": 1},
        {"offset_key": "   "},
    ):
        try:
            Webot("test-token", **options)
        except (ValueError, TypeError):
            pass
        else:
            raise AssertionError(f"invalid client configuration must be rejected: {options}")


def test_sync_inline_message_is_exported_from_package_root():
    from webuka import SyncInlineMessage

    assert SyncInlineMessage is webuka.SyncInlineMessage


def test_rubka_compatibility_import_modules_resolve_public_symbols():
    from webuka.asynco import Robot, Message, InlineMessage
    from webuka.button import InlineBuilder
    from webuka.keypad import ChatKeypadBuilder
    from webuka.api import Robot as SyncRobot, Message as SyncMessage

    assert Robot is webuka.Webot
    assert Message is webuka.Message
    assert InlineMessage is webuka.InlineMessage
    assert InlineBuilder is webuka.InlineBuilder
    assert ChatKeypadBuilder is webuka.ChatKeypadBuilder
    assert SyncRobot is webuka.Bot
    assert SyncMessage.__name__ == "SyncMessage"
