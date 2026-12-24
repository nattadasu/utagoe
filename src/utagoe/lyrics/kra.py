"""ESLyric square-bracket karaoke (``.kra`` sidecar parsing plus ASS export).

Each line is a chain of ``[mm:ss.xxx]`` word boundaries::

    [00:00.684]Nah-[00:01.235]Nah-[00:01.663]Nah-[00:04.104]

The first stamp is the line start, the last stamp (with no text after it)
is the line end, and every stamp in between starts a new word. Word
duration is the gap to the next stamp, so timing is gap-inclusive.

A literal ``[00:00.000]`` stamp carries no timing: generators emit it
before inter-word spaces (``Nah,[00:00.000] [00:02.646]Ready``). The
parser ignores such zero stamps for timing and folds their text (usually
a single space) onto the previous word, so joining syllables rebuilds
the exact line text.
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

_STAMP_RE = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")
_METADATA_RE = re.compile(r"\[([A-Za-z]+):(.*)\]")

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


def _parse_stamp(minutes: str, seconds: str) -> float:
    return int(minutes) * 60 + float(seconds)


def _stamp(seconds: float) -> str:
    """Format seconds as a KRA ``[mm:ss.xxx]`` stamp."""
    total_ms = max(0, round(seconds * 1000))
    minutes, rem = divmod(total_ms, 60000)
    secs, millis = divmod(rem, 1000)
    return f"[{minutes:02d}:{secs:02d}.{millis:03d}]"


class KraParser(LyricsParser):
    """Parser for ``.kra`` sidecar files (ESLyric word-boundary timing)."""

    suffixes = (".kra",)

    def parse_text(self, content: str) -> ParsedLyrics:
        """Parse KRA content into metadata, lyric lines, and breaks."""
        metadata = Metadata()
        lyrics: list[LyricLine] = []
        offset_seconds = 0.0

        for raw_line in content.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            stamps = list(_STAMP_RE.finditer(line))
            if not stamps:
                continue
            # Metadata lines (``[ti:...]``) never match the stamp pattern,
            # because the tag head is not numeric.
            if (meta := _METADATA_RE.fullmatch(line)) and not _STAMP_RE.search(line):
                key = meta.group(1).lower()
                if key == "offset":
                    with suppress(ValueError):
                        offset_seconds = int(meta.group(2).strip()) / 1000.0
                    continue
                if key in _METADATA_FIELDS:
                    setattr(metadata, _METADATA_FIELDS[key], meta.group(2).strip())
                continue

            # Slice the text following every stamp up to the next stamp.
            tokens: list[tuple[float, str]] = []
            for i, match in enumerate(stamps):
                stop = stamps[i + 1].start() if i + 1 < len(stamps) else len(line)
                tokens.append(
                    (
                        _parse_stamp(match.group(1), match.group(2)),
                        line[match.end() : stop],
                    )
                )

            # Fold zero-stamp text (inter-word spaces) onto the previous
            # word so syllable texts join back to the plain line.
            words: list[tuple[float, str]] = []
            pending_prefix = ""
            for stamp, text in tokens:
                if stamp == 0.0:
                    if words:
                        prev_start, prev_text = words[-1]
                        words[-1] = (prev_start, prev_text + text)
                    else:
                        pending_prefix += text
                    continue
                if text:
                    words.append((stamp, pending_prefix + text))
                    pending_prefix = ""
                else:
                    # Empty text: line-end marker (or stray stamp).
                    if pending_prefix:
                        if words:
                            prev_start, prev_text = words[-1]
                            words[-1] = (prev_start, prev_text + pending_prefix)
                        pending_prefix = ""
            if pending_prefix and words:
                prev_start, prev_text = words[-1]
                words[-1] = (prev_start, prev_text + pending_prefix)

            if not words:
                continue
            timed = [(stamp, text) for stamp, text in words if text]
            if not timed:
                continue
            # The trailing stamp (empty text) bounds the last word.
            trailing = [stamp for stamp, text in tokens if stamp != 0.0]
            line_end = trailing[-1] if trailing else timed[-1][0]
            plain = "".join(text for _, text in timed)
            if not plain.strip():
                continue
            start_time = timed[0][0]
            syllables: list[Syllable] = []
            for i, (stamp, text) in enumerate(timed):
                end = timed[i + 1][0] if i + 1 < len(timed) else max(line_end, stamp)
                syllables.append(
                    Syllable(
                        text=text, start_time=stamp, duration=max(0.0, end - stamp)
                    )
                )
            lyrics.append(
                LyricLine(
                    start_time=start_time,
                    text=plain,
                    end_time=max(line_end, start_time),
                    syllables=syllables,
                )
            )

        if offset_seconds != 0.0 and lyrics:
            lyrics = apply_offset_to_lyrics(lyrics, offset_seconds)
        lyrics.sort(key=lambda lyric: lyric.start_time)
        return ParsedLyrics(metadata, lyrics, [])


class KraConverter:
    """ASS -> KRA writer (word-boundary stamps, no metadata header)."""

    def ass_to_kra(self, doc: ass.Document, metadata: Metadata) -> str:
        """Convert an ASS document to KRA karaoke."""
        _ = metadata
        out: list[str] = []
        for dialogue in dialogues(doc, ordered=True):
            start = dialogue.start.total_seconds()
            end = dialogue.end.total_seconds()
            plain, words = parse_karaoke(dialogue.text or "", start)
            if not plain.strip() and not words:
                continue
            if words:
                body = "".join(f"{_stamp(word.start)}{word.text}" for word in words)
                out.append(f"{body}{_stamp(max(end, start))}")
            else:
                out.append(f"{_stamp(start)}{plain.strip()}{_stamp(max(end, start))}")
        return "\n".join(out) + "\n" if out else ""
