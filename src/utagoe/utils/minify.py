"""Minify ASS files for delivery.

Drops ``Comment`` events that carry neither metadata (``UTAGOE:META``)
nor inline tool config (``UTAGOE:CONFIG``), strips ``{...}`` override
blocks without karaoke timing (karaoke ``{\\k}`` tags are lyric data
and stay), removes styles no event references, and deletes bloat
sections (``Aegisub Project Garbage``, ``[Fonts]``,
``[Graphics]``) plus stray ``!`` script-info keys. dialogue timing,
text, and metadata are untouched.
"""

from __future__ import annotations

import re
from typing import NamedTuple

import ass

from utagoe.ass_meta import CONFIG_ACTOR, META_ACTOR

#: Any ``{...}`` override block (karaoke text never contains ``{``/``}``).
_BLOCK_RE = re.compile(r"\{[^{}]*\}")

#: Karaoke timing tags (``\k``, ``\K``, ``\kf``, ``\ko``, ``\kt``, ...).
_KARAOKE_TOKEN_RE = re.compile(r"\\[kK][a-z]*\d+(?:\.\d+)?")

#: Script-info keys python-ass keeps from unknown ``!`` header lines.
_JUNK_INFO_PREFIX = "!"

#: Sections that are not needed for lyric delivery.
_JUNK_SECTIONS = frozenset(
    {
        "aegisub project garbage",
        "fonts",
        "graphics",
    }
)

#: Comment actors worth keeping (metadata + inline tool config).
_KEPT_COMMENT_ACTORS = frozenset({META_ACTOR, CONFIG_ACTOR})


class MinifyStats(NamedTuple):
    """What ``minify_ass`` dropped from the document."""

    overrides_removed: int
    styles_removed: int
    comments_removed: int
    garbage_removed: bool


def _minify_text(text: str) -> tuple[str, int]:
    """Strip non-karaoke override blocks; return new text + blocks dropped."""
    dropped = 0

    def _replace(match: re.Match[str]) -> str:
        nonlocal dropped
        block = match.group(0)
        tokens = _KARAOKE_TOKEN_RE.findall(block[1:-1])
        if not tokens:
            dropped += 1
            return ""  # pure comment or styling override
        if "".join(tokens) == block[1:-1]:
            return block  # karaoke only, keep as is
        dropped += 1
        return "{" + "".join(tokens) + "}"  # mixed: keep timing, drop styling

    return _BLOCK_RE.sub(_replace, text), dropped


def _prune_comments(doc: ass.Document) -> int:
    """Drop comments without metadata or inline config; return count."""
    kept = [
        event
        for event in doc.events
        if type(event).__name__ != "Comment"
        or (event.name or "").strip() in _KEPT_COMMENT_ACTORS
    ]
    removed = len(doc.events) - len(kept)
    doc.events = kept
    return removed


def minify_ass(doc: ass.Document) -> MinifyStats:
    """Minify an ASS document in place; return what was dropped."""
    comments_removed = _prune_comments(doc)

    overrides = 0
    for event in doc.events:
        if type(event).__name__ not in ("Dialogue", "Comment"):
            continue
        text = event.text or ""
        if "{" not in text:
            continue
        new_text, dropped = _minify_text(text)
        if dropped:
            event.text = new_text
            overrides += dropped

    used = {
        event.style
        for event in doc.events
        if type(event).__name__ in ("Dialogue", "Comment") and event.style
    }
    kept = [style for style in doc.styles if style.name in used]
    styles_removed = len(doc.styles) - len(kept)
    doc.styles = kept

    garbage_removed = False
    for name in [name for name in doc.sections if name.casefold() in _JUNK_SECTIONS]:
        del doc.sections[name]
        garbage_removed = True
    for key in [key for key in doc.info if key.startswith(_JUNK_INFO_PREFIX)]:
        del doc.info[key]
        garbage_removed = True

    return MinifyStats(overrides, styles_removed, comments_removed, garbage_removed)
