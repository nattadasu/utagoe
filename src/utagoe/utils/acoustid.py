"""AcoustID fingerprinting for audio files.

Requires an external fingerprint tool (``fpcalc`` or ``chromaprint``) on
``PATH``.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import ass
import mutagen

from utagoe.ass_builder import dump_document

#: External fingerprint tool names, tried in order.
_EXTERNAL_TOOLS = ("fpcalc", "chromaprint")

#: Metadata marker used to tag the AcoustID comment line in an ASS file.
META_ACTOR = "UTAGOE:META"
META_EFFECT = "AccoustIDFingerprint"


def _fallback_tool_dirs() -> list[Path]:
    """Return common OS-specific install directories for fpcalc/chromaprint."""
    if sys.platform == "darwin":
        return [Path("/opt/homebrew/bin"), Path("/usr/local/bin")]
    if sys.platform == "win32":
        dirs: list[Path] = [
            Path.home() / "scoop" / "shims",
            Path.home() / "scoop" / "apps" / "chromaprint" / "current",
            Path(os.environ.get("ProgramData", r"C:\ProgramData"))
            / "chocolatey"
            / "bin",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Chromaprint",
        ]
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            dirs.append(Path(local_app_data) / "Microsoft" / "WinGet" / "Links")
        return dirs
    return []


def find_external_tool() -> str | None:
    """Return the path to an external fingerprint tool, or ``None``."""
    for name in _EXTERNAL_TOOLS:
        path = shutil.which(name)
        if path:
            return path
    suffix = ".exe" if sys.platform == "win32" else ""
    for directory in _fallback_tool_dirs():
        for name in _EXTERNAL_TOOLS:
            candidate = directory / f"{name}{suffix}"
            if candidate.is_file():
                return str(candidate)
    return None


def _copy_to_clipboard(text: str) -> None:
    """Copy ``text`` to the OS clipboard using platform tools (no extra deps)."""
    if sys.platform == "darwin":
        cmd = ["pbcopy"]
    elif sys.platform.startswith("linux"):
        cmd = (
            ["wl-copy"]
            if shutil.which("wl-copy")
            else ["xclip", "-selection", "clipboard"]
        )
    elif sys.platform == "win32":
        cmd = ["clip"]
    else:
        cmd = []
    if not cmd:
        return
    try:
        subprocess.run(cmd, input=text.encode("utf-8"), check=True, timeout=5)
    except (subprocess.SubprocessError, OSError, FileNotFoundError):
        pass


def _external_fingerprint(tool: str, audio_path: Path) -> str:
    """Run an external fingerprint tool and return the fingerprint string."""
    try:
        result = subprocess.run(
            [tool, str(audio_path)],
            capture_output=True,
            text=True,
            check=True,
            timeout=300,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        raise RuntimeError(f"external fingerprint tool failed: {exc}") from exc
    for line in result.stdout.splitlines():
        line = line.strip()
        if line.startswith("FINGERPRINT="):
            return line.split("=", 1)[1]
        if line.startswith("FINGERPRINT:"):
            return line.split(":", 1)[1]
    # Fallback: treat the whole (trimmed) stdout as the fingerprint.
    return result.stdout.strip()


def _tag_value_to_text(raw: object) -> str:
    """Coerce one mutagen tag value into a stripped string."""
    if isinstance(raw, list):
        raw = raw[0] if raw else ""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="ignore").strip()
    text = getattr(raw, "text", raw)
    if isinstance(text, list):
        text = text[0] if text else ""
    return str(text).strip()


def read_embedded_acoustid(audio_path: Path | str) -> str | None:
    """Return an existing AcoustID fingerprint from the audio file's tags, or ``None``."""
    try:
        audio = mutagen.File(audio_path)
    except Exception:  # noqa: BLE001
        return None
    if not audio or not audio.tags:
        return None

    for key, value in audio.tags.items():
        norm = str(key).lower()
        if norm in (
            "acoustid_fingerprint",
            "txxx:acoustid fingerprint",
            "----:com.apple.itunes:acoustid fingerprint",
        ):
            text = _tag_value_to_text(value)
            if text:
                return text
    return None


def fingerprint(audio_path: Path | str) -> str:
    """Return the AcoustID fingerprint for ``audio_path``.

    Requires ``fpcalc`` or ``chromaprint`` on ``PATH``.
    """
    audio_file = Path(audio_path)
    if not audio_file.exists():
        raise FileNotFoundError(f"audio file not found: {audio_file}")
    tool = find_external_tool()
    if not tool:
        raise RuntimeError(
            "no external fingerprint tool (fpcalc/chromaprint) found on "
            "PATH -- install chromaprint/fpcalc to compute AcoustID fingerprints"
        )
    return _external_fingerprint(tool, audio_file)


def fingerprint_and_copy(audio_path: Path | str) -> str:
    """Compute the fingerprint, copy it to the clipboard, and return it."""
    fp = fingerprint(audio_path)
    _copy_to_clipboard(fp)
    return fp


def apply_to_ass(ass_path: Path | str, fingerprint: str) -> None:
    """Write ``fingerprint`` into the ASS ``Comment`` line where::

        Actor == UTAGOE:META
        Effect == AccoustIDFingerprint

    Creates the line if it does not exist. Rewrites the file in place.
    """
    ass_file = Path(ass_path)
    if not ass_file.exists():
        raise FileNotFoundError(f"ASS file not found: {ass_file}")

    with open(ass_file, encoding="utf-8-sig") as f:
        doc = ass.parse(f)

    target = None
    for event in doc.events:
        if type(event).__name__ != "Comment":
            continue
        if (event.name or "").strip() != META_ACTOR:
            continue
        if (event.effect or "").strip() != META_EFFECT:
            continue
        target = event
        break

    if target is None:
        target = ass.Comment()
        target.name = META_ACTOR
        target.effect = META_EFFECT
        target.text = ""
        doc.events.append(target)

    target.text = fingerprint

    ass_file.write_text(dump_document(doc), encoding="utf-8")
