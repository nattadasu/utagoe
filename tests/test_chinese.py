"""Tests for KRA, YRC, QRC, and KRC parsers, converters, and CLI wiring."""

from __future__ import annotations

import zlib
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tests.conftest import make_wav
from utagoe.ass_builder import build_document
from utagoe.cli import app
from utagoe.lyrics import parser_for_filename
from utagoe.lyrics.kra import KraConverter, KraParser
from utagoe.lyrics.krc import KrcConverter, KrcParser, decrypt_krc, encrypt_krc_for_test
from utagoe.lyrics.qrc import QrcConverter, QrcParser, decrypt_qrc_hex
from utagoe.lyrics.qrc_crypto import encrypt_qrc_payload, unmask_qmc_file
from utagoe.lyrics.yrc import YrcConverter, YrcParser

runner = CliRunner()

YRC_SAMPLE = (
    "[684,3420](684,551,0)Nah-(1235,428,0)Nah-(1663,282,0)Nah-"
    "(1945,397,0)Nah-(2342,304,0)Nah, (2646,395,0)Ready "
    "(3041,216,0)for (3257,223,0)my (3480,624,0)show\n"
    "[4171,3884](4171,837,0)Okay(5357,413,0)たちまち\n"
)

QRC_SAMPLE = (
    "[684,3420]Nah-(684,551)Nah-(1235,428)Nah-(1663,282)"
    "Nah-(1945,397)Nah,(2342,304) Ready(2646,395)\n"
)

KRA_SAMPLE = (
    "[00:00.684]Nah-[00:01.235]Nah-[00:02.342]Nah,"
    "[00:00.000] [00:02.646]Ready[00:04.104]\n"
)

KRC_SAMPLE = (
    "[ti:Title]\n[ar:Artist]\n[offset:0]\n"
    "[684,3420]<0,551,0>Nah-<551,428,0>Nah-<979,282,0>Nah-\n"
)


def test_suffixes_and_discovery() -> None:
    assert KraParser().suffixes == (".kra",)
    assert YrcParser().suffixes == (".yrc",)
    assert QrcParser().suffixes == (".qrc",)
    assert KrcParser().suffixes == (".krc",)
    assert isinstance(parser_for_filename("song.kra"), KraParser)
    assert isinstance(parser_for_filename("song.yrc"), YrcParser)
    assert isinstance(parser_for_filename("song.qrc"), QrcParser)
    assert isinstance(parser_for_filename("song.krc"), KrcParser)


def test_yrc_parser() -> None:
    parsed = YrcParser().parse_text(YRC_SAMPLE)
    assert len(parsed.lyrics) == 2
    first = parsed.lyrics[0]
    assert first.text == "Nah-Nah-Nah-Nah-Nah, Ready for my show"
    assert abs(first.start_time - 0.684) < 1e-9
    assert abs((first.end_time or 0) - 4.104) < 1e-9
    assert [
        (s.text, round(s.start_time, 3), round(s.duration, 3))
        for s in first.syllables[:2]
    ] == [
        ("Nah-", 0.684, 0.551),
        ("Nah-", 1.235, 0.428),
    ]
    assert parsed.lyrics[1].text == "Okayたちまち"


def test_qrc_parser() -> None:
    parsed = QrcParser().parse_text(QRC_SAMPLE)
    assert len(parsed.lyrics) == 1
    first = parsed.lyrics[0]
    assert first.text == "Nah-Nah-Nah-Nah-Nah, Ready"
    assert abs(first.start_time - 0.684) < 1e-9
    assert [(s.text, round(s.start_time, 3)) for s in first.syllables[:2]] == [
        ("Nah-", 0.684),
        ("Nah-", 1.235),
    ]


def test_qrc_xml_unwrap() -> None:
    xml = (
        '<Lyric_1 LyricType="1" LyricContent="[684,1000]Hi(684,500)there(1184,500)" />'
    )
    parsed = QrcParser().parse_text(xml)
    assert len(parsed.lyrics) == 1
    assert parsed.lyrics[0].text == "Hithere"


def test_qrc_xml_prefers_original_lyrics() -> None:
    xml = (
        '<Lyric_1 LyricType="2" LyricContent="[684,1000]translation" />'
        '<Lyric_1 LyricType="1" LyricContent="[684,1000]Hi(684,500)there(1184,500)" />'
    )
    parsed = QrcParser().parse_text(xml)
    assert len(parsed.lyrics) == 1
    assert parsed.lyrics[0].text == "Hithere"


QRC_XML = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<QrcInfos><LyricInfo LyricCount="1">'
    '<Lyric_1 LyricType="1" LyricContent="[ti:Hex]\n'
    '[684,1000]Hi(684,500)there(1184,500)" />'
    "</LyricInfo></QrcInfos>"
)


def _qrc_encrypt_xml(xml: str) -> bytes:
    """Compress + triple-DES-encrypt XML the way QQ ships it."""
    return encrypt_qrc_payload(zlib.compress(xml.encode("utf-8")))


def test_qrc_decrypt_hex_blob() -> None:
    blob = _qrc_encrypt_xml(QRC_XML).hex()
    assert decrypt_qrc_hex(blob).replace("\r", "") == QRC_XML.replace("\r", "")
    parsed = QrcParser().parse_text(blob)
    assert parsed.metadata.title == "Hex"
    assert [line.text for line in parsed.lyrics] == ["Hithere"]


def test_qrc_decrypt_local_file(tmp_path: Path) -> None:
    target = tmp_path / "song.qrc"
    target.write_bytes(b"[offset:0]\n" + _qrc_encrypt_xml(QRC_XML))
    parsed = QrcParser().parse_file(target)
    assert parsed.metadata.title == "Hex"
    assert [line.text for line in parsed.lyrics] == ["Hithere"]


def test_qrc_decrypt_qmc_cache_file(tmp_path: Path) -> None:
    target = tmp_path / "song.qm.qrc"
    masked = unmask_qmc_file(b"[offset:0]\n" + _qrc_encrypt_xml(QRC_XML))
    target.write_bytes(masked)
    parsed = QrcParser().parse_file(target)
    assert [line.text for line in parsed.lyrics] == ["Hithere"]


def test_qrc_garbage_raises_value_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="invalid qrc"):
        QrcParser().parse_text("ab12" * 32)
    garbage = tmp_path / "garbage.qrc"
    garbage.write_bytes(bytes(range(256)) * 4)
    with pytest.raises(ValueError, match="invalid qrc"):
        QrcParser().parse_file(garbage)


def test_kra_parser_folds_zero_stamps() -> None:
    parsed = KraParser().parse_text(KRA_SAMPLE)
    assert len(parsed.lyrics) == 1
    line = parsed.lyrics[0]
    assert line.text == "Nah-Nah-Nah, Ready"
    assert abs(line.start_time - 0.684) < 1e-9
    assert abs((line.end_time or 0) - 4.104) < 1e-9
    # "Nah," keeps its trailing space; duration spans the zero stamp.
    assert line.syllables[2].text == "Nah, "
    assert abs(line.syllables[2].duration - 0.304) < 1e-9
    assert line.syllables[3].text == "Ready"


def test_krc_parser_relative_offsets() -> None:
    parsed = KrcParser().parse_text(KRC_SAMPLE)
    assert parsed.metadata.title == "Title"
    assert parsed.metadata.artist == "Artist"
    assert len(parsed.lyrics) == 1
    line = parsed.lyrics[0]
    assert line.text == "Nah-Nah-Nah-"
    assert abs(line.start_time - 0.684) < 1e-9
    assert abs(line.syllables[0].start_time - 0.684) < 1e-9
    assert abs(line.syllables[1].start_time - (0.684 + 0.551)) < 1e-9


def test_krc_decrypt_round_trip(tmp_path: Path) -> None:
    text = "[ti:T]\n[1025,1000]<0,500,0>hello<500,500,0>world\n"
    blob = encrypt_krc_for_test(text)
    assert blob.startswith(b"krc1")
    assert decrypt_krc(blob).replace("\ufeff", "") == text
    target = tmp_path / "song.krc"
    target.write_bytes(blob)
    parsed = KrcParser().parse_file(target)
    assert parsed.lyrics[0].text == "helloworld"


def test_krc_offset_applied() -> None:
    parsed = KrcParser().parse_text("[offset:100]\n[1000,500]<0,500,0>hi\n")
    assert abs(parsed.lyrics[0].start_time - 1.1) < 1e-9


def test_converters_round_trip_text() -> None:
    parsed = YrcParser().parse_text(YRC_SAMPLE)
    doc = build_document(parsed.metadata, parsed.lyrics, "", 10.0)
    assert (
        YrcParser()
        .parse_text(YrcConverter().ass_to_yrc(doc, parsed.metadata))
        .lyrics[0]
        .text
        == parsed.lyrics[0].text
    )
    assert (
        QrcParser()
        .parse_text(QrcConverter().ass_to_qrc(doc, parsed.metadata))
        .lyrics[0]
        .text
        == parsed.lyrics[0].text
    )
    assert (
        KrcParser()
        .parse_text(KrcConverter().ass_to_krc(doc, parsed.metadata))
        .lyrics[0]
        .text
        == parsed.lyrics[0].text
    )
    kra_text = KraConverter().ass_to_kra(doc, parsed.metadata)
    assert KraParser().parse_text(kra_text).lyrics[0].text == parsed.lyrics[0].text


def test_cli_convert_new_formats(tmp_path: Path) -> None:
    src = tmp_path / "song.yrc"
    src.write_text(YRC_SAMPLE, encoding="utf-8")
    for target, suffix in [
        ("kra", ".kra"),
        ("yrc", ".yrc"),
        ("qrc", ".qrc"),
        ("krc", ".krc"),
        ("ass", ".ass"),
    ]:
        if target == "yrc":
            continue  # same-format guard
        result = runner.invoke(app, ["convert", str(src), "--to", target])
        assert result.exit_code == 0, (target, result.output)
        assert (tmp_path / f"song{suffix}").is_file()

    ass_path = tmp_path / "song.ass"
    for target, suffix in [
        ("kra", ".kra"),
        ("yrc", ".yrc"),
        ("qrc", ".qrc"),
        ("krc", ".krc"),
    ]:
        result = runner.invoke(
            app, ["convert", str(ass_path), "--to", target, "--force"]
        )
        assert result.exit_code == 0, (target, result.output)
        assert (tmp_path / f"song{suffix}").is_file()


def test_cli_convert_encrypted_qrc(tmp_path: Path) -> None:
    src = tmp_path / "song.qrc"
    src.write_bytes(b"[offset:0]\n" + _qrc_encrypt_xml(QRC_XML))
    result = runner.invoke(app, ["convert", str(src), "--to", "ass"])
    assert result.exit_code == 0, result.output
    content = (tmp_path / "song.ass").read_text(encoding="utf-8")
    assert "{\\k50}Hi{\\k50}there" in content


def test_init_imports_encrypted_qrc_sidecar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    music = make_wav(tmp_path / "song.wav")
    (tmp_path / "song.qrc").write_bytes(b"[offset:0]\n" + _qrc_encrypt_xml(QRC_XML))
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["init", str(music), "-o", str(tmp_path / "out.ass")])
    assert result.exit_code == 0, result.output
    content = (tmp_path / "out.ass").read_text(encoding="utf-8")
    assert "{\\k50}Hi{\\k50}there" in content
