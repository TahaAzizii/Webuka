# Webuka

**A Rust-powered Python SDK for the Rubika Bot API.**

Webuka aims to keep bot development extremely simple while placing network I/O, JSON processing, request admission and memory-sensitive work in a native Rust core.

> Early development. The transport foundation and migration architecture are in progress. This repository does not yet claim full Rubka feature compatibility.

## Design goals

- **Simple Python API:** readable method names and a small number of concepts.
- **Rust-first runtime:** shared HTTP client, async transport, bounded concurrency and streaming response parsing.
- **Controlled resource use:** configurable in-flight requests, optional request rate cap, request timeout and response-size limit.
- **Easy API growth:** call a newly documented Rubika API method through `api_call()` immediately; add a Python convenience wrapper later without writing a new HTTP implementation.
- **Small-host friendly:** no unbounded request queue, no blind retries for message-sending operations, and no default whole-response buffering without a size cap.

## Current native transport controls

```python
from webuka import Webot

bot = Webot(
    token="YOUR_RUBIKA_BOT_TOKEN",
    timeout=20,
    max_concurrent_requests=8,
    max_requests_per_second=3,  # 0 disables the optional client-side cap
    max_response_bytes=2 * 1024 * 1024,
)
```

The native transport rejects new calls immediately when all request slots are occupied. This avoids silently accumulating an unbounded queue of pending request futures.

Polling automatically retries only safe, read-only `getUpdates` requests after transient transport failures and HTTP 408, 425, 429 or 5xx responses. Retry delay starts at 0.5 seconds and doubles up to 30 seconds by default. You can tune it:

```python
await bot.start(
    poll_interval=1.0,
    retry_initial_delay=0.25,
    retry_max_delay=20.0,
)
```

Permanent HTTP errors and Rubika API rejections are surfaced immediately. Webuka does not blindly retry message sends or other side-effecting operations.

## Rubka-style Python API

The primary async entry point follows the familiar Rubka naming:

```python
import asyncio
from webuka import Robot, Message, filters

bot = Robot(token="YOUR_RUBIKA_BOT_TOKEN")

@bot.on_message(commands=["start"])
async def start_handler(bot: Robot, message: Message):
    await message.reply("سلام! به ربات خوش آمدید.")

@bot.on_message(filters=filters.is_text)
async def text_handler(bot: Robot, message: Message):
    if message.text and message.text.strip():
        await message.reply(f"پیام شما: {message.text}")

async def main():
    await bot.start()

if __name__ == "__main__":
    asyncio.run(main())
```

`Robot` is an actual public compatibility alias of `Webot`, so both names use the same Rust-backed async runtime and behavior. Existing Webuka projects can keep importing `Webot`; Rubka-style projects can use `Robot`.

For blocking applications, use the matching synchronous facade:

```python
from webuka import Bot, Message

bot = Bot(token="YOUR_RUBIKA_BOT_TOKEN")

@bot.on_message(commands=["start"])
def start_handler(bot: Bot, message: Message):
    message.reply("سلام! ربات آماده است.")

if __name__ == "__main__":
    try:
        bot.run()
    finally:
        bot.close()
```

Do not mix blocking `Bot` calls into an active asyncio event loop. Use `Robot` there.

Blocking syntax:

```python
from webuka import Bot

with Bot("YOUR_TOKEN") as bot:
    @bot.on_message(commands=["start"])
    def start_handler(bot, message):
        message.reply("Hello from Webuka!")

    bot.run()
```

The blocking `Bot` facade reuses one dedicated background event loop for all API and state calls. Sync handlers run outside that loop, and per-chat update order is preserved. Use `close()` or the context manager to shut the loop down cleanly. Use `Webot` in applications that already use asyncio.


`Webot` is the canonical client name. `Robot` remains an alias for `Webot`; `Bot` is the separate blocking interface.

```python
import asyncio
from webuka import Webot

bot = Webot("YOUR_RUBIKA_BOT_TOKEN")

async def main():
    me = await bot.get_me()
    print(me)

    # Generic API access: newly added Rubika methods need no Rust changes.
    result = await bot.api_call("someNewMethod", option="value")
    print(result)

asyncio.run(main())
```

Convenience methods are being expanded and contract-tested against the current Rubika Bot API. Methods not yet wrapped remain available through `bot.api.method_name(...)` or `bot.api.call("methodName", ...)`. See [the compatibility map](docs/rubka-feature-map.md).

## Keyboards

```python
from webuka import InlineBuilder, ChatKeypadBuilder

inline = (
    InlineBuilder()
    .row(
        InlineBuilder.button_simple("about", "About"),
        InlineBuilder.button_simple("help", "Help"),
    )
    .build()
)

chat_menu = (
    ChatKeypadBuilder()
    .row(
        ChatKeypadBuilder.button("profile", "Profile"),
        ChatKeypadBuilder.button("help", "Help"),
    )
    .build()
)
```

The builders include named helpers for link/open-chat/join-channel, payment, calendar, pickers, location, text input, camera, gallery, file, audio, phone and barcode buttons. Structured payloads are generated by the helpers; `button_custom()` remains the escape hatch for future button types. Test the final payload against the live Bot API before production use.

Callback handlers:

```python
@bot.on_message(commands=["menu"])
async def show_menu(bot, message):
    await message.reply("Choose an option:", inline_keypad=inline)

@bot.on_callback("help")
async def help_callback(bot, message):
    await message.reply("This is the help section.")
```

## Composable filters

```python
from webuka import filters

@bot.on_message(
    filters.all_of(
        filters.is_text,
        filters.any_of(
            filters.sender("USER_ID"),
            filters.chat("CHAT_ID"),
        ),
    )
)
async def filtered(bot, message):
    await message.reply("Matched")
```

Filter composition supports both regular and async predicates.

## State storage

The default state store is bounded in-memory storage. Use SQLite when state must survive process restarts:

```python
bot = Webot("TOKEN", state_db="webuka-state.sqlite3")
await bot.set_state("user:123", {"step": "waiting"}, namespace="registration", ttl=900)
state = await bot.get_state("user:123", namespace="registration")
```

Both stores support namespaces, TTL, deletion and clearing. State values must be JSON-serializable.

## Plugins

```python
await bot.load_plugin("my_project.plugins.analytics")
print(bot.get_plugins())
```

Plugins are loaded only when explicitly requested. Importing a plugin executes its Python module, so only load code you trust. Webuka runs plugin setup on startup and shutdown in reverse load order.

## Webhooks (ASGI)

```python
app = bot.webhook_app(
    path="/rubika/webhook",
    secret_token="YOUR_PRIVATE_WEBHOOK_SECRET",
)
```

Mount the returned ASGI application in an ASGI server. It validates the HTTP method and path, caps request size, optionally checks a secret header, bounds concurrent updates, and deduplicates recent update IDs when supplied by the platform.

## Routers and middleware

```python
from webuka import Webot, Router, filters, MiddlewarePriority

bot = Webot("YOUR_TOKEN")
router = Router(name="account")

@router.message(filters.command("start"))
async def start(bot, message):
    await message.reply("Welcome!")

bot.include_router(router)

@bot.middleware.before_middleware(MiddlewarePriority.HIGH)
async def log_request(bot, message, context):
    context["checked"] = True

bot.run()
```

Routers can include child routers. Middleware supports ordered before/after/error stages, context shared across a handler pipeline, short-circuiting, and explicit error consumption.

## Extending the API and custom buttons

Any Bot API method can be called through the dynamic API proxy. Snake_case names are converted to Rubika's camelCase method names:

```python
chat = await bot.api.get_chat_info(chat_id="CHAT_ID")
members = await bot.api.get_chat_members(chat_id="CHAT_ID")
```

No Rust or SDK source changes are needed for a new endpoint. Use the generic custom-button builder when Rubika adds a button type not yet covered by a named helper:

```python
button = InlineBuilder.button_custom(
    "Link", "website", "Open website", url="https://example.com"
)
```

The button type and extra fields are passed through as supplied; verify them against the current Rubika API schema.

## Architecture

- `crates/webuka-core` — Rust/PyO3 extension and native HTTP transport.
- `python/webuka` — thin public Python API and type declarations.
- `docs/architecture.md` — architecture and performance rules.
- `docs/compatibility-matrix.md` — detailed feature checklist.
- `docs/rubka-feature-map.md` — Rubka feature-family migration map.
- `docs/rubka-compatibility.md` — Rubka-style import, handler and runtime compatibility contract.
- `docs/adding-api-method.md` — how to add a convenience method without touching Rust.

## Installation

After a compatible release is published to PyPI, install Webuka with:

```bash
python -m pip install webuka
```

The release pipeline builds native wheels for supported 64-bit Linux, Windows, and macOS targets and CPython 3.10–3.13. A matching wheel installs without requiring users to install Rust.

## Development build

Requirements: Python 3.10+, Rust stable toolchain and Maturin.

```bash
python -m pip install maturin
maturin develop
python -m pytest -q
```

## Performance policy

Performance claims require repeatable benchmarks. Webuka will track throughput, p50/p95/p99 latency, resident memory, idle memory, CPU, queue depth and behavior under overload. Correctness and predictable resource limits take priority over misleading peak-throughput numbers.

## License and compatibility

Webuka is independently implemented under the Webuka Proprietary License 1.0. It does not include copied Rubka source code. Rubka's current PyPI metadata declares its own exclusive license; Webuka uses public behavior and API contracts as compatibility references only.
