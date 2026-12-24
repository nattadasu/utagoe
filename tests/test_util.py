"""Tests for ``utagoe util`` (lrc-compact + ass-minify + keyframe tools)."""

from __future__ import annotations

import datetime
from pathlib import Path

import ass
from ass.section import ScriptInfoSection
from typer.testing import CliRunner

from tests.conftest import make_dialogue
from utagoe import utils
from utagoe.ass_builder import add_comment, make_style, new_dialogue
from utagoe.ass_meta import CONFIG_ACTOR, META_ACTOR
from utagoe.cli import app
from utagoe.utils.acoustid import (
    META_EFFECT,
    apply_to_ass,
    fingerprint,
)
from utagoe.utils.compact import compact_lrc
from utagoe.utils.minify import minify_ass
from utagoe.utils.snap import SnapStats, snap_document

runner = CliRunner()

ELRC = (
    "[ti:Title]\n"
    "[ar:Artist]\n"
    "[00:01.00]<00:01.00>Hello <00:01.50>world\n"
    "[00:05.00]<00:05.00>Plain line\n"
)


def test_utils_package_reexports() -> None:
    assert utils.compact_lrc is compact_lrc
    assert utils.minify_ass is minify_ass
    assert utils.snap_document is snap_document
    assert utils.CompactStats(3).tags_removed == 3
    assert utils.MinifyStats(0, 0, 0, False).comments_removed == 0
    assert utils.SnapStats(1, 1, 0).lines_changed == 1


def test_compact_strips_word_timing() -> None:
    compacted, stats = compact_lrc(ELRC)
    assert stats.tags_removed == 3
    assert compacted == (
        "[ti:Title]\n[ar:Artist]\n[00:01.00]Hello world\n[00:05.00]Plain line\n"
    )


def test_compact_plain_lrc_untouched() -> None:
    content = "[ti:Hi]\n[00:01.00]Hello\n"
    compacted, stats = compact_lrc(content)
    assert stats.tags_removed == 0
    assert compacted == content


def test_minify_ass() -> None:
    doc = ass.Document()
    doc.info["Title"] = "X"
    garbage = ScriptInfoSection("Aegisub Project Garbage")
    garbage["Audio File"] = "song.flac"
    doc.sections["Aegisub Project Garbage"] = garbage
    doc.sections["Fonts"] = ScriptInfoSection("Fonts")
    doc.sections["Graphics"] = ScriptInfoSection("Graphics")

    doc.styles.append(make_style("Default"))
    doc.styles.append(make_style("Unused"))
    doc.events.append(
        new_dialogue(1, 2, "Default", "This is{ inline comment}, {\\i1}yep{\\k50} ok")
    )
    stats = minify_ass(doc)
    assert stats.overrides_removed == 2
    assert stats.styles_removed == 1
    assert stats.garbage_removed is True
    assert [s.name for s in doc.styles] == ["Default"]
    assert "Aegisub Project Garbage" not in doc.sections
    assert "Fonts" not in doc.sections
    assert "Graphics" not in doc.sections
    assert doc.events[0].text == "This is, yep{\\k50} ok"


def test_minify_keeps_mixed_karaoke_timing() -> None:
    doc = ass.Document()
    doc.styles.append(make_style("Default"))
    doc.events.append(new_dialogue(1, 2, "Default", "{\\i1\\k50}Hi"))
    stats = minify_ass(doc)
    assert stats.overrides_removed == 1
    assert doc.events[0].text == "{\\k50}Hi"


def _config_comment(key: str, value: str) -> ass.Comment:
    comment = ass.Comment()
    comment.style = "Default"
    comment.name = CONFIG_ACTOR
    comment.effect = key
    comment.text = value
    return comment


def _stray_comment(text: str, actor: str = "") -> ass.Comment:
    comment = ass.Comment()
    comment.style = "Default"
    comment.name = actor
    comment.text = text
    return comment


def test_minify_prunes_stray_comments() -> None:
    doc = ass.Document()
    doc.styles.append(make_style("Default"))
    add_comment(doc, "Title", "Song")
    doc.events.append(_config_comment("MaxLineLength", "42"))
    doc.events.append(_stray_comment("todo: re-time verse"))
    doc.events.append(_stray_comment("old draft", actor="Aegisub"))
    doc.events.append(new_dialogue(1, 2, "Default", "Hello"))

    stats = minify_ass(doc)
    assert stats.comments_removed == 2
    actors = [event.name for event in doc.events if type(event).__name__ == "Comment"]
    assert actors == [META_ACTOR, CONFIG_ACTOR]
    assert any(type(event).__name__ == "Dialogue" for event in doc.events)


def test_lrc_compact_cli(tmp_path: Path) -> None:
    src = tmp_path / "song.elrc"
    src.write_text(ELRC, encoding="utf-8")
    result = runner.invoke(app, ["util", "lrc-compact", str(src)])
    assert result.exit_code == 0, result.output
    out = tmp_path / "song.lrc"
    assert "[00:01.00]Hello world" in out.read_text(encoding="utf-8")
    assert "<00:01.00>" not in out.read_text(encoding="utf-8")


def test_lrc_compact_cli_lrc_input_gets_compact_name(tmp_path: Path) -> None:
    src = tmp_path / "song.lrc"
    src.write_text("[00:01.00]<00:01.00>Hi\n", encoding="utf-8")
    assert runner.invoke(app, ["util", "lrc-compact", str(src)]).exit_code == 0
    assert (tmp_path / "song.compact.lrc").is_file()
    assert src.read_text(encoding="utf-8") == "[00:01.00]<00:01.00>Hi\n"


def test_lrc_compact_cli_rejects_other_formats(tmp_path: Path) -> None:
    src = tmp_path / "song.srt"
    src.write_text("1\n", encoding="utf-8")
    result = runner.invoke(app, ["util", "lrc-compact", str(src)])
    assert result.exit_code == 1
    assert "unsupported input format" in result.output


def test_ass_minify_cli(tmp_path: Path) -> None:
    src = tmp_path / "song.ass"
    src.write_text(
        "[Script Info]\n"
        "Title: X\n"
        "\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: Default,Arial,32,&H00000000,&H00000000,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,2,5,10,10,10,1\n"
        "Style: Unused,Arial,32,&H00000000,&H00000000,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,2,5,10,10,10,1\n"
        "\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        "Comment: 0,0:00:00.00,0:00:00.09,Default,UTAGOE:META,0,0,0,Title,Song Title\n"
        "Comment: 0,0:00:00.00,0:00:00.09,Default,UTAGOE:CONFIG,0,0,0,MaxLineLength,42\n"
        "Comment: 0,0:00:00.00,0:00:00.09,Default,,0,0,0,,todo: fix this\n"
        "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,This is{ inline comment}, yep\n",
        encoding="utf-8",
    )
    result = runner.invoke(app, ["util", "ass-minify", str(src)])
    assert result.exit_code == 0, result.output
    assert "1 comment(s)" in result.output
    content = (tmp_path / "song.min.ass").read_text(encoding="utf-8")
    assert "inline comment" not in content
    assert "This is, yep" in content
    assert "Unused" not in content
    assert "todo: fix this" not in content
    assert "Song Title" in content
    assert "MaxLineLength" in content


def test_ass_minify_cli_rejects_non_ass(tmp_path: Path) -> None:
    src = tmp_path / "song.lrc"
    src.write_text("[00:01.00]Hi\n", encoding="utf-8")
    result = runner.invoke(app, ["util", "ass-minify", str(src)])
    assert result.exit_code == 1
    assert "unsupported input format" in result.output


def _snap_doc() -> ass.Document:
    doc = ass.Document()
    doc.events.append(make_dialogue(1.02, 2.0, "Hello"))
    doc.events.append(make_dialogue(5.0, 6.5, "Far away"))
    return doc


def test_snap_moves_boundaries_within_cap() -> None:
    doc = _snap_doc()
    stats = snap_document(doc, [1.0, 2.0, 5.0, 6.5], 0.1)
    assert stats == SnapStats(1, 1, 0)
    assert doc.events[0].start.total_seconds() == 1.0
    assert doc.events[0].end.total_seconds() == 2.0  # exact hit is a no-op
    assert doc.events[1].start.total_seconds() == 5.0
    assert doc.events[1].end.total_seconds() == 6.5


def test_snap_leaves_distant_lines_alone() -> None:
    doc = _snap_doc()
    stats = snap_document(doc, [1.0, 2.0], 0.01)
    assert stats == SnapStats(0, 0, 0)
    assert doc.events[0].start.total_seconds() == 1.02  # 20ms beats a 10ms cap


def test_snap_skips_meta_and_config() -> None:
    doc = _snap_doc()
    meta = ass.Comment()
    meta.start = datetime.timedelta(seconds=1.02)
    meta.end = datetime.timedelta(seconds=2.0)
    meta.style = "Default"
    meta.name = META_ACTOR
    meta.effect = "Title"
    meta.text = "Song"
    doc.events.append(meta)
    stats = snap_document(doc, [1.0, 2.0], 0.1)
    assert meta.start.total_seconds() == 1.02  # excluded actor stays put
    assert doc.events[0].start.total_seconds() == 1.0  # dialogue still snaps
    assert stats == SnapStats(1, 1, 0)


def test_snap_never_collapses_a_line() -> None:
    doc = ass.Document()
    doc.events.append(make_dialogue(1.0, 1.05, "Short"))
    stats = snap_document(doc, [1.0], 0.1)
    assert stats == SnapStats(0, 0, 0)
    assert doc.events[0].end.total_seconds() == 1.05


KF = "# keyframe format v1\nfps 0\n30\n80\n130\n"


def test_keyframe_offset_cli(tmp_path: Path) -> None:
    src = tmp_path / "song.keyframes.txt"
    src.write_text(KF, encoding="utf-8")
    result = runner.invoke(app, ["util", "keyframe-offset", str(src), "--by", "120"])
    assert result.exit_code == 0, result.output
    out = tmp_path / "song.keyframes.shifted.txt"
    assert out.read_text(encoding="utf-8") == (
        "# keyframe format v1\nfps 0\n42\n92\n142\n"
    )
    assert "Shifted 3 keyframe(s) by +0.120s (+12 frames at 100fps)." in result.output


def test_keyframe_offset_cli_seconds_suffix(tmp_path: Path) -> None:
    src = tmp_path / "song.keyframes.txt"
    src.write_text(KF, encoding="utf-8")
    result = runner.invoke(app, ["util", "keyframe-offset", str(src), "--by", "0.12s"])
    assert result.exit_code == 0, result.output
    out = tmp_path / "song.keyframes.shifted.txt"
    assert out.read_text(encoding="utf-8") == (
        "# keyframe format v1\nfps 0\n42\n92\n142\n"
    )


def test_keyframe_offset_cli_milliseconds_and_negative(tmp_path: Path) -> None:
    src = tmp_path / "song.keyframes.txt"
    src.write_text(KF, encoding="utf-8")
    result = runner.invoke(app, ["util", "keyframe-offset", str(src), "--by", "-50ms"])
    assert result.exit_code == 0, result.output
    out = tmp_path / "song.keyframes.shifted.txt"
    assert out.read_text(encoding="utf-8") == (
        "# keyframe format v1\nfps 0\n25\n75\n125\n"
    )
    assert "by -0.050s (-5 frames at 100fps)" in result.output


def test_keyframe_offset_cli_drops_below_zero(tmp_path: Path) -> None:
    src = tmp_path / "song.keyframes.txt"
    src.write_text("# keyframe format v1\nfps 0\n5\n50\n", encoding="utf-8")
    result = runner.invoke(app, ["util", "keyframe-offset", str(src), "--by", "-0.1s"])
    assert result.exit_code == 0, result.output
    out = tmp_path / "song.keyframes.shifted.txt"
    assert out.read_text(encoding="utf-8") == "# keyframe format v1\nfps 0\n40\n"
    assert "Dropped 1 keyframe(s) below frame zero." in result.output


def test_keyframe_offset_cli_rejects_garbage(tmp_path: Path) -> None:
    src = tmp_path / "song.keyframes.txt"
    src.write_text("not keyframes\n", encoding="utf-8")
    result = runner.invoke(app, ["util", "keyframe-offset", str(src), "--by", "120"])
    assert result.exit_code == 1
    assert "not a keyframes file" in result.output

    src.write_text(KF, encoding="utf-8")
    bad = runner.invoke(app, ["util", "keyframe-offset", str(src), "--by", "soon"])
    assert bad.exit_code == 1
    assert "invalid offset" in bad.output


SNAP_ASS = (
    "[Script Info]\n"
    "Title: X\n"
    "\n"
    "[V4+ Styles]\n"
    "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
    "Style: Default,Arial,32,&H00000000,&H00000000,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,2,5,10,10,10,1\n"
    "\n"
    "[Events]\n"
    "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    "Comment: 0,0:00:00.00,0:00:00.09,Default,UTAGOE:META,0,0,0,Title,Song\n"
    "Dialogue: 0,0:00:01.02,0:00:02.00,Default,,0,0,0,,Hello\n"
    "Dialogue: 0,0:00:05.00,0:00:06.50,Default,,0,0,0,,Far away\n"
)


def test_keyframe_snap_cli(tmp_path: Path) -> None:
    src = tmp_path / "song.ass"
    src.write_text(SNAP_ASS, encoding="utf-8")
    kf = tmp_path / "song.keyframes.txt"
    kf.write_text("# keyframe format v1\nfps 0\n100\n200\n", encoding="utf-8")
    result = runner.invoke(
        app, ["util", "keyframe-snap", str(src), "--keyframes", str(kf)]
    )
    assert result.exit_code == 0, result.output
    assert "Snapped 1 start(s) and 0 end(s) across 1 line(s)" in result.output
    content = (tmp_path / "song.snapped.ass").read_text(encoding="utf-8")
    assert "0:00:01.00,0:00:02.00,Default,,0,0,0,,Hello" in content
    assert "0:00:05.00,0:00:06.50,Default,,0,0,0,,Far away" in content
    assert "UTAGOE:META,0,0,0,Title,Song" in content


def test_keyframe_snap_cli_nothing_to_do(tmp_path: Path) -> None:
    src = tmp_path / "song.ass"
    src.write_text(SNAP_ASS, encoding="utf-8")
    kf = tmp_path / "song.keyframes.txt"
    kf.write_text("# keyframe format v1\nfps 0\n700\n", encoding="utf-8")
    result = runner.invoke(
        app, ["util", "keyframe-snap", str(src), "--keyframes", str(kf)]
    )
    assert result.exit_code == 0, result.output
    assert "Nothing snapped" in result.output


def test_keyframe_snap_cli_rejects_bad_inputs(tmp_path: Path) -> None:
    src = tmp_path / "song.ass"
    src.write_text(SNAP_ASS, encoding="utf-8")
    missing = runner.invoke(
        app,
        ["util", "keyframe-snap", str(src), "--keyframes", str(tmp_path / "no.txt")],
    )
    assert missing.exit_code == 1
    assert "not found" in missing.output

    kf = tmp_path / "song.keyframes.txt"
    kf.write_text("not keyframes\n", encoding="utf-8")
    garbage = runner.invoke(
        app, ["util", "keyframe-snap", str(src), "--keyframes", str(kf)]
    )
    assert garbage.exit_code == 1
    assert "not a keyframes file" in garbage.output

    kf.write_text("# keyframe format v1\nfps 0\n", encoding="utf-8")
    empty = runner.invoke(
        app, ["util", "keyframe-snap", str(src), "--keyframes", str(kf)]
    )
    assert empty.exit_code == 1
    assert "holds no keyframes" in empty.output

    kf.write_text(KF, encoding="utf-8")
    drift = runner.invoke(
        app,
        [
            "util",
            "keyframe-snap",
            str(src),
            "--keyframes",
            str(kf),
            "--max-drift",
            "-1",
        ],
    )
    assert drift.exit_code == 1
    assert "--max-drift must not be negative" in drift.output

    not_ass = tmp_path / "song.lrc"
    not_ass.write_text("[00:01.00]Hi\n", encoding="utf-8")
    wrong = runner.invoke(
        app, ["util", "keyframe-snap", str(not_ass), "--keyframes", str(kf)]
    )
    assert wrong.exit_code == 1
    assert "unsupported input format" in wrong.output


def _snap_ass_with_garbage(keyframes_entry: str | None) -> str:
    garbage = ""
    if keyframes_entry is not None:
        garbage = (
            "[Aegisub Project Garbage]\n"
            "Audio File: song.wav\n"
            "Video File: ?dummy:100.000000:500:1280:720:0:0:0:\n"
            f"Keyframes File: {keyframes_entry}\n"
            "\n"
        )
    return SNAP_ASS.replace("[V4+ Styles]\n", garbage + "[V4+ Styles]\n", 1)


def test_keyframe_snap_discovers_garbage(tmp_path: Path) -> None:
    src = tmp_path / "song.ass"
    src.write_text(_snap_ass_with_garbage("beats.keyframes.txt"), encoding="utf-8")
    (tmp_path / "beats.keyframes.txt").write_text(
        "# keyframe format v1\nfps 0\n100\n200\n", encoding="utf-8"
    )
    result = runner.invoke(app, ["util", "keyframe-snap", str(src)])
    assert result.exit_code == 0, result.output
    assert "Keyframes: beats.keyframes.txt (Aegisub garbage)." in result.output
    content = (tmp_path / "song.snapped.ass").read_text(encoding="utf-8")
    assert "0:00:01.00,0:00:02.00,Default,,0,0,0,,Hello" in content


def test_keyframe_snap_discovers_sidecar(tmp_path: Path) -> None:
    src = tmp_path / "song.ass"
    src.write_text(SNAP_ASS, encoding="utf-8")
    (tmp_path / "song.keyframes.txt").write_text(
        "# keyframe format v1\nfps 0\n100\n200\n", encoding="utf-8"
    )
    result = runner.invoke(app, ["util", "keyframe-snap", str(src)])
    assert result.exit_code == 0, result.output
    assert "Keyframes: song.keyframes.txt (sidecar)." in result.output
    content = (tmp_path / "song.snapped.ass").read_text(encoding="utf-8")
    assert "0:00:01.00,0:00:02.00,Default,,0,0,0,,Hello" in content


def test_keyframe_snap_explicit_beats_discovery(tmp_path: Path) -> None:
    src = tmp_path / "song.ass"
    src.write_text(_snap_ass_with_garbage("beats.keyframes.txt"), encoding="utf-8")
    (tmp_path / "beats.keyframes.txt").write_text(
        "# keyframe format v1\nfps 0\n100\n200\n", encoding="utf-8"
    )
    other = tmp_path / "other.txt"
    other.write_text("# keyframe format v1\nfps 0\n700\n", encoding="utf-8")
    result = runner.invoke(
        app, ["util", "keyframe-snap", str(src), "--keyframes", str(other)]
    )
    assert result.exit_code == 0, result.output
    assert "Keyframes:" not in result.output  # explicit needs no announcement
    assert "Nothing snapped" in result.output  # 7.0s is far from every line


def test_keyframe_snap_stale_garbage_falls_back_to_sidecar(tmp_path: Path) -> None:
    src = tmp_path / "song.ass"
    src.write_text(_snap_ass_with_garbage("gone.txt"), encoding="utf-8")
    (tmp_path / "song.keyframes.txt").write_text(
        "# keyframe format v1\nfps 0\n100\n200\n", encoding="utf-8"
    )
    result = runner.invoke(app, ["util", "keyframe-snap", str(src)])
    assert result.exit_code == 0, result.output
    assert "Keyframes: song.keyframes.txt (sidecar)." in result.output


def test_keyframe_snap_errors_without_keyframes(tmp_path: Path) -> None:
    src = tmp_path / "song.ass"
    src.write_text(SNAP_ASS, encoding="utf-8")
    result = runner.invoke(app, ["util", "keyframe-snap", str(src)])
    assert result.exit_code == 1
    assert "no keyframes for song.ass" in result.output


ACOUSTID_ASS = (
    "[Script Info]\n"
    "Title: Test\n"
    "\n"
    "[V4+ Styles]\n"
    "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
    "Style: Default,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,0,2,10,10,10,1\n"
    "\n"
    "[Events]\n"
    "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    "Comment: 0,0:00:00.00,0:00:00.00,Default,UTAGOE:META,0,0,0,AccoustIDFingerprint,\n"
    "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hello world\n"
)

WAV_HEX = (
    b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00"
    b"\x44\xac\x00\x00\x88X\x01\x00\x02\x00\x10\x00data\x00\x00\x00\x00"
)


def test_find_external_tool_none_when_missing(monkeypatch) -> None:
    """No fpcalc/chromaprint on PATH -> None."""
    import utagoe.utils.acoustid as a

    monkeypatch.setattr(a.shutil, "which", lambda name: None)
    assert a.find_external_tool() is None


def test_apply_to_ass_writes_fingerprint(tmp_path: Path) -> None:
    src = tmp_path / "song.ass"
    src.write_text(ACOUSTID_ASS, encoding="utf-8")
    apply_to_ass(src, "ABC123FINGERPRINT")
    import ass

    with open(src, encoding="utf-8-sig") as f:
        doc = ass.parse(f)
    for event in doc.events:
        if type(event).__name__ == "Comment":
            assert event.name == META_ACTOR
            assert event.effect == META_EFFECT
            assert event.text == "ABC123FINGERPRINT"


def test_apply_to_ass_creates_comment_when_missing(tmp_path: Path) -> None:
    src = tmp_path / "song.ass"
    src.write_text(
        "[Script Info]\nTitle: Test\n\n[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: Default,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,"
        "&H00000000,0,0,0,0,100,100,0,0,1,1,0,2,10,10,10,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, "
        "MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hello\n",
        encoding="utf-8",
    )
    apply_to_ass(src, "XYZ789")
    import ass

    with open(src, encoding="utf-8-sig") as f:
        doc = ass.parse(f)
    found = [
        e
        for e in doc.events
        if type(e).__name__ == "Comment"
        and (e.name or "").strip() == META_ACTOR
        and (e.effect or "").strip() == META_EFFECT
    ]
    assert len(found) == 1
    assert found[0].text == "XYZ789"


def test_fingerprint_requires_external_tool(tmp_path: Path, monkeypatch) -> None:
    """Missing fpcalc/chromaprint on PATH raises RuntimeError."""
    import pytest

    import utagoe.utils.acoustid as a

    monkeypatch.setattr(a, "find_external_tool", lambda: None)
    src = tmp_path / "tone.wav"
    src.write_bytes(WAV_HEX)
    with pytest.raises(RuntimeError, match="fpcalc/chromaprint"):
        fingerprint(src)


def test_acoustid_cli(tmp_path: Path, monkeypatch) -> None:
    import utagoe.utils.acoustid as a

    monkeypatch.setattr(a, "find_external_tool", lambda: "/usr/bin/fpcalc")
    monkeypatch.setattr(a, "_external_fingerprint", lambda tool, p: "AQADtE4SZtSQ")
    src = tmp_path / "tone.wav"
    src.write_bytes(WAV_HEX)
    result = runner.invoke(app, ["util", "acoustid", str(src)])
    assert result.exit_code == 0, result.output
    assert result.output.strip() == "AQADtE4SZtSQ"


def test_acoustid_cli_with_ass(tmp_path: Path, monkeypatch) -> None:
    import utagoe.utils.acoustid as a

    monkeypatch.setattr(a, "find_external_tool", lambda: "/usr/bin/fpcalc")
    monkeypatch.setattr(a, "_external_fingerprint", lambda tool, p: "AQADtE4SZtSQ")
    src = tmp_path / "tone.wav"
    src.write_bytes(WAV_HEX)
    ass_file = tmp_path / "song.ass"
    ass_file.write_text(ACOUSTID_ASS, encoding="utf-8")
    result = runner.invoke(app, ["util", "acoustid", str(src), "--ass", str(ass_file)])
    assert result.exit_code == 0, result.output
    import ass

    with open(ass_file, encoding="utf-8-sig") as f:
        doc = ass.parse(f)
    for event in doc.events:
        if type(event).__name__ == "Comment":
            assert event.text == "AQADtE4SZtSQ"


def test_init_acoustid_flag(tmp_path: Path, monkeypatch) -> None:
    import ass

    import utagoe.utils.acoustid as a

    monkeypatch.setattr(a, "find_external_tool", lambda: "/usr/bin/fpcalc")
    monkeypatch.setattr(a, "_external_fingerprint", lambda tool, p: "AQADtE4SZtSQ")
    src = tmp_path / "tone.wav"
    src.write_bytes(WAV_HEX)
    out = tmp_path / "tone.ass"
    result = runner.invoke(
        app, ["init", str(src), "--no-lyrics", "--acoustid", "-o", str(out)]
    )
    assert result.exit_code == 0, result.output
    with open(out, encoding="utf-8-sig") as f:
        doc = ass.parse(f)
    found = [
        e
        for e in doc.events
        if type(e).__name__ == "Comment"
        and (e.name or "").strip() == META_ACTOR
        and (e.effect or "").strip() == META_EFFECT
    ]
    assert len(found) == 1
    assert found[0].text == "AQADtE4SZtSQ"


def test_init_acoustid_uses_embedded_tag(tmp_path: Path, monkeypatch) -> None:
    import ass

    import utagoe.cli as cli_mod

    called = False

    def fail_if_called(_path):
        nonlocal called
        called = True
        return "SHOULD_NOT_RUN"

    monkeypatch.setattr(cli_mod, "read_embedded_acoustid", lambda _p: "EMBEDDED_FP")
    monkeypatch.setattr(cli_mod, "fingerprint", fail_if_called)
    src = tmp_path / "tone.wav"
    src.write_bytes(WAV_HEX)
    out = tmp_path / "tone.ass"
    result = runner.invoke(
        app, ["init", str(src), "--no-lyrics", "--acoustid", "-o", str(out)]
    )
    assert result.exit_code == 0, result.output
    assert not called
    with open(out, encoding="utf-8-sig") as f:
        doc = ass.parse(f)
    found = [
        e
        for e in doc.events
        if type(e).__name__ == "Comment"
        and (e.name or "").strip() == META_ACTOR
        and (e.effect or "").strip() == META_EFFECT
    ]
    assert len(found) == 1
    assert found[0].text == "EMBEDDED_FP"


def test_acoustid_cli_check_mismatch(tmp_path: Path, monkeypatch) -> None:
    import utagoe.cli as cli_mod

    copied: list[str] = []
    monkeypatch.setattr(cli_mod, "fingerprint", lambda _p: "COMPUTED_FP")
    monkeypatch.setattr(cli_mod, "read_embedded_acoustid", lambda _p: "OLD_FP")
    monkeypatch.setattr(cli_mod, "_copy_to_clipboard", copied.append)
    src = tmp_path / "tone.wav"
    src.write_bytes(WAV_HEX)
    result = runner.invoke(app, ["util", "acoustid", str(src), "--check"])
    assert result.exit_code == 0, result.output
    assert "Warning:" in result.output
    assert copied == []


def test_acoustid_cli_check_match(tmp_path: Path, monkeypatch) -> None:
    import utagoe.cli as cli_mod

    copied: list[str] = []
    monkeypatch.setattr(cli_mod, "fingerprint", lambda _p: "SAME_FP")
    monkeypatch.setattr(cli_mod, "read_embedded_acoustid", lambda _p: "SAME_FP")
    monkeypatch.setattr(cli_mod, "_copy_to_clipboard", copied.append)
    src = tmp_path / "tone.wav"
    src.write_bytes(WAV_HEX)
    result = runner.invoke(app, ["util", "acoustid", str(src), "--check"])
    assert result.exit_code == 0, result.output
    assert "Warning:" not in result.output
    assert copied == ["SAME_FP"]
