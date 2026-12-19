# Webuka CLI

Webuka's CLI is deliberately implemented with the Python standard library. It
does not add Click, Rich or another runtime dependency.

## Entry points

After installing Webuka:

```bash
webuka --help
webuka --version
webuka doctor
webuka init my_bot
```

The module entry point is also available:

```bash
python -m webuka --help
python -m webuka doctor
python -m webuka init my_bot --path ./projects
```

## Commands

### `doctor`

Reports the Python version, installed package metadata, whether the compiled
Rust extension is present, whether Maturin is available, and whether a token
environment variable is configured. It never prints token values and never
makes a network request. Missing Maturin is a warning because it is needed
only when building from source.

### `init`

Creates a minimal asynchronous bot project containing:

- `bot.py` with a `Webot` client and basic message handlers;
- `.env.example` with a placeholder, never a real credential;
- `.gitignore` that excludes `.env` and common Python artifacts;
- a project README with setup instructions.

The command refuses to overwrite an existing destination and validates the
project name. It does not install dependencies, create virtual environments,
or execute generated code.

## Environment

The diagnostic recognizes `WEBUKA_TOKEN` and `RUBIKA_BOT_TOKEN`. The starter
application reads `WEBUKA_TOKEN`. Set it in the process environment before
running the bot. Do not commit credentials or paste them into issue reports.

## Current scope

This is the first CLI foundation, not the complete operations console. Future
work should add explicit, testable commands for API health checks, update
schema inspection, structured log viewing, benchmark execution, compatibility
reports and packaging diagnostics. Network commands must require an explicit
opt-in and must never expose tokens.
