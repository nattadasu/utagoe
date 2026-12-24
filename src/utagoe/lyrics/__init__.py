"""Lyric models, format parsers, and sidecar discovery."""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

import typer

from utagoe.lyrics.kra import KraParser
from utagoe.lyrics.krc import KrcParser
from utagoe.lyrics.lrc import ElrcParser, LrcParser
from utagoe.lyrics.lyricsfile import LyricsfileParser
from utagoe.lyrics.models import (
    AudioTags,
    LyricLine,
    Metadata,
    ParsedLyrics,
    Syllable,
)
from utagoe.lyrics.parser import LyricsParser
from utagoe.lyrics.qrc import QrcParser
from utagoe.lyrics.srt import SrtParser
from utagoe.lyrics.ttml import TtmlParser
from utagoe.lyrics.txt import TxtParser
from utagoe.lyrics.vtt import VttParser
from utagoe.lyrics.yrc import YrcParser

__all__ = [
    "AudioTags",
    "ElrcParser",
    "KraParser",
    "KrcParser",
    "LrcParser",
    "LyricLine",
    "LyricsParser",
    "LyricsfileParser",
    "Metadata",
    "ParsedLyrics",
    "QrcParser",
    "SidecarResult",
    "SrtParser",
    "Syllable",
    "TtmlParser",
    "TxtParser",
    "VttParser",
    "YrcParser",
    "import_sidecar_lyrics",
    "parser_for_filename",
]

#: Sidecar priority: ttml/xml, lyricsfile, webvtt, srt, kra, yrc, qrc,
#: krc, elrc, lrc, txt.
_SIDECAR_PARSERS: tuple[LyricsParser, ...] = (
    TtmlParser(),
    LyricsfileParser(),
    VttParser(),
    SrtParser(),
    KraParser(),
    YrcParser(),
    QrcParser(),
    KrcParser(),
    ElrcParser(),
    LrcParser(),
    TxtParser(),
)


class SidecarResult(NamedTuple):
    """Sidecar import result: lyrics plus the file they came from (if any)."""

    metadata: Metadata
    lyrics: list[LyricLine]
    breaks: list[float]
    path: Path | None


def parser_for_filename(filename: str) -> LyricsParser | None:
    """Find the sidecar parser handling a filename (``None`` when unknown)."""
    name = filename.lower()
    for parser in _SIDECAR_PARSERS:
        if any(name.endswith(ext) for ext in parser.suffixes):
            return parser
    return None


def import_sidecar_lyrics(
    music_file: Path, search_dir: Path | None = None
) -> SidecarResult:
    """Import the first readable sidecar file (by parser priority)."""
    for parser in _SIDECAR_PARSERS:
        for ext in parser.suffixes:
            candidates: list[Path] = [music_file.with_suffix(ext)]
            if search_dir is not None:
                candidates.append(search_dir / music_file.with_suffix(ext).name)
            for candidate in candidates:
                if not candidate.is_file():
                    continue
                try:
                    parsed = parser.parse_file(candidate)
                except (ValueError, TypeError, UnicodeError) as exc:
                    typer.echo(f"Warning: skipping unreadable {candidate.name}: {exc}")
                    continue
                return SidecarResult(
                    parsed.metadata, parsed.lyrics, parsed.breaks, candidate
                )
    return SidecarResult(Metadata(), [], [], None)
