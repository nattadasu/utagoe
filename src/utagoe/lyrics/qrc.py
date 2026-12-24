"""QQ Music word-level lyrics (``.qrc`` parsing plus ASS export).

Decrypted QRC lines look like ``[start_ms,duration_ms]`` followed by
``text(start_ms,duration_ms)`` chunks with absolute word timing::

    [684,3420]Nah-(684,551)Nah-(1235,428) ... show(3480,624)

Only ``(digits,digits)`` groups are timestamps; any other parentheses
stay lyric text. QQ also distributes QRC wrapped in XML
(``<Lyric_1 LyricContent="..."/>``); the parser unwraps that first,
preferring the ``LyricType="1"`` (original) lyrics when several are
present.

Encrypted QRC is decrypted transparently (pure-Python triple-DES, no
extra dependencies): API hex blobs in ``.qrc`` text files, PC local
``.qrc`` files (``[offset:N]`` header plus encrypted payload), and PC
cache ``.qm.qrc`` files (QMC-masked). Export always writes decrypted
plaintext.
"""

from __future__ import annotations

import re
from contextlib import suppress
from pathlib import Path
from xml.sax.saxutils import unescape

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
from utagoe.lyrics.qrc_crypto import (
    decrypt_qrc_payload,
    inflate_qrc_payload,
    unmask_qmc_file,
)

_LINE_RE = re.compile(r"^\[(\d+),(\d+)\]")
_WORD_RE = re.compile(r"(.*?)\(\s*(\d+)\s*,\s*(\d+)\s*\)")
_ATTR_RE = re.compile(r"^\[([A-Za-z]+):(.*)\]$")
_OFFSET_HEADER_RE = re.compile(r"^\[offset:-?\d+\]")
_XML_TYPED_CONTENT_RE = re.compile(
    r"<Lyric_\d+\s[^>]*LyricType\s*=\s*[\"']1[\"'][^>]*"
    r"LyricContent\s*=\s*[\"'](.*?)[\"']",
    re.DOTALL,
)
_XML_CONTENT_RE = re.compile(r"LyricContent\s*=\s*[\"'](.*?)[\"']", re.DOTALL)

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


def _unescape_qrc_xml(value: str) -> str:
    """Unescape XML entities in ``LyricContent`` (including newlines)."""
    return unescape(value).replace("&#10;", "\n").replace("&#13;", "\r")


def _unwrap_xml(content: str) -> str:
    """Extract QRC text from QQ XML, else return content as-is.

    Prefers the ``LyricType="1"`` (original) lyrics when the XML carries
    several ``LyricContent`` entries (translations, romanizations).
    """
    if "LyricContent" not in content:
        return content
    typed = _XML_TYPED_CONTENT_RE.findall(content)
    if typed:
        return "\n".join(_unescape_qrc_xml(match) for match in typed if match.strip())
    matches = _XML_CONTENT_RE.findall(content)
    if not matches:
        return content
    return "\n".join(_unescape_qrc_xml(match) for match in matches[:1] if match.strip())


def _is_hex_blob(content: str) -> bool:
    """Detect hex-encoded encrypted QRC blobs (API responses)."""
    stripped = re.sub(r"\s+", "", content)
    return (
        len(stripped) >= 64
        and len(stripped) % 2 == 0
        and all(c in "0123456789abcdefABCDEF" for c in stripped)
    )


def _looks_like_qrc_text(content: str) -> bool:
    """Detect decrypted QRC text (lines, tags, or XML lyrics)."""
    if "LyricContent" in content:
        return True
    return any(
        _LINE_RE.match(line) or _ATTR_RE.match(line)
        for line in content.splitlines()
        if line.strip()
    )


def decrypt_qrc_hex(content: str) -> str:
    """Decrypt an API hex blob into XML/text (raises ``ValueError``)."""
    try:
        payload = bytes.fromhex(re.sub(r"\s+", "", content))
    except ValueError as exc:
        raise ValueError("invalid qrc: not a hex blob") from exc
    return _decrypt_payload(payload)


def _decrypt_payload(payload: bytes) -> str:
    """Triple-DES-decrypt plus inflate a payload into XML/text."""
    if len(payload) < 8:
        raise ValueError("invalid qrc: encrypted payload too short")
    try:
        decrypted = decrypt_qrc_payload(payload)
        return inflate_qrc_payload(decrypted).decode("utf-8-sig")
    except (ValueError, UnicodeError) as exc:
        raise ValueError(
            "invalid qrc: cannot decrypt payload (unsupported variant?)"
        ) from exc


def _decrypt_local_file(data: bytes) -> str:
    """Decrypt PC local ``.qrc``/``.qm.qrc`` bytes into XML/text."""
    candidates = [data]
    with suppress(ValueError, IndexError):
        candidates.append(unmask_qmc_file(data))
    errors: list[str] = []
    for candidate in candidates:
        newline = candidate.find(b"\n")
        if newline >= 0 and _OFFSET_HEADER_RE.match(
            candidate[:newline].decode("utf-8", errors="replace").strip()
        ):
            try:
                return _decrypt_payload(candidate[newline + 1 :])
            except ValueError as exc:
                errors.append(str(exc))
                continue
    try:
        return _decrypt_payload(data)
    except ValueError as exc:
        errors.append(str(exc))
    raise ValueError("; ".join(errors) or "invalid qrc: cannot decrypt file")


class QrcParser(LyricsParser):
    """Parser for ``.qrc`` sidecar files (decrypts encrypted inputs)."""

    suffixes = (".qrc",)

    def parse_file(self, path: Path) -> ParsedLyrics:
        """Parse a QRC file, decrypting encrypted wrappings transparently."""
        raw = path.read_bytes()
        try:
            content = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            content = ""
        else:
            if _looks_like_qrc_text(content):
                return self.parse_text(content)
            if _is_hex_blob(content):
                return self.parse_text(decrypt_qrc_hex(content))
        try:
            return self.parse_text(_decrypt_local_file(raw))
        except ValueError as exc:
            raise ValueError(f"invalid qrc: {path.name} ({exc})") from exc

    def parse_text(self, content: str) -> ParsedLyrics:
        """Parse QRC content (decrypting hex blobs) into lines and breaks."""
        if _is_hex_blob(content) and not _looks_like_qrc_text(content):
            content = decrypt_qrc_hex(content)
        content = _unwrap_xml(content)
        metadata = Metadata()
        lyrics: list[LyricLine] = []
        offset_seconds = 0.0

        for raw_line in content.splitlines():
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
                    if key in _METADATA_FIELDS:
                        setattr(metadata, _METADATA_FIELDS[key], attr.group(2).strip())
                continue
            line_start = int(header.group(1)) / 1000.0
            line_dur = int(header.group(2)) / 1000.0
            body = line[header.end() :]
            matches = list(_WORD_RE.finditer(body))
            # Trailing text without a timestamp (should not happen in
            # practice) is kept as untimed tail text.
            tail = _WORD_RE.sub("", body)
            if not matches:
                if body.strip():
                    lyrics.append(
                        LyricLine(
                            start_time=line_start,
                            text=body.strip(),
                            end_time=line_start + line_dur,
                        )
                    )
                continue
            syllables: list[Syllable] = []
            for match in matches:
                text = match.group(1)
                if not text:
                    continue
                syllables.append(
                    Syllable(
                        text=text,
                        start_time=int(match.group(2)) / 1000.0,
                        duration=int(match.group(3)) / 1000.0,
                    )
                )
            if tail.strip():
                syllables.append(
                    Syllable(
                        text=tail,
                        start_time=syllables[-1].end_time if syllables else line_start,
                        duration=0.0,
                    )
                )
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


class QrcConverter:
    """ASS -> QRC writer (absolute word timing, decrypted form)."""

    def ass_to_qrc(self, doc: ass.Document, metadata: Metadata) -> str:
        """Convert an ASS document to QQ QRC lyrics."""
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
                    f"{w.text}({round(w.start * 1000)},{round((w.end - w.start) * 1000)})"
                    for w in words
                )
            else:
                body = plain.strip()
            out.append(f"[{start_ms},{dur_ms}]{body}")
        return "\n".join(out) + "\n" if out else ""
