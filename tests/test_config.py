"""Tests for config resolution and loading."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from utagoe.config import find_project_root, load_config, resolve_config_path


def write_config(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    return path


def test_no_config_uses_cwd_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    config = load_config()
    assert config.config_path is None
    assert not config.uses_config_file
    assert config.project_root == tmp_path.resolve()
    assert config.ass_dir == tmp_path.resolve() / "ass"
    assert config.library_root is None


def test_config_autoresolved_from_subdirectory(tmp_path: Path) -> None:
    write_config(
        tmp_path / "utagoe.toml",
        '[general]\nass_dir = "lyrics"\n[lint]\nmax_line_length = 100\n',
    )
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    assert resolve_config_path(nested) == tmp_path / "utagoe.toml"
    assert find_project_root(nested) == tmp_path


def test_library_root_platform_key(tmp_path: Path) -> None:
    key = (
        "linux"
        if sys.platform.startswith("linux")
        else "windows"
        if sys.platform.startswith("win")
        else "darwin"
    )
    write_config(
        tmp_path / "utagoe.toml",
        '[general]\nroot = { linux = "/mus", windows = "D:/mus", darwin = "/mus" }\n',
    )
    config = load_config(tmp_path / "utagoe.toml")
    assert config.uses_config_file
    assert config.library_root == Path(
        "/mus" if key == "linux" else "D:/mus" if key == "windows" else "/mus"
    )


def test_lint_options_parsed(tmp_path: Path) -> None:
    write_config(
        tmp_path / "utagoe.toml",
        '[lint]\ndisabled_rules = ["ugl-101", "MX-202", "MX303"]\n'
        'allowed_uppers = ["NASA"]\nmax_line_length = 100\n',
    )
    config = load_config(tmp_path / "utagoe.toml")
    assert config.disabled_rules == {"UGL-101", "UGL-202", "UGL-303"}
    assert config.allowed_uppers == {"NASA"}
    assert config.max_line_length == 100


def test_broken_values_fall_back_to_defaults(tmp_path: Path) -> None:
    write_config(tmp_path / "utagoe.toml", "[lint]\nmax_line_length = 'wide'\n")
    config = load_config(tmp_path / "utagoe.toml")
    assert config.max_line_length == 80
    assert config.disabled_rules == set()
    assert config.allowed_uppers == set()


def test_auto_break_gap_defaults(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert load_config().auto_break_gap == 3.0


def test_auto_break_gap_parsed(tmp_path: Path) -> None:
    write_config(tmp_path / "utagoe.toml", '[general]\nauto_break_gap = "2.5s"\n')
    assert load_config(tmp_path / "utagoe.toml").auto_break_gap == 2.5

    write_config(tmp_path / "utagoe.toml", "[general]\nauto_break_gap = 5000\n")
    assert load_config(tmp_path / "utagoe.toml").auto_break_gap == 5.0

    write_config(tmp_path / "utagoe.toml", '[general]\nauto_break_gap = "off"\n')
    assert load_config(tmp_path / "utagoe.toml").auto_break_gap == 0.0


def test_auto_break_gap_broken_falls_back(tmp_path: Path) -> None:
    for body in (
        '[general]\nauto_break_gap = "long"\n',
        "[general]\nauto_break_gap = true\n",
    ):
        write_config(tmp_path / "utagoe.toml", body)
        assert load_config(tmp_path / "utagoe.toml").auto_break_gap == 3.0
