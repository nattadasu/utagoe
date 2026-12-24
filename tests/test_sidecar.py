"""Tests for WebVTT/SRT sidecar parsers and sidecar priority."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.conftest import make_wav
from utagoe.lyrics import import_sidecar_lyrics
from utagoe.lyrics.srt import SrtParser
from utagoe.lyrics.vtt import VttParser

VTT_SAMPLE = """\
WEBVTT - Song Title

NOTE this is a comment

1
00:01.000 --> 00:03.000 align:start
<v Singer>Hello <b>world</b></v>

00:05.000 --> 00:06.500
Second line
"""

SRT_SAMPLE = """\
1
00:00:01,000 --> 00:00:03,000
Hello <i>world</i>

2
00:00:05,000 --> 00:00:06,500
First line
Second row
"""


def test_vtt_parser() -> None:
    parsed = VttParser().parse_text(VTT_SAMPLE)
    assert parsed.metadata.title == "Song Title"
    assert [
        (round(l.start_time, 3), round(l.end_time or 0, 3), l.text, l.actor)
        for l in parsed.lyrics
    ] == [
        (1.0, 3.0, "Hello world", "Singer"),
        (5.0, 6.5, "Second line", ""),
    ]
    assert VttParser().suffixes == (".vtt",)


def test_srt_parser() -> None:
    parsed = SrtParser().parse_text(SRT_SAMPLE)
    assert [
        (round(l.start_time, 3), round(l.end_time or 0, 3), l.text)
        for l in parsed.lyrics
    ] == [
        (1.0, 3.0, "Hello world"),
        (5.0, 6.5, "First line Second row"),
    ]
    assert SrtParser().suffixes == (".srt",)


def test_srt_rejects_bad_timestamps() -> None:
    with pytest.raises(ValueError, match="bad timestamp"):
        SrtParser().parse_text("1\nnope --> also-nope\nHi\n")


def _touch(path: Path, content: str = "") -> Path:
    path.write_text(content, encoding="utf-8")
    return path


def test_elrc_beats_lrc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    music = _touch(tmp_path / "song.wav")
    _touch(tmp_path / "song.lrc", "[00:01.00]plain\n")
    _touch(tmp_path / "song.elrc", "[00:01.00]enhanced\n")
    monkeypatch.chdir(tmp_path)
    result = import_sidecar_lyrics(music, tmp_path)
    assert result.path is not None and result.path.suffix == ".elrc"


def test_ttml_sidecar_has_top_priority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    music = _touch(tmp_path / "song.wav")
    _touch(tmp_path / "song.lrc", "[00:01.00]lrc\n")
    _touch(
        tmp_path / "song.ttml",
        '<?xml version="1.0"?>\n<tt xmlns="http://www.w3.org/ns/ttml" xml:lang="en">'
        "<head><metadata /></head><body><div>"
        '<p begin="00:01.000" end="00:02.000">ttml line</p>'
        "</div></body></tt>",
    )
    monkeypatch.chdir(tmp_path)
    result = import_sidecar_lyrics(music, tmp_path)
    assert result.path is not None and result.path.suffix == ".ttml"
    assert result.lyrics[0].text == "ttml line"


def test_broken_preferred_sidecar_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    music = _touch(tmp_path / "song.wav")
    _touch(tmp_path / "song.ttml", "this is not xml")
    _touch(tmp_path / "song.lrc", "[00:01.00]fallback\n")
    monkeypatch.chdir(tmp_path)
    result = import_sidecar_lyrics(music, tmp_path)
    assert result.path is not None and result.path.suffix == ".lrc"
    assert result.lyrics[0].text == "fallback"


def test_vtt_sidecar_flows_into_init(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    music = make_wav(tmp_path / "song.wav", seconds=8.0)
    _touch(tmp_path / "song.vtt", VTT_SAMPLE)
    monkeypatch.chdir(tmp_path)
    result = import_sidecar_lyrics(music, tmp_path)
    assert [line.text for line in result.lyrics] == ["Hello world", "Second line"]
