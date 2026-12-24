"""Tests for the shared metadata table."""

from utagoe.ass_builder import create_document
from utagoe.ass_meta import META_ACTOR, META_FIELDS, META_KEYS, read_metadata
from utagoe.lyrics import Metadata


def test_table_covers_all_metadata_fields() -> None:
    fields = {field for _, field in META_FIELDS}
    assert fields == {
        "title",
        "artist",
        "album",
        "author",
        "lyricist",
        "created_by",
        "length",
        "language",
        "tool",
        "musicbrainz_recording",
        "musicbrainz_work",
        "musicbrainz_release",
        "musicbrainz_artists",
        "acoustid_fingerprint",
        "asin",
        "isrc",
    }
    assert dict(META_FIELDS) == META_KEYS


def test_writer_reader_round_trip_through_table() -> None:
    metadata = Metadata(
        title="T",
        artist="A",
        album="Al",
        author="Au",
        lyricist="L",
        created_by="B",
        length="3:33",
        language="en",
        tool="SomeTool",
        musicbrainz_recording="f43b56df-4b6b-46f1-be65-b8e06b04b74e",
        musicbrainz_work="11111111-2222-3333-4444-555555555555",
        musicbrainz_release="6c1d3de1-637d-472f-ab6f-7fc6d0b01116",
        musicbrainz_artists=(
            "c5fb9677-b013-4cd7-b89b-bb6e73ad851b cccccccc-cccc-cccc-cccc-cccccccccccc"
        ),
        acoustid_fingerprint="fp-1",
        asin="asin-1",
        isrc="isrc-1",
    )
    doc = create_document("", 10.0, metadata)
    keys = [
        event.effect
        for event in doc.events
        if type(event).__name__ == "Comment" and event.name == META_ACTOR
    ]
    assert keys == [key for key, _ in META_FIELDS if key != "Tool"]
    assert read_metadata(doc).language == "en"
    assert (
        read_metadata(doc).musicbrainz_recording
        == "f43b56df-4b6b-46f1-be65-b8e06b04b74e"
    )
    assert read_metadata(doc).musicbrainz_artists == (
        "c5fb9677-b013-4cd7-b89b-bb6e73ad851b cccccccc-cccc-cccc-cccc-cccccccccccc"
    )
