"""Break markers shared by text lyric writers.

A *break* marks an instrumental gap where formats carry no end times:
a bare ``[mm:ss.xx]`` in LRC/ELRC, a blank line in Lyricsfile ``plain``
and TXT. Empty dialogues mark their start; ``Break`` lines mark their
end, as do lyric lines followed by at least ``auto_break_gap`` seconds
of silence — and the trailing lyric always marks its end, so players
(and re-imports) know where the last line stops. Timed formats need
none of this: gaps stay implicit in their line timing.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import NamedTuple

import ass

from utagoe.ass_meta import (
    BREAK_TOKEN,
    CONFIG_ACTOR,
    canonical_effect_token,
    effect_tokens,
)
from utagoe.lyrics.karaoke import Word, parse_karaoke

#: Silence before the next dialogue that auto-marks a break (seconds).
AUTO_BREAK_GAP = 3.0

#: ``UTAGOE:CONFIG`` effect key for the per-file auto-break threshold.
AUTO_BREAK_GAP_KEY = "AutoBreakGap"

#: Values meaning "no automatic breaks" (forced markers still apply).
_DISABLED_VALUES = frozenset({"off", "none", "false", "disabled"})

_DURATION_RE = re.compile(r"^([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*([a-z]*)$")


class MarkedLine(NamedTuple):
    """One dialogue with parsed text plus its optional break timestamp."""

    start: float
    end: float
    plain: str
    words: list[Word]
    marker: float | None


def mark_breaks(
    dialogues_list: Sequence[ass.Dialogue], *, auto_break_gap: float = AUTO_BREAK_GAP
) -> list[MarkedLine]:
    """Parse dialogues once, attaching at most one break marker each.

    Empty dialogues mark their start; lyric lines mark their end when
    forced (``Break`` effect), automatic (a gap of at least
    ``auto_break_gap`` before the next dialogue starts), or trailing
    the file. A gap of zero or less disables automatic marks; forced
    and trailing ones still apply.
    """
    marked: list[MarkedLine] = []
    for index, dialogue in enumerate(dialogues_list):
        start = dialogue.start.total_seconds()
        end = max(dialogue.end.total_seconds(), start)
        plain, words = parse_karaoke(dialogue.text or "", start)
        if not plain.strip() and not words:
            marked.append(MarkedLine(start, end, plain, words, start))
            continue
        marker: float | None = None
        last = index + 1 >= len(dialogues_list)
        gap = dialogues_list[index + 1].start.total_seconds() - end if not last else 0.0
        if (
            _has_break_effect(dialogue.effect)
            or last
            or (auto_break_gap > 0 and gap >= auto_break_gap)
        ):
            marker = end
        marked.append(MarkedLine(start, end, plain, words, marker))
    return marked


def _has_break_effect(effect: str | None) -> bool:
    """Check an effect field for the ``Break`` token (any casing)."""
    return any(
        canonical_effect_token(token) == BREAK_TOKEN for token in effect_tokens(effect)
    )


def parse_break_duration(text: str) -> float:
    """Parse an auto-break threshold into seconds (``0.0`` disables).

    Bare numbers read as milliseconds (``3000``), with explicit
    ``ms``, ``cs`` (centiseconds), and ``s`` suffixes (``3000ms``,
    ``300cs``, ``3s``). ``off``/``none`` (and zero) disable automatic
    marks. Raises :class:`ValueError` on anything else, including
    negative durations.
    """
    cleaned = text.strip().lower()
    if not cleaned:
        raise ValueError("invalid break duration: '' (try '3000', '3s', or 'off')")
    if cleaned in _DISABLED_VALUES:
        return 0.0
    match = _DURATION_RE.match(cleaned)
    if not match:
        raise ValueError(
            f"invalid break duration: {text.strip()!r} (try '3000', '3s', or 'off')"
        )
    amount, unit = float(match.group(1)), match.group(2)
    if unit in ("", "ms"):
        seconds = amount / 1000.0
    elif unit == "cs":
        seconds = amount / 100.0
    elif unit == "s":
        seconds = amount
    else:
        raise ValueError(
            f"invalid break duration: {text.strip()!r} (try '3000', '3s', or 'off')"
        )
    if seconds < 0:
        raise ValueError(
            f"invalid break duration: {text.strip()!r} (must not be negative)"
        )
    return seconds


def resolve_auto_break_gap(
    doc: ass.Document | None, fallback: float | None = None
) -> float:
    """Resolve the auto-break threshold for a document (seconds).

    A ``UTAGOE:CONFIG`` ``AutoBreakGap`` comment wins (last valid one),
    then ``fallback`` (the ``utagoe.toml`` value), then the default.
    Invalid comments are ignored.
    """
    if doc is not None:
        gap = AUTO_BREAK_GAP
        seen = False
        for event in doc.events:
            if type(event).__name__ != "Comment":
                continue
            if (event.name or "").strip() != CONFIG_ACTOR:
                continue
            if (event.effect or "").strip().lower() != AUTO_BREAK_GAP_KEY.lower():
                continue
            try:
                gap = parse_break_duration(event.text or "")
            except ValueError:
                continue
            seen = True
        if seen:
            return gap
    if fallback is not None:
        return fallback
    return AUTO_BREAK_GAP


def join_text_parts(parts: list[str]) -> str:
    """Join lyric lines, keeping single blank lines for breaks.

    Consecutive blanks (a ``Break`` ending landing on an instrumental
    gap) collapse into one, and trailing blanks (trailing silence) are
    dropped; the result always ends with a single newline.
    """
    collapsed: list[str] = []
    for part in parts:
        if part == "" and collapsed and collapsed[-1] == "":
            continue
        collapsed.append(part)
    while collapsed and collapsed[-1] == "":
        collapsed.pop()
    return "\n".join(collapsed) + "\n"
