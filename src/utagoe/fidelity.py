"""Fidelity warnings for conversions that gain or lose information.

Aspects are read off the hub ASS document, so every directed pair is
covered without per-pair rules. Warnings never block the conversion.
"""

from __future__ import annotations

import ass

from utagoe.ass_meta import (
    BG_TOKEN,
    canonical_effect_token,
    dialogues,
    effect_tokens,
)
from utagoe.lyrics.karaoke import parse_karaoke
from utagoe.styles import SectionStyle, resolve_style

_ASPECT_LABELS = {
    "timing": "timing",
    "words": "word timing",
    "sections": "sections",
    "actors": "performers",
    "bg": "background marks",
    "furigana": "furigana readings",
}

#: What each target format can carry.
_SUPPORTS: dict[str, set[str]] = {
    "ass": {"timing", "words", "sections", "actors", "bg", "furigana"},
    "ttml": {"timing", "words", "sections", "actors", "bg"},
    "lyricsfile": {"timing", "words"},
    "kra": {"timing", "words"},
    "yrc": {"timing", "words"},
    "qrc": {"timing", "words"},
    "krc": {"timing", "words"},
    "elrc": {"timing", "words"},
    "lrc": {"timing"},
    "srt": {"timing"},
    "vtt": {"timing", "words", "sections", "actors", "bg", "furigana"},
    "plaintext": set(),
}

_TIMED_TARGETS = {
    "ass",
    "ttml",
    "lyricsfile",
    "kra",
    "yrc",
    "qrc",
    "krc",
    "elrc",
    "lrc",
    "srt",
    "vtt",
}
_WORD_TIMED_TARGETS = {"ass", "ttml", "lyricsfile", "kra", "yrc", "qrc", "krc", "elrc"}

#: Targets where overlapping cues stack on screen (ASS/TTML/Lyricsfile
#: keep overlap legally; LRC drops end times so overlap is irrelevant).
_OVERLAP_WARN_TARGETS = {"srt", "vtt"}


def _overlap_count(doc: ass.Document) -> int:
    """Count Dialogue pairs where the next line starts before the current ends."""
    spans = sorted(
        (
            event.start.total_seconds(),
            max(event.end.total_seconds(), event.start.total_seconds()),
        )
        for event in dialogues(doc)
        if (event.text or "").strip()
    )
    overlaps = 0
    current_end: float | None = None
    for start, end in spans:
        if current_end is not None and start < current_end - 1e-9:
            overlaps += 1
        current_end = max(end, current_end) if current_end is not None else end
    return overlaps


def doc_aspects(doc: ass.Document) -> set[str]:
    """Collect the lyric aspects present in an ASS document."""
    aspects: set[str] = set()
    for event in doc.events:
        if type(event).__name__ != "Dialogue":
            continue
        if event.start.total_seconds() > 0 or event.end.total_seconds() > 0:
            aspects.add("timing")
        if resolve_style(event.style) is not SectionStyle.VERSE:
            aspects.add("sections")
        if (event.name or "").strip():
            aspects.add("actors")
        tokens = effect_tokens(event.effect)
        if any(canonical_effect_token(token) == BG_TOKEN for token in tokens):
            aspects.add("bg")
        _, words = parse_karaoke(event.text or "", 0.0)
        if words:
            aspects.add("words")
            if any(word.furigana for word in words):
                aspects.add("furigana")
    return aspects


def fidelity_warnings(doc: ass.Document, source: str, target: str) -> list[str]:
    """Warn about information lost (or missing) converting source to target."""
    if source == target:
        return []
    present = doc_aspects(doc)
    supported = _SUPPORTS.get(target, set())

    warnings = []
    dropped = [
        aspect
        for aspect in _ASPECT_LABELS
        if aspect in present and aspect not in supported
    ]
    if dropped:
        labels = ", ".join(_ASPECT_LABELS[aspect] for aspect in dropped)
        warnings.append(f"converting {source} to {target} may lose {labels}")
    if target in _OVERLAP_WARN_TARGETS:
        overlaps = _overlap_count(doc)
        if overlaps > 0:
            warnings.append(
                f"converting {source} to {target}: "
                f"{overlaps} overlapping cue(s), "
                "earlier end times clipped to the next start "
                "(zero-length cues dropped)"
            )
    if "timing" not in present and target in _TIMED_TARGETS:
        warnings.append(
            f"converting {source} to {target}: no timing info, everything starts at 0:00"
        )
    elif (
        "words" not in present and "timing" in present and target in _WORD_TIMED_TARGETS
    ):
        warnings.append(
            f"converting {source} to {target}: no word timing, using line timing only"
        )
    return warnings
