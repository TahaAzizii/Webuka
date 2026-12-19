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


def test_bot_is_sync_and_distinct_from_webot():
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

def test_webot_is_the_only_async_client_name():
    assert webuka.Webot.__name__ == 'Webot'
    assert not hasattr(webuka, 'Robot')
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


def test_rubka_callback_decorator_aliases_are_available_on_both_clients():
    from webuka import Bot, Webot

    assert Webot.on_callback_query is Webot.on_callback
    assert Webot.callback_query_handler is Webot.on_callback
    assert Webot.callback_query is Webot.on_callback
    assert Bot.on_callback_query is Bot.on_callback
    assert Bot.callback_query_handler is Bot.on_callback
    assert Bot.callback_query is Bot.on_callback


def test_inline_query_prefix_handler_filters_and_normalizes_prefix():
    bot = webuka.Webot("test-token")
    seen = []

    @bot.on_inline_query_prefix("search")
    async def search_handler(instance, message):
        seen.append(message.text)

    async def run():
        await bot._dispatch_update({
            "type": "ReceiveQuery",
            "inline_message": {"text": "/search cats", "chat_id": "chat-1"},
        })
        await bot._dispatch_update({
            "type": "ReceiveQuery",
            "inline_message": {"text": "/other cats", "chat_id": "chat-1"},
        })

    asyncio.run(run())
    assert seen == ["/search cats"]




def test_inline_query_prefix_normalizes_whitespace_and_respects_button_id():
    bot = webuka.Webot("test-token")
    seen = []

    @bot.on_inline_query_prefix("  /search  ", button_id="search-button")
    async def search_handler(instance, message):
        seen.append(message.text)

    async def dispatch(text, button_id):
        await bot._dispatch_update({
            "type": "ReceiveQuery",
            "inline_message": {
                "text": text,
                "chat_id": "chat-1",
                "aux_data": {"button_id": button_id},
            },
        })

    async def run():
        await dispatch("/search cats", "other-button")
        await dispatch("/search cats", "search-button")
        await dispatch("", "search-button")
        await dispatch(None, "search-button")

    asyncio.run(run())
    assert seen == ["/search cats"]

def test_inline_query_prefix_rejects_empty_prefix():
    bot = webuka.Webot("test-token")
    with pytest.raises(ValueError, match="non-empty"):
        bot.on_inline_query_prefix("")


def test_inline_query_prefix_rejects_whitespace_and_non_string_values():
    bot = webuka.Webot("test-token")
    for invalid_prefix in ("   ", "\t\n", None, 123):
        with pytest.raises(ValueError, match="non-empty"):
            bot.on_inline_query_prefix(invalid_prefix)

    sync_bot = webuka.Bot("test-token")
    for invalid_prefix in ("   ", "\t\n", None, 123):
        with pytest.raises(ValueError, match="non-empty"):
            sync_bot.on_inline_query_prefix(invalid_prefix)


def test_sync_inline_query_prefix_uses_regular_handler():
    bot = webuka.Bot("test-token")
    seen = []

    @bot.on_inline_query_prefix("search")
    def search_handler(instance, message):
        seen.append((instance, message.text))

    asyncio.run(bot._webot._dispatch_update({
        "type": "ReceiveQuery",
        "inline_message": {"text": "/search cats", "chat_id": "chat-1"},
    }))
    assert seen == [(bot, "/search cats")]


def test_webot_run_is_awaitable_inside_async_application():
    bot = webuka.Webot("test-token")
    calls = []

    async def fake_start(**options):
        calls.append(options)
        return "stopped"

    bot.start = fake_start

    async def main():
        task = bot.run()
        assert isinstance(task, asyncio.Task)
        assert await task == "stopped"

    asyncio.run(main())
    assert calls == [{
        "poll_interval": 1.0,
        "update_limit": 100,
        "retry_initial_delay": 0.5,
        "retry_max_delay": 30.0,
    }]
