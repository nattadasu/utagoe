"""LRCLIB Lyricsfile (``.lyricsfile.yaml``) converter.

Draft spec: https://github.com/tranxuanthang/lyricsfile — YAML lyrics with
plain, line-synced, and word-synced lyrics. Notes on the mapping:

- ASS sections, actors, and effects have no equivalent in ``lines``
  and are dropped (karaoke timing is kept as ``words``); gaps stay
  implicit there as ``end_ms`` to the next ``start_ms``.
- Breaks surface as blank lines in ``plain`` (see
  :mod:`utagoe.lyrics.breaks`).
- A song without lines becomes ``instrumental: true`` with no
  ``lines``/``plain``.
- ``offset_ms`` is never written and ignored on read (unresolved in spec).
- Furigana cannot round-trip (see :mod:`utagoe.lyrics.ttml`).
"""

from __future__ import annotations

from collections.abc import Mapping

import ass
import yaml

from utagoe.ass_meta import dialogues
from utagoe.lyrics.breaks import join_text_parts, mark_breaks, resolve_auto_break_gap
from utagoe.lyrics.models import (
    LyricLine,
    Metadata,
    ParsedLyrics,
    Syllable,
    apply_offset_to_lyrics,
    language_code,
)
from utagoe.lyrics.parser import LyricsParser
from utagoe.lyrics.txt import TxtParser

FORMAT_VERSION = "1.0"
SUFFIX = ".lyricsfile.yaml"


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate mapping keys (per spec)."""


def _reject_duplicates(
    loader: _UniqueKeyLoader, node: yaml.MappingNode
) -> dict[object, object]:
    mapping: dict[object, object] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=True)
        if key in mapping:
            raise ValueError(f"duplicate key: {key!r}")
        mapping[key] = loader.construct_object(value_node, deep=True)
    return mapping


_UniqueKeyLoader.add_constructor("tag:yaml.org,2002:map", _reject_duplicates)


class _LiteralStr(str):
    """String subclass dumped in YAML literal block style."""


class _LyricsfileDumper(yaml.SafeDumper):
    """SafeDumper rendering :class:`_LiteralStr` with ``|`` style."""


def _represent_literal(dumper: _LyricsfileDumper, data: str) -> yaml.ScalarNode:
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|")


_LyricsfileDumper.add_representer(_LiteralStr, _represent_literal)


def _ms(seconds: float) -> int:
    return round(seconds * 1000)


def _as_str(value: object, what: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"invalid lyricsfile: {what} must be a string")
    return value


def _as_int(value: object, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"invalid lyricsfile: {what} must be an integer")
    return value


def _as_ms(value: object, what: str) -> float:
    millis = _as_int(value, what)
    if millis < 0:
        raise ValueError(f"invalid lyricsfile: {what} must not be negative")
    return millis / 1000.0


def _as_list(value: object, what: str) -> list[object]:
    if not isinstance(value, list):
        raise TypeError(f"invalid lyricsfile: {what} must be a sequence")
    return value


def _end_ms(item: Mapping[str, object], what: str, start: float) -> float | None:
    """Optional ``end_ms`` validated against ``start`` (``None`` when absent)."""
    if "end_ms" not in item:
        return None
    end = _as_ms(item.get("end_ms"), f"{what}.end_ms")
    if end < start:
        raise ValueError(f"invalid lyricsfile: {what}.end_ms must not precede start_ms")
    return end


def _parse_line(item: object, index: int) -> LyricLine:
    """Parse one ``lines`` entry (structure validated)."""
    if not isinstance(item, dict):
        raise TypeError(f"invalid lyricsfile: lines[{index}] must be a mapping")
    what = f"lines[{index}]"
    start = _as_ms(item.get("start_ms"), f"{what}.start_ms")
    return LyricLine(
        start_time=start,
        text=_as_str(item.get("text"), f"{what}.text"),
        end_time=_end_ms(item, what, start),
        syllables=[
            _parse_word(raw_word, f"{what}.words[{j}]")
            for j, raw_word in enumerate(
                _as_list(item.get("words", []), f"{what}.words")
            )
        ],
    )


def _parse_word(item: object, what: str) -> Syllable:
    """Parse one ``words`` entry (structure validated)."""
    if not isinstance(item, dict):
        raise TypeError(f"invalid lyricsfile: {what} must be a mapping")
    start = _as_ms(item.get("start_ms"), f"{what}.start_ms")
    end = _end_ms(item, what, start) or start
    return Syllable(_as_str(item.get("text"), f"{what}.text"), start, end - start)


class LyricsfileConverter:
    """Bidirectional ASS <-> LRCLIB Lyricsfile converter."""

    def ass_to_lyricsfile(
        self,
        doc: ass.Document,
        metadata: Metadata,
        duration: float | None = None,
        *,
        auto_break_gap: float | None = None,
    ) -> str:
        """Convert an ASS document to Lyricsfile YAML."""
        lines_data: list[dict[str, object]] = []
        plain_parts: list[str] = []
        for line in mark_breaks(
            dialogues(doc, ordered=True),
            auto_break_gap=resolve_auto_break_gap(doc, auto_break_gap),
        ):
            if not line.plain.strip() and not line.words:
                # Instrumental gap: implicit in ``lines`` timing, but kept
                # as a blank line in ``plain`` so the structure survives.
                plain_parts.append("")
                continue
            entry: dict[str, object] = {
                "text": line.plain,
                "start_ms": _ms(line.start),
                "end_ms": _ms(line.end),
            }
            if line.words:
                entry["words"] = [
                    {
                        "text": word.text,
                        "start_ms": _ms(word.start),
                        "end_ms": _ms(max(word.end, word.start)),
                    }
                    for word in line.words
                ]
            lines_data.append(entry)
            plain_parts.append(line.plain)
            if line.marker is not None:
                plain_parts.append("")

        meta: dict[str, object] = {"title": metadata.title, "artist": metadata.artist}
        if metadata.album:
            meta["album"] = metadata.album
        if duration is not None:
            meta["duration_ms"] = _ms(duration)
        if code := language_code(metadata.language):
            meta["language"] = code
        meta["instrumental"] = not lines_data

        data: dict[str, object] = {"version": FORMAT_VERSION, "metadata": meta}
        if lines_data:
            data["lines"] = lines_data
            data["plain"] = _LiteralStr(join_text_parts(plain_parts))
        return yaml.dump(
            data,
            Dumper=_LyricsfileDumper,
            allow_unicode=True,
            sort_keys=False,
            width=1024,
        )

    def parse_lyricsfile(self, content: str) -> tuple[ParsedLyrics, float | None]:
        """Parse Lyricsfile YAML into lyrics plus track duration."""
        try:
            data = yaml.load(content, Loader=_UniqueKeyLoader)
        except yaml.YAMLError as exc:
            raise ValueError(f"invalid lyricsfile: {exc}") from exc
        if not isinstance(data, dict):
            raise TypeError("invalid lyricsfile: top level must be a mapping")
        version = data.get("version")
        if isinstance(version, bool) or version not in ("1.0", 1):
            raise ValueError("invalid lyricsfile: unsupported version")

        raw_meta = data.get("metadata")
        if not isinstance(raw_meta, dict):
            raise TypeError("invalid lyricsfile: metadata must be a mapping")
        metadata = Metadata(
            title=_as_str(raw_meta.get("title"), "metadata.title"),
            artist=_as_str(raw_meta.get("artist"), "metadata.artist"),
        )
        if "album" in raw_meta:
            metadata.album = _as_str(raw_meta.get("album"), "metadata.album")
        if "language" in raw_meta:
            metadata.language = _as_str(raw_meta.get("language"), "metadata.language")
        duration: float | None = None
        if "duration_ms" in raw_meta:
            duration = _as_ms(raw_meta.get("duration_ms"), "metadata.duration_ms")
        # offset_ms is optional and unresolved in spec; apply if present
        offset_seconds: float | None = None
        if "offset_ms" in raw_meta:
            try:
                offset_ms = _as_int(raw_meta.get("offset_ms"), "metadata.offset_ms")
            except Exception as exc:
                raise ValueError(
                    "invalid lyricsfile: metadata.offset_ms must be integer"
                ) from exc
            offset_seconds = offset_ms / 1000.0
        instrumental = raw_meta.get("instrumental", False)
        if not isinstance(instrumental, bool):
            raise TypeError(
                "invalid lyricsfile: metadata.instrumental must be a boolean"
            )

        raw_lines = data.get("lines", [])
        if not isinstance(raw_lines, list):
            raise TypeError("invalid lyricsfile: lines must be a sequence")
        plain = data.get("plain", "")
        if plain is not None and not isinstance(plain, str):
            raise TypeError("invalid lyricsfile: plain must be a string")
        if instrumental and (raw_lines or plain):
            raise ValueError(
                "invalid lyricsfile: instrumental files must omit lines and plain"
            )

        lyrics = [_parse_line(item, i) for i, item in enumerate(raw_lines)]
        if not lyrics and plain:
            lyrics = TxtParser().parse_text(plain).lyrics
        lyrics.sort(key=lambda line: line.start_time)
        if offset_seconds is not None and offset_seconds != 0.0:
            lyrics = apply_offset_to_lyrics(lyrics, offset_seconds)
        return ParsedLyrics(metadata, lyrics, []), duration


class LyricsfileParser(LyricsParser):
    """Parser for ``.lyricsfile.yaml`` sidecar files."""

    suffixes = (SUFFIX,)

    def parse_text(self, content: str) -> ParsedLyrics:
        """Parse Lyricsfile content (duration is not needed for init)."""
        parsed, _ = LyricsfileConverter().parse_lyricsfile(content)
        return parsed
