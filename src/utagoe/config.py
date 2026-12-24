"""Project config resolution and loading (``utagoe.toml``).

The config file is autoresolved by walking upward from the current working
directory (or an explicit start path). If no file is found, sensible
defaults rooted at the current directory are used.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

from utagoe.lint.codes import normalize_code
from utagoe.lyrics.breaks import AUTO_BREAK_GAP, parse_break_duration

CONFIG_FILENAME = "utagoe.toml"

_PLATFORM_KEYS: dict[str, str] = {
    "linux": "linux",
    "win": "windows",
    "darwin": "darwin",
}


@dataclass
class UtagoeConfig:
    """Resolved project configuration."""

    project_root: Path
    config_path: Path | None = None
    library_root: Path | None = None
    ass_dir: Path = field(default_factory=lambda: Path.cwd() / "ass")
    disabled_rules: set[str] = field(default_factory=set)
    allowed_uppers: set[str] = field(default_factory=set)
    max_line_length: int = 80
    auto_break_gap: float = AUTO_BREAK_GAP

    @property
    def uses_config_file(self) -> bool:
        return self.config_path is not None


def resolve_config_path(start: Path | None = None) -> Path | None:
    """Search ``start`` and its parents for ``utagoe.toml``."""
    current = (start or Path.cwd()).resolve()
    for candidate in (current, *current.parents):
        config_file = candidate / CONFIG_FILENAME
        if config_file.is_file():
            return config_file
    return None


def find_project_root(start: Path | None = None) -> Path:
    """Return the directory containing ``utagoe.toml``, else ``cwd``."""
    config_path = resolve_config_path(start)
    if config_path is not None:
        return config_path.parent
    return (start or Path.cwd()).resolve()


def _section(data: dict[str, Any], name: str) -> dict[str, Any]:
    section = data.get(name, {})
    return section if isinstance(section, dict) else {}


def _library_root(general: dict[str, Any]) -> Path | None:
    roots = general.get("root")
    if not isinstance(roots, dict):
        return None
    for prefix, key in _PLATFORM_KEYS.items():
        if sys.platform.startswith(prefix):
            value = roots.get(key)
            return Path(str(value)).expanduser() if value else None
    return None


def _normalize_lint_code(raw: str) -> str | None:
    """Normalize a lint code, dropping the disable-everything wildcard."""
    code = normalize_code(raw)
    return None if code == "*" else code


def _auto_break_gap(general: dict[str, Any]) -> float:
    """Read the auto-break threshold (numbers are ms, strings take units).

    Accepts ``3000``/``3000.0`` (milliseconds), ``"3000ms"``,
    ``"300cs"``, ``"3s"``, and ``"off"``; anything else (including
    booleans) falls back to the default.
    """
    raw = general.get("auto_break_gap", AUTO_BREAK_GAP)
    if isinstance(raw, bool):
        return AUTO_BREAK_GAP
    try:
        return parse_break_duration(str(raw))
    except ValueError:
        return AUTO_BREAK_GAP


def load_config(config_path: Path | None = None) -> UtagoeConfig:
    """Load config from ``config_path`` (autoresolved when omitted)."""
    resolved = config_path.resolve() if config_path else resolve_config_path()
    if resolved is None:
        root = Path.cwd().resolve()
        return UtagoeConfig(project_root=root, ass_dir=root / "ass")

    try:
        data = tomllib.loads(resolved.read_text(encoding="utf-8"))
    except OSError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    general, lint = _section(data, "general"), _section(data, "lint")

    ass_dir = Path(str(general.get("ass_dir", "ass"))).expanduser()
    if not ass_dir.is_absolute():
        ass_dir = resolved.parent / ass_dir

    disabled = lint.get("disabled_rules", [])
    allowed = lint.get("allowed_uppers", [])
    try:
        max_line_length = int(lint.get("max_line_length", 80))
    except (TypeError, ValueError):
        max_line_length = 80

    normalized_disabled: set[str] = set()
    if isinstance(disabled, list):
        for raw in disabled:
            code = _normalize_lint_code(str(raw))
            if code is not None:
                normalized_disabled.add(code)

    normalized_uppers: set[str] = set()
    if isinstance(allowed, list):
        for raw in allowed:
            word = str(raw).strip()
            if word:
                normalized_uppers.add(word)

    return UtagoeConfig(
        project_root=resolved.parent,
        config_path=resolved,
        library_root=_library_root(general),
        ass_dir=ass_dir,
        disabled_rules=normalized_disabled,
        allowed_uppers=normalized_uppers,
        max_line_length=max_line_length,
        auto_break_gap=_auto_break_gap(general),
    )
