"""Tests for ASS-side metadata conventions."""

import datetime

import ass

from utagoe.ass_meta import (
    BG_TOKEN,
    BREAK_TOKEN,
    META_ACTOR,
    canonical_effect_token,
    effect_tokens,
    parse_garbage_duration,
    parse_script_info,
    read_garbage_keyframes,
    read_metadata,
)


def meta_comment(key: str, value: str) -> ass.Comment:
    comment = ass.Comment()
    comment.start = datetime.timedelta(seconds=0)
    comment.end = datetime.timedelta(seconds=0.09)
    comment.style = "Default"
    comment.name = META_ACTOR
    comment.effect = key
    comment.text = value
    return comment


def test_read_new_scheme_comments() -> None:
    doc = ass.Document()
    doc.events.append(meta_comment("Title", "Song"))
    doc.events.append(meta_comment("Language", "en"))
    metadata = read_metadata(doc)
    assert metadata.title == "Song"
    assert metadata.language == "en"
    assert metadata.artist == ""


def test_script_info_title_and_by_fallback() -> None:
    doc = ass.Document()
    doc.info["Title"] = "Header Title"
    doc.info["Script Updated By"] = "Updater"
    metadata = read_metadata(doc)
    assert (metadata.title, metadata.created_by) == ("Header Title", "Updater")


def test_comments_override_headers() -> None:
    doc = ass.Document()
    doc.info["Title"] = "Header"
    doc.events.append(meta_comment("Title", "Comment Wins"))
    assert read_metadata(doc).title == "Comment Wins"


def test_dialogue_tag_metadata_ignored() -> None:
    doc = ass.Document()
    dialogue = ass.Dialogue()
    dialogue.start = datetime.timedelta(seconds=1)
    dialogue.end = datetime.timedelta(seconds=2)
    dialogue.effect = "tag"
    dialogue.text = "Ignored Title"
    doc.events.append(dialogue)
    assert read_metadata(doc).title == ""


def test_parse_script_info_headers() -> None:
    headers = parse_script_info(
        {
            "Title": "T",
            "Original Timing": "Timer",
            "!": ["a", "b"],
        }
    )
    assert (headers.title, headers.original_timing, headers.extra) == (
        "T",
        "Timer",
        ("a", "b"),
    )


def test_effect_tokens() -> None:
    assert effect_tokens("Break Apple:Background") == ["Break", "Apple:Background"]
    assert effect_tokens("") == []
    assert effect_tokens(None) == []
    assert BG_TOKEN == "Apple:Background"
    assert BREAK_TOKEN == "Break"


def test_canonical_effect_token() -> None:
    assert canonical_effect_token("Break") == "Break"
    assert canonical_effect_token("break") == "Break"
    assert canonical_effect_token("BREAK") == "Break"
    assert canonical_effect_token("Apple:Background") == "Apple:Background"
    assert canonical_effect_token("APPLE:BG") == "Apple:Background"
    assert canonical_effect_token("apple:bg") == "Apple:Background"
    assert canonical_effect_token("Lint:Skip") == "Lint:Skip"
    assert canonical_effect_token("lint:skip:UGL-101") == "Lint:Skip:UGL-101"
    assert canonical_effect_token("FROBNICATE") is None


def test_garbage_keyframes() -> None:
    assert (
        read_garbage_keyframes({"Keyframes File": "song.keyframes.txt"})
        == "song.keyframes.txt"
    )
    assert read_garbage_keyframes({"Keyframes File": "  "}) is None
    assert read_garbage_keyframes({}) is None
    assert read_garbage_keyframes(None) is None


def test_garbage_duration() -> None:
    assert (
        parse_garbage_duration({"Video File": "?dummy:100.000000:500:1280:720:0:0:0:"})
        == 5.0
    )
    assert (
        parse_garbage_duration({"Video File": "?dummy:25.000000:250:0:0:0:0:0:"})
        == 10.0
    )
    assert parse_garbage_duration(None) is None
    assert parse_garbage_duration({}) is None
    assert parse_garbage_duration({"Video File": "movie.mkv"}) is None
    assert parse_garbage_duration({"Video File": "?dummy:0:500:0:0:0:0:0:"}) is None
