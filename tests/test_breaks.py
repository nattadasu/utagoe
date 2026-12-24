"""Tests for break duration parsing, marking, and config resolution."""

import ass
import pytest

from tests.conftest import make_doc
from utagoe.lyrics.breaks import (
    AUTO_BREAK_GAP,
    join_text_parts,
    mark_breaks,
    parse_break_duration,
    resolve_auto_break_gap,
)


def markers(doc: ass.Document) -> list[float | None]:
    return [line.marker for line in mark_breaks(doc.events)]


def markers_with(doc: ass.Document, gap: float) -> list[float | None]:
    return [line.marker for line in mark_breaks(doc.events, auto_break_gap=gap)]


def test_parse_break_duration_units() -> None:
    assert parse_break_duration("3000") == 3.0
    assert parse_break_duration("3000ms") == 3.0
    assert parse_break_duration("300cs") == 3.0
    assert parse_break_duration("3s") == 3.0
    assert parse_break_duration("2.5s") == 2.5
    assert parse_break_duration("  1500MS  ") == 1.5


def test_parse_break_duration_disable_values() -> None:
    assert parse_break_duration("0") == 0.0
    assert parse_break_duration("0s") == 0.0
    assert parse_break_duration("off") == 0.0
    assert parse_break_duration("OFF") == 0.0
    assert parse_break_duration("none") == 0.0


def test_parse_break_duration_rejects_garbage() -> None:
    for bad in ("", "abc", "3x", "ms", "s", "-3s", "-5"):
        with pytest.raises(ValueError):
            parse_break_duration(bad)


def test_mark_breaks_custom_gap() -> None:
    doc = make_doc(
        [
            (1.0, 3.0, "Hi", "Verse", ""),
            (8.0, 9.0, "Yo", "Verse", ""),
        ]
    )
    assert markers(doc) == [3.0, 9.0]
    assert markers_with(doc, 10.0) == [None, 9.0]
    assert markers_with(doc, 1.0) == [3.0, 9.0]
    assert markers_with(doc, 0.0) == [None, 9.0]


def test_mark_breaks_disabled_keeps_forced_and_trailing() -> None:
    doc = make_doc(
        [
            (1.0, 3.0, "Hi", "Verse", "Break"),
            (4.0, 5.0, "", "Instrumental", ""),
            (20.0, 21.0, "Yo", "Verse", ""),
        ]
    )
    assert markers_with(doc, 0.0) == [3.0, 4.0, 21.0]


def test_trailing_lyric_marks_its_end() -> None:
    doc = make_doc(
        [
            (1.0, 3.0, "Hi", "Verse", ""),
            (3.0, 5.0, "Yo", "Verse", ""),
        ]
    )
    assert markers(doc) == [None, 5.0]


def test_trailing_empty_marks_start_only() -> None:
    doc = make_doc(
        [
            (1.0, 3.0, "Hi", "Verse", ""),
            (3.0, 10.0, "", "Instrumental", ""),
        ]
    )
    assert markers(doc) == [None, 3.0]


def test_resolve_prefers_file_comment() -> None:
    doc = make_doc([(1.0, 2.0, "Hi", "Verse", "")])
    assert resolve_auto_break_gap(doc, 5.0) == 5.0
    comment = ass.Comment()
    comment.name = "UTAGOE:CONFIG"
    comment.effect = "AutoBreakGap"
    comment.text = "10s"
    doc.events.append(comment)
    assert resolve_auto_break_gap(doc, 5.0) == 10.0
    comment.text = "bogus"
    assert resolve_auto_break_gap(doc, 5.0) == 5.0
    comment.text = "off"
    assert resolve_auto_break_gap(doc, 5.0) == 0.0


def test_resolve_falls_back_without_comments() -> None:
    doc = make_doc([(1.0, 2.0, "Hi", "Verse", "")])
    assert resolve_auto_break_gap(doc) == AUTO_BREAK_GAP
    assert resolve_auto_break_gap(doc, 7.5) == 7.5
    assert resolve_auto_break_gap(None, 7.5) == 7.5
    assert resolve_auto_break_gap(None) == AUTO_BREAK_GAP


def test_join_text_parts() -> None:
    assert join_text_parts(["Hi", "", "", "Yo", ""]) == "Hi\n\nYo\n"
