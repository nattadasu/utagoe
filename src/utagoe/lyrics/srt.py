"""SRT subtitles (sidecar parsing plus ASS export)."""

from __future__ import annotations

import re

import ass

from utagoe.ass_meta import dialogues
from utagoe.lyrics.karaoke import parse_karaoke, strip_ass_tags
from utagoe.lyrics.models import LyricLine, Metadata, ParsedLyrics
from utagoe.lyrics.parser import LyricsParser

_TS_RE = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)")
_TAG_RE = re.compile(r"<[^>]*>")


class SrtParser(LyricsParser):
    """Parser for ``.srt`` sidecar files (multi-line cues joined by space)."""

    suffixes = (".srt",)

    def parse_text(self, content: str) -> ParsedLyrics:
        """Parse SRT cues into timed lyric lines."""
        lyrics: list[LyricLine] = []

        for index, block in enumerate(re.split(r"\n[ \t]*\n", content.strip())):
            lines = block.splitlines()
            if lines and lines[0].strip().isdigit():
                lines.pop(0)
            if not lines:
                continue
            start, end = self._parse_timestamp(lines.pop(0), index)
            text = strip_ass_tags(_TAG_RE.sub("", " ".join(lines))).strip()
            if text:
                lyrics.append(LyricLine(start_time=start, text=text, end_time=end))

        lyrics.sort(key=lambda line: line.start_time)
        return ParsedLyrics(Metadata(), lyrics, [])

    @staticmethod
    def _parse_timestamp(line: str, index: int) -> tuple[float, float]:
        """Parse an ``HH:MM:SS,mmm --> HH:MM:SS,mmm`` cue timing line."""
        halves = line.split("-->", 1)
        if len(halves) != 2:
            raise ValueError(f"invalid srt: bad timestamp on cue {index}")
        start = _parse_ts(halves[0].strip(), index)
        end = _parse_ts(halves[1].strip(), index)
        if end < start:
            raise ValueError(f"invalid srt: end precedes start on cue {index}")
        return start, end


def _parse_ts(value: str, index: int) -> float:
    match = _TS_RE.fullmatch(value)
    if not match:
        raise ValueError(f"invalid srt: bad timestamp {value!r} on cue {index}")
    hours, minutes, seconds, frac = match.groups()
    millis = int((frac + "000")[:3])
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds) + millis / 1000.0


def _stamp(seconds: float) -> str:
    """Format seconds as an SRT ``HH:MM:SS,mmm`` timestamp."""
    total_ms = max(0, round(seconds * 1000))
    hours, rem = divmod(total_ms, 3600000)
    minutes, rem = divmod(rem, 60000)
    secs, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


class SrtConverter:
    """ASS -> SRT writer (cues with plain text; actors and sections dropped).

    Overlaps are clipped to the next start; zero-length cues are dropped.
    """

    def ass_to_srt(self, doc: ass.Document, metadata: Metadata) -> str:
        """Convert an ASS document to SRT (metadata unused)."""
        cues = []
        for dialogue in dialogues(doc, ordered=True):
            start = dialogue.start.total_seconds()
            end = dialogue.end.total_seconds()
            plain, _ = parse_karaoke(dialogue.text or "", start)
            if plain.strip():
                cues.append((start, max(end, start), plain.strip()))
        for i in range(len(cues) - 1):
            start, end, text = cues[i]
            next_start = cues[i + 1][0]
            if next_start < end:
                cues[i] = (start, max(start, next_start), text)
        cues = [(start, end, text) for start, end, text in cues if end > start]
        return "\n\n".join(
            f"{number}\n{_stamp(start)} --> {_stamp(end)}\n{text}"
            for number, (start, end, text) in enumerate(cues, start=1)
        ) + ("\n" if cues else "")
