"""Tests for fidelity warnings."""

import ass

from tests.conftest import make_dialogue
from utagoe.ass_builder import create_document
from utagoe.fidelity import doc_aspects, fidelity_warnings
from utagoe.lyrics import Metadata


def rich_doc() -> ass.Document:
    doc = create_document("", 10.0, Metadata(title="T"))
    doc.events.append(
        make_dialogue(1.0, 3.0, "{\\k50}明日|あした", style="Chorus", actor="Diva")
    )
    doc.events.append(make_dialogue(4.0, 5.0, "Plain"))
    return doc


def test_aspects_detect_everything() -> None:
    assert doc_aspects(rich_doc()) == {
        "timing",
        "words",
        "sections",
        "actors",
        "furigana",
    }


def test_lossless_to_lossy_warns() -> None:
    doc = rich_doc()
    warnings = fidelity_warnings(doc, "ass", "plaintext")
    assert len(warnings) == 1 and "may lose" in warnings[0]
    for aspect in ("timing", "word timing", "furigana"):
        assert aspect in warnings[0]


def test_equivalent_fidelity_stays_quiet() -> None:
    doc = rich_doc()
    assert fidelity_warnings(doc, "ass", "vtt") == []
    assert fidelity_warnings(doc, "ass", "ass") == []


def test_furigana_loss_warns_for_ttml() -> None:
    warnings = fidelity_warnings(rich_doc(), "ass", "ttml")
    assert warnings == ["converting ass to ttml may lose furigana readings"]


def test_sparse_source_warns() -> None:
    doc = create_document("", 5.0, Metadata())
    doc.events.append(make_dialogue(0.0, 0.0, "Untimed"))
    assert fidelity_warnings(doc, "plaintext", "ass") == [
        "converting plaintext to ass: no timing info, everything starts at 0:00"
    ]

    timed = create_document("", 5.0, Metadata())
    timed.events.append(make_dialogue(1.0, 2.0, "Timed but plain"))
    assert fidelity_warnings(timed, "lrc", "ttml") == [
        "converting lrc to ttml: no word timing, using line timing only"
    ]
