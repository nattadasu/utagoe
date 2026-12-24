"""Base class for lyric sidecar parsers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from utagoe.lyrics.models import ParsedLyrics


class LyricsParser(ABC):
    """One lyric format: file suffixes plus text/file parsing."""

    suffixes: tuple[str, ...] = ()

    @abstractmethod
    def parse_text(self, content: str) -> ParsedLyrics:
        """Parse lyric content into metadata, lines, and breaks."""
        ...  # pragma: no cover - interface only

    def parse_file(self, path: Path) -> ParsedLyrics:
        """Parse a lyric file (UTF-8, BOM-tolerant)."""
        return self.parse_text(path.read_text(encoding="utf-8-sig"))
