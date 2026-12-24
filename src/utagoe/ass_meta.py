"""ASS-side metadata conventions.

- Editable metadata lives in ``Comment`` events only (never ``Dialogue``):
  ``Actor`` is ``UTAGOE:META``, ``Effect`` is the UpperCamelCase key
  (``Title``, ``Artist``, ...), ``Text`` is the value.
- Per-file tool config (lint overrides, ...) lives in ``Comment`` events
  with ``Actor`` ``UTAGOE:CONFIG`` (``Effect`` names the setting).
- Dialogue ``Actor`` carries the performing agent (``ttm:agent`` in TTML).
- Dialogue ``Effect`` holds space-separated tokens (``Break``,
  ``Apple:Background`` for background vocals). Legacy casings (``break``,
  ``APPLE:BG``, ...) still read the same; only the canonical forms are
  written.
- Informational ``[Script Info]`` headers (per libass) are parsed read-only.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, NamedTuple

import ass

if TYPE_CHECKING:
    # Runtime import would cycle: lyrics/__init__ pulls converters that
    # import this module. read_metadata imports it lazily instead.
    from utagoe.lyrics.models import Metadata

#: Aegisub dummy video reference: ``?dummy:<fps>:<frames>:...``.
_DUMMY_RE = re.compile(r"\?dummy:([\d.]+):(\d+)")

#: Actor marker for editable metadata comments.
META_ACTOR = "UTAGOE:META"

#: Actor marker for inline per-file tool config comments.
CONFIG_ACTOR = "UTAGOE:CONFIG"

#: Effect token marking background vocals (Apple ``x-bg``).
BG_TOKEN = "Apple:Background"

#: Effect token marking a short instrumental break (no empty line).
BREAK_TOKEN = "Break"

#: Lowercase legacy spellings mapped onto their canonical Effect token.
#: Readers accept these (plus any casing); writers emit the canonical form.
LEGACY_EFFECT_TOKENS: dict[str, str] = {
    "break": BREAK_TOKEN,
    "apple:bg": BG_TOKEN,
    "apple:background": BG_TOKEN,
}


def canonical_effect_token(token: str) -> str | None:
    """Map an Effect token to canonical casing (``None`` when unknown).

    Matches case-insensitively, so ``break``, ``BREAK``, ``APPLE:BG``,
    and ``apple:background`` all resolve. ``Lint:Skip``-family tokens
    keep their payload and only get a canonical prefix.
    """
    low = token.lower()
    if low in LEGACY_EFFECT_TOKENS:
        return LEGACY_EFFECT_TOKENS[low]
    if low == "lint:skip":
        return "Lint:Skip"
    if low.startswith("lint:skip:"):
        return "Lint:Skip:" + token[len("lint:skip:") :]
    return None


#: (UpperCamelCase key, Metadata field) table shared by reader and writer.
META_FIELDS: tuple[tuple[str, str], ...] = (
    ("Title", "title"),
    ("Artist", "artist"),
    ("Album", "album"),
    ("Author", "author"),
    ("Lyricist", "lyricist"),
    ("CreatedBy", "created_by"),
    ("Length", "length"),
    ("Language", "language"),
    ("Tool", "tool"),
    ("MusicBrainzRecording", "musicbrainz_recording"),
    ("MusicBrainzWork", "musicbrainz_work"),
    ("MusicBrainzRelease", "musicbrainz_release"),
    ("MusicBrainzArtists", "musicbrainz_artists"),
    ("AcoustIDFingerprint", "acoustid_fingerprint"),
    ("ASIN", "asin"),
    ("ISRC", "isrc"),
)

#: UpperCamelCase comment keys mapped onto :class:`Metadata` fields.
META_KEYS: dict[str, str] = dict(META_FIELDS)


#: libass informational ``[Script Info]`` headers mapped onto fields.
SCRIPT_HEADER_KEYS: dict[str, str] = {
    "Title": "title",
    "Original Script": "original_script",
    "Original Translation": "original_translation",
    "Original Editing": "original_editing",
    "Original Timing": "original_timing",
    "Script Updated By": "script_updated_by",
    "Update Details": "update_details",
}


class ScriptHeaders(NamedTuple):
    """Informational ``[Script Info]`` headers (libass, rendering-neutral)."""

    title: str = ""
    original_script: str = ""
    original_translation: str = ""
    original_editing: str = ""
    original_timing: str = ""
    script_updated_by: str = ""
    update_details: str = ""
    extra: tuple[str, ...] = ()


def parse_script_info(info: Mapping[str, object]) -> ScriptHeaders:
    """Parse libass informational headers out of ``doc.info``."""
    raw_extra = info.get("!", ())
    extra: tuple[str, ...]
    if isinstance(raw_extra, str):
        extra = (raw_extra,)
    elif isinstance(raw_extra, (list, tuple)):
        extra = tuple(str(v) for v in raw_extra)
    else:
        extra = ()
    return ScriptHeaders(
        **{
            field: str(info.get(header, ""))
            for header, field in SCRIPT_HEADER_KEYS.items()
        },
        extra=extra,
    )


def effect_tokens(effect: str | None) -> list[str]:
    """Split a space-separated ``Effect`` field into tokens."""
    return effect.split() if effect else []


def dialogues(doc: ass.Document, *, ordered: bool = False) -> list[ass.Dialogue]:
    """Collect Dialogue events, optionally sorted by start time.

    Matches on the class name (as libass tooling does) rather than bare
    ``isinstance``, so duck-typed events keep working.
    """
    found = [
        event
        for event in doc.events
        if type(event).__name__ == "Dialogue" and isinstance(event, ass.Dialogue)
    ]
    if ordered:
        found.sort(key=lambda event: event.start)
    return found


def parse_garbage_duration(garbage: Mapping[str, object] | None) -> float | None:
    """Read the duration from Aegisub dummy video length (``None`` if absent).

    Understands ``Video File: ?dummy:<fps>:<frames>:...`` as written by
    Aegisub and utagoe itself (100 fps centisecond frames).
    """
    if not garbage:
        return None
    video = garbage.get("Video File")
    if not isinstance(video, str):
        return None
    match = _DUMMY_RE.match(video.strip())
    if not match:
        return None
    try:
        fps = float(match.group(1))
    except ValueError:
        return None
    if fps <= 0:
        return None
    return int(match.group(2)) / fps


def read_garbage_keyframes(garbage: Mapping[str, object] | None) -> str | None:
    """Read the ``Keyframes File`` garbage entry (``None`` if absent).

    Returns the stored value untouched: absolute as-is, relative
    resolved against the ASS file's own directory by the caller.
    """
    if not garbage:
        return None
    value = garbage.get("Keyframes File")
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def read_metadata(doc: ass.Document) -> Metadata:
    """Read editable metadata from ``UTAGOE:META`` comments (comments only).

    ``[Script Info]`` headers are the fallback (``Title`` → title,
    ``Script Updated By`` → created_by, ``Original Script`` → created_by);
    comment keys override them.
    """
    from utagoe.lyrics.models import Metadata

    headers = parse_script_info(doc.info)
    metadata = Metadata(
        title=headers.title,
        created_by=headers.script_updated_by or headers.original_script,
    )

    for event in doc.events:
        if type(event).__name__ != "Comment":
            continue
        if (event.name or "").strip() != META_ACTOR:
            continue
        effect = (event.effect or "").strip()
        if effect in META_KEYS:
            setattr(metadata, META_KEYS[effect], event.text or "")

    return metadata
