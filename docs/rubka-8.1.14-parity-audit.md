# Rubka 8.1.14 → Webuka parity audit

Audit baseline: Webuka `feat/rust-core-foundation` plus the packaging changes in PR #9 (head `5036ce3`). Rubka reference: public PyPI documentation and method inventory for Rubka 8.1.14, checked 2026-12-19.

This is a behavior/API inventory, not a claim of full compatibility. Rubka's PyPI page labels parts of its detailed documentation as 8.1.11 while the package release is 8.1.14. Confirm each signature against the versioned method reference and the official Rubika Bot API before implementation.

Webuka must remain an independent implementation. Do not copy Rubka source, internal implementation, or proprietary assets. Reproduce only documented public API behavior with original code.

## Intentional differences

- Async client is named `Webot`; blocking facade is `Bot`. Webuka intentionally does not export Rubka's `Robot` name.
- Webuka targets the official Rubika Bot API only. Rubino and TV integrations listed by Rubka are out of scope unless the product scope is explicitly changed.
- Webuka's transport is Rust/PyO3/Tokio; its public developer API remains Python.
- Webuka has bounded request admission, request rate limiting, response/upload size caps, streaming file transfers, typed error categories, state adapters, routers, middleware and plugin lifecycle. These are additional design goals, not proof of superior measured performance.

## Current implementation observed in the Webuka foundation branch

### Already present (but not all externally contract-verified)

- Async `Webot`, sync `Bot`, API proxy and explicit `api_call()`.
- Core message send/edit/delete/forward, polls/quizzes, contacts and locations.
- Message/media helpers for image, photo, video, document, file, music, voice, GIF and sticker.
- Upload URL negotiation, streamed upload/download and file-size limits in Rust.
- Chat/member/admin wrappers, membership/admin/owner checks, moderation, pinning, invite links, group/channel creation and leaving.
- Chat and inline keypad builders; callback and inline-query handler registries.
- Polling, bounded handler concurrency, per-chat FIFO grouping, transient polling retry/backoff and optional offset persistence.
- ASGI webhook receiver, secret validation, body/concurrency bounds and deduplication.
- Memory/SQLite state, conversations, Router, middleware manager, PluginManager, scheduled tasks, bulk operations and runtime statistics.
- Rust owns HTTP transport, connection pooling, admission control, rate gate, JSON conversion and streaming file I/O.

The [compatibility matrix](compatibility-matrix.md) remains the detailed source of truth for tested, partial and missing areas.

## Rubka public API gaps to close

The following public methods or equivalent behaviors appear in the Rubka 8.1.14 method inventory but are not exposed as equivalent first-class Webuka methods in the inspected foundation source. Some may be achievable through the generic API proxy; that does not count as a compatible convenience API.

### Handler and event API

- `on_message_forwarded`
- `on_message_reply`
- `on_message_private`
- `on_message_group`
- `on_message_channel`
- `remove_handler`
- `add_event_handler`
- `remove_event_handler`
- `dispatch_event`
- Full callback aliases from Rubka's inventory (`callback_query_handler`, `callback_query`) need to be checked on the current Webuka branch/PR stack and consolidated without duplicate behavior.
- Full `on_inline_query_prefix` parity, including validation and tests, needs the same branch-stack check.

### Message and keyboard API

- `disable_inline_keyboard`
- Full `send_message` compatibility for `parse_mode`, `meta_data`, and `delete_after`.
- Markdown/HTML parsing and escaping must be implemented safely and tested; do not silently treat raw HTML/Markdown as plain text.
- Complete InlineMessage response methods and metadata/aux-data convenience properties.
- Complete builder parity for documented button families (payment, calendar, pickers, location, textbox, camera/gallery, file/audio, user data and barcode), only where the current Bot API supports them.

### Media and file API

- `send_mini_gif`
- `re_send`
- `get_extension`
- Transfer progress callbacks and documented `chunk_size`, `timeout_sec`, and `verbose` behavior where useful.
- Rubka's documented `upload_media_file(upload_url=..., name=..., path=...)` calling convention should be supported as a compatibility signature without breaking Webuka's current signature.
- `get_avatar_me` exists in Webuka's Python API; verify request/response behavior and add tests rather than adding a duplicate name.

### Chat and member API

- `ban_member_chat` and `unban_member_chat` naming aliases.
- `get_all_member`.
- Normalize response schemas and validate every wrapper against documented API responses, including permission-denied and not-found cases.

### Update, state and lifecycle API

- `get_last_update`, `get_last_message`, `get_last_message_text`.
- Rubka-style `save_offset_id` / `load_offset_id` signatures and restart behavior should be checked against Webuka's state-backed offset implementation.
- Complete `close()` resource lifecycle and full sync conversation/context-manager parity.
- Plugin auto-discovery (`auto_load_plugins`) is not present; only add trusted, explicit plugin loading unless a secure discovery contract is defined.

### Configuration parity

Rubka documents constructor controls including retries/retry delay, parse mode, endpoint selection, proxy, user-agent, progress output, duplicate/message-age controls, chunk size, target language and offset persistence. Webuka currently exposes a different set centered on timeout, bounded concurrency, rate limiting, payload limits, state backend and offset persistence.

Do not copy every option blindly. Add only those with a clear Bot API use case, documented semantics, safe defaults and tests. In particular:
- retry only operations classified as safe/idempotent; never blindly retry message sends;
- proxy support must preserve TLS verification and token redaction;
- endpoint selection must remain restricted to supported official Bot API endpoints;
- message-age and duplicate suppression must not silently drop valid updates without an explicit opt-in policy.

## Rust migration required before claiming Rust-first runtime

Rust currently owns the transport and file I/O, not the complete bot runtime. These are still Python responsibilities in the inspected source:

1. Polling loop, retry state, update parsing and offset lifecycle.
2. Update grouping, per-chat FIFO scheduling and bounded dispatch orchestration.
3. Handler registry, filter evaluation, Router traversal and middleware pipeline.
4. Conversation waiters, cancellation and pending conversation state.
5. Scheduler/background task lifecycle and sync facade orchestration.
6. Webhook request handling, deduplication and update handoff.
7. Message/InlineMessage model construction and response convenience behavior.

Migration order:
1. Add a Rust-native bounded update queue/dispatcher with per-chat FIFO and cancellation-safe shutdown; keep Python callbacks as the façade.
2. Move update parsing and polling state machine to Rust; preserve offset persistence through a narrow storage interface.
3. Move routing/filter matching and dispatch scheduling to Rust while invoking Python handlers only at the boundary.
4. Move conversation correlation/state and timer scheduling to Rust with bounded capacity and deterministic cancellation.
5. Keep user-defined handlers, decorators and plugin code in Python; these are extension points, not performance-critical core.
6. Benchmark each stage against the Python baseline before claiming speedups.

## PyPI installability gates

A user should need only:

```bash
python -m pip install --upgrade webuka
```

A successful release must satisfy all of the following:

- Build wheels for supported CPython versions and OS/architectures, including Linux glibc/musl policy, Windows and macOS Intel/Apple Silicon.
- Test each produced wheel by installing it into a clean environment and importing `webuka`, constructing `Webot` and `Bot`, and running smoke tests.
- Build and validate one source distribution.
- Verify wheel tags and platform coverage; no compatible wheel should unexpectedly trigger a local Rust build.
- Test minimum supported Python and Rust versions.
- Publish with Trusted Publishing only after all artifacts pass; attach provenance/attestations where supported.
- Keep package name `webuka`; never publish a differently named replacement.
- Do not publish from CI until a reviewed GitHub Release is deliberately published.

## Acceptance criteria

No item is complete because a method name exists. Each feature needs:
1. Verified request/response schema against official Rubika Bot API documentation.
2. Positive, invalid-input, API-error, transport-error, timeout and cancellation tests as applicable.
3. Async and sync parity where promised.
4. Type stubs, docs and runnable examples.
5. Bounded memory/concurrency and explicit retry semantics.
6. CI on the supported OS/Python matrix.
7. Benchmarks for performance claims.

