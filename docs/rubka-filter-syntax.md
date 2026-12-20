# Rubka-style filter syntax

Webuka keeps its native Rust-backed filter evaluation and also accepts the compact
filter expressions familiar to Rubka users.

## Commands

```python
from webuka import Webot, filters

bot = Webot("TOKEN")

@bot.on_message(filters=filters.is_command.start)
async def start(bot, message):
    await message.reply("Welcome!")

bot.run()
```

These forms are equivalent:

```python
filters.is_command.start
filters.command("start")
filters.is_command("start")
```

## Text matching

```python
@bot.on_message(filters=filters.is_text("hello"))
async def hello(bot, message):
    await message.reply("Hi!")
```

The no-argument predicate form remains available as `filters.is_text`.

## Combining predicates

Use `&` for AND, `|` for OR, and `~` for NOT:

```python
only_group_start = filters.is_command.start & filters.group
not_commands = ~filters.is_command

@bot.on_message(filters=only_group_start)
async def group_start(bot, message):
    await message.reply("Hello group!")
```

Composed filters support synchronous and asynchronous user predicates. Simple built-in
checks continue to use the native Rust evaluator. No Rust types or configuration are
needed in application code.
