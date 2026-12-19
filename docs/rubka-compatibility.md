# Rubka-style API compatibility contract

Webuka's goal is to preserve the familiar public Python experience of Rubka while replacing the internals with an independently engineered, Rust-backed runtime.

This is a compatibility contract, not a claim that every Rubka 8.1.14 method has already been implemented. The live feature status remains in [the compatibility matrix](compatibility-matrix.md).

## Import and client names

| Rubka-style name | Webuka name | Contract |
|---|---|---|
| `Webot` | `Webot` | The sole public async client class. |
| `Bot` | `Bot` | Separate synchronous facade. |
| `Message` | `Message` | Message context model. |
| `InlineMessage` | `InlineMessage` | Inline/callback context model. |
| `filters` | `filters` | Composable update predicates. |
| `InlineBuilder` | `InlineBuilder` | Inline keypad builder. |
| `ChatKeypadBuilder` | `ChatKeypadBuilder` | Persistent chat keypad builder. |

## Async syntax

The expected user-facing shape is:

```python
import asyncio
from webuka import Webot, Message, filters

bot = Webot(token="YOUR_TOKEN")

@bot.on_message(commands=["start"])
async def start(bot: Webot, message: Message):
    await message.reply("Welcome!")

@bot.on_message(filters=filters.is_text)
async def text(bot: Webot, message: Message):
    await message.reply(message.text or "")

async def main():
    await bot.run()

asyncio.run(main())
```

## Sync syntax

```python
from webuka import Bot, Message

bot = Bot(token="YOUR_TOKEN")

@bot.on_message(commands=["start"])
def start(bot: Bot, message: Message):
    message.reply("Welcome!")

try:
    bot.run()
finally:
    bot.close()
```

Sync handlers must be regular functions. They must not block the dedicated event-loop thread or invoke blocking Bot methods from inside an already-running asyncio loop.

## Handler decorator parity

The following Rubka-style callback and inline-query spellings are supported by both clients:

- `on_callback()`
- `on_callback_query()`
- `callback_query_handler()`
- `callback_query()`
- `on_inline_query()`
- `on_inline_query_prefix(prefix, button_id=None)`

For example:

```python
@bot.on_inline_query_prefix("search")
async def search(bot, message):
    await message.reply("Search query received")
```

The prefix is normalized to begin with `/`, and the handler is called only when the inline message text starts with that prefix. The synchronous `Bot` exposes the same decorator shape with a regular `def` handler.

`on_inline_query_prefix` is a convenience decorator; it does not add a new Rubika Bot API method. An empty or whitespace-only prefix is rejected; surrounding whitespace is trimmed before matching.

## Compatibility rules

1. Preserve familiar import names, decorator names, handler argument order and message helper names where the public Rubka behavior is clear.
2. Keep Async and Sync behavior explicit. Do not silently return coroutine objects from synchronous methods or block an active event loop.
3. Preserve Rubika Bot API payload field names and response envelopes exactly. A Python alias must not invent an API endpoint.
4. Unknown documented API methods remain reachable through `bot.api.some_method(...)` or `bot.api.call("methodName", ...)`.
5. Add contract tests for the exact serialized request body, response parsing, API rejection, transport failure and cancellation before marking a method compatible.
6. Keep differences explicit in docs and type stubs. Do not silently accept a Rubka option if Webuka cannot implement its semantics correctly.

## Faster and safer internals

Compatibility is the outer interface; it does not require copying Rubka's internals.

- **Rust transport:** one reusable HTTP client, connection pooling, bounded request admission, rate control and streaming file transfer.
- **Bounded memory:** explicit response/upload limits and bounded handler/background-task capacity.
- **Async concurrency:** preserve FIFO order within a chat while allowing independent chats to proceed concurrently.
- **Safe retries:** retry only operations classified as safe to repeat. Never blindly retry message sends, edits or other side effects.
- **Secret handling:** never print bot tokens; redact token-bearing URLs and sensitive headers from errors and logs.
- **Input validation:** reject invalid method names, malformed URLs, invalid upload paths and out-of-policy payload sizes before network I/O.
- **Lifecycle:** provide deterministic stop/close behavior and cancel owned background tasks during shutdown.
- **Evidence-based speed:** benchmark throughput, p50/p95/p99 latency, memory and CPU against the same workload. Do not publish speed multipliers without reproducible results.

## Constructor and option parity

The current Webuka client exposes its own explicit resource controls, including `timeout`, `max_concurrent_requests`, `max_requests_per_second`, `max_response_bytes`, `max_upload_bytes`, `max_concurrent_handlers` and `max_background_tasks`.

Rubka constructor options such as retry settings, parse mode, proxy, progress display and endpoint selection must be audited one by one. They are not considered compatible merely because a similarly named keyword is accepted. In particular, retry behavior must remain operation-aware so a network timeout cannot accidentally duplicate a sent message.

## Release gate

A Rubka-facing feature is complete only when its API shape, types, payload, response behavior, failure behavior, lifecycle, docs and tests all agree. See [the compatibility matrix](compatibility-matrix.md) for the current status.
