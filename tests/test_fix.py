"""Tests for ``lint --fix`` autofix and SRT/VTT overlap clipping."""

from __future__ import annotations

import io
from pathlib import Path

import ass
import pytest
from typer.testing import CliRunner

from tests.conftest import make_doc
from utagoe.cli import app
from utagoe.fidelity import fidelity_warnings
from utagoe.lint.linter import UtagoeLinter
from utagoe.lyrics.models import Metadata
from utagoe.lyrics.srt import SrtConverter
from utagoe.lyrics.vtt import VttConverter
from utagoe.utils.fix import fix_document, fix_text_for_codes

runner = CliRunner()

_HEADER = """[Script Info]
Title: Demo
ScriptType: v4.00+

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,32,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,2,2,10,10,10,1
Style: Verse,Arial,32,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,2,2,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def parse(body: str) -> ass.Document:
    return ass.parse(io.StringIO(_HEADER + body))


def remaining_codes(doc: ass.Document) -> set[str]:
    errors, warnings = UtagoeLinter(doc).lint()
    return {i.code for i in [*errors, *warnings]}


def dialogues(doc: ass.Document) -> list[ass.Dialogue]:
    out = [e for e in doc.events if type(e).__name__ == "Dialogue"]
    assert all(isinstance(e, ass.Dialogue) for e in out)
    return list(out)  # type: ignore[return-value]


def test_fix_text_levels() -> None:
    assert (
        fix_text_for_codes(
            "the  WORLD,", {"UGL-101", "UGL-102", "UGL-201", "UGL-301"}, set()
        )
        == "The world"
    )
    assert fix_text_for_codes("“Hello”", {"UGL-303"}, set()) == '"Hello"'
    assert fix_text_for_codes("Fading...", {"UGL-304"}, set()) == "Fading…"
    assert (
        fix_text_for_codes("{\\K20}Hi{\\kf30}x", {"UGL-306"}, set())
        == "{\\k20}Hi{\\k30}x"
    )
    assert fix_text_for_codes("{\\i1}Hi", {"UGL-306"}, set()) == "Hi"
    assert (
        fix_text_for_codes("I have twenty dollars", {"UGL-404"}, set())
        == "I have 20 dollars"
    )
    assert fix_text_for_codes('She said "Hi"', {"UGL-601"}, set()) == 'She said, "Hi"'
    assert fix_text_for_codes('She said "hi"', {"UGL-602"}, set()) == 'She said "Hi"'
    # Tags survive word-level fixes.
    assert (
        fix_text_for_codes("{\\k20}HELLO {\\k20}WORLD", {"UGL-102"}, set())
        == "{\\k20}hello {\\k20}world"
    )


def test_fix_document_converges() -> None:
    doc = parse(
        "Dialogue: 0,0:00:05.00,0:00:07.00,Verse,,0,0,0,,the  WORLD,\n"
        "Dialogue: 0,0:00:01.00,0:00:03.00,Nope,,0,0,0,FROBNICATE,Hello world\n"
    )
    stats = fix_document(doc)
    assert stats.issues_remaining == 0
    assert stats.issues_fixed > 0
    first, second = dialogues(doc)
    assert (first.text, first.style, first.effect) == ("Hello world", "Default", "")
    assert second.text == "The world"


def test_fix_respects_suppression() -> None:
    doc = parse(
        "Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,Lint:Skip:UGL-101,the world\n"
    )
    fix_document(doc)
    assert dialogues(doc)[0].text == "the world"


def test_fix_normalizes_effect_casing() -> None:
    doc = parse(
        "Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,break APPLE:BG,Hello world\n"
        "Dialogue: 0,0:00:04.00,0:00:06.00,Verse,,0,0,0,lint:skip:UGL-101,Hello again\n"
    )
    stats = fix_document(doc)
    assert stats.issues_remaining == 0
    first, second = dialogues(doc)
    assert first.effect == "Break Apple:Background"
    assert second.effect == "Lint:Skip:UGL-101"


def test_fix_structural_rules() -> None:
    doc = parse(
        "Dialogue: 0,0:00:05.00,0:00:07.00,Verse,,0,0,0,,Hello world\n"
        "Dialogue: 0,0:00:01.00,0:00:01.00,Verse,,0,0,0,,Hello again\n"
        "Dialogue: 0,0:00:08.00,0:00:09.00,Verse,,0,0,0,,   \n"
    )
    fix_document(doc)
    lines = dialogues(doc)
    assert len(lines) == 2  # empty line dropped
    assert lines[0].text == "Hello again"
    assert lines[0].end.total_seconds() == pytest.approx(2.0)  # zero-duration +1s
    assert lines[0].start.total_seconds() < lines[1].start.total_seconds()  # sorted


def test_fix_leaves_human_rules() -> None:
    doc = parse(
        "Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,,{\\k20}Hello\n"
        "Dialogue: 0,0:00:04.00,0:00:05.00,Verse,,0,0,0,,Hello world\n"
    )
    stats = fix_document(doc)
    assert stats.issues_remaining > 0
    assert "UGL-311" in stats.remaining_codes  # mixed file needs a human


def test_cli_lint_fix_rewrites_in_place(tmp_path: Path) -> None:
    src = tmp_path / "song.ass"
    src.write_text(
        _HEADER + "Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,,the world,\n",
        encoding="utf-8",
    )
    result = runner.invoke(app, ["lint", str(src), "--fix"])
    assert result.exit_code == 0, result.output
    assert "The world" in src.read_text(encoding="utf-8")
    assert "Fixed" in result.output


def test_cli_lint_dry_run_writes_nothing(tmp_path: Path) -> None:
    src = tmp_path / "song.ass"
    body = "Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,,the world,\n"
    src.write_text(_HEADER + body, encoding="utf-8")
    result = runner.invoke(app, ["lint", str(src), "--dry-run"])
    assert result.exit_code == 0, result.output  # post-fix state is clean
    assert src.read_text(encoding="utf-8") == _HEADER + body
    assert "Would fix" in result.output
    assert "nothing written" in result.output


def _overlap_doc() -> ass.Document:
    return make_doc(
        [
            (2.3, 4.3, "First line", "Verse", ""),
            (4.0, 5.0, "Second line", "Verse", ""),
        ]
    )


def test_srt_clips_overlap() -> None:
    out = SrtConverter().ass_to_srt(_overlap_doc(), Metadata())
    assert "00:00:02,300 --> 00:00:04,000" in out
    assert "00:00:04,000 --> 00:00:05,000" in out
    assert "04,300" not in out


def _chain_doc() -> ass.Document:
    return make_doc(
        [
            (1.0, 10.0, "A", "Verse", ""),
            (2.0, 3.0, "B", "Verse", ""),
            (4.0, 5.0, "C", "Verse", ""),
        ]
    )


def test_srt_clips_overlap_chain() -> None:
    out = SrtConverter().ass_to_srt(_chain_doc(), Metadata())
    assert "00:00:01,000 --> 00:00:02,000" in out
    assert "00:00:02,000 --> 00:00:03,000" in out
    assert "00:00:04,000 --> 00:00:05,000" in out


def _equal_start_doc() -> ass.Document:
    return make_doc(
        [
            (1.0, 5.0, "First", "Verse", ""),
            (1.0, 3.0, "Second", "Verse", ""),
        ]
    )


def test_srt_drops_equal_start_cues() -> None:
    out = SrtConverter().ass_to_srt(_equal_start_doc(), Metadata())
    # The earlier cue would be zero-length: drop it, keep numbering tight.
    assert "00:00:01,000 --> 00:00:01,000" not in out
    assert out.startswith("1\n00:00:01,000 --> 00:00:03,000\nSecond")


def test_vtt_clips_overlap() -> None:
    out = VttConverter().ass_to_vtt(_overlap_doc(), Metadata(title="T"))
    assert "00:00:02.300 --> 00:00:04.000" in out
    assert "00:00:04.000 --> 00:00:05.000" in out
    assert "04.300" not in out


def test_vtt_clips_overlap_chain() -> None:
    out = VttConverter().ass_to_vtt(_chain_doc(), Metadata(title="T"))
    assert "00:00:01.000 --> 00:00:02.000" in out
    assert "00:00:02.000 --> 00:00:03.000" in out
    assert "00:00:04.000 --> 00:00:05.000" in out


def test_vtt_drops_equal_start_cues() -> None:
    out = VttConverter().ass_to_vtt(_equal_start_doc(), Metadata(title="T"))
    assert "00:00:01.000 --> 00:00:01.000" not in out
    assert "00:00:01.000 --> 00:00:03.000\nSecond" in out


def test_vtt_drops_word_cues_swallowed_by_later_line() -> None:
    doc = make_doc(
        [
            (1.0, 5.0, r"{\k100}Hi{\k100}Yo", "Verse", ""),
            (1.0, 3.5, "Oh", "Verse", ""),
        ]
    )
    out = VttConverter().ass_to_vtt(doc, Metadata(title="T"))
    # Both words are fully covered by the later line: neither may survive
    # as an overlapping (or inverted) cue.
    assert "\nHi\n" not in out
    assert "\nYo\n" not in out
    assert "00:00:01.000 --> 00:00:03.500\nOh" in out


def test_fidelity_overlap_mentions_clipping() -> None:
    warnings = fidelity_warnings(_overlap_doc(), "ass", "srt")
    assert any("overlapping" in w and "clipped" in w for w in warnings)
    assert not any(
        "overlapping" in w for w in fidelity_warnings(_overlap_doc(), "ass", "lrc")
    )
