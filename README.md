# Webuka

**A Rust-powered Python SDK for the Rubika Bot API.**

Webuka keeps the developer experience in Python while moving networking, connection
pooling, concurrency control, and performance-sensitive work into a native Rust core.

> Status: early foundation. The compatibility surface is being ported in verified stages;
> this first milestone provides the native asynchronous HTTP client, not the complete bot API.

## Design goals

- Rust owns the hot path: HTTP, connection pooling, bounded concurrency, parsing, and scheduling.
- Python owns ergonomics: decorators, handlers, filters, builders, and application logic.
- Async-first, with a small and explicit memory footprint.
- Bounded work queues and backpressure rather than unbounded task creation.
- No mandatory heavyweight runtime services or external database.
- Keep the familiar Rubka-style API where practical, while making new APIs simpler.

## Development build

Install Rust and Python, then:

```bash
python -m pip install maturin
maturin develop
```

## Minimal client

```python
import asyncio
from webuka import Client

async def main():
    api = Client("YOUR_BOT_TOKEN")
    result = await api.call("getMe")
    print(result)

asyncio.run(main())
```

## Compatibility and attribution

Webuka is an independent implementation. Its initial compatibility research uses the
publicly documented behavior and examples of Rubka by Mahdi Ahmadi
([original repository](https://github.com/Mahdy-Ahmadi/rubka),
[documentation](https://rubka.ir)). No Rubka source files are copied into this repository.
The original project has its own license; Webuka does not redistribute or rebrand its source.

## Project map

- `src/`: Rust native engine.
- `python/webuka/`: Python public API.
- `tests/`: compatibility and behavior tests (being added).
- `ROADMAP.md`: feature inventory, architecture and staged delivery plan.
