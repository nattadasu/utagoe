"""Tests for the Typer CLI (init + convert)."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tests.conftest import make_wav
from utagoe.cli import _prompt_music_path, _resolve_song_duration, app

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.output.startswith("utagoe ")


def test_init_creates_ass(tmp_path: Path, monkeypatch) -> None:
    music = make_wav(tmp_path / "song.wav")
    (tmp_path / "song.lrc").write_text("[ti:Hi]\n[00:01.00]Hello\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["init", str(music), "-o", str(tmp_path / "out.ass")])
    assert result.exit_code == 0, result.output
    content = (tmp_path / "out.ass").read_text(encoding="utf-8")
    assert "UTAGOE:META,0,0,0,Title,Hi" in content
    assert "Hello" in content


def test_init_missing_file_errors(tmp_path: Path) -> None:
    result = runner.invoke(app, ["init", str(tmp_path / "ghost.wav")])
    assert result.exit_code == 1
    assert "not found" in result.output


def test_init_refuses_overwrite_without_force(tmp_path: Path) -> None:
    music = make_wav(tmp_path / "song.wav")
    out = tmp_path / "out.ass"
    assert runner.invoke(app, ["init", str(music), "-o", str(out)]).exit_code == 0
    second = runner.invoke(app, ["init", str(music), "-o", str(out)])
    assert second.exit_code == 1
    assert "already exists" in second.output


def test_convert_ass_to_ttml(tmp_path: Path) -> None:
    music = make_wav(tmp_path / "song.wav")
    ass_path = tmp_path / "song.ass"
    assert runner.invoke(app, ["init", str(music), "-o", str(ass_path)]).exit_code == 0
    result = runner.invoke(
        app, ["convert", str(ass_path), "--to", "ttml", "--dur", "5"]
    )
    assert result.exit_code == 0, result.output
    ttml = tmp_path / "song.ttml"
    assert ttml.is_file()
    assert 'itunes:song-part="Verse"' in ttml.read_text(encoding="utf-8")


def test_convert_requires_target(tmp_path: Path) -> None:
    ass_path = tmp_path / "x.ass"
    ass_path.write_text("anything", encoding="utf-8")
    result = runner.invoke(app, ["convert", str(ass_path)])
    assert result.exit_code != 0


def test_convert_all_text_targets(tmp_path: Path) -> None:
    music = make_wav(tmp_path / "song.wav")
    ass_path = tmp_path / "song.ass"
    assert runner.invoke(app, ["init", str(music), "-o", str(ass_path)]).exit_code == 0
    for target, suffix in [
        ("ttml", ".ttml"),
        ("lyricsfile", ".lyricsfile.yaml"),
        ("vtt", ".vtt"),
        ("srt", ".srt"),
        ("elrc", ".elrc"),
        ("lrc", ".lrc"),
        ("plaintext", ".txt"),
    ]:
        result = runner.invoke(
            app, ["convert", str(ass_path), "--to", target, "--dur", "5"]
        )
        assert result.exit_code == 0, (target, result.output)
        assert (tmp_path / f"song{suffix}").is_file()


def test_convert_warns_on_fidelity_loss(tmp_path: Path) -> None:
    music = make_wav(tmp_path / "song.wav")
    ass_path = tmp_path / "song.ass"
    assert runner.invoke(app, ["init", str(music), "-o", str(ass_path)]).exit_code == 0
    result = runner.invoke(
        app, ["convert", str(ass_path), "--to", "plaintext", "--dur", "5"]
    )
    assert result.exit_code == 0
    assert "Warning: " in result.output
    assert "may lose" in result.output


def test_convert_ttml_to_ass(tmp_path: Path) -> None:
    ttml = tmp_path / "song.ttml"
    ttml.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<tt xmlns="http://www.w3.org/ns/ttml" xml:lang="en">'
        "<head><metadata>"
        '<ttm:title xmlns:ttm="http://www.w3.org/ns/ttml#metadata">T</ttm:title>'
        "</metadata></head>"
        '<body><div><p begin="00:01.000" end="00:02.000">Hi</p></div></body></tt>',
        encoding="utf-8",
    )
    result = runner.invoke(app, ["convert", str(ttml), "--to", "ass"])
    assert result.exit_code == 0, result.output
    content = (tmp_path / "song.ass").read_text(encoding="utf-8")
    assert "Hi" in content


def test_convert_rejects_garbage_and_same_format(tmp_path: Path) -> None:
    bad = tmp_path / "bad.ttml"
    bad.write_text("not xml", encoding="utf-8")
    assert runner.invoke(app, ["convert", str(bad), "--to", "ass"]).exit_code == 1

    ass_path = tmp_path / "x.ass"
    ass_path.write_text("anything", encoding="utf-8")
    same = runner.invoke(app, ["convert", str(ass_path), "--to", "ass"])
    assert same.exit_code == 1
    assert "already in ASS" in same.output


def test_ttml_dur_defaults_to_garbage(tmp_path: Path) -> None:
    music = make_wav(tmp_path / "song.wav", seconds=7.0)
    ass_path = tmp_path / "song.ass"
    assert runner.invoke(app, ["init", str(music), "-o", str(ass_path)]).exit_code == 0
    result = runner.invoke(app, ["convert", str(ass_path), "--to", "ttml"])
    assert result.exit_code == 0, result.output
    assert 'dur="00:07.000"' in (tmp_path / "song.ttml").read_text(encoding="utf-8")


def test_lyricsfile_duration_from_flag_and_garbage(tmp_path: Path) -> None:
    music = make_wav(tmp_path / "song.wav", seconds=7.0)
    ass_path = tmp_path / "song.ass"
    assert runner.invoke(app, ["init", str(music), "-o", str(ass_path)]).exit_code == 0

    plain = runner.invoke(app, ["convert", str(ass_path), "--to", "lyricsfile"])
    assert plain.exit_code == 0, plain.output
    assert "duration_ms: 7000" in (tmp_path / "song.lyricsfile.yaml").read_text(
        encoding="utf-8"
    )

    flagged = runner.invoke(
        app, ["convert", str(ass_path), "--to", "lyricsfile", "--dur", "9.5", "--force"]
    )
    assert flagged.exit_code == 0, flagged.output
    assert "duration_ms: 9500" in (tmp_path / "song.lyricsfile.yaml").read_text(
        encoding="utf-8"
    )


def test_resolve_song_duration() -> None:
    assert _resolve_song_duration("srt", 5.0, 7.0, "") is None
    assert _resolve_song_duration("ttml", 5.0, 7.0, "") == 5.0
    assert _resolve_song_duration("ttml", None, 7.0, "") == 7.0
    assert _resolve_song_duration("lyricsfile", None, None, "") is None
    assert _resolve_song_duration("lyricsfile", None, None, "  ") is None


def test_prompt_skipped_without_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    class NonTty(io.StringIO):
        def isatty(self) -> bool:
            return False

    monkeypatch.setattr(sys, "stdin", NonTty("/music/x.flac\n"))
    assert _prompt_music_path() == ""


def test_prompt_accepts_path_with_tty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    music = make_wav(tmp_path / "song.wav", seconds=4.0)

    class Tty(io.StringIO):
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr(sys, "stdin", Tty(f"{music}\n"))
    assert _prompt_music_path() == str(music)
    assert _resolve_song_duration("ttml", None, None, str(music)) == 4.0


def _spy_on_music_prompt(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Record _prompt_music_path calls (CliRunner stdin is never a TTY)."""
    calls: list[int] = []

    def spy() -> str:
        calls.append(1)
        return ""

    monkeypatch.setattr("utagoe.cli._prompt_music_path", spy)
    return calls


def test_convert_skips_prompt_when_duration_known(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    music = make_wav(tmp_path / "song.wav", seconds=7.0)
    ass_path = tmp_path / "song.ass"
    assert runner.invoke(app, ["init", str(music), "-o", str(ass_path)]).exit_code == 0

    calls = _spy_on_music_prompt(monkeypatch)
    result = runner.invoke(app, ["convert", str(ass_path), "--to", "ttml"])
    assert result.exit_code == 0, result.output
    assert calls == []
    assert 'dur="00:07.000"' in (tmp_path / "song.ttml").read_text(encoding="utf-8")


def test_convert_audio_flag_sets_duration_without_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    music = make_wav(tmp_path / "song.wav", seconds=7.0)
    ass_path = tmp_path / "song.ass"
    assert runner.invoke(app, ["init", str(music), "-o", str(ass_path)]).exit_code == 0
    other = make_wav(tmp_path / "other.wav", seconds=5.0)

    calls = _spy_on_music_prompt(monkeypatch)
    result = runner.invoke(
        app, ["convert", str(ass_path), "--to", "ttml", "--audio", str(other)]
    )
    assert result.exit_code == 0, result.output
    assert calls == []
    assert 'dur="00:05.000"' in (tmp_path / "song.ttml").read_text(encoding="utf-8")


def test_convert_dur_flag_skips_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    music = make_wav(tmp_path / "song.wav", seconds=7.0)
    ass_path = tmp_path / "song.ass"
    assert runner.invoke(app, ["init", str(music), "-o", str(ass_path)]).exit_code == 0

    calls = _spy_on_music_prompt(monkeypatch)
    result = runner.invoke(
        app, ["convert", str(ass_path), "--to", "ttml", "--dur", "9.5"]
    )
    assert result.exit_code == 0, result.output
    assert calls == []
    assert 'dur="00:09.500"' in (tmp_path / "song.ttml").read_text(encoding="utf-8")


def test_convert_still_prompts_when_duration_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    music = make_wav(tmp_path / "song.wav", seconds=7.0)
    ass_path = tmp_path / "song.ass"
    assert runner.invoke(app, ["init", str(music), "-o", str(ass_path)]).exit_code == 0
    # Minify drops the Aegisub garbage holding the dummy length.
    assert runner.invoke(app, ["util", "ass-minify", str(ass_path)]).exit_code == 0
    bare = tmp_path / "song.min.ass"

    calls = _spy_on_music_prompt(monkeypatch)
    result = runner.invoke(app, ["convert", str(bare), "--to", "ttml"])
    assert result.exit_code == 0, result.output
    assert calls == [1]


_GAP_ASS = """[Script Info]
Title: Gaps
ScriptType: v4.00+

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,32,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,2,2,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,Hello
Dialogue: 0,0:00:08.00,0:00:09.00,Default,,0,0,0,,World
"""


def test_convert_toml_auto_break_gap_off(tmp_path: Path) -> None:
    ass_path = tmp_path / "song.ass"
    ass_path.write_text(_GAP_ASS, encoding="utf-8")
    toml = tmp_path / "utagoe.toml"
    toml.write_text('[general]\nauto_break_gap = "off"\n', encoding="utf-8")

    defaulted = runner.invoke(app, ["convert", str(ass_path), "--to", "lrc", "--force"])
    assert defaulted.exit_code == 0, defaulted.output
    assert "[00:03.00]\n" in (tmp_path / "song.lrc").read_text(encoding="utf-8")

    silenced = runner.invoke(
        app,
        ["convert", str(ass_path), "--to", "lrc", "--config", str(toml), "--force"],
    )
    assert silenced.exit_code == 0, silenced.output
    assert "Using config" in silenced.output
    lrc = (tmp_path / "song.lrc").read_text(encoding="utf-8")
    # Automatic marks obey "off"; the trailing line end still marks.
    assert "[00:03.00]\n" not in lrc
    assert lrc.splitlines()[-1] == "[00:09.00]"
