"""Tests for the Lyricsfile converter and sidecar parser."""

import ass
import pytest
import yaml

from tests.conftest import make_doc
from utagoe.ass_builder import build_document, create_document
from utagoe.lyrics import Metadata
from utagoe.lyrics.lyricsfile import LyricsfileConverter, LyricsfileParser

SAMPLE = """\
version: '1.0'
metadata:
  title: Sample
  artist: Someone
  language: en
lines:
- text: Hello world
  start_ms: 1000
  end_ms: 3000
  words:
  - text: 'Hello '
    start_ms: 1000
    end_ms: 1500
  - text: world
    start_ms: 1500
    end_ms: 3000
plain: |
  Hello world
"""


def test_parse_valid() -> None:
    parsed, duration = LyricsfileConverter().parse_lyricsfile(SAMPLE)
    assert (parsed.metadata.title, parsed.metadata.artist) == ("Sample", "Someone")
    assert parsed.metadata.language == "en"
    assert duration is None
    (line,) = parsed.lyrics
    assert (line.text, line.start_time, line.end_time) == ("Hello world", 1.0, 3.0)
    assert [(s.text, s.start_time, s.duration) for s in line.syllables] == [
        ("Hello ", 1.0, 0.5),
        ("world", 1.5, 1.5),
    ]


def test_parse_plain_only_fallback() -> None:
    content = (
        "version: '1.0'\nmetadata:\n  title: T\n  artist: A\nplain: |\n  one\n  two\n"
    )
    parsed, _ = LyricsfileConverter().parse_lyricsfile(content)
    assert [line.text for line in parsed.lyrics] == ["one", "two"]


def test_parse_errors() -> None:
    converter = LyricsfileConverter()
    with pytest.raises(ValueError, match="unsupported version"):
        converter.parse_lyricsfile(
            "version: '2.0'\nmetadata:\n  title: T\n  artist: A\n"
        )
    with pytest.raises(ValueError, match="duplicate key"):
        converter.parse_lyricsfile(
            "version: '1.0'\nmetadata:\n  title: T\n  title: U\n  artist: A\n"
        )
    with pytest.raises(TypeError, match="top level must be a mapping"):
        converter.parse_lyricsfile("- just\n- list\n")
    with pytest.raises(ValueError, match="must not be negative"):
        converter.parse_lyricsfile(
            "version: '1.0'\nmetadata:\n  title: T\n  artist: A\n"
            "lines:\n- text: X\n  start_ms: -1\n"
        )
    with pytest.raises(ValueError, match="must not precede"):
        converter.parse_lyricsfile(
            "version: '1.0'\nmetadata:\n  title: T\n  artist: A\n"
            "lines:\n- text: X\n  start_ms: 5\n  end_ms: 1\n"
        )
    with pytest.raises(ValueError, match="instrumental"):
        converter.parse_lyricsfile(
            "version: '1.0'\nmetadata:\n  title: T\n  artist: A\n  instrumental: true\n"
            "lines:\n- text: X\n  start_ms: 1\n"
        )


def test_write_and_reparse_round_trip() -> None:
    converter = LyricsfileConverter()
    parsed, _ = converter.parse_lyricsfile(SAMPLE)
    doc = build_document(parsed.metadata, parsed.lyrics, "", 10.0)
    out = converter.ass_to_lyricsfile(doc, parsed.metadata)

    data = yaml.safe_load(out)
    assert data["version"] == "1.0"
    assert data["metadata"]["language"] == "en"
    assert data["metadata"]["instrumental"] is False
    assert data["lines"][0]["words"][0]["text"] == "Hello "
    assert isinstance(data["plain"], str)

    reparsed, _ = converter.parse_lyricsfile(out)
    assert [(line.text, line.start_time) for line in reparsed.lyrics] == [
        ("Hello world", 1.0)
    ]


def test_write_instrumental() -> None:
    out = LyricsfileConverter().ass_to_lyricsfile(
        create_document("", 5.0, Metadata(title="T", artist="A")),
        Metadata(title="T", artist="A"),
    )
    data = yaml.safe_load(out)
    assert data["metadata"]["instrumental"] is True
    assert "lines" not in data
    assert "plain" not in data


def test_sidecar_parser_suffix() -> None:
    assert LyricsfileParser().suffixes == (".lyricsfile.yaml",)
    parsed = LyricsfileParser().parse_text(SAMPLE)
    assert parsed.metadata.title == "Sample"


def _break_doc() -> ass.Document:
    """Doc with an instrumental gap plus a ``Break`` line ending."""
    return make_doc(
        [
            (1.0, 3.0, "Hello", "Verse", ""),
            (3.0, 10.0, "", "Instrumental", ""),
            (10.0, 12.0, "Again", "Verse", "Break"),
            (12.0, 13.0, "Done", "Verse", ""),
        ]
    )


def test_write_breaks_as_plain_blank_lines() -> None:
    out = LyricsfileConverter().ass_to_lyricsfile(
        _break_doc(), Metadata(title="T", artist="A")
    )
    data = yaml.safe_load(out)
    # Gaps stay implicit in lines (timing only).
    assert [line["text"] for line in data["lines"]] == ["Hello", "Again", "Done"]
    assert [line["start_ms"] for line in data["lines"]] == [1000, 10000, 12000]
    # ... but surface as blank lines in plain.
    assert data["plain"] == "Hello\n\nAgain\n\nDone\n"

    reparsed, _ = LyricsfileConverter().parse_lyricsfile(out)
    assert [line.text for line in reparsed.lyrics] == ["Hello", "Again", "Done"]


def test_write_auto_gap_as_plain_blank_line() -> None:
    doc = make_doc(
        [
            (1.0, 3.0, "Hello", "Verse", ""),
            (8.0, 9.0, "World", "Verse", ""),
        ]
    )
    data = yaml.safe_load(
        LyricsfileConverter().ass_to_lyricsfile(doc, Metadata(title="T", artist="A"))
    )
    # The 5 s silence auto-marks; lines keep gaps implicit in timing.
    assert [line["text"] for line in data["lines"]] == ["Hello", "World"]
    assert data["plain"] == "Hello\n\nWorld\n"


def test_write_collapses_adjacent_break_blanks() -> None:
    doc = make_doc(
        [
            (1.0, 3.0, "Hi", "Verse", "Break"),
            (3.0, 10.0, "", "Instrumental", ""),
            (10.0, 11.0, "Yo", "Verse", ""),
            (11.0, 20.0, "", "Instrumental", ""),
        ]
    )
    data = yaml.safe_load(
        LyricsfileConverter().ass_to_lyricsfile(doc, Metadata(title="T", artist="A"))
    )
    # Adjacent Break + gap collapse to one blank; trailing gap leaves none.
    assert data["plain"] == "Hi\n\nYo\n"
