"""Tests for audio duration probing and tag reading."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from utagoe import audio
from utagoe.audio import get_audio_duration, read_audio_tags


def test_mutagen_duration_wav(wav_file: Path) -> None:
    assert get_audio_duration(wav_file) == 5.0


def test_missing_file_exits_nonzero(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exc:
        get_audio_duration(tmp_path / "nope.wav")
    assert exc.value.code == 1


def test_mediainfo_fallback(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(audio.mutagen, "File", lambda *a, **k: None)

    def fake_run(cmd: list[str], **kwargs: object) -> object:
        if cmd[0] == "mediainfo":
            return subprocess.CompletedProcess(cmd, 0, stdout="4200\n", stderr="")
        raise FileNotFoundError(cmd[0])

    monkeypatch.setattr(audio.subprocess, "run", fake_run)
    assert get_audio_duration(tmp_path / "song.flac") == 4.2


def test_read_audio_tags_mapping() -> None:
    monkeypatch_tags = {
        "title": ["Song"],
        "artist": ["Singer", "Featured"],
        "album": ["Record"],
        "musicbrainz_trackid": ["f43b56df-4b6b-46f1-be65-b8e06b04b74e"],
        "musicbrainz_workid": ["11111111-2222-3333-4444-555555555555"],
        "musicbrainz_albumid": ["6c1d3de1-637d-472f-ab6f-7fc6d0b01116"],
        "musicbrainz_artistid": [
            "c5fb9677-b013-4cd7-b89b-bb6e73ad851b",
            "cccccccc-cccc-cccc-cccc-cccccccccccc",
        ],
        "acoustid_fingerprint": ["fp-1"],
        "asin": ["asin-1"],
        "isrc": ["isrc-1"],
    }
    original = audio.mutagen.File
    audio.mutagen.File = lambda *a, **k: monkeypatch_tags  # type: ignore[assignment]
    try:
        assert read_audio_tags(Path("x.mp3")) == {
            "title": "Song",
            "artist": "Singer",
            "album": "Record",
            "musicbrainz_recording": "f43b56df-4b6b-46f1-be65-b8e06b04b74e",
            "musicbrainz_work": "11111111-2222-3333-4444-555555555555",
            "musicbrainz_release": "6c1d3de1-637d-472f-ab6f-7fc6d0b01116",
            "musicbrainz_artists": (
                "c5fb9677-b013-4cd7-b89b-bb6e73ad851b "
                "cccccccc-cccc-cccc-cccc-cccccccccccc"
            ),
            "acoustid_fingerprint": "fp-1",
            "asin": "asin-1",
            "isrc": "isrc-1",
        }
    finally:
        audio.mutagen.File = original


def test_read_audio_tags_unreadable() -> None:
    original = audio.mutagen.File

    def boom(*args: object, **kwargs: object) -> object:
        raise OSError("nope")

    audio.mutagen.File = boom  # type: ignore[assignment]
    try:
        assert read_audio_tags(Path("x.mp3")) == {}
    finally:
        audio.mutagen.File = original
