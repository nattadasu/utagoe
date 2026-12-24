"""Plain-text lyrics (sidecar parsing plus ASS export)."""

from __future__ import annotations

import ass

from utagoe.ass_meta import dialogues
from utagoe.lyrics.breaks import join_text_parts, mark_breaks, resolve_auto_break_gap
from utagoe.lyrics.models import LyricLine, Metadata, ParsedLyrics
from utagoe.lyrics.parser import LyricsParser


class TxtParser(LyricsParser):
    """Parser for ``.txt`` sidecar files (one line per lyric, untimed)."""

    suffixes = (".txt",)

    def parse_text(self, content: str) -> ParsedLyrics:
        """Parse plain-text content into untimed lyric lines."""
        lyrics = [
            LyricLine(start_time=0.0, text=line)
            for line in (line.strip() for line in content.splitlines())
            if line
        ]
        return ParsedLyrics(Metadata(), lyrics, [])


class TxtConverter:
    """ASS -> plain text writer (one lyric per line, blanks for breaks)."""

    def ass_to_txt(
        self,
        doc: ass.Document,
        metadata: Metadata,
        *,
        auto_break_gap: float | None = None,
    ) -> str:
        """Convert an ASS document to plain text (metadata unused)."""
        parts: list[str] = []
        for line in mark_breaks(
            dialogues(doc, ordered=True),
            auto_break_gap=resolve_auto_break_gap(doc, auto_break_gap),
        ):
            if not line.plain.strip() and not line.words:
                parts.append("")
                continue
            if line.plain.strip():
                parts.append(line.plain.strip())
            if line.marker is not None:
                parts.append("")
        return join_text_parts(parts) if parts else ""
