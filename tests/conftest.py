"""Shared pytest fixtures."""

from __future__ import annotations

import datetime
import struct
import wave
from pathlib import Path

import ass
import pytest

from utagoe.ass_builder import create_document
from utagoe.lyrics import Metadata


def make_wav(path: Path, seconds: float = 5.0) -> Path:
    """Write a silent WAV file for duration/tag tests."""
    frames = int(8000 * seconds)
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(8000)
        handle.writeframes(b"".join(struct.pack("<h", 0) for _ in range(frames)))
    return path


def make_dialogue(
    start: float,
    end: float,
    text: str,
    style: str = "Default",
    actor: str = "",
    effect: str = "",
) -> ass.Dialogue:
    dialogue = ass.Dialogue()
    dialogue.start = datetime.timedelta(seconds=start)
    dialogue.end = datetime.timedelta(seconds=end)
    dialogue.style = style
    dialogue.name = actor
    dialogue.effect = effect
    dialogue.text = text
    return dialogue


def make_doc(rows: list[tuple[float, float, str, str, str]]) -> ass.Document:
    """Build an ASS document from ``(start, end, text, style, effect)`` rows."""
    doc = ass.Document()
    for start, end, text, style, effect in rows:
        doc.events.append(make_dialogue(start, end, text, style=style, effect=effect))
    return doc


@pytest.fixture()
def wav_file(tmp_path: Path) -> Path:
    return make_wav(tmp_path / "song.wav")


@pytest.fixture()
def ass_doc() -> ass.Document:
    doc = create_document("/music/song.flac", 200.0, Metadata(title="Demo"))
    doc.events.append(make_dialogue(9.327, 12.109, "City of stars", actor="Singer A"))
    doc.events.append(make_dialogue(13.0, 16.0, "{\\k50}Whoa{\\k100} yeah", "Chorus"))
    doc.events.append(make_dialogue(16.0, 20.0, "", "Instrumental"))
    return doc
