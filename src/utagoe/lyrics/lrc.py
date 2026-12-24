"""LRC/ELRC lyrics (sidecar parsing plus ASS export)."""

from __future__ import annotations

import re
from typing import NamedTuple

import ass

from utagoe.ass_meta import dialogues
from utagoe.lyrics.breaks import mark_breaks, resolve_auto_break_gap
from utagoe.lyrics.models import (
    LyricLine,
    Metadata,
    ParsedLyrics,
    Syllable,
    apply_offset_to_lyrics,
)
from utagoe.lyrics.parser import LyricsParser

TIMESTAMP_RE = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")
INLINE_TIMESTAMP_RE = re.compile(r"<(\d+):(\d+(?:\.\d+)?)>")
METADATA_RE = re.compile(r"\[([A-Za-z#]+):(.*)\]")
EMPTY_LINE_RE = re.compile(r"^\s*\[(\d+):(\d+(?:\.\d+)?)\]\s*$")

_METADATA_FIELDS: dict[str, str] = {
    "ti": "title",
    "ar": "artist",
    "al": "album",
    "au": "author",
    "lr": "lyricist",
    "by": "created_by",
    "length": "length",
    "language": "language",
    "re": "tool",
    "tool": "tool",
}


def parse_timestamp(minutes: str, seconds: str) -> float:
    return int(minutes) * 60 + float(seconds)


class LyricChunk(NamedTuple):
    """One word with its start time, sliced from inline timestamps."""

    start: float
    text: str


class ParsedLine(NamedTuple):
    """Plain text plus word timing for one lyric line."""

    text: str
    syllables: list[Syllable]


class LrcParser(LyricsParser):
    """Parser for ``.lrc`` sidecar files (reads word timing when present)."""

    suffixes = (".lrc",)

    def parse_text(self, content: str) -> ParsedLyrics:
        """Parse LRC/ELRC content into metadata, lyric lines, and breaks."""
        metadata = Metadata()
        lyrics: list[LyricLine] = []
        empty_timestamps: list[float] = []
        offset_seconds = 0.0

        for raw_line in content.splitlines():
            if not (line := raw_line.strip()):
                continue

            if empty_match := EMPTY_LINE_RE.match(line):
                empty_timestamps.append(
                    parse_timestamp(empty_match.group(1), empty_match.group(2))
                )
                continue

            if (meta_match := METADATA_RE.match(line)) and not TIMESTAMP_RE.search(
                line
            ):
                key = meta_match.group(1).lower()
                if key == "offset":
                    try:
                        offset_ms = int(meta_match.group(2).strip())
                        offset_seconds = offset_ms / 1000.0
                    except ValueError:
                        pass
                    continue
                if key in _METADATA_FIELDS:
                    value = meta_match.group(2).strip()
                    # [au:instrumental] is a LRCLIB marker, not a real author
                    if key == "au" and value.lower() == "instrumental":
                        # skip setting author, keep metadata.author from other sources
                        continue
                    setattr(metadata, _METADATA_FIELDS[key], value)
                continue

            if not (stamps := list(TIMESTAMP_RE.finditer(line))):
                continue
            plain_text, syllables = _parse_enhanced_text(TIMESTAMP_RE.sub("", line))
            if not plain_text and not syllables:
                empty_timestamps.extend(
                    parse_timestamp(s.group(1), s.group(2)) for s in stamps
                )
                continue
            lyrics.extend(
                LyricLine(
                    start_time=parse_timestamp(stamp.group(1), stamp.group(2)),
                    text=plain_text,
                    syllables=list(syllables) if len(stamps) == 1 else [],
                )
                for stamp in stamps
            )

        # Apply global offset if present in the file
        if offset_seconds != 0.0 and lyrics:
            lyrics = apply_offset_to_lyrics(lyrics, offset_seconds)

        lyrics.sort(key=lambda lyric: lyric.start_time)
        return ParsedLyrics(metadata, lyrics, empty_timestamps)


class ElrcParser(LrcParser):
    """Parser for ``.elrc`` sidecar files (preferred over plain ``.lrc``)."""

    suffixes = (".elrc",)


_TAG_FIELDS: tuple[tuple[str, str], ...] = (
    ("ti", "title"),
    ("ar", "artist"),
    ("al", "album"),
    ("au", "author"),
    ("lr", "lyricist"),
    ("by", "created_by"),
    ("length", "length"),
    ("language", "language"),
    ("re", "tool"),
)


def _stamp_body(seconds: float) -> str:
    """Format seconds as LRC ``mm:ss.xx`` (no brackets)."""
    total = max(0.0, seconds)
    minutes = int(total // 60)
    return f"{minutes:02d}:{total - minutes * 60:05.2f}"


def _stamp(seconds: float) -> str:
    """Format seconds as an LRC ``[mm:ss.xx]`` timestamp."""
    return f"[{_stamp_body(seconds)}]"


class LrcConverter:
    """ASS -> LRC/ELRC writer (``enhanced`` adds inline word timing).

    Empty dialogues become bare ``[mm:ss.xx]`` markers; ``Break`` lines
    (and long silences) gain one at their end, as does the last line.
    Markers read back as ``breaks`` (see :mod:`utagoe.lyrics.breaks`).
    """

    def __init__(self, *, enhanced: bool = False) -> None:
        self.enhanced = enhanced

    def ass_to_lrc(
        self,
        doc: ass.Document,
        metadata: Metadata,
        *,
        auto_break_gap: float | None = None,
    ) -> str:
        """Convert an ASS document to LRC (or enhanced LRC)."""
        lines = mark_breaks(
            dialogues(doc, ordered=True),
            auto_break_gap=resolve_auto_break_gap(doc, auto_break_gap),
        )
        if not any(line.plain.strip() or line.words for line in lines):
            # LRCLIB convention: instrumental files are marked with [au:instrumental]
            return "[au:instrumental]\n"
        out = []
        for tag, field in _TAG_FIELDS:
            value = getattr(metadata, field, "")
            if value:
                out.append(f"[{tag}:{value}]")
        for line in lines:
            if not line.plain.strip() and not line.words:
                marker = _stamp(line.start)
                # Skip back-to-back duplicates (a Break marker landing
                # exactly on an instrumental gap start marks one break).
                if not out or out[-1] != marker:
                    out.append(marker)
                continue
            if self.enhanced and line.words:
                body = "".join(
                    f"<{_stamp_body(word.start)}>{word.text}" for word in line.words
                )
            else:
                body = line.plain
            out.append(f"{_stamp(line.start)}{body}")
            if line.marker is not None:
                out.append(_stamp(line.marker))
        return "\n".join(out) + "\n" if out else ""


def _parse_enhanced_text(text: str) -> ParsedLine:
    """Split ``<mm:ss.xx>word`` sequences into plain text + syllables."""
    matches = list(INLINE_TIMESTAMP_RE.finditer(text))
    if not matches:
        return ParsedLine(text.strip(), [])

    chunks: list[LyricChunk] = []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        if word := text[match.end() : end]:
            chunks.append(
                LyricChunk(parse_timestamp(match.group(1), match.group(2)), word)
            )

    syllables: list[Syllable] = []
    for i, chunk in enumerate(chunks):
        word_end = chunks[i + 1].start if i + 1 < len(chunks) else chunk.start
        syllables.append(
            Syllable(
                text=chunk.text,
                start_time=chunk.start,
                duration=max(0.0, word_end - chunk.start),
            )
        )
    return ParsedLine("".join(chunk.text for chunk in chunks).strip(), syllables)
