# Message history

Webuka provides an opt-in message history helper with the same simple workflow as
Rubka's `save_message`, `get_message` and `start_save_message` methods.

## Automatic capture

```python
from webuka import Webot

bot = Webot("YOUR_TOKEN", state_db="webuka.sqlite3")
bot.start_save_message(max_messages=1000)

@bot.on_message()
async def handle(bot, message):
    saved = await bot.get_message(message.chat_id, message.message_id)
    await message.reply(f"Saved: {saved is not None}")
    
bot.run()
```

## Manual capture

```python
@bot.on_message()
async def handle(bot, message):
    await bot.save_message(message)
    saved = await bot.get_message(message.chat_id, message.message_id)
```

The stored record contains `chat_id`, `message_id`, `sender_id`, `text`,
`raw_data`, `time` and `saved_at`.

## Retention and storage

- `start_save_message(max_messages=N)` enables automatic capture of new and edited messages.
- The history retains at most the newest `N` records. The default is 1,000.
- `MemoryStateStore` keeps history in process memory; it is lost when the process exits.
- Configure `state_db="path/to/file.sqlite3"` to persist history across restarts.
- History uses the configured Webuka state backend and the `webuka.message_history` namespace.
- This is a bounded convenience archive, not a full-text search index or a distributed multi-process message log.
