# Webuka

**A Rust-powered Python SDK for the Rubika Bot API.**

Webuka keeps bot development simple while moving networking, serialization and high-volume runtime work into a native Rust core.

> Early development: the native transport foundation is being built first. The full Rubka-compatible handler, router, media and group-management surface is tracked in docs/compatibility-matrix.md.

## Design

- Python for the developer-facing API: readable handlers, decorators, filters and middleware.
- Rust for the native core: pooled networking, serialization, bounded concurrency and memory-aware processing.
- PyO3 + Maturin for native Python wheels and installation through pip.
- Small-host friendly: bounded queues, connection reuse, streaming uploads and configurable concurrency are core design requirements.

## Planned quick-start API

The following is the target API shape; handler registration and the complete runtime are still under development:

```python
import asyncio
from webuka import Robot

bot = Robot("YOUR_RUBIKA_BOT_TOKEN")

async def main():
    me = await bot.get_me()
    print(me)

asyncio.run(main())
```

## Development build

Requirements: a supported Python version, Rust toolchain and Maturin.

```bash
python -m pip install maturin
maturin develop
```

## Project map

- crates/webuka-core — Rust extension and native runtime.
- python/webuka — public Python package.
- docs/architecture.md — architecture and performance rules.
- docs/compatibility-matrix.md — feature-by-feature migration checklist.

## License

MIT. Webuka is an independent implementation. It does not include copied Rubka source code.
