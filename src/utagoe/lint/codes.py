"""UGL- lint codes.

Rule set building on ``lint_lyrics.py`` from nattadasu's lyrics-collection
(a curated collection of timed ASS lyrics), which follows the Musixmatch
contribution guidelines (its ``MX…`` labels are renamed here to ``UGL-…``),
plus utagoe timing, karaoke, and project-convention extensions.
"""

from __future__ import annotations

import re
from typing import NamedTuple


class RuleDef(NamedTuple):
    """Static definition for one lint rule."""

    code: str
    message: str
    level: str  # "error" or "warning"
    category: str
    slug: str


# Compact table: (code, level, category, message, slug).
_RULES: tuple[tuple[str, str, str, str, str], ...] = (
    ("UGL-000", "error", "Parse Errors", "Failed to parse ASS file", "parse-error"),
    (
        "UGL-101",
        "error",
        "Capitalization",
        "First letter must be capitalized",
        "first-capital",
    ),
    (
        "UGL-102",
        "error",
        "Capitalization",
        "Don't use all caps for emphasis",
        "all-caps",
    ),
    (
        "UGL-103",
        "error",
        "Capitalization",
        "Don't capitalize every word (title case)",
        "title-case",
    ),
    (
        "UGL-201",
        "error",
        "Punctuation",
        "Don't end lines with commas",
        "trailing-comma",
    ),
    (
        "UGL-202",
        "error",
        "Punctuation",
        "Don't end lines with periods (unless acronym or ellipsis)",
        "trailing-period",
    ),
    (
        "UGL-203",
        "error",
        "Punctuation",
        "Don't use multiple punctuation marks",
        "multiple-punctuation",
    ),
    (
        "UGL-204",
        "error",
        "Punctuation",
        "Remove space before punctuation",
        "space-before-punctuation",
    ),
    (
        "UGL-205",
        "error",
        "Punctuation",
        "Add space after punctuation",
        "space-after-punctuation",
    ),
    (
        "UGL-301",
        "error",
        "Formatting & Line Breaks",
        "Remove multiple consecutive spaces",
        "double-space",
    ),
    (
        "UGL-302",
        "error",
        "Formatting & Line Breaks",
        "Remove leading/trailing spaces",
        "edge-space",
    ),
    (
        "UGL-303",
        "error",
        "Formatting & Line Breaks",
        'Use straight quotes (") instead of smart quotes',
        "smart-quotes",
    ),
    (
        "UGL-304",
        "warning",
        "Formatting & Line Breaks",
        "Use Unicode ellipsis (…) instead of three dots (...)",
        "ellipsis",
    ),
    (
        "UGL-305",
        "warning",
        "Formatting & Line Breaks",
        "Consider splitting multi-line lyrics into separate events",
        "multiline",
    ),
    (
        "UGL-306",
        "error",
        "Formatting & Line Breaks",
        "Don't use ASS override tags; use bare {\\kN} for karaoke",
        "karaoke-tag",
    ),
    (
        "UGL-307",
        "warning",
        "Formatting & Line Breaks",
        "Line length exceeds configured maximum",
        "line-length",
    ),
    (
        "UGL-310",
        "error",
        "Formatting & Line Breaks",
        "Karaoke timing does not match event duration",
        "karaoke-duration",
    ),
    (
        "UGL-311",
        "error",
        "Formatting & Line Breaks",
        "Mixed karaoke and plain lines in one file",
        "mixed-karaoke",
    ),
    (
        "UGL-312",
        "error",
        "Formatting & Line Breaks",
        "Malformed furigana (ruby) markup",
        "bad-ruby",
    ),
    (
        "UGL-401",
        "error",
        "Content & Style",
        "Don't use square brackets [ ] in lyrics",
        "brackets",
    ),
    (
        "UGL-402",
        "error",
        "Content & Style",
        "Don't censor with asterisks. Use hyphen if audio is censored (e.g., 'f-')",
        "censoring",
    ),
    (
        "UGL-403",
        "warning",
        "Content & Style",
        "Excessive Arabic harakah/vowels used. Consider removing them",
        "arabic-vowels",
    ),
    (
        "UGL-404",
        "error",
        "Content & Style",
        "Write numbers over 10 numerically, not as words",
        "number-words",
    ),
    (
        "UGL-405",
        "error",
        "Content & Style",
        "Don't use multipliers like (x5). Transcribe repetitions fully",
        "multiplier",
    ),
    (
        "UGL-501",
        "error",
        "Non-Vocal Content",
        "Don't include structure labels like (Verse - Artist)",
        "structure-label",
    ),
    (
        "UGL-502",
        "error",
        "Non-Vocal Content",
        "Don't include sound effect descriptions like *dial tone*",
        "sound-effect",
    ),
    (
        "UGL-601",
        "warning",
        "Direct Speech",
        "Direct speech should follow a comma: 'text, \"Speech\"'",
        "speech-comma",
    ),
    (
        "UGL-602",
        "error",
        "Direct Speech",
        "Direct speech must start with capital letter",
        "speech-capital",
    ),
    # Timing & structure (overlap is legal in ASS/TTML/Lyricsfile: no code).
    (
        "UGL-701",
        "error",
        "Timing & Structure",
        "Events are out of chronological order",
        "out-of-order",
    ),
    (
        "UGL-702",
        "error",
        "Timing & Structure",
        "Event has zero or negative duration",
        "zero-duration",
    ),
    (
        "UGL-703",
        "error",
        "Timing & Structure",
        "Empty lyric or unfilled placeholder",
        "empty-lyric",
    ),
    (
        "UGL-704",
        "warning",
        "Timing & Structure",
        "Slow line for its duration (possible unmarked break)",
        "slow-line",
    ),
    (
        "UGL-705",
        "error",
        "Timing & Structure",
        "Line spans an instrumental-length gap (mark it Instrumental)",
        "unmarked-instrumental",
    ),
    (
        "UGL-801",
        "warning",
        "Project Conventions",
        "Unknown section style",
        "unknown-style",
    ),
    (
        "UGL-802",
        "warning",
        "Project Conventions",
        "Unknown Effect token",
        "unknown-effect",
    ),
    (
        "UGL-803",
        "warning",
        "Project Conventions",
        "Instrumental lines must be empty",
        "instrumental-text",
    ),
    (
        "UGL-804",
        "warning",
        "Project Conventions",
        "Missing Title metadata",
        "missing-title",
    ),
    (
        "UGL-805",
        "warning",
        "Project Conventions",
        "Effect token should use canonical casing (Break, Apple:Background)",
        "effect-casing",
    ),
)

CODES: dict[str, RuleDef] = {
    code: RuleDef(code, message, level, category, slug)
    for code, level, category, message, slug in _RULES
}

_SLUG_TO_CODE: dict[str, str] = {rule.slug: code for code, rule in CODES.items()}

_CODE_RE = re.compile(r"^(?:UGL|MX)-?(\d{3})$", re.IGNORECASE)

#: Brand names that must stay lowercase at line start (an exception to UGL-101).
BRAND_LOWER_START = ("iPhone", "iPad", "eBay")


def normalize_code(raw: str) -> str | None:
    """Normalize a code, legacy alias, or slug to canonical ``UGL-XXX``.

    Accepts ``UGL-101``/``UGL101`` (any case), legacy ``MX101``/``MX-101``,
    and kebab-case slugs (``all-caps``). Returns
    ``*`` for ``all``/``*`` (disable everything), else ``None`` when unknown.
    """
    text = raw.strip()
    if not text:
        return None
    if text in ("*", "all"):
        return "*"
    slug = text.lower()
    if slug in _SLUG_TO_CODE:
        return _SLUG_TO_CODE[slug]
    match = _CODE_RE.match(text)
    if not match:
        return None
    candidate = f"UGL-{match.group(1)}"
    return candidate if candidate in CODES else None


def split_code_list(text: str) -> list[str]:
    """Split a space/comma-delimited code list into canonical codes.

    Unknown tokens are ignored (callers may warn via UGL-802 separately).
    ``*``/``all``/empty handling is left to the caller: an empty *result*
    from empty *input* means "all rules".
    """
    parts = re.split(r"[\s,]+", text.strip())
    codes: list[str] = []
    for part in parts:
        if not part:
            continue
        code = normalize_code(part)
        if code is not None and code not in codes:
            codes.append(code)
    return codes
