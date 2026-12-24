"""Tests for LRC/TXT parsers and sidecar discovery."""

from __future__ import annotations

from pathlib import Path

from utagoe.lyrics import import_sidecar_lyrics
from utagoe.lyrics.lrc import ElrcParser, LrcParser, parse_timestamp
from utagoe.lyrics.txt import TxtParser

LRC_SAMPLE = """\
[ti:Title Here]
[ar:Some Artist]
[al:Some Album]
[language:English]
[00:01.00]Hello world
[00:03.00]
[00:05.00]Second line
[00:07.00]<00:07.00>Timed<00:07.50> words
"""


def test_parse_timestamp() -> None:
    assert parse_timestamp("01", "02.500") == 62.5


def test_lrc_metadata_lyrics_breaks(tmp_path: Path) -> None:
    path = tmp_path / "song.lrc"
    path.write_text(LRC_SAMPLE, encoding="utf-8")
    parsed = LrcParser().parse_text(path.read_text(encoding="utf-8"))

    assert parsed.metadata.title == "Title Here"
    assert parsed.metadata.artist == "Some Artist"
    assert parsed.metadata.album == "Some Album"
    assert parsed.metadata.language == "English"
    assert [line.start_time for line in parsed.lyrics] == [1.0, 5.0, 7.0]
    assert parsed.lyrics[0].text == "Hello world"
    assert parsed.breaks == [3.0]

    enhanced = parsed.lyrics[2]
    assert enhanced.text == "Timed words"
    assert [
        (s.text, s.start_time, round(s.duration, 3)) for s in enhanced.syllables
    ] == [
        ("Timed", 7.0, 0.5),
        (" words", 7.5, 0.0),
    ]


def test_lrc_multi_timestamp_lines_share_text(tmp_path: Path) -> None:
    parser = LrcParser()
    parsed = parser.parse_text("[00:01.00][00:02.00]Chorus\n")
    assert [line.start_time for line in parsed.lyrics] == [1.0, 2.0]
    assert all(line.text == "Chorus" for line in parsed.lyrics)


def test_lrc_suffixes() -> None:
    assert LrcParser().suffixes == (".lrc",)
    assert ElrcParser().suffixes == (".elrc",)
    assert TxtParser().suffixes == (".txt",)


def test_txt_parser(tmp_path: Path) -> None:
    path = tmp_path / "song.txt"
    path.write_text("One\n\nTwo\n", encoding="utf-8")
    parsed = TxtParser().parse_file(path)
    assert [(line.text, line.start_time) for line in parsed.lyrics] == [
        ("One", 0.0),
        ("Two", 0.0),
    ]


def test_sidecar_prefers_lrc_over_txt(tmp_path: Path, monkeypatch) -> None:
    music = tmp_path / "song.wav"
    music.touch()
    (tmp_path / "song.txt").write_text("txt lyrics\n", encoding="utf-8")
    (tmp_path / "song.lrc").write_text("[00:01.00]lrc lyrics\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    result = import_sidecar_lyrics(music, tmp_path)
    assert result.path is not None and result.path.name == "song.lrc"
    assert result.lyrics[0].text == "lrc lyrics"


def test_sidecar_missing_returns_empty(tmp_path: Path) -> None:
    result = import_sidecar_lyrics(tmp_path / "ghost.wav", tmp_path)
    assert (result.metadata.title, result.lyrics, result.breaks, result.path) == (
        "",
        [],
        [],
        None,
    )
