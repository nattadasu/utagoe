"""Tests for the TTML converter."""

import xml.etree.ElementTree as ET
from datetime import timedelta

import ass
import pytest

from utagoe.lyrics import Metadata
from utagoe.lyrics.ttml import (
    TtmlConverter,
    assign_agent_ids,
    format_time,
    parse_time,
    slugify,
    to_lang_tag,
)


def test_time_format_and_parse() -> None:
    assert format_time(9.327) == "00:09.327"
    assert format_time(149.72) == "02:29.720"
    assert parse_time("01:02.500") == 62.5
    assert parse_time("01:02:03.000") == 3723.0
    assert parse_time("17.097") == 17.097
    assert parse_time("0") == 0.0
    assert parse_time("1:02") == 62.0
    assert parse_time("nope") is None
    assert parse_time(None) is None
    assert parse_time("") is None


def test_lang_tags() -> None:
    assert to_lang_tag("English") == "en"
    assert to_lang_tag("en-US") == "en-US"
    assert to_lang_tag("Klingon") == "und"
    assert to_lang_tag(None) == "und"


def test_slug_ids() -> None:
    assert slugify("Ryan Gosling") == "ryan-gosling"
    assert slugify("Beyoncé") == "beyonce"
    assert assign_agent_ids(["A B", "C D", "A B", "A-B"]) == {
        "A B": "a-b",
        "C D": "c-d",
        "A-B": "a-b-2",
    }


def test_ass_to_ttml_structure(ass_doc: ass.Document) -> None:
    out = TtmlConverter().ass_to_ttml(ass_doc, Metadata(title="Demo", language="en"))
    assert out.startswith('<?xml version="1.0" encoding="UTF-8"?>\n')
    assert 'xml:lang="en"' in out
    assert "<ttm:title>Demo</ttm:title>" in out
    assert 'xml:id="singer-a"' in out
    assert 'itunes:song-part="Verse"' in out
    assert 'itunes:song-part="Chorus"' in out
    assert 'itunes:song-part="Instrumental" />' in out
    assert "<span" in out  # karaoke line became beat-by-beat


def test_overlapping_background_vocal_nests_with_timing(
    ass_doc: ass.Document,
) -> None:
    background = ass.Dialogue()
    background.start = timedelta(seconds=11.0)
    background.end = timedelta(seconds=13.0)
    background.style = "Default"
    background.name = "Singer A"
    background.effect = "Apple:Background"
    background.text = "Echo"
    ass_doc.events.append(background)

    out = TtmlConverter().ass_to_ttml(ass_doc, Metadata(title="Demo"))
    root = ET.fromstring(out)
    ns = {
        "tt": "http://www.w3.org/ns/ttml",
        "ttm": "http://www.w3.org/ns/ttml#metadata",
    }
    parent = next(
        element
        for element in root.findall(".//tt:p", ns)
        if "".join(element.itertext()).startswith("City of stars")
    )
    bg = parent.find('.//tt:span[@ttm:role="x-bg"]', ns)
    assert bg is not None
    timed_text = bg.find("tt:span", ns)
    assert timed_text is not None
    assert timed_text.attrib == {"begin": "00:11.000", "end": "00:13.000"}
    assert parent.attrib["end"] == "00:13.000"


def test_background_karaoke_keeps_word_timing_inside_x_bg(
    ass_doc: ass.Document,
) -> None:
    background = ass.Dialogue()
    background.start = timedelta(seconds=11.5)
    background.end = timedelta(seconds=12.0)
    background.style = "Default"
    background.name = "Singer A"
    background.effect = "Apple:Background"
    background.text = r"{\k50}Echo{\k50} again"
    ass_doc.events.append(background)

    out = TtmlConverter().ass_to_ttml(ass_doc, Metadata(title="Demo"))
    root = ET.fromstring(out)
    ns = {
        "tt": "http://www.w3.org/ns/ttml",
        "ttm": "http://www.w3.org/ns/ttml#metadata",
    }
    parent = next(
        element
        for element in root.findall(".//tt:p", ns)
        if "".join(element.itertext()).startswith("City of stars")
    )
    bg = parent.find('.//tt:span[@ttm:role="x-bg"]', ns)
    assert bg is not None
    words = bg.findall("tt:span", ns)
    assert [word.attrib for word in words] == [
        {"begin": "00:11.500", "end": "00:12.000"},
        {"begin": "00:12.000", "end": "00:12.500"},
    ]
    assert parent.attrib["end"] == "00:12.500"


def test_solo_default_fills_blanks(ass_doc: ass.Document) -> None:
    for event in ass_doc.events:
        if type(event).__name__ == "Dialogue":
            event.name = "" if event.text == "City of stars" else "Solo"
    out = TtmlConverter().ass_to_ttml(ass_doc, Metadata(title="Demo"))
    assert out.count('ttm:agent="solo"') == 2


def test_parse_ttml_round_trip(ass_doc: ass.Document) -> None:
    converter = TtmlConverter(duration=200.0)
    text = converter.ass_to_ttml(ass_doc, Metadata(title="Demo", language="en"))
    parsed, duration = converter.parse_ttml(text)
    assert parsed.metadata.title == "Demo"
    assert parsed.metadata.language == "en"
    assert duration == 200.0
    assert [line.text for line in parsed.lyrics] == [
        "City of stars",
        "Whoa yeah",
        "",
    ]
    assert parsed.lyrics[0].actor == "Singer A"
    assert parsed.lyrics[2].style == "Instrumental"


def test_parse_ttml_rejects_garbage() -> None:
    with pytest.raises(ValueError, match="invalid TTML"):
        TtmlConverter().parse_ttml("not xml at all <")
