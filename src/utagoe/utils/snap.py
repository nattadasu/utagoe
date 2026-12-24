"""Snap ASS event boundaries to the nearest keyframe.

Each ``Dialogue``/``Comment`` boundary moves to the closest keyframe
time when that keyframe is within the drift cap; anything farther away
stays put, and lines never collapse or invert. Metadata and per-file
config comments (``UTAGOE:META``, ``UTAGOE:CONFIG`` actors) are left
untouched.
"""

from __future__ import annotations

import bisect
import datetime
from typing import NamedTuple

import ass

from utagoe.ass_meta import CONFIG_ACTOR, META_ACTOR

#: Actors whose events are never snapped.
_EXCLUDED_ACTORS = frozenset({META_ACTOR, CONFIG_ACTOR})


class SnapStats(NamedTuple):
    """How many boundaries ``snap_document`` moved."""

    lines_changed: int
    starts_snapped: int
    ends_snapped: int


def _nearest(times: list[float], moment: float, max_drift: float) -> float | None:
    """Closest keyframe time within ``max_drift`` (``None`` to stay put)."""
    if not times:
        return None
    at = bisect.bisect_left(times, moment)
    found: float | None = None
    found_drift = max_drift
    for index in (at - 1, at):
        if 0 <= index < len(times):
            drift = abs(times[index] - moment)
            if drift <= max_drift and (found is None or drift < found_drift):
                found, found_drift = times[index], drift
    if found is None or found == moment:
        return None  # too far away, or already exactly on it
    return found


def snap_document(
    doc: ass.Document, keyframe_times: list[float], max_drift_seconds: float
) -> SnapStats:
    """Snap event boundaries to keyframe times (in seconds, sorted inside).

    Returns what moved. Events with excluded actors are skipped, and a
    line is left alone when snapping would collapse or invert it.
    """
    times = sorted(keyframe_times)
    lines = starts = ends = 0
    for event in doc.events:
        if type(event).__name__ not in ("Dialogue", "Comment"):
            continue
        if (event.name or "").strip() in _EXCLUDED_ACTORS:
            continue
        start = event.start.total_seconds()
        end = event.end.total_seconds()
        snapped_start = _nearest(times, start, max_drift_seconds)
        snapped_end = _nearest(times, end, max_drift_seconds)
        final_start = snapped_start if snapped_start is not None else start
        final_end = snapped_end if snapped_end is not None else end
        if final_end <= final_start:
            continue
        if snapped_start is not None:
            event.start = datetime.timedelta(seconds=snapped_start)
            starts += 1
        if snapped_end is not None:
            event.end = datetime.timedelta(seconds=snapped_end)
            ends += 1
        if snapped_start is not None or snapped_end is not None:
            lines += 1
    return SnapStats(lines, starts, ends)
