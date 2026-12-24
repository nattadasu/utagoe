"""WebVTT cues (sidecar parsing plus ASS export).

Writer modes per line:

- plain lines become single cues (``<v Name>`` wrapper when an actor exists);
- karaoke lines become one cue per word, grouped by a ``NOTE utagoe line``
  comment carrying bounds, style, actor, and effect;
- furigana travels inline as ``<ruby>main<rt>reading</rt></ruby>``;
- empty lines are skipped.

The parser understands all of the above (regrouping word cues into
karaoke lines, restoring furigana) plus plain foreign VTT.
"""

from __future__ import annotations

import re
import shlex
from typing import NamedTuple
from xml.sax.saxutils import escape, unescape

import ass

from utagoe.ass_meta import dialogues
from utagoe.lyrics.karaoke import parse_karaoke
from utagoe.lyrics.models import LyricLine, Metadata, ParsedLyrics, Syllable
from utagoe.lyrics.parser import LyricsParser

_TS_RE = re.compile(r"(?:(\d+):)?(\d+):(\d+)\.(\d+)")
_VOICE_RE = re.compile(r"<v\s+([^>]+)>")
_RUBY_RE = re.compile(r"<ruby>(.*?)<rt>(.*?)</rt></ruby>")
_TAG_RE = re.compile(r"<[^>]*>")


def _to_seconds(hours: str | None, minutes: str, seconds: str, frac: str) -> float:
    millis = int((frac + "000")[:3])
    return int(hours or 0) * 3600 + int(minutes) * 60 + float(seconds) + millis / 1000.0


def _parse_ts(value: str, index: int) -> float:
    match = _TS_RE.fullmatch(value)
    if not match:
        raise ValueError(f"invalid webvtt: bad timestamp {value!r} on cue {index}")
    hours, minutes, seconds, frac = match.groups()
    return _to_seconds(hours, minutes, seconds, frac)


def _stamp(seconds: float) -> str:
    """Format seconds as a WebVTT ``HH:MM:SS.mmm`` timestamp."""
    total_ms = max(0, round(seconds * 1000))
    hours, rem = divmod(total_ms, 3600000)
    minutes, rem = divmod(rem, 60000)
    secs, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{millis:03d}"


def _split_ruby(text: str) -> tuple[str, str]:
    """Split cue text into ``(main text, furigana)`` (both unescaped)."""
    mains: list[str] = []
    furis: list[str] = []
    pos = 0
    for match in _RUBY_RE.finditer(text):
        mains.append(text[pos : match.start()])
        furis.append(match.group(2))
        mains.append(match.group(1))
        pos = match.end()
    mains.append(text[pos:])
    main = unescape(_TAG_RE.sub("", "".join(mains)))
    return main, unescape(_TAG_RE.sub("", "".join(furis)))


def _quote(value: str) -> str:
    value = value.replace('"', "'")
    return f'"{value}"' if any(c in value for c in (" ", "=", "\t")) else value


class _NoteLine(NamedTuple):
    """A parsed ``NOTE utagoe line`` grouping comment."""

    start: float
    end: float
    style: str
    actor: str
    effect: str


class VttParser(LyricsParser):
    """Parser for ``.vtt`` sidecar files (voice tags become actors)."""

    suffixes = (".vtt",)

    def parse_text(self, content: str) -> ParsedLyrics:
        """Parse WebVTT cues (plus utagoe NOTE groups) into lyric lines."""
        metadata = Metadata()
        lyrics: list[LyricLine] = []
        pending: _NoteLine | None = None
        pending_words: list[tuple[str, str, float, float]] = []

        def flush() -> None:
            if pending is None or not pending_words:
                return
            text = "".join(word[0] for word in pending_words)
            lyrics.append(
                LyricLine(
                    start_time=pending.start,
                    text=text,
                    end_time=pending.end,
                    style=pending.style,
                    actor=pending.actor,
                    syllables=[
                        Syllable(main, start, max(0.0, end - start), furi)
                        for main, furi, start, end in pending_words
                    ],
                    effect=pending.effect,
                )
            )

        blocks = re.split(r"\n[ \t]*\n", content.strip())
        for index, block in enumerate(blocks):
            lines = block.splitlines()
            if index == 0 and lines and lines[0].startswith("WEBVTT"):
                title = lines.pop(0)[len("WEBVTT") :].lstrip(" \t-")
                if title:
                    metadata.title = title
                if not lines:
                    continue
            if not lines:
                continue
            first = lines[0]
            if first == "NOTE" or first.startswith(("NOTE ", "NOTE\t")):
                flush()
                pending = _parse_note(block)
                pending_words = []
                continue
            if first.startswith(("STYLE", "REGION")):
                continue
            stamp_at = next((i for i, line in enumerate(lines) if "-->" in line), None)
            if stamp_at is None:
                continue
            start, end = self._parse_timestamp(lines[stamp_at], index)
            cue_text = " ".join(lines[stamp_at + 1 :])
            if pending is not None and start >= pending.end:
                flush()
                pending = None
                pending_words = []
            if pending is not None:
                main, furi = _split_ruby(cue_text)
                if main.strip():
                    pending_words.append((main, furi, start, end))
                continue
            actor = ""
            if voice := _VOICE_RE.search(cue_text):
                actor = unescape(voice.group(1)).strip()
            main, _ = _split_ruby(cue_text)
            if main.strip():
                lyrics.append(
                    LyricLine(
                        start_time=start, text=main.strip(), end_time=end, actor=actor
                    )
                )

        flush()
        lyrics.sort(key=lambda line: line.start_time)
        return ParsedLyrics(metadata, lyrics, [])

    @staticmethod
    def _parse_timestamp(line: str, index: int) -> tuple[float, float]:
        """Parse a ``start --> end`` cue timing line."""
        halves = line.split("-->", 1)
        if len(halves) != 2:
            raise ValueError(f"invalid webvtt: bad timestamp on cue {index}")
        start = _parse_ts(halves[0].strip().split()[0], index)
        end = _parse_ts(halves[1].strip().split()[0], index)
        if end < start:
            raise ValueError(f"invalid webvtt: end precedes start on cue {index}")
        return start, end


def _parse_note(block: str) -> _NoteLine | None:
    """Parse a ``NOTE utagoe line ...`` grouping comment (``None`` if foreign)."""
    try:
        tokens = shlex.split(block)
    except ValueError:
        return None
    if tokens[:3] != ["NOTE", "utagoe", "line"]:
        return None
    fields: dict[str, str] = {}
    for token in tokens[3:]:
        if "=" not in token:
            return None
        key, _, value = token.partition("=")
        fields[key] = value
    try:
        start_ms = int(fields["start_ms"])
        end_ms = int(fields["end_ms"])
    except (KeyError, ValueError):
        return None
    return _NoteLine(
        start=max(0.0, start_ms / 1000.0),
        end=max(0.0, end_ms / 1000.0),
        style=fields.get("style", "Default"),
        actor=fields.get("actor", ""),
        effect=fields.get("effect", ""),
    )


class VttConverter:
    """ASS -> WebVTT writer (word cues, inline ruby, NOTE grouping).

    Overlaps are clipped to the next start; zero-length cues are dropped.
    """

    def ass_to_vtt(self, doc: ass.Document, metadata: Metadata) -> str:
        """Convert an ASS document to WebVTT."""
        header = "WEBVTT"
        if metadata.title and "\n" not in metadata.title:
            header += f" - {metadata.title}"
        blocks = [header]
        cue_block: list[int] = []
        cue_starts: list[float] = []
        cue_ends: list[float] = []

        def _push(start: float, end: float, body: str) -> None:
            end = max(end, start)
            if end <= start:
                return
            while cue_starts and start < cue_ends[-1]:
                if cue_starts[-1] >= start:
                    # The new cue starts at or before the previous one:
                    # clipping would invert or zero it, so drop it
                    # instead. Plain cues arrive start-ordered (one drop
                    # suffices there); word cues may swallow several.
                    idx = cue_block.pop()
                    del cue_starts[-1]
                    del cue_ends[-1]
                    blocks.pop(idx)
                    for pos in range(len(cue_block)):
                        if cue_block[pos] > idx:
                            cue_block[pos] -= 1
                else:
                    cue_ends[-1] = start
                    idx = cue_block[-1]
                    _, _, tail = blocks[idx].partition("\n")
                    prev_start = cue_starts[-1]
                    blocks[idx] = f"{_stamp(prev_start)} --> {_stamp(start)}\n{tail}"
                    break
            cue_starts.append(start)
            cue_ends.append(end)
            cue_block.append(len(blocks))
            blocks.append(f"{_stamp(start)} --> {_stamp(end)}\n{body}")

        for dialogue in dialogues(doc, ordered=True):
            start = dialogue.start.total_seconds()
            end = dialogue.end.total_seconds()
            plain, words = parse_karaoke(dialogue.text or "", start)
            if not plain and not words:
                continue
            actor = (dialogue.name or "").strip()
            if not words:
                cue = escape(plain.strip())
                if actor:
                    cue = f"<v {escape(actor)}>{cue}</v>"
                _push(start, max(end, start), cue)
                continue
            note = [
                "NOTE",
                "utagoe",
                "line",
                f"start_ms={round(start * 1000)}",
                f"end_ms={round(max(end, start) * 1000)}",
            ]
            if dialogue.style and dialogue.style != "Default":
                note.append(f"style={_quote(dialogue.style)}")
            if actor:
                note.append(f"actor={_quote(actor)}")
            if dialogue.effect:
                note.append(f"effect={_quote(dialogue.effect)}")
            blocks.append(" ".join(note))
            for word in words:
                if word.furigana:
                    cue = (
                        f"<ruby>{escape(word.text)}"
                        f"<rt>{escape(word.furigana)}</rt></ruby>"
                    )
                else:
                    cue = escape(word.text)
                _push(word.start, max(word.end, word.start), cue)
        return "\n\n".join(blocks) + "\n"
