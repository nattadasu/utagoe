"""Tests for lyric data models."""

from utagoe.lyrics.models import LyricLine, Metadata, Syllable, language_code


def test_syllable_end_time() -> None:
    assert Syllable("la", 1.0, 0.5).end_time == 1.5


def test_merge_audio_tags_sidecar_wins() -> None:
    metadata = Metadata(title="Sidecar", artist="", album="", asin="")
    metadata.merge_audio_tags(
        {
            "title": "Audio",
            "artist": "Singer",
            "album": "",
            "musicbrainz_recording": "f43b56df-4b6b-46f1-be65-b8e06b04b74e",
            "musicbrainz_work": "11111111-2222-3333-4444-555555555555",
            "musicbrainz_release": "6c1d3de1-637d-472f-ab6f-7fc6d0b01116",
            "musicbrainz_artists": (
                "c5fb9677-b013-4cd7-b89b-bb6e73ad851b "
                "cccccccc-cccc-cccc-cccc-cccccccccccc"
            ),
            "acoustid_fingerprint": "fp-1",
            "asin": "ASIN1",
            "isrc": "ISRC1",
        }
    )
    assert (metadata.title, metadata.artist, metadata.album) == (
        "Sidecar",
        "Singer",
        "",
    )
    assert (
        metadata.musicbrainz_recording,
        metadata.musicbrainz_work,
        metadata.musicbrainz_release,
        metadata.musicbrainz_artists,
        metadata.acoustid_fingerprint,
        metadata.asin,
        metadata.isrc,
    ) == (
        "f43b56df-4b6b-46f1-be65-b8e06b04b74e",
        "11111111-2222-3333-4444-555555555555",
        "6c1d3de1-637d-472f-ab6f-7fc6d0b01116",
        ("c5fb9677-b013-4cd7-b89b-bb6e73ad851b cccccccc-cccc-cccc-cccc-cccccccccccc"),
        "fp-1",
        "ASIN1",
        "ISRC1",
    )


def test_lyric_line_defaults() -> None:
    line = LyricLine(start_time=1.0, text="Hi")
    assert line.end_time is None
    assert line.style == "Default"
    assert line.actor == ""
    assert line.syllables == []
    assert line.effect == ""


def test_language_code() -> None:
    assert language_code("English") == "en"
    assert language_code("  JAPANESE ") == "ja"
    assert language_code("en") == "en"
    assert language_code("Klingon") is None
    assert language_code("") is None
