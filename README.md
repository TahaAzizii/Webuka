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

Polling automatically retries safe, read-only `getUpdates` requests after transient transport failures, HTTP 408, 425, 429 or 5xx responses, and API errors explicitly marked retryable. Permanent HTTP/API errors fail fast. Rust owns retry classification, capped exponential-backoff state, and the decision to wait between empty polling batches; Python only performs interruptible async waits so shutdown remains responsive. Retry delay starts at 0.5 seconds and doubles up to 30 seconds by default. You can tune it:

```python
await bot.start(
    poll_interval=1.0,
    retry_initial_delay=0.25,
    retry_max_delay=20.0,
)
```

Permanent HTTP errors and Rubika API rejections are surfaced immediately. Webuka does not blindly retry message sends or other side-effecting operations.

### Outbound destination safety

The native HTTP clients enforce a destination policy before connecting:

- HTTPS is required for remote API, upload and download URLs. Plain HTTP is reserved for explicit loopback test endpoints.
- DNS answers for remote hostnames are accepted only when every returned address is globally routable. Empty answers and mixed public/private answers fail closed.
- Download redirects are limited to HTTPS destinations (or a loopback-only HTTP test chain), reject embedded credentials, and pass through the same DNS/IP checks as initial requests. API and upload requests do not follow redirects.
- System and environment proxies are disabled because a proxy could resolve the destination outside Webuka's validated resolver. Proxy-based deployments are not currently supported by this transport policy.
- IPv4-embedded IPv6 checks cover IPv4-mapped/compatible forms, the well-known NAT64 prefix, 6to4 and Teredo. Network-specific NAT64 prefixes cannot be inferred generically; deployments using a custom NAT64 prefix must enforce equivalent destination restrictions at their network egress boundary.

This policy reduces SSRF exposure; it is not a substitute for application-level authorization or careful handling of user-supplied URLs.

## Default behavior (no extra configuration required)

A normal bot should work with only its token. Webuka chooses bounded defaults for common workloads; advanced constructor options are overrides, not setup requirements.

| Behavior | Default |
|---|---:|
| Request timeout | 30 seconds |
| Concurrent API requests | 16 |
| Concurrent file transfers | 4 |
| Maximum API response body | 4 MiB |
| Maximum upload size | 50 MiB |
| Concurrent handlers | 32 |
| Background tasks | 1,000 |
| Per-chat message sessions | 10,000, with 24-hour inactivity TTL |
| Message parse mode | Markdown |
| API retries | Up to 3 additional attempts for an explicit safe-read allowlist |
| API retry delay | 0.5-second initial delay, exponential backoff capped at 8 seconds |
| Server `Retry-After` | Honors delta-seconds and HTTP-date, but never retries earlier than requested; values beyond the configured wait budget are surfaced instead |
| Client-side request rate cap | Disabled; bounded concurrency remains enabled |

Updates are normalized automatically: handlers receive the message/event context and its available identifiers without manually extracting `chat_id`, `sender_id` or `message_id`. Nested event payload fields take precedence, with outer Update fields filling missing context. The polling cursor is committed only after the full batch is dispatched. With durable offset storage, processing is at-least-once rather than exactly-once: a crash between handler completion and cursor commit can redeliver an update, so handlers that trigger external side effects should be idempotent. When the provider supplies a stable `update_id`, Webuka also suppresses successful duplicate polling deliveries for 24 hours using a bounded in-process cache; with SQLite state storage, those markers survive restarts. Updates without a stable ID are never deduplicated by payload hash, because identical-looking events may be legitimate. For multiple processes, enable the SQLite polling lease so only one poller owns a cursor. SQLite dedup-marker read/write failures stop the batch and prevent cursor advancement rather than silently accepting an unrecorded delivery. A handler's external side effect may already have happened before a marker-write failure, so handlers should be idempotent.

The defaults are intentionally not a literal copy of Rubka's constructor values. They are selected for Webuka's bounded Rust runtime and can be overridden when a deployment has different latency, traffic or memory requirements. Side-effecting operations such as sending messages are not retried automatically.

## Current Python API

`Webot` is the canonical async client. `Bot` is the synchronous facade. No `Robot` alias is exported.

Async-first syntax:

```python
import asyncio
from webuka import Webot, filters

bot = Webot("YOUR_TOKEN")

@bot.on_message(commands=["start"])
async def start_handler(bot, message):
    await message.reply("Hello from Webuka!")

@bot.on_message(filters=filters.is_text)
async def text_handler(bot, message):
    await message.reply(f"You said: {message.text}")

asyncio.run(bot.start())
```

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


`Webot` is the canonical async client; `Bot` is the separate blocking interface. The public `Robot` name is intentionally not provided.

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
    .build(resize_keyboard=True, on_time_keyboard=False)
)

# ChatKeypadBuilder inherits the same named button helpers as InlineBuilder.
chat_menu_with_location = (
    ChatKeypadBuilder()
    .row(ChatKeypadBuilder.button_ask_location("location", "Share location"))
    .build()
)
```

`ChatKeypadBuilder` follows Rubka’s `on_time_keyboard` payload field and inherits the inline button helper family. The old Webuka `one_time_keyboard` keyword remains accepted as an input alias. `button_link()` preserves Rubka’s legacy top-level `url` field; use `button_url_link()` for the newer nested URL-link payload. Structured payloads are generated by the helpers; `button_custom()` remains the escape hatch for future button types. Test the final payload against the live Bot API before production use.

Callback handlers:

```python
@bot.on_message(commands=["menu"])
async def show_menu(bot, message):
    await message.reply("Choose an option:", inline_keypad=inline)

@bot.on_callback("help")
async def help_callback(bot, message):
    await message.reply("This is the help section.")
```


## Inline interaction replies

`InlineMessage` supports the same practical reply families as `Message`, including polls, file-ID reuse, image/video/document/music/voice/GIF/sticker replies, location/contact replies, and chat or inline keypads. Every helper automatically targets the originating chat and, when available, sets `reply_to_message_id`; an explicitly supplied reply target takes precedence.

```python
@bot.on_inline_query()
async def inline_handler(bot, message):
    await message.reply_poll("Choose", ["A", "B"])
    await message.reply_music(file_id="EXISTING_FILE_ID", text="Track")
    await message.reply_keypad("Choose an action", chat_keypad)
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

## Safe text formatting

Use the `Markdown` and `HTML` helpers to format messages without treating untrusted text as markup:

```python
from webuka import HTML, Markdown

markdown_text = Markdown.bold("Welcome") + "\n" + Markdown.link(
    "Open Webuka", "https://github.com/TahaAzizii/Webuka"
)
html_text = HTML.bold("Welcome") + "<br>" + HTML.link(
    "Open Webuka", "https://github.com/TahaAzizii/Webuka"
)

await bot.send_message("CHAT_ID", markdown_text)
await bot.send_message("CHAT_ID", html_text, parse_mode="HTML")
```

Available helpers include bold, italic, underline, strikethrough, spoiler, inline code, fenced code, links, and quotes. Text is escaped automatically. Generated links accept absolute HTTP(S) URLs only. Confirm the platform's parser behavior for the selected parse mode before relying on advanced formatting.

## Media transfer progress

Uploads and downloads stream through the Rust core and can report progress to a synchronous callback. The callback receives `(transferred_bytes, total_bytes)`; `total_bytes` is zero when the download server does not provide a content length. Keep callbacks lightweight because they run synchronously on the transfer task.

```python
def show_progress(transferred: int, total: int) -> None:
    if total:
        print(f"{transferred * 100 // total}%")

await bot.send_media(
    chat_id,
    path="video.mp4",
    progress_callback=show_progress,
)

await bot.download(
    file_id,
    "video.mp4",
    progress_callback=show_progress,
)
```

Asynchronous callback functions are intentionally rejected. Callback exceptions abort the transfer and preserve any existing file. Downloads are written to a temporary file and finalized without overwriting: if the destination already exists (or is created concurrently), the download fails and leaves that file untouched. Choose a new path when you want to keep both files. Finalization uses an atomic hard-link operation; filesystems or mounted volumes that do not support hard links will return an error rather than falling back to a potentially overwriting rename. Use a destination on a filesystem that supports hard links.

## Bot avatar and GIF helpers

Retrieve the bot's current avatar URL, or download it to a local path with the same bounded Rust transfer pipeline:

```python
avatar_url = await bot.get_avatar_me()
saved_url = await bot.get_avatar_me("bot-avatar.jpg", max_bytes=5 * 1024 * 1024)
```

The method returns the URL, or `None` when the bot has no avatar. GIF uploads use Rubika's file media type and normalize the upload filename to a `.gif` extension:

```python
await bot.send_gif(chat_id, "animation.mp4")  # uploaded as animation.gif
```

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

Mount the returned ASGI application in an ASGI server. It validates the HTTP method and path, caps request size, optionally checks a secret header, bounds concurrent updates, and deduplicates stable message/callback payloads. The optional `secret_token` is checked through the `X-Webhook-Secret` header; Rubika does not document sending that header itself, so configure a trusted reverse proxy to inject it before enabling this check.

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
    "Simple", "custom-id", "Custom label"
)
```

The button type and extra fields are passed through as supplied; verify them against the current Rubika API schema.

## Migrate from Rubka

Webuka keeps Rubka's familiar entry points so most async bots can migrate by changing the package name and installing Webuka. The async client is available as both `Robot` (Rubka-compatible) and `Webot` (the explicit Webuka name).

### Minimal async migration

Rubka:
```python
from rubka import Robot, Message

bot = Robot("YOUR_TOKEN")

@bot.on_message(commands=["start"])
async def start(bot: Robot, message: Message):
    await message.reply("سلام!")

bot.run()
```

Webuka:
```python
from webuka import Robot, Message

bot = Robot("YOUR_TOKEN")

@bot.on_message(commands=["start"])
async def start(bot: Robot, message: Message):
    await message.reply("سلام!")

bot.run()
```

The example intentionally keeps the same class name, decorator, handler arguments, reply call and run call. Existing async code should be checked against the compatibility matrix for methods or payloads that differ.

### Keep legacy import paths

- `webuka.asynco` — async `Robot`, `Message`, `InlineMessage`
- `webuka.button` — `InlineBuilder`
- `webuka.keypad` — `ChatKeypadBuilder` and `create_simple_keyboard`
- `webuka.api` — synchronous `Robot`/`Bot` facade and blocking message wrappers

### Sync and async are explicit

- `from webuka import Robot` or `Webot`: async client; use `async def` handlers and `await` for network methods.
- `from webuka import Bot`: blocking synchronous facade; use regular `def` handlers. It cannot run inside an already-running asyncio event loop.

Do not mechanically replace imports in synchronous Rubka projects until checking their handler style. The compatibility layer is being expanded and this guide does not claim complete Rubka parity yet.

---
## Architecture

- `crates/webuka-core` — Rust/PyO3 extension and native HTTP transport.
- `python/webuka` — thin public Python API and type declarations.
- `docs/architecture.md` — architecture and performance rules.
- `docs/compatibility-matrix.md` — detailed feature checklist.
- `docs/rubka-feature-map.md` — Rubka feature-family migration map.
- `docs/adding-api-method.md` — how to add a convenience method without touching Rust.

## Installation

After a compatible release is published to PyPI, install Webuka with:

```bash
pip install webuka
```

The release pipeline builds native wheels for supported 64-bit Linux, Windows, and macOS targets and CPython 3.10–3.15. A matching wheel installs without requiring users to install Rust. The release workflow also builds a source distribution as a fallback for platforms without a matching wheel; source builds require Rust 1.85+ and a C build toolchain.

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
