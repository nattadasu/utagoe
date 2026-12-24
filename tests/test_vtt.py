"""Tests for WebVTT writing (word cues, ruby, NOTEs) and regrouping."""

import ass

from tests.conftest import make_dialogue
from utagoe.ass_builder import create_document
from utagoe.lyrics import Metadata
from utagoe.lyrics.models import Syllable
from utagoe.lyrics.vtt import VttConverter, VttParser


def karaoke_doc() -> ass.Document:
    doc = create_document("", 10.0, Metadata(title="T"))
    doc.events.append(make_dialogue(1.0, 3.0, "{\\k100}Hel{\\k100}lo", actor="Diva"))
    doc.events.append(make_dialogue(4.0, 5.0, "Plain line"))
    return doc


def test_word_cues_with_note_grouping() -> None:
    out = VttConverter().ass_to_vtt(karaoke_doc(), Metadata(title="T"))
    assert out.startswith("WEBVTT - T\n")
    assert "NOTE utagoe line start_ms=1000 end_ms=3000 actor=Diva" in out
    assert "00:00:01.000 --> 00:00:02.000\nHel" in out
    assert "00:00:04.000 --> 00:00:05.000\nPlain line" in out


def test_ruby_inline() -> None:
    doc = create_document("", 10.0, Metadata())
    doc.events.append(make_dialogue(1.0, 2.0, "{\\k100}明日|あした"))
    out = VttConverter().ass_to_vtt(doc, Metadata())
    assert "<ruby>明日<rt>あした</rt></ruby>" in out


def test_regroup_round_trip() -> None:
    out = VttConverter().ass_to_vtt(karaoke_doc(), Metadata(title="T"))
    parsed = VttParser().parse_text(out)
    assert [(line.text, line.actor, line.effect) for line in parsed.lyrics] == [
        ("Hello", "Diva", ""),
        ("Plain line", "", ""),
    ]
    assert [round(s.start_time, 3) for s in parsed.lyrics[0].syllables] == [1.0, 2.0]


def test_ruby_round_trip() -> None:
    doc = create_document("", 10.0, Metadata())
    doc.events.append(make_dialogue(1.0, 2.0, "{\\k50}明日|あ{\\k50}#|した"))
    out = VttConverter().ass_to_vtt(doc, Metadata())
    parsed = VttParser().parse_text(out)
    (line,) = parsed.lyrics
    assert line.text == "明日"
    assert [(s.text, s.furigana) for s in line.syllables] == [("明日", "あした")]


def test_trailing_standalone_cue_not_swallowed() -> None:
    text = (
        "WEBVTT\n\nNOTE utagoe line start_ms=1000 end_ms=2000\n\n"
        "00:00:01.000 --> 00:00:02.000\nWord\n\n"
        "00:00:02.000 --> 00:00:03.000\nNext line\n"
    )
    parsed = VttParser().parse_text(text)
    assert [(line.text, line.start_time) for line in parsed.lyrics] == [
        ("Word", 1.0),
        ("Next line", 2.0),
    ]


def test_syllable_furigana_model() -> None:
    assert Syllable("x", 0.0, 0.1).furigana == ""
    assert Syllable("x", 0.0, 0.1, "y").furigana == "y"
