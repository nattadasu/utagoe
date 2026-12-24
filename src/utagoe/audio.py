"""Audio helpers: duration probing and tag reading."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import mutagen
import typer

from utagoe.lyrics.models import AudioTags

_FFPROBE_CMD = [
    "ffprobe",
    "-v",
    "error",
    "-show_entries",
    "format=duration",
    "-of",
    "default=noprint_wrappers=1:nokey=1",
]


def _mutagen_duration(file_path: Path) -> float | None:
    try:
        audio = mutagen.File(file_path)
    except Exception:  # noqa: BLE001 - fall through to external probers
        return None
    if audio is None or audio.info is None:
        return None
    return float(audio.info.length)


def _command_duration(cmd: list[str], scale: float = 1.0) -> float | None:
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        return float(result.stdout.strip()) * scale
    except (subprocess.CalledProcessError, FileNotFoundError, ValueError):
        return None


def get_audio_duration(file_path: Path) -> float:
    """Return audio duration in seconds via mutagen, mediainfo, or ffprobe."""
    target = str(file_path)
    if (duration := _mutagen_duration(file_path)) is not None:
        return duration
    if (
        duration := _command_duration(
            ["mediainfo", "--Output=General;%Duration%", target], 0.001
        )
    ) is not None:
        return duration
    if (duration := _command_duration([*_FFPROBE_CMD, target])) is not None:
        return duration
    typer.echo(
        "Error: failed to get duration. Ensure ffprobe/mediainfo is installed "
        "or the file is valid audio.",
        err=True,
    )
    sys.exit(1)


def _to_text(item: Any) -> str | None:
    """Clean one tag value; ``None`` for empty or non-text pairs."""
    if item is None:
        return None
    if isinstance(item, str):
        return item.strip() or None
    if isinstance(item, bytes):
        return item.decode("utf-8", errors="replace").strip() or None
    if isinstance(item, (tuple, list)):
        return None  # e.g. MP4 ``(track, total)`` pairs
    return str(item).strip() or None


def _to_list(value: Any) -> list[str]:
    """Flatten a tag value (scalar or list) into clean strings."""
    items = value if isinstance(value, list) else [value]
    return [text for item in items if (text := _to_text(item))]


def _normalize_key(key: Any) -> str:
    """Normalize tag keys across MP4/Vorbis/ID3 spellings."""
    text = str(key)
    # MP4 freeform: ``----:com.apple.iTunes:NAME`` -> ``NAME``.
    if text.startswith("----:"):
        text = text.rsplit(":", 1)[-1]
    return text.strip().lower().replace(" ", "_").replace("-", "_")


def _raw_tag_map(raw: Any) -> dict[str, list[str]]:
    """Index raw (non-easy) tags by normalized key."""
    try:
        items = list(raw.items())
    except Exception:  # noqa: BLE001 - not a mapping; no fallback
        return {}
    flat: dict[str, list[str]] = {}
    for key, value in items:
        if texts := _to_list(value):
            flat.setdefault(_normalize_key(key), []).extend(texts)
    return flat


def _lookup(source: Any, keys: tuple[str, ...], *, join: bool) -> str | None:
    """First matching key's value (joined when the field holds a list)."""
    get = getattr(source, "get", None)
    if get is None:
        return None
    for key in keys:
        if texts := _to_list(get(key)):
            return " ".join(texts) if join else texts[0]
    return None


#: AudioTags field -> (easy keys, raw keys, join list values).
_FIELD_SPECS: dict[str, tuple[tuple[str, ...], tuple[str, ...], bool]] = {
    "title": (("title",), ("title", "©nam", "tit2"), False),
    "artist": (("artist", "albumartist"), ("artist", "©art", "tpe1"), False),
    "album": (("album",), ("album", "©alb", "talb"), False),
    "language": (("language", "lang"), ("language", "lang", "©lan", "tlan"), False),
    "musicbrainz_recording": (
        ("musicbrainz_trackid", "musicbrainz_recordingid", "recording_id"),
        ("musicbrainz_trackid", "musicbrainz_recordingid", "recording_id"),
        False,
    ),
    "musicbrainz_work": (
        ("musicbrainz_workid", "work_id"),
        ("musicbrainz_workid", "work_id"),
        False,
    ),
    "musicbrainz_release": (
        (
            "musicbrainz_albumid",
            "musicbrainz_releaseid",
            "musicbrainz_release_id",
            "release_id",
        ),
        (
            "musicbrainz_albumid",
            "musicbrainz_releaseid",
            "musicbrainz_release_id",
            "release_id",
        ),
        False,
    ),
    "musicbrainz_artists": (
        ("musicbrainz_artistid", "musicbrainz_artist_id", "musicbrainz_artists"),
        ("musicbrainz_artistid", "musicbrainz_artist_id", "musicbrainz_artists"),
        True,
    ),
    "acoustid_fingerprint": (
        ("acoustid_fingerprint", "chromaprint_fingerprint"),
        (
            "acoustid_fingerprint",
            "acoustid_fingerprint_id",
            "chromaprint_fingerprint",
            "musicip_fingerprint",
        ),
        False,
    ),
    "asin": (("asin",), ("asin",), False),
    "isrc": (("isrc",), ("isrc",), False),
}


def format_length(duration: float) -> str:
    """Format seconds as LRC ``mm:ss.xx`` length (matches lyric timestamps)."""
    total = max(0.0, duration)
    minutes = int(total // 60)
    return f"{minutes:02d}:{total - minutes * 60:05.2f}"


def read_audio_tags(file_path: Path) -> AudioTags:
    """Best-effort read of title/artist/album tags; never raises."""
    try:
        easy: Any = mutagen.File(file_path, easy=True)
    except Exception:  # noqa: BLE001 - unreadable file still inits fine
        easy = None
    try:
        raw: Any = mutagen.File(file_path, easy=False)
    except Exception:  # noqa: BLE001 - easy tags already collected
        raw = None
    if easy is None and raw is None:
        return {}
    # EasyMP4 maps only a handful of freeform keys, so ISRC/AcoustID/
    # language/work IDs stay invisible there; the raw map recovers them.
    flat = _raw_tag_map(raw) if raw is not None else {}

    tags: AudioTags = {}
    for field_name, (easy_keys, raw_keys, join) in _FIELD_SPECS.items():
        value: str | None = None
        if easy is not None:
            value = _lookup(easy, easy_keys, join=join)
        if value is None and flat:
            value = _lookup(flat, raw_keys, join=join)
        if value:
            tags[field_name] = value  # type: ignore[literal-required]
    return tags
