# Rubka-compatible Message context shortcuts

The main client remains `Webot`, and the normalized `Message` object keeps Webuka's
existing properties. This compatibility layer adds familiar Rubka names as aliases
or safe convenience properties; it does not replace the canonical API.

```python
@bot.on_message()
async def handle(bot, message):
    # Rubka-style names:
    chat = message.object_guid
    author = message.author_guid

    if message.is_user:
        await message.reply("Private chat")

    if message.is_mention:
        await message.reply("You mentioned someone")

    if message.is_poll:
        await message.reply(f"Poll: {message.poll_question}")
```

For poll details, `poll_options`, `poll_state`, `poll_total_vote` and the other
`poll_*` shortcuts are safe when the update does not contain a poll. For media,
`has_any_media` and `is_live_location` mirror the corresponding context checks.

The original Webuka names (`chat_id`, `sender_id`, `has_media`, typed `poll_info`,
and `live_location_info`) remain available. No Rust internals are exposed.

## Automatic update context

`Webot` receives updates and builds each `Message` from the update payload. Applications do
not need to pass identifiers into the handler or manually populate message fields:

```python
@bot.on_message_group()
async def handle(bot, message):
    print(message.chat_id)
    print(message.sender_id)
    print(message.message_id)
    print(message.chat_type)
    print(message.text)
```

`chat_id` and `sender_id` arguments on `on_message_group()` or `on_message_private()` are optional
filters for selecting particular chats or senders. They are not required for normal
message handling. The same automatically extracted context is available to every
registered handler.

The rule applies by default to every update family:

- `NewMessage` and `UpdatedMessage`: the payload matching the exact event type is selected (`new_message` versus `updated_message`); fields are read from that nested payload first,
  then filled from the outer Update envelope when absent.
- `ReceiveQuery`: `InlineMessage` uses the same nested-first, envelope-fallback rule,
  including identifiers, text, file metadata, sender type, time and auxiliary data.
- Other event types: `on_event()` receives the complete original Update dictionary, so
  event-specific fields are already available without manual extraction. If a generic event groups its fields inside `event_data`, `Update` exposes those fields directly as fallbacks while explicit outer envelope values take precedence; the original nested object remains available as `update.event_data`. `Update.from_payload()` also exposes common top-level fields (`chat_id`, `sender_id`, `message_id`, `text`, `chat_type`, `sender_type`, `time`, `file`, `aux_data`) as direct properties, while retaining the complete event dictionary and `event_data`.

Nested payload values always take precedence over conflicting outer values. The same
normalization is used by direct handlers, typed `Update.from_payload()`, and Routers. Router and command matching also use the normalized nested message payload, so conflicting outer text or IDs cannot hide the actual message. Official webhook envelopes retain outer delivery metadata such as `update_id`, and `Update.from_payload()` accepts those official envelopes directly.



## Per-chat sessions

`Message.session` is a mutable dictionary shared by messages from the same chat on one `Webot` instance. It is an in-process compatibility convenience, not persistent storage. The default maximum is 10,000 chat sessions and the default inactivity TTL is 24 hours; least-recently-used sessions are evicted when the limit is reached. Configure `max_message_sessions` and `message_session_ttl` in `Webot(...)`. Call `bot.clear_message_sessions()` to clear them. For durable or cross-process data, use `bot.state` instead.
