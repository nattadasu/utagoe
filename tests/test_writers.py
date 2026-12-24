"""Tests for LRC/ELRC, SRT, and plaintext writers."""

import datetime

import ass

from tests.conftest import make_doc
from utagoe.ass_builder import create_document
from utagoe.lyrics import Metadata
from utagoe.lyrics.lrc import ElrcParser, LrcConverter, LrcParser
from utagoe.lyrics.srt import SrtConverter
from utagoe.lyrics.txt import TxtConverter


def break_doc() -> ass.Document:
    """Doc with an instrumental gap plus a ``Break`` line ending."""
    return make_doc(
        [
            (1.0, 3.0, "Hello", "Verse", ""),
            (3.0, 10.0, "", "Instrumental", ""),
            (10.0, 12.0, "Again", "Verse", "Break"),
            (12.0, 13.0, "Done", "Verse", ""),
        ]
    )


def karaoke_doc() -> ass.Document:
    doc = create_document("", 10.0, Metadata(title="T", artist="A", language="en"))
    for start, end, text in [
        (1.0, 3.0, "{\\k50}Hel{\\k50}lo"),
        (4.0, 5.0, "Plain"),
        (6.0, 7.0, ""),
    ]:
        dialogue = ass.Dialogue()
        dialogue.start = datetime.timedelta(seconds=start)
        dialogue.end = datetime.timedelta(seconds=end)
        dialogue.text = text
        doc.events.append(dialogue)
    return doc


def test_lrc_writer() -> None:
    out = LrcConverter().ass_to_lrc(
        karaoke_doc(), Metadata(title="T", artist="A", language="en")
    )
    assert "[ti:T]" in out
    assert "[ar:A]" in out
    assert "[language:en]" in out
    assert "[00:01.00]Hello" in out
    assert "<00:" not in out


def test_elrc_writer_has_inline_timing() -> None:
    out = LrcConverter(enhanced=True).ass_to_lrc(karaoke_doc(), Metadata(title="T"))
    assert "[00:01.00]<00:01.00>Hel<00:01.50>lo" in out
    assert "[00:04.00]Plain" in out


def test_srt_writer() -> None:
    out = SrtConverter().ass_to_srt(karaoke_doc(), Metadata())
    assert out.startswith("1\n00:00:01,000 --> 00:00:03,000\nHello\n")
    assert "\n\n2\n00:00:04,000 --> 00:00:05,000\nPlain\n" in out


def test_txt_writer() -> None:
    out = TxtConverter().ass_to_txt(karaoke_doc(), Metadata())
    assert out == "Hello\nPlain\n"


def test_txt_writer_keeps_break_blanks() -> None:
    out = TxtConverter().ass_to_txt(break_doc(), Metadata())
    assert out == "Hello\n\nAgain\n\nDone\n"


def test_txt_writer_auto_marks_long_silence() -> None:
    out = TxtConverter().ass_to_txt(_gapped_doc(), Metadata())
    assert out == "One\n\nTwo\n\nThree\nFour\n"


def test_empty_doc_writes_nothing() -> None:
    doc = create_document("", 5.0, Metadata())
    assert LrcConverter().ass_to_lrc(doc, Metadata()) == "[au:instrumental]\n"
    assert SrtConverter().ass_to_srt(doc, Metadata()) == ""
    assert TxtConverter().ass_to_txt(doc, Metadata()) == ""


def test_lrc_writer_emits_instrumental_and_break_markers() -> None:
    out = LrcConverter().ass_to_lrc(break_doc(), Metadata(title="T"))
    lines = out.splitlines()
    assert "[00:01.00]Hello" in lines
    assert "[00:10.00]Again" in lines
    assert "[00:12.00]Done" in lines
    # Instrumental gap start and Break line end become bare markers,
    # as does the trailing line end (Done starts at 12.00, ends at 13.00).
    assert "[00:03.00]" in lines
    assert sum(1 for line in lines if line.startswith("[00:12.00]")) == 2
    assert "[00:13.00]" in lines

    parsed = LrcParser().parse_text(out)
    assert [line.text for line in parsed.lyrics] == ["Hello", "Again", "Done"]
    assert parsed.breaks == [3.0, 12.0, 13.0]


def test_elrc_writer_emits_break_markers() -> None:
    out = LrcConverter(enhanced=True).ass_to_lrc(break_doc(), Metadata(title="T"))
    assert "[00:03.00]" in out.splitlines()
    assert "[00:12.00]" in out.splitlines()
    assert "[00:13.00]" in out.splitlines()
    assert ElrcParser().parse_text(out).breaks == [3.0, 12.0, 13.0]


def test_lrc_writer_merges_break_into_following_gap() -> None:
    doc = make_doc(
        [
            (1.0, 3.0, "Hi", "Verse", "Break"),
            (3.0, 10.0, "", "Instrumental", ""),
            (10.0, 11.0, "Yo", "Verse", ""),
        ]
    )
    out = LrcConverter().ass_to_lrc(doc, Metadata(title="T"))
    # One marker, not a Break duplicate plus the gap marker.
    assert out.splitlines().count("[00:03.00]") == 1


def _gapped_doc() -> ass.Document:
    """Doc with un-annotated gaps (5 s, then exactly 3 s, then 2 s)."""
    return make_doc(
        [
            (1.0, 3.0, "One", "Verse", ""),
            (8.0, 9.0, "Two", "Verse", ""),
            (12.0, 13.0, "Three", "Verse", ""),
            (15.0, 16.0, "Four", "Verse", ""),
        ]
    )


def test_lrc_writer_auto_marks_long_silence() -> None:
    out = LrcConverter().ass_to_lrc(_gapped_doc(), Metadata(title="T"))
    lines = out.splitlines()
    assert "[00:03.00]" in lines  # 5 s gap auto-marks at the line end
    assert "[00:09.00]" in lines  # exactly 3 s still counts
    assert "[00:13.00]" not in lines  # 2 s gap stays unmarked
    assert "[00:16.00]" in lines  # trailing line always marks its end
    assert LrcParser().parse_text(out).breaks == [3.0, 9.0, 16.0]


def test_lrc_writer_break_plus_long_gap_emits_once() -> None:
    doc = make_doc(
        [
            (1.0, 3.0, "Hi", "Verse", "Break"),
            (10.0, 11.0, "Yo", "Verse", ""),
        ]
    )
    out = LrcConverter().ass_to_lrc(doc, Metadata(title="T"))
    # Forced and automatic markers share the timestamp: emit one break.
    assert out.splitlines().count("[00:03.00]") == 1


def test_lrc_writer_legacy_break_casing_marks_gap() -> None:
    doc = make_doc(
        [
            (1.0, 3.0, "Hi", "Verse", "break"),
            (5.0, 6.0, "Yo", "Verse", ""),
        ]
    )
    out = LrcConverter().ass_to_lrc(doc, Metadata(title="T"))
    assert "[00:03.00]" in out.splitlines()


def test_lrc_writer_explicit_gap_param() -> None:
    out = LrcConverter().ass_to_lrc(
        _gapped_doc(), Metadata(title="T"), auto_break_gap=10.0
    )
    assert "[00:03.00]" not in out.splitlines()
    assert "[00:09.00]" not in out.splitlines()
    # Gap guessing obeys the threshold; the trailing end still marks.
    assert LrcParser().parse_text(out).breaks == [16.0]

    off = LrcConverter().ass_to_lrc(
        _gapped_doc(), Metadata(title="T"), auto_break_gap=0.0
    )
    assert LrcParser().parse_text(off).breaks == [16.0]


def test_lrc_writer_file_comment_beats_gap_param() -> None:
    doc = _gapped_doc()
    comment = ass.Comment()
    comment.name = "UTAGOE:CONFIG"
    comment.effect = "AutoBreakGap"
    comment.text = "1s"
    doc.events.append(comment)
    out = LrcConverter().ass_to_lrc(doc, Metadata(title="T"), auto_break_gap=10.0)
    assert "[00:03.00]" in out.splitlines()
    assert "[00:09.00]" in out.splitlines()
    assert "[00:13.00]" in out.splitlines()


def test_lrc_writer_marks_final_line_end() -> None:
    doc = make_doc(
        [
            (189.36, 191.12, "A fatal error error error", "Outro", ""),
            (191.12, 195.00, "", "Instrumental", ""),
            (195.00, 196.42, "A fatal error error error", "Outro", ""),
        ]
    )
    out = LrcConverter().ass_to_lrc(doc, Metadata(title="T"))
    assert out.splitlines()[-3:] == [
        "[03:11.12]",
        "[03:15.00]A fatal error error error",
        "[03:16.42]",
    ]
