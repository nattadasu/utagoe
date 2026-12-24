"""Tests for ASS karaoke parsing, serialization, and furigana filtering."""

from utagoe.lyrics.karaoke import Word, karaoke_text, parse_karaoke
from utagoe.lyrics.models import Syllable


def test_plain_text_passthrough() -> None:
    assert parse_karaoke("Just text", 1.0) == ("Just text", [])
    assert parse_karaoke("a | b", 0.0) == ("a | b", [])


def test_karaoke_word_timing() -> None:
    plain, words = parse_karaoke("{\\k20}Hel{\\k20}lo {\\k160}world", 1.0)
    assert plain == "Hello world"
    assert [(w.text, w.start, w.end) for w in words] == [
        ("Hel", 1.0, 1.2),
        ("lo ", 1.2, 1.4),
        ("world", 1.4, 3.0),
    ]


def test_furigana_filtered_per_spec_example() -> None:
    text = "{\\k5}明日|あ{\\k10}#|し{\\k5}#|た{\\k10}ま"
    plain, words = parse_karaoke(text, 0.0)
    assert plain == "明日ま"
    assert [(w.text, round(w.start, 3), round(w.end, 3)) for w in words] == [
        ("明日", 0.0, 0.2),
        ("ま", 0.2, 0.3),
    ]


def test_furigana_variants() -> None:
    plain, words = parse_karaoke("{\\k10}魂|!た{\\k10}中｜ちゅう", 0.0)
    assert plain == "魂中"
    assert [w.text for w in words] == ["魂", "中"]


def test_leading_repeat_dropped_but_time_elapses() -> None:
    _, words = parse_karaoke("{\\k10}#|し{\\k10}あ", 1.0)
    assert [(w.text, round(w.start, 3), round(w.end, 3)) for w in words] == [
        ("あ", 1.1, 1.2)
    ]


def test_karaoke_text_round_trip() -> None:
    syllables = [Syllable("He", 0.0, 0.2), Syllable("llo", 0.2, 0.3)]
    assert karaoke_text("Hello", syllables) == "{\\k20}He{\\k30}llo"
    assert karaoke_text("Hello", []) == "Hello"
    assert isinstance(Word("x", 0.0, 1.0).text, str)
