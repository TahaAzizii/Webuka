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
