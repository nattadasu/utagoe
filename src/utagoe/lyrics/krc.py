"""Kugou word-level lyrics (``.krc`` parsing plus ASS export).

Decrypted KRC lines look like ``[start_ms,duration_ms]`` followed by
``<offset_ms,duration_ms,flag>text`` chunks where offsets are relative
to the line start::

    [1025,14331]<0,1429,0>遥<1429,506,0>か ...

``.krc`` files on disk are usually still encrypted (``krc1`` magic,
XOR with a fixed key, then zlib). The parser transparently decrypts
those; see :func:`decrypt_krc`. The algorithm mirrors the
Lyric-Importer-for-Aegisub ``LyricDecoder`` flow (also documented in
``krc2lrc``/``lyric-project`` ports).
"""

from __future__ import annotations

import re
import zlib
from contextlib import suppress
from pathlib import Path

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

_KRC_KEY = (64, 71, 97, 119, 94, 50, 116, 71, 81, 54, 49, 45, 206, 210, 110, 105)

_LINE_RE = re.compile(r"^\[(\d+),(\d+)\]")
_WORD_RE = re.compile(r"<\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*>")
_ATTR_RE = re.compile(r"^\[([A-Za-z$]+):(.*)\]$")

_METADATA_FIELDS: dict[str, str] = {
    "ti": "title",
    "ar": "artist",
    "al": "album",
    "au": "author",
    "lr": "lyricist",
    "by": "created_by",
    "length": "length",
    "re": "tool",
    "tool": "tool",
}


def decrypt_krc(data: bytes) -> str:
    """Decrypt ``krc1`` payload bytes into plaintext KRC text."""
    if not data.startswith((b"krc1", b"krc")):
        raise ValueError("invalid krc: missing krc1 magic")
    masked = bytes(b ^ _KRC_KEY[i % len(_KRC_KEY)] for i, b in enumerate(data[4:]))
    try:
        text = zlib.decompress(masked).decode("utf-8-sig")
    except (zlib.error, UnicodeDecodeError) as exc:
        raise ValueError("invalid krc: cannot decompress payload") from exc
    # Reference ports drop one leading char (BOM/version flag).
    text = text.lstrip("\ufeff")
    if text and not text.startswith("[") and "[" in text[:8]:
        text = text[1:]
    return text


def encrypt_krc_for_test(text: str) -> bytes:
    """Encrypt plaintext KRC (test helper, inverse of :func:`decrypt_krc`)."""
    payload = zlib.compress(("\ufeff" + text).encode("utf-8"))
    masked = bytes(b ^ _KRC_KEY[i % len(_KRC_KEY)] for i, b in enumerate(payload))
    return b"krc1" + masked


class KrcParser(LyricsParser):
    """Parser for ``.krc`` sidecar files (decrypts ``krc1`` when needed)."""

    suffixes = (".krc",)

    def parse_file(self, path: Path) -> ParsedLyrics:
        """Parse a KRC file, decrypting encrypted payloads transparently."""
        raw = path.read_bytes()
        if raw.startswith((b"krc1", b"krc")):
            return self.parse_text(decrypt_krc(raw))
        try:
            return self.parse_text(raw.decode("utf-8-sig"))
        except UnicodeDecodeError as exc:
            raise ValueError(f"invalid krc: {path.name} is not decodable") from exc

    def parse_text(self, content: str) -> ParsedLyrics:
        """Parse decrypted KRC content into metadata, lines, and breaks."""
        metadata = Metadata()
        lyrics: list[LyricLine] = []
        offset_seconds = 0.0

        for raw_line in content.replace("\r\n", "\n").replace("\r", "\n").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            header = _LINE_RE.match(line)
            if not header:
                if attr := _ATTR_RE.match(line):
                    key = attr.group(1).lower()
                    if key == "offset":
                        with suppress(ValueError):
                            offset_seconds = int(attr.group(2).strip()) / 1000.0
                        continue
                    # ``[language:]`` carries base64 translations, not a
                    # language name; other unknown tags are ignored.
                    if key in _METADATA_FIELDS:
                        setattr(metadata, _METADATA_FIELDS[key], attr.group(2).strip())
                continue
            line_start_ms = int(header.group(1))
            line_dur_ms = int(header.group(2))
            line_start = line_start_ms / 1000.0
            body = line[header.end() :]
            matches = list(_WORD_RE.finditer(body))
            if not matches:
                if body.strip():
                    lyrics.append(
                        LyricLine(
                            start_time=line_start,
                            text=body.strip(),
                            end_time=line_start + line_dur_ms / 1000.0,
                        )
                    )
                continue
            syllables: list[Syllable] = []
            for i, match in enumerate(matches):
                end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
                text = body[match.end() : end]
                if not text:
                    continue
                offset_ms = int(match.group(1))
                dur_ms = int(match.group(2))
                syllables.append(
                    Syllable(
                        text=text,
                        start_time=(line_start_ms + offset_ms) / 1000.0,
                        duration=dur_ms / 1000.0,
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
                    end_time=line_start + line_dur_ms / 1000.0,
                    syllables=syllables,
                )
            )

        if offset_seconds != 0.0 and lyrics:
            lyrics = apply_offset_to_lyrics(lyrics, offset_seconds)
        lyrics.sort(key=lambda lyric: lyric.start_time)
        return ParsedLyrics(metadata, lyrics, [])


class KrcConverter:
    """ASS -> KRC writer (relative word offsets, decrypted form)."""

    def ass_to_krc(self, doc: ass.Document, metadata: Metadata) -> str:
        """Convert an ASS document to Kugou KRC lyrics (plaintext)."""
        out: list[str] = []
        for tag, field in (("ti", "title"), ("ar", "artist"), ("al", "album")):
            if value := getattr(metadata, field, ""):
                out.append(f"[{tag}:{value}]")
        out.append("[offset:0]")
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
                    f"<{round(w.start * 1000) - start_ms},"
                    f"{round((w.end - w.start) * 1000)},0>{w.text}"
                    for w in words
                )
            else:
                body = plain.strip()
            out.append(f"[{start_ms},{dur_ms}]{body}")
        return "\n".join(out) + "\n" if out else ""
