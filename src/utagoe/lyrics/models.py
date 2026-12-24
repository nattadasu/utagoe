"""Shared lyric data models."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import NamedTuple, TypedDict

from utagoe.styles import DEFAULT_STYLE_NAME

_CODE_RE = re.compile(r"^[A-Za-z]{2,3}$")

#: Lowercase language names mapped onto ISO 639-1 codes.
LANG_CODES: dict[str, str] = {
    "english": "en",
    "japanese": "ja",
    "korean": "ko",
    "chinese": "zh",
    "cantonese": "yue",
    "spanish": "es",
    "french": "fr",
    "german": "de",
    "italian": "it",
    "portuguese": "pt",
    "russian": "ru",
    "arabic": "ar",
    "hindi": "hi",
    "indonesian": "id",
    "malay": "ms",
    "thai": "th",
    "vietnamese": "vi",
    "dutch": "nl",
    "polish": "pl",
    "turkish": "tr",
    "tagalog": "tl",
    "filipino": "fil",
}


def language_code(value: str) -> str | None:
    """Map a freeform language name to ISO 639-1 (``None`` when unknown)."""
    text = value.strip()
    if code := LANG_CODES.get(text.lower()):
        return code
    if _CODE_RE.match(text):
        return text.lower()
    return None


@dataclass
class Syllable:
    text: str
    start_time: float
    duration: float = 0.0
    furigana: str = ""

    @property
    def end_time(self) -> float:
        return self.start_time + self.duration


@dataclass
class LyricLine:
    """One lyric line in any format (LRC lines leave timing/style open)."""

    start_time: float
    text: str
    end_time: float | None = None
    style: str = DEFAULT_STYLE_NAME
    actor: str = ""
    syllables: list[Syllable] = field(default_factory=list)
    effect: str = ""


class ParsedLyrics(NamedTuple):
    """Parser result shared by every lyric format."""

    metadata: Metadata
    lyrics: list[LyricLine]
    breaks: list[float]


class AudioTags(TypedDict, total=False):
    """Audio file tags that can fill empty :class:`Metadata` fields."""

    title: str
    artist: str
    album: str
    language: str
    musicbrainz_recording: str
    musicbrainz_work: str
    musicbrainz_release: str
    musicbrainz_artists: str
    acoustid_fingerprint: str
    asin: str
    isrc: str


@dataclass
class Metadata:
    title: str = ""
    artist: str = ""
    album: str = ""
    author: str = ""
    lyricist: str = ""
    created_by: str = ""
    length: str = ""
    tool: str = ""
    language: str = ""
    musicbrainz_recording: str = ""
    musicbrainz_work: str = ""
    musicbrainz_release: str = ""
    musicbrainz_artists: str = ""
    acoustid_fingerprint: str = ""
    asin: str = ""
    isrc: str = ""

    def merge_audio_tags(self, tags: AudioTags) -> None:
        """Fill empty fields from audio file tags (sidecar wins)."""
        for key, value in tags.items():
            if value and not getattr(self, key, None):
                setattr(self, key, value)


def apply_offset_to_lyrics(
    lyrics: list[LyricLine], offset_seconds: float
) -> list[LyricLine]:
    """Shift all line and syllable timings by a global offset."""
    if offset_seconds == 0.0:
        return lyrics
    adjusted: list[LyricLine] = []
    for line in lyrics:
        new_start = line.start_time + offset_seconds
        new_end = (
            (line.end_time + offset_seconds) if line.end_time is not None else None
        )
        new_syllables = [
            Syllable(s.text, s.start_time + offset_seconds, s.duration, s.furigana)
            for s in line.syllables
        ]
        adjusted.append(
            LyricLine(
                start_time=new_start,
                text=line.text,
                end_time=new_end,
                style=line.style,
                actor=line.actor,
                syllables=new_syllables,
                effect=line.effect,
            )
        )
    return adjusted
