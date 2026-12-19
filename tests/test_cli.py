from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import webuka
from webuka.cli import _project_files, main


def test_project_template_contains_no_real_token():
    files = _project_files("sample_bot")
    assert "WEBUKA_TOKEN=replace_with_your_bot_token" in files[".env.example"]
    assert "WEBUKA_TOKEN" in files["bot.py"]
    assert "YOUR_TOKEN" not in files["bot.py"]
    assert "await bot.stop()" in files["bot.py"]


def test_init_creates_safe_starter_project(tmp_path: Path):
    assert main(["init", "sample_bot", "--path", str(tmp_path)]) == 0
    project = tmp_path / "sample_bot"
    assert (project / "bot.py").is_file()
    assert (project / ".env.example").is_file()
    assert ".env" in (project / ".gitignore").read_text(encoding="utf-8")
    assert "WEBUKA_TOKEN" in (project / "bot.py").read_text(encoding="utf-8")


def test_init_refuses_to_overwrite_existing_directory(tmp_path: Path):
    project = tmp_path / "existing"
    project.mkdir()
    sentinel = project / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")

    assert main(["init", "existing", "--path", str(tmp_path)]) == 2
    assert sentinel.read_text(encoding="utf-8") == "keep"


def test_init_rejects_unsafe_project_names(tmp_path: Path):
    assert main(["init", "../outside", "--path", str(tmp_path)]) == 2
    assert not (tmp_path.parent / "outside").exists()


def test_help_is_available_without_subcommand(capsys):
    assert main([]) == 0
    output = capsys.readouterr().out
    assert "doctor" in output
    assert "init" in output


def test_cli_imports_when_native_extension_is_unavailable():
    package_parent = str(Path(webuka.__file__).resolve().parent.parent)
    env = os.environ.copy()
    env["PYTHONPATH"] = package_parent + os.pathsep + env.get("PYTHONPATH", "")
    script = """
import importlib.abc
import sys

class BlockNative(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "webuka._native":
            raise ModuleNotFoundError("native extension blocked for test")

sys.meta_path.insert(0, BlockNative())
import webuka
import webuka.cli as cli

assert callable(cli.build_parser)
cli._native_extension_present = lambda: False
assert cli.main(["doctor"]) == 0
try:
    webuka.Webot("test-token")
except RuntimeError as exc:
    assert "Rust extension is unavailable" in str(exc)
else:
    raise AssertionError("Webot should fail clearly without the native extension")
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
