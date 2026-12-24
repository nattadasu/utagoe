"""Compact enhanced LRC down to plain LRC.

Strips inline word timing (``<mm:ss.xx>``) so the result plays on devices
that only understand plain LRC. line timestamps, headers, and everything
else stay byte-identical.
"""

from __future__ import annotations

from typing import NamedTuple

from utagoe.lyrics.lrc import INLINE_TIMESTAMP_RE


class CompactStats(NamedTuple):
    """How many word timestamps ``compact_lrc`` removed."""

    tags_removed: int


def compact_lrc(content: str) -> tuple[str, CompactStats]:
    """Strip inline word timing from LRC/ELRC content (plain LRC out)."""
    tags_removed = len(INLINE_TIMESTAMP_RE.findall(content))
    return INLINE_TIMESTAMP_RE.sub("", content), CompactStats(tags_removed)
