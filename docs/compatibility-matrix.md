# Rubka → Webuka Compatibility Inventory

This is the migration checklist. Each item must be verified against the current Rubka docs/source and the Rubika Bot API contract before being marked implemented. Status values: planned, in-progress, implemented, verified, not-supported-by-api.

## Developer API and runtime

- [ ] Robot / Bot construction and configuration
- [ ] Sync facade (without maintaining a second networking implementation)
- [ ] Async facade
- [ ] run(), graceful shutdown and cancellation
- [ ] on_message, command handlers and callback handlers
- [ ] Inline-query handlers
- [ ] Dispatcher, Router and composable handler groups
- [ ] Filters and filter composition
- [ ] Middleware lifecycle and error propagation
- [ ] Context and dependency injection
- [ ] Per-handler concurrency limits and backpressure

## Updates and delivery

- [ ] getMe
- [ ] getUpdates, offset handling and update ordering
- [ ] Polling lifecycle, retry policy and reconnect behavior
- [ ] updateBotEndpoints webhook registration
- [ ] Webhook receiver, validation, acknowledgement and duplicate handling
- [ ] NewMessage, StartedBot, StoppedBot and other documented update types
- [ ] Edited/deleted message and callback update coverage where exposed by API

## Messages and interactions

- [ ] sendMessage and Message.reply
- [ ] editMessageText and deleteMessage
- [ ] forwardMessage
- [ ] sendPoll
- [ ] sendLocation
- [ ] sendContact
- [ ] setCommands
- [ ] Message properties and raw payload access
- [ ] InlineMessage and callback context
- [ ] Reply-to-message support
- [ ] Markdown, HTML and metadata formatting

## Keyboards

- [ ] ChatKeypad builder and serialization
- [ ] InlineBuilder and serialization
- [ ] All documented button types
- [ ] editChatKeypad / remove keypad
- [ ] editMessageKeypad and callback routing

## Files and media

- [ ] requestSendFile upload handshake
- [ ] Upload streaming without reading whole files into RAM
- [ ] sendFile and media-specific convenience methods
- [ ] File IDs and getFile/download URL helpers
- [ ] Images, videos, documents, audio, voice, music, GIF and stickers
- [ ] File metadata, size limits and MIME validation
- [ ] Async file I/O and bounded upload concurrency

## Chats, groups and channels

- [ ] getChat, getChatAdmins, getChatMembers and getChatInfo
- [ ] getChatMember and member count
- [ ] addChatMembers, banChatMember, unbanChatMember
- [ ] restrict/promote/demote member operations where API supports them
- [ ] edit title, description and photo
- [ ] pin/unpin messages
- [ ] invite link export/revoke
- [ ] create group/channel and leave chat
- [ ] check_join helper, with documented limitations

## Utilities and optional integrations

- [ ] Bulk send/edit/delete with bounded concurrency
- [ ] Scheduled messages and lightweight job scheduler
- [ ] Structured logging and redaction
- [ ] Typed API errors and retry classification
- [ ] Configuration via environment variables
- [ ] Optional Markdown/HTML helpers
- [ ] Optional Rubino/TV or other non-core modules only after their API and legal status are verified

## New Webuka-only capabilities (after compatibility)

- [ ] Bounded dispatcher and queue backpressure
- [ ] Low-memory streaming media pipeline
- [ ] Pluggable storage for update offsets
- [ ] Metrics and tracing hooks
- [ ] Rate-limit policy per bot and method
- [ ] Multi-bot runtime with isolation
- [ ] Plugin/extension API
- [ ] Benchmark suite and performance regression gates
- [ ] Small-host profile with conservative resource defaults

Do not mark an item complete because a method exists. It is complete only after contract tests, failure-path tests, docs and examples exist.
