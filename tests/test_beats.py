"""Tests for beat-grid keyframes (BPM tags, offset, tempo guess, v1)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from tests.conftest import make_wav
from utagoe import beats
from utagoe import cli as cli_module
from utagoe.beats import (
    DecodeError,
    beat_frames,
    beat_timestamps_ms,
    detect_offset,
    format_keyframe_frames,
    format_keyframes,
    guess_bpm,
    parse_keyframes_v1,
    parse_shift_seconds,
    read_embedded_bpm,
    resolve_beat_grid,
    shift_keyframes,
)
from utagoe.cli import app

runner = CliRunner()
SR = 8000


def make_click_samples(
    bpm: float, offset: float, seconds: float, sample_rate: int = SR
) -> list[float]:
    """Metronome clicks (decaying blips) after ``offset`` leading silence."""
    samples = [0.0] * int(sample_rate * seconds)
    step = 60.0 / bpm
    index = 0
    while (start := offset + index * step) < seconds:
        first = int(start * sample_rate)
        for tap in range(60):
            pos = first + tap
            if pos < len(samples):
                samples[pos] += 0.9 * (1.0 - tap / 60)
        index += 1
    return [max(-1.0, min(1.0, value)) for value in samples]


def _fake_mutagen(monkeypatch: pytest.MonkeyPatch, easy: Any, raw: Any) -> None:
    def fake_file(*args: object, **kwargs: object) -> Any:
        return easy if kwargs.get("easy") else raw

    monkeypatch.setattr(beats.mutagen, "File", fake_file)


def test_read_embedded_bpm_easy_tag(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_mutagen(monkeypatch, {"bpm": ["128"]}, {})
    assert read_embedded_bpm(Path("song.mp3")) == 128.0


def test_read_embedded_bpm_mp4_tmpo(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_mutagen(monkeypatch, {}, {"tmpo": [174]})
    assert read_embedded_bpm(Path("song.m4a")) == 174.0


def test_read_embedded_bpm_id3_txxx(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_mutagen(monkeypatch, {}, {"TXXX:BPM": ["150 BPM"]})
    assert read_embedded_bpm(Path("song.mp3")) == 150.0


def test_read_embedded_bpm_rejects_garbage(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_mutagen(monkeypatch, {"bpm": ["9999"]}, {"tmpo": ["allegro"]})
    assert read_embedded_bpm(Path("song.mp3")) is None


def test_read_embedded_bpm_unreadable(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: object, **kwargs: object) -> Any:
        raise OSError("nope")

    monkeypatch.setattr(beats.mutagen, "File", boom)
    assert read_embedded_bpm(Path("song.mp3")) is None


def test_detect_offset_finds_first_sound() -> None:
    samples = make_click_samples(120.0, 0.3, 5.0)
    assert detect_offset(samples, SR) == pytest.approx(0.3, abs=0.03)


def test_detect_offset_silent_is_zero() -> None:
    assert detect_offset([0.0] * SR, SR) == 0.0


def test_guess_bpm_metronome() -> None:
    samples = make_click_samples(120.0, 0.3, 30.0)
    guess = guess_bpm(samples, SR)
    assert guess.bpm == pytest.approx(120.0, abs=1.0)
    assert guess.bpm.is_integer()  # guesses read whole, never 119.8-style floats


def test_guess_bpm_names_half_time_shadow() -> None:
    samples = make_click_samples(170.0, 0.2, 30.0)
    guess = guess_bpm(samples, SR)
    assert guess.bpm == pytest.approx(170.0, abs=2.0)
    assert 85.0 in guess.candidates  # half-time echo rides along, not hidden


def test_fractional_bpm_flag_keeps_precision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    music = make_wav(tmp_path / "song.wav", seconds=5.0)
    monkeypatch.chdir(tmp_path)
    _patch_click_decode(monkeypatch)

    result = runner.invoke(
        app, ["init", str(music), "-o", str(tmp_path / "song.ass"), "--bpm", "172.5"]
    )
    assert result.exit_code == 0, result.output
    assert "Tempo: 172.5 BPM (from --bpm)" in result.output


def test_guess_bpm_silent_raises() -> None:
    with pytest.raises(DecodeError):
        guess_bpm([0.0] * SR, SR)


def test_resolve_beat_grid_counts_frames() -> None:
    grid = resolve_beat_grid(duration=5.0, bpm=120.0, offset=0.3, source="--bpm")
    assert grid.frames == 10
    assert grid.interval == pytest.approx(0.5)
    stamps = beat_timestamps_ms(grid)
    assert stamps[0] == pytest.approx(300.0)
    assert stamps[-1] <= 5000.0


def test_resolve_beat_grid_clamps_bad_offset() -> None:
    grid = resolve_beat_grid(duration=5.0, bpm=120.0, offset=99.0, source="tag")
    assert grid.offset == 0.0
    assert grid.frames == 11


def test_resolve_beat_grid_rejects_bpm() -> None:
    with pytest.raises(ValueError):
        resolve_beat_grid(duration=5.0, bpm=10.0, source="tag")


def test_format_keyframes() -> None:
    grid = resolve_beat_grid(duration=5.0, bpm=120.0, offset=0.3, source="tag")
    lines = format_keyframes(grid).splitlines()
    assert lines[:2] == ["# keyframe format v1", "fps 0"]
    frames = [int(line) for line in lines[2:]]
    # 0.3 s gap, 120 BPM over 5 s at the 100 fps dummy rate.
    assert frames == [30, 80, 130, 180, 230, 280, 330, 380, 430, 480]
    assert frames == beat_frames(grid)
    assert max(frames) < 500  # inside the dummy video


def test_parse_keyframes_v1() -> None:
    text = "# keyframe format v1\nfps 0\n130\n\n30\n80\n"
    assert parse_keyframes_v1(text) == [30, 80, 130]


def test_parse_keyframes_v1_rejects_garbage() -> None:
    with pytest.raises(ValueError, match="not a keyframes file"):
        parse_keyframes_v1("hello\n")
    with pytest.raises(ValueError, match="not a keyframes file"):
        parse_keyframes_v1("# keyframe format v1\nno fps here\n1\n")
    with pytest.raises(ValueError, match="not a frame number"):
        parse_keyframes_v1("# keyframe format v1\nfps 0\n12x\n")


def test_parse_shift_seconds() -> None:
    assert parse_shift_seconds("120") == pytest.approx(0.12)
    assert parse_shift_seconds("-50") == pytest.approx(-0.05)
    assert parse_shift_seconds("120ms") == pytest.approx(0.12)
    assert parse_shift_seconds("-50MS") == pytest.approx(-0.05)
    assert parse_shift_seconds("+0.3s") == pytest.approx(0.3)
    assert parse_shift_seconds("0.12s") == pytest.approx(0.12)
    with pytest.raises(ValueError, match="invalid offset"):
        parse_shift_seconds("soon")


def test_shift_keyframes() -> None:
    shifted, dropped = shift_keyframes([18, 53, 89], 0.12)
    assert shifted == [30, 65, 101]
    assert dropped == 0


def test_shift_keyframes_drops_below_zero() -> None:
    shifted, dropped = shift_keyframes([5, 50], -0.1)
    assert shifted == [40]
    assert dropped == 1


def test_shift_keyframes_rejects_bad_fps() -> None:
    with pytest.raises(ValueError, match="fps must be positive"):
        shift_keyframes([10], 0.1, fps=0.0)


def test_keyframes_round_trip() -> None:
    grid = resolve_beat_grid(duration=5.0, bpm=120.0, offset=0.3, source="tag")
    assert parse_keyframes_v1(format_keyframe_frames(beat_frames(grid))) == beat_frames(
        grid
    )


def _patch_click_decode(
    monkeypatch: pytest.MonkeyPatch, bpm: float = 120.0, offset: float = 0.3
) -> None:

    samples = make_click_samples(bpm, offset, 5.0)
    monkeypatch.setattr(cli_module, "decode_mono", lambda *a, **k: (samples, SR))


def test_init_keyframes_from_tag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    music = make_wav(tmp_path / "song.wav", seconds=5.0)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli_module, "read_embedded_bpm", lambda *a, **k: 120.0)
    _patch_click_decode(monkeypatch)

    result = runner.invoke(
        app, ["init", str(music), "-o", str(tmp_path / "song.ass"), "--keyframes"]
    )
    assert result.exit_code == 0, result.output
    assert "Tempo: 120 BPM (from audio tags)" in result.output
    assert "Song starts at 0.30s" in result.output

    kf = tmp_path / "song.keyframes.txt"
    assert kf.is_file()
    lines = kf.read_text(encoding="utf-8").splitlines()
    assert lines[:2] == ["# keyframe format v1", "fps 0"]
    assert len(lines) == 12  # header + 10 beats (0.3 s gap, 120 BPM over 5 s)
    content = (tmp_path / "song.ass").read_text(encoding="utf-8")
    assert "?dummy:100.000000:500:" in content  # dummy untouched by keyframes
    assert "Keyframes File: song.keyframes.txt" in content  # garbage points at it
    assert max(int(line) for line in lines[2:]) < 500


def test_init_bpm_flag_implies_keyframes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    music = make_wav(tmp_path / "song.wav", seconds=5.0)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        cli_module,
        "read_embedded_bpm",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("tag must not be consulted with --bpm")
        ),
    )
    _patch_click_decode(monkeypatch)

    result = runner.invoke(
        app, ["init", str(music), "-o", str(tmp_path / "song.ass"), "--bpm", "100"]
    )
    assert result.exit_code == 0, result.output
    assert "Tempo: 100 BPM (from --bpm)" in result.output
    assert (tmp_path / "song.keyframes.txt").is_file()


def test_init_keyframes_guess_without_tag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    music = make_wav(tmp_path / "song.wav", seconds=30.0)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli_module, "read_embedded_bpm", lambda *a, **k: None)
    monkeypatch.setattr(
        cli_module,
        "decode_mono",
        lambda *a, **k: (make_click_samples(120.0, 0.3, 30.0), SR),
    )

    result = runner.invoke(
        app, ["init", str(music), "-o", str(tmp_path / "song.ass"), "--keyframes"]
    )
    assert result.exit_code == 0, result.output
    assert "guessed from the audio" in result.output
    assert (tmp_path / "song.keyframes.txt").is_file()


def test_init_keyframes_low_confidence_lists_rivals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    music = make_wav(tmp_path / "song.wav", seconds=5.0)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli_module, "read_embedded_bpm", lambda *a, **k: None)
    _patch_click_decode(monkeypatch)
    monkeypatch.setattr(
        cli_module,
        "guess_bpm",
        lambda *a, **k: beats.TempoGuess(
            bpm=113.0, confidence=0.1, candidates=(171.0,)
        ),
    )

    result = runner.invoke(
        app, ["init", str(music), "-o", str(tmp_path / "song.ass"), "--keyframes"]
    )
    assert result.exit_code == 0, result.output
    assert "around 113 BPM" in result.output
    assert "also plausible: 171 BPM" in result.output


def test_init_keyframes_skipped_gracefully_without_decoder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    music = make_wav(tmp_path / "song.wav", seconds=5.0)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli_module, "read_embedded_bpm", lambda *a, **k: None)

    def boom(*args: object, **kwargs: object) -> Any:
        raise DecodeError("ffmpeg not found")

    monkeypatch.setattr(cli_module, "decode_mono", boom)

    result = runner.invoke(
        app, ["init", str(music), "-o", str(tmp_path / "song.ass"), "--keyframes"]
    )
    assert result.exit_code == 0, result.output
    assert "Warning: skipping keyframes" in result.output
    assert (tmp_path / "song.ass").is_file()
    assert not (tmp_path / "song.keyframes.txt").exists()


def test_init_rejects_bad_bpm_flag(tmp_path: Path) -> None:
    music = make_wav(tmp_path / "song.wav")
    result = runner.invoke(
        app, ["init", str(music), "-o", str(tmp_path / "o.ass"), "--bpm", "5"]
    )
    assert result.exit_code == 1
    assert "out of range" in result.output


def test_init_key_offset_nudges_grid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    music = make_wav(tmp_path / "song.wav", seconds=5.0)
    monkeypatch.chdir(tmp_path)
    _patch_click_decode(monkeypatch)

    result = runner.invoke(
        app,
        [
            "init",
            str(music),
            "-o",
            str(tmp_path / "song.ass"),
            "--bpm",
            "120",
            "--key-offset",
            "120ms",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "--key-offset +0.12s" in result.output
    lines = (tmp_path / "song.keyframes.txt").read_text(encoding="utf-8").splitlines()
    # 0.30 s detected gap plus the 120 ms nudge puts beat 1 on frame 42.
    assert next(int(line) for line in lines[2:]) == 42


def test_init_key_offset_rejects_garbage(tmp_path: Path) -> None:
    music = make_wav(tmp_path / "song.wav")
    result = runner.invoke(
        app,
        ["init", str(music), "-o", str(tmp_path / "o.ass"), "--key-offset", "soon"],
    )
    assert result.exit_code == 1
    assert "invalid offset" in result.output


def test_init_keyframes_respects_force(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    music = make_wav(tmp_path / "song.wav", seconds=5.0)
    monkeypatch.chdir(tmp_path)
    args = ["init", str(music), "-o", str(tmp_path / "song.ass"), "--bpm", "120"]
    assert runner.invoke(app, args).exit_code == 0
    second = runner.invoke(app, args)
    assert second.exit_code == 1
    assert "already exists" in second.output
