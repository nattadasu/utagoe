"""Tests for section styles."""

from utagoe.styles import (
    ALL_SECTION_STYLES,
    DEFAULT_SECTION,
    DEFAULT_STYLE_NAME,
    SectionStyle,
    resolve_style,
)


def test_section_set_matches_spec() -> None:
    assert [s.value for s in ALL_SECTION_STYLES] == [
        "Verse",
        "Chorus",
        "PreChorus",
        "Hook",
        "Bridge",
        "Intro",
        "Outro",
        "Refrain",
        "Instrumental",
    ]
    assert DEFAULT_SECTION is SectionStyle.VERSE
    assert DEFAULT_STYLE_NAME == "Default"


def test_resolve_style_aliases() -> None:
    assert resolve_style(None) is SectionStyle.VERSE
    assert resolve_style("") is SectionStyle.VERSE
    assert resolve_style("Default") is SectionStyle.VERSE
    assert resolve_style("default") is SectionStyle.VERSE
    assert resolve_style("pre-chorus") is SectionStyle.PRECHORUS
    assert resolve_style("pre_chorus") is SectionStyle.PRECHORUS
    assert resolve_style("HOOK") is SectionStyle.HOOK
    assert resolve_style("Refrain") is SectionStyle.REFRAIN


def test_resolve_style_unknown_falls_back_to_verse() -> None:
    assert resolve_style("AdLib") is SectionStyle.VERSE
    assert resolve_style("  ") is SectionStyle.VERSE
