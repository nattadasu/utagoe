"""Section styles shared by init/convert/lint.

The ASS template always contains a ``Default`` style (required by Aegisub)
plus one style per lyric section. A dialogue left on ``Default`` is
auto-resolved to :attr:`DEFAULT_SECTION` (``Verse``) by the CLI, so plain
imports keep working while section-aware exports (Apple Music TTML,
Musixmatch) can rely on explicit styles.
"""

from __future__ import annotations

from enum import Enum


class SectionStyle(str, Enum):
    """Lyric section styles recognised by utagoe."""

    VERSE = "Verse"
    CHORUS = "Chorus"
    PRECHORUS = "PreChorus"
    HOOK = "Hook"  # Musixmatch section
    BRIDGE = "Bridge"
    INTRO = "Intro"
    OUTRO = "Outro"
    REFRAIN = "Refrain"  # Apple Music section
    INSTRUMENTAL = "Instrumental"  # gap/break, maps to TTML/MM instrumental


#: Style used when a dialogue does not declare a section.
DEFAULT_SECTION = SectionStyle.VERSE

#: Aegisub style name that autoresolves to :data:`DEFAULT_SECTION`.
DEFAULT_STYLE_NAME = "Default"

#: All section styles written into an initialized ASS file (in order).
ALL_SECTION_STYLES: tuple[SectionStyle, ...] = tuple(SectionStyle)

_ALIASES: dict[str, SectionStyle] = {
    "default": SectionStyle.VERSE,
    "pre-chorus": SectionStyle.PRECHORUS,
    "pre_chorus": SectionStyle.PRECHORUS,
}
_ALIASES.update({style.value.lower(): style for style in SectionStyle})


def resolve_style(name: str | None) -> SectionStyle:
    """Resolve an ASS style name to its canonical section (default ``Verse``)."""
    if not name:
        return DEFAULT_SECTION
    return _ALIASES.get(name.strip().lower(), DEFAULT_SECTION)
