# Webuka implementation roadmap

This is an independently written implementation plan based on public API documentation.
It is an inventory, not a claim that every feature is already implemented.

## Compatibility surface to port first

### Bot lifecycle and updates
- Robot/client construction and token configuration.
- Polling, update retrieval, automatic offset tracking.
- Webhook endpoint configuration and webhook update delivery.
- Graceful start/stop, cancellation, reconnect and bounded retry behavior.

### Dispatch and handlers
- Message handlers: `on_message(filters=None, commands=None)`.
- Callback handlers: `on_callback(button_id=None)`.
- Inline-query handlers: `on_inline_query()`.
- Filter composition, command parsing, handler ordering and error isolation.

### Message model and replies
- Message context: chat, sender, message IDs, text, raw update and auxiliary data.
- Text replies, edit and delete.
- Reply-to-message behavior.
- Poll, location, contact, sticker and file replies.

### Sending and editing
- Text, image, document, music, voice and GIF.
- Message text and inline-keypad editing.
- Chat-keypad editing/removal.
- Forwarding, command registration, chat/user metadata and membership checks.

### Builders
- ChatKeypadBuilder: buttons, rows and build options.
- InlineBuilder: simple, payment, calendar, location, picker, textbox, selection,
  camera/gallery, file/audio/recording, phone/location request, barcode and link buttons.
- Stable JSON serialization matching documented API payloads.

### Media and upload
- Upload URL discovery for supported media categories.
- Upload from local paths and URLs with bounded streaming.
- File ID reuse and metadata handling.
- MIME/type validation, size limits and cancellation-safe cleanup.

### Utilities and advanced features
- Job scheduling and delayed tasks.
- Markdown/HTML formatting helpers.
- Typed API errors, structured logging and diagnostics.
- Sync-friendly convenience layer only where it does not compromise the async core.

## Architecture

1. **Transport** — one reusable Rust HTTP client per bot, TLS via rustls, keep-alive,
   HTTP/2 where supported, explicit timeouts and bounded in-flight requests.
2. **Protocol** — typed request/response models, strict method/path validation,
   compact JSON handling and redacted secrets.
3. **Runtime** — bounded update queue, configurable worker count, backpressure,
   cancellation and graceful shutdown.
4. **Dispatcher** — deterministic handler registry, fast command/filter matching,
   isolated handler failures and optional ordered execution per chat.
5. **Media** — streaming upload/download, chunked I/O, bounded buffers and no
   unnecessary whole-file copies.
6. **Python bridge** — PyO3 facade; Python callbacks are invoked safely without
   moving network I/O back into Python.
7. **Observability** — opt-in metrics, tracing, request timing and memory benchmarks.

## Performance rules

- Never create an unbounded task per update.
- Reuse HTTP connections and TLS sessions.
- Bound concurrency, queues, response bodies and media buffers.
- Avoid cloning large payloads; use shared immutable buffers where possible.
- Keep Python/Rust crossings coarse-grained and batch work where practical.
- Do not claim speed or memory improvements without reproducible benchmarks.
- Benchmark on both a small-host profile and a high-concurrency profile.

## Delivery stages

- [x] Stage 0: repository discovery and Rust/Python packaging foundation.
- [x] Stage 1: native async HTTP client with pooled connections and bounded requests.
- [ ] Stage 2: typed protocol models, errors, token-safe diagnostics and API method coverage.
- [ ] Stage 3: update polling, offset persistence, bounded queue and graceful runtime.
- [ ] Stage 4: handler decorators, filters, Message context and callback dispatch.
- [ ] Stage 5: send/edit/delete/forward and all documented message methods.
- [ ] Stage 6: keyboard builders and complete button payload compatibility.
- [ ] Stage 7: streaming media upload/download and file ID management.
- [ ] Stage 8: webhook, jobs, formatting helpers and utility methods.
- [ ] Stage 9: parity suite, integration tests, stress tests and benchmark publication.
- [ ] Stage 10: wheels for supported platforms, PyPI release and complete documentation.

## Compatibility policy

Preserve familiar names and call patterns when they are clear and stable. Where the old
interface is inconsistent, keep a compatibility alias and introduce a simpler canonical
method. Document every intentional difference. Never silently drop unsupported parameters.
