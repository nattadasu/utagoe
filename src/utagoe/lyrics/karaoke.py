"""ASS karaoke helpers shared by every lyric format.

Covers ``{\\k}`` timing tags (all ``\\k`` variants), override stripping,
and furigana (ruby) filtering — ``main|furigana`` keeps the main text,
``#`` repeat-syllables extend the previous word, ``!``/``<`` layout
controls are dropped with the furigana. Both halfwidth and fullwidth
codepoints are accepted throughout.
"""

from __future__ import annotations

import re
from typing import NamedTuple

from utagoe.lyrics.models import Syllable

_KARAOKE_RE = re.compile(r"\{\\[kK][a-z]*(\d+(?:\.\d+)?)\}")
_OVERRIDE_RE = re.compile(r"\{[^}]*\}")

#: Furigana separators: ``|`` U+007C and ``｜`` U+FF5C.
_FURIGANA_SEPS = ("|", "｜")
#: Repeat-syllable marks: ``#`` U+0023 and ``＃`` U+FF03.
_REPEAT_MARKS = ("#", "＃")
#: Furigana layout controls: ``!`` U+0021, ``！`` U+FF01, ``<`` U+003C, ``＜`` U+FF1C.
_LAYOUT_MARKS = ("!", "！", "<", "＜")


class Word(NamedTuple):
    """One karaoke word with absolute timing (plus optional furigana)."""

    text: str
    start: float
    end: float
    furigana: str = ""


def strip_ass_tags(text: str) -> str:
    """Remove ASS override blocks; ``\\N`` becomes a space."""
    return _OVERRIDE_RE.sub("", text).replace("\\N", " ").replace("\\n", " ")


def karaoke_text(text: str, syllables: list[Syllable]) -> str:
    """Render plain text + syllables as ``{\\k}`` karaoke (keeps furigana)."""
    if not syllables:
        return text
    parts = []
    for s in syllables:
        ruby = f"|{s.furigana}" if s.furigana else ""
        parts.append(f"{{\\k{round(s.duration * 100)}}}{s.text}{ruby}")
    return "".join(parts)


def parse_karaoke(text: str, line_start: float) -> tuple[str, list[Word]]:
    """Split ``{\\k}`` karaoke into plain text + timed words (may be empty)."""
    parts = _KARAOKE_RE.split(text)
    if len(parts) == 1:
        return strip_ass_tags(text), []

    words: list[Word] = []
    cursor = line_start
    for i in range(1, len(parts), 2):
        duration = float(parts[i]) / 100.0
        raw = parts[i + 1] if i + 1 < len(parts) else ""
        main, furigana = _split_furigana(strip_ass_tags(raw))
        if main in _REPEAT_MARKS:
            if words:
                prev = words[-1]
                words[-1] = Word(
                    prev.text,
                    prev.start,
                    prev.end + duration,
                    prev.furigana + furigana,
                )
        elif main:
            words.append(Word(main, cursor, cursor + duration, furigana))
        cursor += duration
    plain = strip_ass_tags(parts[0]) + "".join(word.text for word in words)
    return plain, words


def _split_furigana(chunk: str) -> tuple[str, str]:
    """Split a karaoke chunk into ``(main text, furigana)``."""
    for sep in _FURIGANA_SEPS:
        if sep in chunk:
            main, _, furigana = chunk.partition(sep)
            return main, furigana.lstrip("".join(_LAYOUT_MARKS))
    return chunk, ""
