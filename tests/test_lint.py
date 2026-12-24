"""Tests for UGL- lyric linting (codes, rules, suppression, CLI)."""

from __future__ import annotations

import datetime
import io
import json
from pathlib import Path

import ass
import pytest
from typer.testing import CliRunner

from utagoe.ass_builder import create_document
from utagoe.cli import app
from utagoe.fidelity import fidelity_warnings
from utagoe.lint.codes import CODES, normalize_code
from utagoe.lint.linter import UtagoeLinter
from utagoe.lyrics import Metadata

runner = CliRunner()

_HEADER = """[Script Info]
Title: Demo
ScriptType: v4.00+

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,32,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,2,2,10,10,10,1
Style: Verse,Arial,32,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,2,2,10,10,10,1
Style: Instrumental,Arial,32,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,2,2,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def parse(text: str) -> ass.Document:
    """Parse an ASS snippet (header prepended)."""
    with_title = text if text.startswith("[") else _HEADER + text
    return ass.parse(io.StringIO(with_title))


def codes_of(doc: ass.Document, **kwargs: object) -> set[str]:
    errors, warnings = UtagoeLinter(doc, **kwargs).lint()  # type: ignore[arg-type]
    return {i.code for i in [*errors, *warnings]}


def write_ass(path: Path, body: str, title: str = "Demo") -> Path:
    """Write a minimal ASS file with the given event lines."""
    header = _HEADER.replace("Title: Demo", f"Title: {title}")
    path.write_text(header + body, encoding="utf-8")
    return path


def test_normalize_codes_and_aliases() -> None:
    assert normalize_code("UGL-101") == "UGL-101"
    assert normalize_code("ugl101") == "UGL-101"
    assert normalize_code("MX101") == "UGL-101"
    assert normalize_code("MX-202") == "UGL-202"
    assert normalize_code("UTA-202") is None
    assert normalize_code("all-caps") == "UGL-102"
    assert normalize_code("all") == "*"
    assert normalize_code("bogus") is None
    assert "UGL-701" in CODES
    assert normalize_code("MX703") == "UGL-703"
    assert normalize_code("slow-line") == "UGL-704"
    assert normalize_code("unmarked-instrumental") == "UGL-705"


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("hello world", "UGL-101"),
        ("I LOVE you", "UGL-102"),
        ("Every Single Word Here", "UGL-103"),
        ("I love you,", "UGL-201"),
        ("I love you.", "UGL-202"),
        ("What??", "UGL-203"),
        ("Hello , world", "UGL-204"),
        ("Hello,world", "UGL-205"),
        ("Hello  world", "UGL-301"),
        ("“Hello”", "UGL-303"),
        ("Fading...", "UGL-304"),
        ("[Verse] Hello", "UGL-401"),
        ("F*** you", "UGL-402"),
        ("I have twenty dollars", "UGL-404"),
        ("La (x3)", "UGL-405"),
        ("(Verse - John) Hello", "UGL-501"),
        ("*dial tone* Hello", "UGL-502"),
        ('She said "hello"', "UGL-602"),
    ],
)
def test_ported_rules_fire(text: str, code: str) -> None:
    doc = parse(f"Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,,{text}\n")
    assert code in codes_of(doc)


def test_clean_line_passes() -> None:
    doc = parse("Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,,Hello world\n")
    assert codes_of(doc) == set()


def test_102_strict_no_whitelist() -> None:
    doc = parse("Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,,I love USA\n")
    assert "UGL-102" in codes_of(doc)


def test_102_allowed_uppers_global_and_inline() -> None:
    doc = parse("Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,,I love NASA\n")
    assert "UGL-102" not in codes_of(doc, allowed_uppers_global={"NASA"})
    inline = parse(
        "Comment: 0,0:00:00.00,0:00:00.01,Verse,UTAGOE:CONFIG,0,0,0,Lint:AllowedUppers,NASA\n"
        "Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,,I love NASA\n"
    )
    assert "UGL-102" not in codes_of(inline)


def test_line_skip() -> None:
    doc = parse(
        "Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,Lint:Skip:UGL-101,the world\n"
    )
    assert "UGL-101" not in codes_of(doc)
    doc_all = parse(
        "Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,Lint:Skip,the world,\n"
    )
    assert codes_of(doc_all) == set()


def test_file_disable_enable_toggle() -> None:
    doc = parse(
        "Comment: 0,0:00:00.00,0:00:00.01,Verse,UTAGOE:CONFIG,0,0,0,Lint:Disable,UGL-101\n"
        "Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,,the world\n"
        "Comment: 0,0:00:04.00,0:00:04.01,Verse,UTAGOE:CONFIG,0,0,0,Lint:Enable,UGL-101\n"
        "Dialogue: 0,0:00:05.00,0:00:07.00,Verse,,0,0,0,,the moon\n"
    )
    errors, _ = UtagoeLinter(doc).lint()
    flagged = [i.line for i in errors if i.code == "UGL-101"]
    assert flagged == [2]


def test_global_disable() -> None:
    doc = parse("Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,,the world\n")
    assert "UGL-101" not in codes_of(doc, disabled_global={"UGL-101"})


def test_inline_max_line_length() -> None:
    long_text = "Hello world this line is definitely long"
    doc = parse(
        "Comment: 0,0:00:00.00,0:00:00.01,Verse,UTAGOE:CONFIG,0,0,0,MaxLineLength,10\n"
        f"Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,,{long_text}\n"
    )
    assert "UGL-307" in codes_of(doc)


def test_new_timing_rules() -> None:
    out_of_order = parse(
        "Dialogue: 0,0:00:05.00,0:00:07.00,Verse,,0,0,0,,Hello world\n"
        "Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,,Hello again\n"
    )
    assert "UGL-701" in codes_of(out_of_order)
    zero = parse("Dialogue: 0,0:00:01.00,0:00:01.00,Verse,,0,0,0,,Hello world\n")
    assert "UGL-702" in codes_of(zero)
    assert "UGL-704" not in codes_of(zero)
    assert "UGL-705" not in codes_of(zero)
    empty = parse("Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,,   \n")
    assert "UGL-703" in codes_of(empty)
    placeholder = parse(
        "Dialogue: 0,0:00:01.00,0:00:05.00,Default,,0,0,0,,Replace with lyrics\n"
    )
    assert "UGL-703" in codes_of(placeholder)


def _slow_line(start: str, end: str, effect: str = "") -> ass.Document:
    return parse(f"Dialogue: 0,{start},{end},Verse,,0,0,0,{effect},Hello world\n")


def test_slow_line_warns_and_fails() -> None:
    assert codes_of(_slow_line("0:00:01.00", "0:00:13.00")) == {"UGL-704"}
    assert codes_of(_slow_line("0:00:01.00", "0:00:36.00")) == {"UGL-705"}


def test_slow_line_boundaries() -> None:
    assert codes_of(_slow_line("0:00:01.00", "0:00:11.00")) == {"UGL-704"}
    assert codes_of(_slow_line("0:00:01.00", "0:00:31.00")) == {"UGL-704"}
    assert codes_of(_slow_line("0:00:01.00", "0:00:31.10")) == {"UGL-705"}


def test_slow_line_gates() -> None:
    # Slow CPS but short duration: fine.
    assert codes_of(_slow_line("0:00:01.00", "0:00:03.00")) == set()
    # Long duration but fast CPS (5.9): fine.
    fast = parse(
        "Dialogue: 0,0:00:01.00,0:00:11.00,Verse,,0,0,0,,"
        "Hello world and everybody else is here today now yes indeed\n"
    )
    assert codes_of(fast) == set()


def test_slow_line_suppressible() -> None:
    doc = _slow_line("0:00:01.00", "0:00:13.00", "Lint:Skip:UGL-704")
    assert "UGL-704" not in codes_of(doc)
    doc = _slow_line("0:00:01.00", "0:00:36.00", "Lint:Skip")
    assert codes_of(doc) == set()


def test_overlap_is_legal() -> None:
    doc = parse(
        "Dialogue: 0,0:00:01.00,0:00:05.00,Verse,,0,0,0,,Hello world\n"
        "Dialogue: 0,0:00:03.00,0:00:06.00,Verse,,0,0,0,,Hello again\n"
    )
    assert codes_of(doc) == set()


def test_project_conventions() -> None:
    assert "UGL-801" in codes_of(
        parse("Dialogue: 0,0:00:01.00,0:00:03.00,Nope,,0,0,0,,Hello world\n")
    )
    assert "UGL-802" in codes_of(
        parse("Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,FROBNICATE,Hello world\n")
    )
    assert "UGL-803" in codes_of(
        parse("Dialogue: 0,0:00:01.00,0:00:03.00,Instrumental,,0,0,0,,Hello world\n")
    )
    no_title = ass.parse(
        io.StringIO(
            _HEADER.replace("Title: Demo\n", "")
            + "Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,,Hello world\n"
        )
    )
    assert "UGL-804" in codes_of(no_title)


def _effect_dialogue(effect: str, text: str = "Hello world") -> ass.Document:
    return parse(f"Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,{effect},{text}\n")


def test_effect_casing_805() -> None:
    assert "UGL-805" not in codes_of(_effect_dialogue("Break"))
    assert "UGL-805" not in codes_of(_effect_dialogue("Apple:Background"))
    assert "UGL-802" not in codes_of(_effect_dialogue("Apple:Background"))

    for legacy in ("break", "BREAK", "APPLE:BG", "apple:bg"):
        codes = codes_of(_effect_dialogue(legacy))
        assert "UGL-805" in codes, legacy
        assert "UGL-802" not in codes, legacy

    lower_skip = _effect_dialogue("lint:skip:UGL-101", "the world")
    assert "UGL-101" not in codes_of(lower_skip)  # skip still works
    assert "UGL-805" in codes_of(lower_skip)  # but the prefix casing flags

    # Legacy break still exempts empty lines from UGL-703.
    gap = _effect_dialogue("break", "   ")
    assert "UGL-703" not in codes_of(gap)


def test_karaoke_variant_and_duration_and_ruby() -> None:
    variant = parse("Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,,{\\K20}Hello\n")
    assert "UGL-306" in codes_of(variant)
    bare = parse("Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,,{\\k20}Hello\n")
    assert "UGL-306" not in codes_of(bare)
    assert "UGL-310" in codes_of(bare)  # 0.2s vs 2s event
    ok_dur = parse("Dialogue: 0,0:00:01.00,0:00:01.20,Verse,,0,0,0,,{\\k20}Hello\n")
    assert "UGL-310" not in codes_of(ok_dur)
    mixed_doc = parse(
        "Dialogue: 0,0:00:01.00,0:00:01.20,Verse,,0,0,0,,{\\k20}Hello\n"
        "Dialogue: 0,0:00:02.00,0:00:03.00,Verse,,0,0,0,,Hello world\n"
    )
    assert "UGL-311" in codes_of(mixed_doc)
    bad_ruby = parse("Dialogue: 0,0:00:01.00,0:00:01.20,Verse,,0,0,0,,{\\k20}明日|\n")
    assert "UGL-312" in codes_of(bad_ruby)


def test_cli_lint_errors_and_json(tmp_path: Path) -> None:
    bad = write_ass(
        tmp_path / "bad.ass",
        "Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,,the world,\n",
    )
    result = runner.invoke(app, ["lint", str(bad)])
    assert result.exit_code == 1
    assert "UGL-101" in result.output
    as_json = runner.invoke(app, ["lint", str(bad), "--json"])
    assert as_json.exit_code == 1
    payload = json.loads(as_json.output)
    assert payload["summary"]["total_errors"] >= 1
    assert payload["files"][0]["path"].endswith("bad.ass")


def test_cli_lint_clean_and_list_codes(tmp_path: Path) -> None:
    good = write_ass(
        tmp_path / "good.ass",
        "Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,,Hello world\n",
    )
    assert runner.invoke(app, ["lint", str(good)]).exit_code == 0
    assert runner.invoke(app, ["lint", "--list-codes"]).exit_code == 0
    disabled = runner.invoke(
        app, ["lint", str(good).replace("good", "good"), "--disable", "UGL-999"]
    )
    assert disabled.exit_code == 0  # unknown code warns, still passes


def test_cli_default_ass_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ass_dir = tmp_path / "ass"
    ass_dir.mkdir()
    write_ass(
        ass_dir / "song.ass",
        "Dialogue: 0,0:00:01.00,0:00:03.00,Verse,,0,0,0,,Hello world\n",
    )
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["lint"]).exit_code == 0


def test_fidelity_overlap_warns_srt_vtt_not_lrc(tmp_path: Path) -> None:
    doc = create_document("/music/song.flac", 200.0, Metadata(title="Demo"))
    d1 = ass.Dialogue()
    d1.start, d1.end, d1.style, d1.text = (
        datetime.timedelta(seconds=1),
        datetime.timedelta(seconds=5),
        "Verse",
        "Hello world",
    )
    d2 = ass.Dialogue()
    d2.start, d2.end, d2.style, d2.text = (
        datetime.timedelta(seconds=3),
        datetime.timedelta(seconds=6),
        "Verse",
        "Hello again",
    )
    doc.events.extend([d1, d2])
    assert any("overlapping" in w for w in fidelity_warnings(doc, "ass", "srt"))
    assert any("overlapping" in w for w in fidelity_warnings(doc, "ass", "vtt"))
    assert not any("overlapping" in w for w in fidelity_warnings(doc, "ass", "lrc"))
    assert not any("overlapping" in w for w in fidelity_warnings(doc, "ass", "ttml"))
