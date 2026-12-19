"""Command-line tools for creating and diagnosing Webuka projects.

The CLI intentionally uses only the Python standard library so it remains
available in minimal environments and does not add a runtime dependency.
"""
from __future__ import annotations

import argparse
import importlib.metadata
import importlib.util
import os
import platform
import re
import shutil
import sys
from pathlib import Path
from typing import Sequence


class _Style:
    def __init__(self, stream=None) -> None:
        self.stream = stream or sys.stdout
        self.enabled = (
            hasattr(self.stream, "isatty")
            and self.stream.isatty()
            and "NO_COLOR" not in os.environ
            and os.environ.get("TERM") != "dumb"
        )

    def paint(self, value: str, code: str) -> str:
        return f"\033[{code}m{value}\033[0m" if self.enabled else value

    def success(self, value: str) -> str:
        return self.paint(value, "32")

    def warning(self, value: str) -> str:
        return self.paint(value, "33")

    def error(self, value: str) -> str:
        return self.paint(value, "31")

    def heading(self, value: str) -> str:
        return self.paint(value, "1;36")


def _version() -> str:
    try:
        return importlib.metadata.version("webuka")
    except importlib.metadata.PackageNotFoundError:
        return "uninstalled"


def _native_extension_present() -> bool:
    """Check for a built extension without importing the SDK or its native code."""
    try:
        spec = importlib.util.find_spec("webuka")
    except (ImportError, ValueError):
        return False
    if spec is None or not spec.submodule_search_locations:
        return False
    suffixes = (".so", ".pyd", ".dll", ".dylib")
    for location in spec.submodule_search_locations:
        package_dir = Path(location)
        if any(
            candidate.is_file()
            for suffix in suffixes
            for candidate in package_dir.glob(f"_native*{suffix}")
        ):
            return True
    return False


def _doctor(style: _Style) -> int:
    print(style.heading("Webuka environment diagnostic"))
    checks: list[tuple[str, bool, str]] = [
        ("Python", sys.version_info >= (3, 10), platform.python_version()),
        ("Webuka package metadata", _version() != "uninstalled", _version()),
        ("Native Rust extension", _native_extension_present(), "built extension detected" if _native_extension_present() else "not found; install a wheel or run maturin develop"),
        ("maturin", shutil.which("maturin") is not None, shutil.which("maturin") or "not installed (only needed for source builds)"),
    ]
    failed = False
    for name, ok, detail in checks:
        marker = style.success("OK") if ok else style.warning("WARN")
        print(f"  [{marker}] {name}: {detail}")
        if name == "Python" and not ok:
            failed = True
    token_present = bool(os.environ.get("WEBUKA_TOKEN") or os.environ.get("RUBIKA_BOT_TOKEN"))
    marker = style.success("SET") if token_present else style.warning("not set")
    print(f"  [{marker}] Bot token environment variable (value never displayed)")
    print()
    if failed:
        print(style.error("Python 3.10 or newer is required."))
        return 1
    print("Diagnostic complete. Warnings above describe optional or build-time setup.")
    return 0


def _project_files(project_name: str) -> dict[str, str]:
    return {
        "bot.py": '''"""Minimal asynchronous Webuka bot."""
import asyncio
import os

from webuka import Webot, filters


async def main() -> None:
    token = os.environ.get("WEBUKA_TOKEN")
    if not token:
        raise RuntimeError("Set WEBUKA_TOKEN before starting the bot")

    bot = Webot(token)

    @bot.on_message(commands=["start"])
    async def start_handler(client, message):
        await message.reply("Hello from Webuka!")

    @bot.on_message(filters=filters.is_text)
    async def text_handler(client, message):
        await message.reply(f"You said: {message.text}")

    try:
        await bot.start()
    finally:
        close = getattr(bot, "close", None)
        if callable(close):
            result = close()
            if hasattr(result, "__await__"):
                await result


if __name__ == "__main__":
    asyncio.run(main())
''',
        ".env.example": "WEBUKA_TOKEN=replace_with_your_bot_token\n",
        ".gitignore": ".env\n.venv/\n__pycache__/\n*.py[cod]\n.pytest_cache/\n",
        "README.md": f"""# {project_name}

A Rubika bot built with Webuka.

## Setup

\`\`\`bash
python -m venv .venv
# Activate the virtual environment, then:
python -m pip install webuka
\`\`\`

Copy `.env.example` to `.env`, set `WEBUKA_TOKEN`, and export it in your
shell before running the bot. Never commit a real token.

Run:

\`\`\`bash
python bot.py
\`\`\`

For environment diagnostics, run `webuka doctor` (or `python -m webuka doctor`).
""",
    }


def _init_project(name: str, destination: Path, style: _Style) -> int:
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,47}", name):
        print(style.error("Project name must start with a letter and contain only letters, numbers, '_' or '-'."))
        return 2
    target = destination.expanduser().resolve()
    if target.exists():
        print(style.error(f"Destination already exists: {target}"))
        return 2
    try:
        target.mkdir(parents=True, exist_ok=False)
        for relative, content in _project_files(name).items():
            (target / relative).write_text(content, encoding="utf-8", newline="\n")
    except OSError as exc:
        # Do not silently overwrite an existing project. A partially created
        # directory is intentionally left visible for recovery/inspection.
        print(style.error(f"Could not create project: {exc}"))
        return 1
    print(style.success(f"Created Webuka project: {target}"))
    print("Next: configure WEBUKA_TOKEN, install Webuka, then run python bot.py.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="webuka",
        description="Create, inspect and develop Rubika bots with Webuka.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {_version()}")
    subparsers = parser.add_subparsers(dest="command")
    subparsers.add_parser("doctor", help="diagnose the Python and native build environment")
    init_parser = subparsers.add_parser("init", help="create a starter bot project")
    init_parser.add_argument("name", help="new project directory name")
    init_parser.add_argument("--path", type=Path, default=Path.cwd(), help="parent directory (default: current directory)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    style = _Style()
    if args.command == "doctor":
        return _doctor(style)
    if args.command == "init":
        return _init_project(args.name, args.path / args.name, style)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
