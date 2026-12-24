"""Beat-grid helpers for ``utagoe init --keyframes``.

Generates an Aegisub keyframes file with one keyframe per beat
(``offset + k * 60000/BPM``), so jumping between keyframes in Aegisub
jumps between beats while timing karaoke. Also detects the song start
(first audible sound) so leading digital silence or encoder padding
does not drag the grid.

Only the standard library plus ``mutagen`` (tags) and ``ffmpeg``
(decoding) are used. ``ffmpeg`` is optional: without it BPM guessing and
offset detection degrade gracefully instead of failing.
"""

from __future__ import annotations

import math
import re
import shutil
import struct
import subprocess
from itertools import pairwise
from pathlib import Path
from typing import Any, NamedTuple

import mutagen

#: Sample rate used for analysis decodes (mono, 16-bit).
ANALYSIS_SR = 8000

#: How many seconds (from the head) are decoded for analysis.
ANALYSIS_SECONDS = 120.0

#: Envelope resolution for onset detection (10 ms hops).
_HOP_SECONDS = 0.01

#: Offset detector: 20 ms RMS windows; a candidate start counts when
#: sound resumes within ~2 s, so a lone encoder tick is skipped.
_OFFSET_WINDOW_SECONDS = 0.02

#: Absolute silence floor (-46 dBFS) and level relative to the peak
#: (-26 dB) for the offset trigger, whichever is louder.
_OFFSET_ABS_FLOOR = 0.005
_OFFSET_PEAK_RATIO = 0.05

#: Accepted BPM range for tags, flags, and guesses.
MIN_BPM = 30.0
MAX_BPM = 300.0

#: Frame rate of the dummy video ``init`` writes into the ASS file. The
#: keyframes file targets this rate so every keyframe lands on a real
#: dummy frame.
DUMMY_FPS = 100.0

#: Tempo search range for the guesser (wider than most songs, but the
#: octave weighting below keeps it sane).
_GUESS_MIN_BPM = 60.0
_GUESS_MAX_BPM = 240.0


class DecodeError(RuntimeError):
    """Raised when the audio cannot be decoded for analysis."""


class BeatGrid(NamedTuple):
    """Resolved beat grid for one song."""

    bpm: float
    bpm_source: str  # "--bpm" | "tag" | "guessed"
    offset: float  # seconds of leading gap ignored
    duration: float
    frames: int  # number of beats (one keyframe each)
    interval: float  # seconds per beat


class TempoGuess(NamedTuple):
    """Tempo guess plus its ambiguity.

    Autocorrelation easily locks onto half-time, double-time, or
    dotted (2/3) shadows of the true tempo, so near-miss peaks ride
    along in ``candidates`` (whole BPM, winner excluded) for the
    caller to offer as alternatives.
    """

    bpm: float
    confidence: float  # 0..1; low values mean the guess is shaky
    candidates: tuple[float, ...]


def _parse_bpm_text(value: Any) -> float | None:
    """Parse a tag value as BPM (``None`` when missing or out of range)."""
    if value is None:
        return None
    if isinstance(value, (bytes, bytearray)):
        try:
            value = bytes(value).decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001 - treat undecodable as missing
            return None
    if isinstance(value, (list, tuple)):
        for item in value:
            if (parsed := _parse_bpm_text(item)) is not None:
                return parsed
        return None
    text = str(value).strip()
    head = text.split()[0] if text else ""
    try:
        bpm = float(head)
    except ValueError:
        return None
    if MIN_BPM <= bpm <= MAX_BPM:
        return bpm
    return None


def _iter_raw_strings(raw: Any) -> list[tuple[str, Any]]:
    """Flatten raw (non-easy) mutagen tags into (normalized key, value)."""
    try:
        items = list(raw.items())
    except Exception:  # noqa: BLE001 - not a mapping; no tags
        return []
    out: list[tuple[str, Any]] = []
    for key, value in items:
        text = str(key).strip().lower()
        if text.startswith("----:"):
            text = text.rsplit(":", 1)[-1]
        out.append((text, value))
    return out


#: Raw tag spellings that carry a tempo (ID3 ``TXXX:BPM`` keeps the
#: description after the colon, hence token matching).
_BPM_TOKENS = frozenset({"bpm", "tempo", "tbpm", "tmpo"})


def _is_bpm_key(normalized: str) -> bool:
    """Check a normalized raw tag key for a tempo token."""
    return any(token in _BPM_TOKENS for token in re.split(r"[^a-z0-9]+", normalized))


def read_embedded_bpm(file_path: Path) -> float | None:
    """Best-effort BPM read across ID3/MP4/Vorbis spellings; never raises."""
    try:
        easy: Any = mutagen.File(file_path, easy=True)
    except Exception:  # noqa: BLE001 - unreadable file means no tag
        easy = None
    try:
        raw: Any = mutagen.File(file_path, easy=False)
    except Exception:  # noqa: BLE001 - easy tags already collected
        raw = None
    if easy is None and raw is None:
        return None

    get = getattr(easy, "get", None)
    if get is not None:
        for key in ("bpm", "tempo"):
            try:
                values = get(key)
            except Exception:  # noqa: BLE001 - odd tag backend
                values = None
            if values is not None and (bpm := _parse_bpm_text(values)) is not None:
                return bpm

    for norm_key, value in _iter_raw_strings(raw):
        if _is_bpm_key(norm_key) and (bpm := _parse_bpm_text(value)) is not None:
            return bpm
    return None


def decode_mono(file_path: Path, duration: float) -> tuple[list[float], int]:
    """Decode the head of the song to normalized mono samples.

    Returns ``(samples, sample_rate)`` with values in ``[-1, 1]``.
    Raises :class:`DecodeError` when ``ffmpeg`` is missing or fails.
    """
    if shutil.which("ffmpeg") is None:
        raise DecodeError("ffmpeg not found")
    length = min(max(duration, 1.0), ANALYSIS_SECONDS)
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        str(file_path),
        "-t",
        f"{length:.2f}",
        "-ac",
        "1",
        "-ar",
        str(ANALYSIS_SR),
        "-f",
        "s16le",
        "-",
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, check=True)
    except (subprocess.CalledProcessError, FileNotFoundError, OSError) as exc:
        raise DecodeError(f"ffmpeg decode failed: {exc}") from exc
    raw = result.stdout
    count = len(raw) // 2
    if count == 0:
        raise DecodeError("ffmpeg decoded no audio")
    ints = struct.unpack(f"<{count}h", raw[: count * 2])
    return [sample / 32768.0 for sample in ints], ANALYSIS_SR


def detect_offset(samples: list[float], sample_rate: int) -> float:
    """Find the first audible sound, ignoring leading silence/padding.

    The first window above the trigger only counts when sound keeps
    going within the next couple of seconds, so a lone encoder tick
    does not become the song start. Returns seconds; a fully silent
    buffer reports ``0.0``.
    """
    window = max(1, int(sample_rate * _OFFSET_WINDOW_SECONDS))
    if len(samples) < window:
        return 0.0
    energies: list[float] = []
    peak = 0.0
    for start in range(0, len(samples) - window + 1, window):
        total = 0.0
        for sample in samples[start : start + window]:
            total += sample * sample
        rms = (total / window) ** 0.5
        energies.append(rms)
        peak = max(peak, rms)
    threshold = max(_OFFSET_ABS_FLOOR, peak * _OFFSET_PEAK_RATIO)
    # Windows covering ~2 s after a candidate; sound must come back
    # there so a lone encoder tick does not become the song start.
    confirm = max(1, int(2.0 / _OFFSET_WINDOW_SECONDS))
    for index, rms in enumerate(energies):
        if rms < threshold:
            continue
        if any(value >= threshold for value in energies[index + 1 : index + confirm]):
            return index * window / sample_rate
    return 0.0


def _novelty(samples: list[float], sample_rate: int) -> list[float]:
    """Half-wave-rectified log-energy onset envelope at 10 ms hops."""
    hop = max(1, int(sample_rate * _HOP_SECONDS))
    envelope: list[float] = []
    for start in range(0, len(samples), hop):
        total = 0.0
        chunk = samples[start : start + hop]
        for sample in chunk:
            total += sample * sample
        envelope.append(total / len(chunk) if chunk else 0.0)
    logs = [math.log(value + 1e-9) for value in envelope]
    return [
        diff if (diff := curr - prev) > 0.0 else 0.0 for prev, curr in pairwise(logs)
    ]


def _weighted_scores(
    centered: list[float], energy: float, hop_seconds: float
) -> dict[int, float]:
    """Autocorrelation of the onset envelope per lag, octave-weighted.

    The weighting prefers tempi near ~120 BPM so a 140 BPM song does
    not come back as 70 or 280 on raw correlation strength alone.
    """
    min_lag = max(2, round(60.0 / _GUESS_MAX_BPM / hop_seconds))
    max_lag = round(60.0 / _GUESS_MIN_BPM / hop_seconds)
    scores: dict[int, float] = {}
    for lag in range(min_lag, max_lag + 1):
        total = 0.0
        for index in range(lag, len(centered)):
            total += centered[index] * centered[index - lag]
        bpm = 60.0 / (lag * hop_seconds)
        scores[lag] = total / energy * math.exp(-0.5 * (math.log2(bpm / 120.0)) ** 2)
    return scores


def _runners_up(
    scores: dict[int, float],
    best_lag: int,
    best_score: float,
    winner: float,
    hop_seconds: float,
) -> tuple[float, ...]:
    """Near-miss tempo peaks (whole BPM), strongest first, at most two.

    Only peaks within shouting distance of the winner (75%) count, so
    noise does not get offered as an alternative.
    """
    picked: list[int] = []
    for lag in sorted(scores, key=lambda item: scores[item], reverse=True):
        if any(abs(lag - other) <= 6 for other in (best_lag, *picked)):
            continue
        if scores[lag] < 0.75 * best_score:
            break
        picked.append(lag)
        if len(picked) == 2:
            break
    found: list[float] = []
    for lag in picked:
        whole = float(round(60.0 / (lag * hop_seconds)))
        if whole != winner and whole not in found:
            found.append(whole)
    return tuple(found)


def guess_bpm(samples: list[float], sample_rate: int) -> TempoGuess:
    """Guess the tempo via autocorrelation of the onset envelope.

    Low confidence means the guess is shaky and ``--bpm`` should be
    passed explicitly; ``candidates`` holds the nearest rival peaks.
    Raises :class:`DecodeError` when the buffer holds no onsets.
    """
    novelty = _novelty(samples, sample_rate)
    if not novelty or max(novelty) <= 0.0:
        raise DecodeError("not enough onsets to guess BPM")
    # Analyze up to ~90 s so long intros do not dominate.
    novelty = novelty[:9000]
    mean = sum(novelty) / len(novelty)
    centered = [value - mean for value in novelty]
    energy = sum(value * value for value in centered)
    if energy <= 0.0:
        raise DecodeError("not enough onsets to guess BPM")

    hop = max(1, round(sample_rate * _HOP_SECONDS))
    hop_seconds = hop / sample_rate
    scores = _weighted_scores(centered, energy, hop_seconds)

    best_lag = max(scores, key=lambda lag: scores[lag])
    best_score = scores[best_lag]

    # Parabolic refinement for sub-hop precision.
    refined = float(best_lag)
    prev_s = scores.get(best_lag - 1)
    next_s = scores.get(best_lag + 1)
    if prev_s is not None and next_s is not None:
        denom = prev_s - 2.0 * best_score + next_s
        if denom < 0.0:
            refined += 0.5 * (prev_s - next_s) / denom
            refined = min(max(refined, float(best_lag - 1)), float(best_lag + 1))
    bpm = 60.0 / (refined * hop_seconds)
    # Guesses read as whole BPM (113, not 113.1). Fractional values
    # only come from explicit sources: --bpm or the file's own tags.
    bpm = float(round(min(max(bpm, MIN_BPM), MAX_BPM)))

    # Confidence: how far the winner stands above the best unrelated
    # rival (outside the peak neighborhood), relative to the spread
    # over all candidates. Shaky guesses score low so callers can
    # nudge the user towards ``--bpm``.
    rivals = [score for lag, score in scores.items() if abs(lag - best_lag) > 6]
    ordered = sorted(scores.values())
    median = ordered[len(ordered) // 2]
    headroom = (best_score - median) or 1.0
    lead = (best_score - (max(rivals) if rivals else median)) / headroom
    confidence = min(max(lead, 0.0), 1.0)
    return TempoGuess(
        bpm=bpm,
        confidence=confidence,
        candidates=_runners_up(scores, best_lag, best_score, bpm, hop_seconds),
    )


def resolve_beat_grid(
    *,
    duration: float,
    bpm: float | None = None,
    offset: float | None = None,
    source: str = "--bpm",
) -> BeatGrid:
    """Build beat timestamps from BPM + offset, clamped to the duration."""
    if bpm is None or not (MIN_BPM <= bpm <= MAX_BPM):
        raise ValueError(f"BPM {bpm} out of range {MIN_BPM:.0f}-{MAX_BPM:.0f}")
    start = max(offset if offset is not None else 0.0, 0.0)
    if duration > 0.0 and start >= duration:
        start = 0.0
    interval = 60.0 / bpm
    frames = 0
    while start + frames * interval <= duration + 1e-9:
        frames += 1
    frames = max(frames, 1)
    return BeatGrid(
        bpm=bpm,
        bpm_source=source,
        offset=start,
        duration=duration,
        frames=frames,
        interval=interval,
    )


def beat_timestamps_ms(grid: BeatGrid) -> list[float]:
    """Millisecond timestamps for every beat in the grid."""
    return [
        (grid.offset + index * grid.interval) * 1000.0 for index in range(grid.frames)
    ]


def beat_frames(grid: BeatGrid, fps: float = DUMMY_FPS) -> list[int]:
    """Zero-indexed dummy-video frames closest to each beat.

    Clamped to the video length and deduplicated, so the result is a
    valid Aegisub keyframe list.
    """
    total = max(int(grid.duration * fps), 1)
    frames = [
        min(max(round(stamp / 1000.0 * fps), 0), total - 1)
        for stamp in beat_timestamps_ms(grid)
    ]
    return sorted(set(frames))


def format_keyframes(grid: BeatGrid, fps: float = DUMMY_FPS) -> str:
    """Render the grid as an Aegisub keyframes v1 document."""
    return format_keyframe_frames(beat_frames(grid, fps))


def format_keyframe_frames(frames: list[int]) -> str:
    """Render frame numbers as an Aegisub keyframes v1 document."""
    lines = ["# keyframe format v1", "fps 0"]
    lines.extend(str(frame) for frame in frames)
    return "\n".join(lines) + "\n"


def write_keyframes(path: Path, grid: BeatGrid, fps: float = DUMMY_FPS) -> None:
    """Write an Aegisub keyframes file (one keyframe per beat)."""
    path.write_text(format_keyframes(grid, fps), encoding="utf-8")


def parse_keyframes_v1(text: str) -> list[int]:
    """Parse an Aegisub keyframes v1 file into sorted frame numbers.

    Raises :class:`ValueError` on a missing header or a line that is
    not a frame number. Blank lines are skipped.
    """
    lines = text.splitlines()
    if len(lines) < 2 or lines[0].strip() != "# keyframe format v1":
        raise ValueError("not a keyframes file (missing '# keyframe format v1')")
    if not lines[1].strip().lower().startswith("fps "):
        raise ValueError("not a keyframes file (missing 'fps' line)")
    frames: list[int] = []
    for lineno, line in enumerate(lines[2:], start=3):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            frame = int(stripped)
        except ValueError:
            raise ValueError(
                f"invalid keyframes: line {lineno} is not a frame number"
            ) from None
        if frame < 0:
            raise ValueError(f"invalid keyframes: line {lineno} is negative")
        frames.append(frame)
    return sorted(set(frames))


def parse_shift_seconds(text: str) -> float:
    """Parse a keyframe shift like ``120``, ``-50ms``, or ``0.12s``.

    Bare numbers read as milliseconds (nudges are usually tens of
    ms); an ``s`` suffix reads as seconds. Raises :class:`ValueError`
    on anything else.
    """
    cleaned = text.strip().lower()
    scale = 0.001
    if cleaned.endswith("ms"):
        cleaned = cleaned[:-2]
    elif cleaned.endswith("s"):
        scale, cleaned = 1.0, cleaned[:-1]
    try:
        return float(cleaned) * scale
    except ValueError:
        raise ValueError(
            f"invalid offset: {text.strip()!r} (try '120' or '0.12s')"
        ) from None


def shift_keyframes(
    frames: list[int], by_seconds: float, fps: float = DUMMY_FPS
) -> tuple[list[int], int]:
    """Shift keyframes by seconds at ``fps``.

    Returns the shifted frames plus how many fell below frame zero and
    were dropped. Raises :class:`ValueError` on a non-positive fps.
    """
    if fps <= 0:
        raise ValueError(f"fps must be positive, got {fps:g}")
    step = round(by_seconds * fps)
    shifted = [frame + step for frame in frames]
    dropped = sum(1 for frame in shifted if frame < 0)
    return sorted({frame for frame in shifted if frame >= 0}), dropped
