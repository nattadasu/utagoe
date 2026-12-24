"""NetEase Cloud Music word-level lyrics (``.yrc`` parsing plus ASS export).

Line header ``[start_ms,duration_ms]`` gives absolute line timing, then
each word is ``(start_ms,duration_ms,flag)text`` with absolute word
timing. The trailing flag is always ``0`` in known samples and is
ignored. Lyric text uses full-width parentheses, so a half-width ``(``
followed by digits always opens a word timestamp.
"""

from __future__ import annotations

import re
from contextlib import suppress

import ass

from utagoe.ass_meta import dialogues
from utagoe.lyrics.karaoke import parse_karaoke
from utagoe.lyrics.models import (
    LyricLine,
    Metadata,
    ParsedLyrics,
    Syllable,
    apply_offset_to_lyrics,
)
from utagoe.lyrics.parser import LyricsParser

_LINE_RE = re.compile(r"^\[(\d+),(\d+)\]")
_WORD_RE = re.compile(r"\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)")
_ATTR_RE = re.compile(r"^\[([A-Za-z]+):(.*)\]$")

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


class YrcParser(LyricsParser):
    """Parser for ``.yrc`` sidecar files (NetEase word timing)."""

    suffixes = (".yrc",)

    def parse_text(self, content: str) -> ParsedLyrics:
        """Parse YRC content into metadata, lyric lines, and breaks."""
        metadata = Metadata()
        lyrics: list[LyricLine] = []
        offset_seconds = 0.0

        for raw_line in content.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("{"):
                continue
            header = _LINE_RE.match(line)
            if not header:
                if attr := _ATTR_RE.match(line):
                    key = attr.group(1).lower()
                    if key == "offset":
                        with suppress(ValueError):
                            offset_seconds = int(attr.group(2).strip()) / 1000.0
                        continue
                    if key in _METADATA_FIELDS:
                        setattr(metadata, _METADATA_FIELDS[key], attr.group(2).strip())
                continue
            line_start = int(header.group(1)) / 1000.0
            line_dur = int(header.group(2)) / 1000.0
            body = line[header.end() :]
            matches = list(_WORD_RE.finditer(body))
            if not matches:
                text = body.strip()
                if text:
                    lyrics.append(
                        LyricLine(
                            start_time=line_start,
                            text=text,
                            end_time=line_start + line_dur,
                        )
                    )
                continue
            syllables: list[Syllable] = []
            for i, match in enumerate(matches):
                end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
                text = body[match.end() : end]
                if not text:
                    continue
                syllables.append(
                    Syllable(
                        text=text,
                        start_time=int(match.group(1)) / 1000.0,
                        duration=int(match.group(2)) / 1000.0,
                    )
                )
            if not syllables:
                continue
            plain = "".join(s.text for s in syllables)
            if not plain.strip():
                continue
            lyrics.append(
                LyricLine(
                    start_time=line_start,
                    text=plain,
                    end_time=line_start + line_dur,
                    syllables=syllables,
                )
            )

        if offset_seconds != 0.0 and lyrics:
            lyrics = apply_offset_to_lyrics(lyrics, offset_seconds)
        lyrics.sort(key=lambda lyric: lyric.start_time)
        return ParsedLyrics(metadata, lyrics, [])


class YrcConverter:
    """ASS -> YRC writer (absolute word timing, full-width parens)."""

    def ass_to_yrc(self, doc: ass.Document, metadata: Metadata) -> str:
        """Convert an ASS document to NetEase YRC lyrics."""
        out: list[str] = []
        for tag, field in (("ti", "title"), ("ar", "artist"), ("al", "album")):
            if value := getattr(metadata, field, ""):
                out.append(f"[{tag}:{value}]")
        for dialogue in dialogues(doc, ordered=True):
            start = dialogue.start.total_seconds()
            end = dialogue.end.total_seconds()
            plain, words = parse_karaoke(dialogue.text or "", start)
            if not plain.strip() and not words:
                continue
            line_end = max(end, start)
            start_ms = round(start * 1000)
            dur_ms = round((line_end - start) * 1000)
            if words:
                body = "".join(
                    f"({round(w.start * 1000)},{round((w.end - w.start) * 1000)},0)"
                    f"{w.text.replace('(', '（').replace(')', '）')}"
                    for w in words
                )
            else:
                body = plain.strip()
            out.append(f"[{start_ms},{dur_ms}]{body}")
        return "\n".join(out) + "\n" if out else ""
