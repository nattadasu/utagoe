"""Autofix ASS files for UGL- lint issues.

Deterministic, idempotent normalizers run per Dialogue line for issues the
linter actually reported (so ``Lint:Skip`` / ``Lint:Disable`` / global
``disabled_rules`` are respected automatically). Text edits are tag-aware:
``{...}`` override blocks are never mangled — karaoke variants are
normalized to bare ``{\\kN}`` and all other blocks are dropped.

Fixable: 101-103, 201-205, 301-304, 306, 401, 404, 501, 502, 601, 602,
701-703 (empty only), 801-803, 805 (canonical Effect casing).
Needs a human: 000 (unparseable), 305 (split events), 307 (reword),
310 (retime karaoke), 311 (unmix file), 312 (fix ruby), 402 (decensor),
403 (harakah), 405 (expand repeats), 703 placeholder (write lyrics),
804 (add title).
"""

from __future__ import annotations

import datetime
import re
from collections.abc import Callable
from contextlib import suppress
from typing import NamedTuple

import ass

from utagoe.ass_meta import canonical_effect_token, dialogues
from utagoe.lint.codes import BRAND_LOWER_START, normalize_code
from utagoe.lint.linter import LintIssue, UtagoeLinter, strip_ass_tags

#: ``{...}`` splitter that keeps the blocks (odd items are tags).
_SEG_RE = re.compile(r"(\{[^{}]*\})")

#: Karaoke variant normalizer (``\K``, ``\kf``, ``\ko``, ``\kt`` → ``\k``).
_KARAOKE_VARIANT_RE = re.compile(r"\{\\[kK][a-z]*(\d+(?:\.\d+)?)\}")

_SMART_MAP = str.maketrans(
    {
        "“": '"',
        "”": '"',
        "„": '"',
        "‟": '"',
        "″": '"',
        "‴": '"',
        "‘": "'",
        "’": "'",
        "‚": "'",
        "‛": "'",
        "′": "'",
        "‵": "'",
        "‶": '"',
        "‷": "'",
    }
)

_NUMBER_MAP = {
    "eleven": "11",
    "twelve": "12",
    "thirteen": "13",
    "fourteen": "14",
    "fifteen": "15",
    "sixteen": "16",
    "seventeen": "17",
    "eighteen": "18",
    "nineteen": "19",
    "twenty": "20",
    "thirty": "30",
    "forty": "40",
    "fifty": "50",
    "sixty": "60",
    "seventy": "70",
    "eighty": "80",
    "ninety": "90",
    "hundred": "100",
    "thousand": "1000",
    "million": "1000000",
}
_NUMBER_RE = re.compile(
    r"\b(" + "|".join(sorted(_NUMBER_MAP, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)

_STRUCTURE_RE = re.compile(
    r"\((Verse|Chorus|Bridge|Intro|Outro|Hook|Pre-Chorus)[\s\-][^)]*\)",
    re.IGNORECASE,
)
_SFX_RE = re.compile(r"\*[^*]+\*")
_SPEECH_COMMA_RE = re.compile(r'([^,\s])\s*("[A-Z])')
_SPEECH_CAPITAL_RE = re.compile(r'"([a-z])')
_ALL_CAPS_WORD_RE = re.compile(r"[A-Za-z][A-Za-z']*")


#: Pass cap (fixes cascade, e.g. lowercase then capitalize).
_MAX_PASSES = 3

#: Zero-duration fallback length.
_ZERO_FALLBACK_SECONDS = 1.0


class FixStats(NamedTuple):
    """What ``fix_document`` changed (counts are approximate)."""

    lines_changed: int
    issues_fixed: int
    issues_remaining: int
    remaining_codes: tuple[str, ...]


def _segments(raw: str) -> list[tuple[bool, str]]:
    """Split raw text into ``(is_tag, chunk)`` pairs (``\\N`` stays text)."""
    parts = _SEG_RE.split(raw)
    return [(i % 2 == 1, part) for i, part in enumerate(parts) if part]


def _join(segments: list[tuple[bool, str]]) -> str:
    return "".join(chunk for _, chunk in segments)


def _map_text(raw: str, func: Callable[[str], str]) -> str:
    """Apply ``func(chunk)`` to every non-tag segment."""
    return _join(
        [(tag, func(chunk) if not tag else chunk) for tag, chunk in _segments(raw)]
    )


def _strip_all_caps(word: str, allowed: set[str]) -> str:
    def _fix(match: re.Match[str]) -> str:
        token = match.group()
        core = re.sub(r"^[^A-Za-z]+|[^A-Za-z]+$", "", token)
        alpha = [c for c in core if c.isalpha()]
        if len(alpha) >= 2 and all(c.isupper() for c in alpha) and core not in allowed:
            return token.replace(core, core.lower())
        return token

    return _ALL_CAPS_WORD_RE.sub(_fix, word)


def fix_text_for_codes(raw: str, codes: set[str], allowed_uppers: set[str]) -> str:
    """Apply idempotent text normalizers for the given flagged codes."""
    text = raw
    if "UGL-306" in codes:
        text = _KARAOKE_VARIANT_RE.sub(r"{\\k\1}", text)
        text = re.sub(
            r"\{[^{}]*\}",
            lambda m: m.group() if m.group().startswith("{\\k") else "",
            text,
        )
    if "UGL-303" in codes:
        text = _map_text(text, lambda chunk: chunk.translate(_SMART_MAP))
    if "UGL-304" in codes:
        text = _map_text(text, lambda chunk: chunk.replace("...", "…"))
    if "UGL-203" in codes:
        text = _map_text(
            text,
            lambda chunk: re.sub(
                r"([!?])[!?.]+", r"\1", re.sub(r"(?<!\.)\.\.(?!\.)", ".", chunk)
            ),
        )
    if "UGL-301" in codes:
        text = _map_text(text, lambda chunk: re.sub(r" {2,}", " ", chunk))
    if "UGL-204" in codes:
        text = _map_text(text, lambda chunk: re.sub(r" +([,.!?;:])", r"\1", chunk))
    if "UGL-205" in codes:
        text = _map_text(
            text, lambda chunk: re.sub(r"([,.!?;:])([A-Za-z])", r"\1 \2", chunk)
        )
    if "UGL-302" in codes:
        segs = _segments(text)
        first = next((i for i, (tag, _) in enumerate(segs) if not tag), None)
        last = next((i for i in range(len(segs) - 1, -1, -1) if not segs[i][0]), None)
        if first is not None:
            segs[first] = (False, segs[first][1].lstrip(" "))
        if last is not None:
            segs[last] = (False, segs[last][1].rstrip(" "))
        text = _join(segs)
    if "UGL-201" in codes:
        segs = _segments(text)
        for i in range(len(segs) - 1, -1, -1):
            if segs[i][0]:
                continue
            segs[i] = (False, re.sub(r"[,、]+$", "", segs[i][1].rstrip(" ")))
            break
        text = _join(segs)
    if "UGL-202" in codes:
        segs = _segments(text)
        for i in range(len(segs) - 1, -1, -1):
            if segs[i][0]:
                continue
            chunk = segs[i][1].rstrip(" ")
            if not re.search(r"[A-Z]\.$", chunk):
                chunk = re.sub(r"[.。]+$", "", chunk)
            segs[i] = (False, chunk)
            break
        text = _join(segs)
    if "UGL-401" in codes:
        text = _map_text(text, lambda chunk: chunk.replace("[", "").replace("]", ""))
    if "UGL-404" in codes:
        text = _map_text(
            text,
            lambda chunk: _NUMBER_RE.sub(
                lambda m: _NUMBER_MAP[m.group().lower()], chunk
            ),
        )
    if "UGL-501" in codes:
        text = _map_text(text, lambda chunk: _STRUCTURE_RE.sub("", chunk))
    if "UGL-502" in codes:
        text = _map_text(text, lambda chunk: _SFX_RE.sub("", chunk))
    if "UGL-601" in codes:
        text = _map_text(text, lambda chunk: _SPEECH_COMMA_RE.sub(r"\1, \2", chunk))
    if "UGL-602" in codes:
        text = _map_text(
            text,
            lambda chunk: _SPEECH_CAPITAL_RE.sub(
                lambda m: '"' + m.group(1).upper(), chunk
            ),
        )
    if "UGL-102" in codes:
        text = _map_text(text, lambda chunk: _strip_all_caps(chunk, allowed_uppers))
    if "UGL-103" in codes:
        text = _lowercase_after_first(text, allowed_uppers)
    if "UGL-101" in codes:
        text = _capitalize_first(text)
    return text


def _capitalize_first(raw: str) -> str:
    plain = strip_ass_tags(raw)
    if any(plain.startswith(p) for p in BRAND_LOWER_START):
        return raw
    segs = _segments(raw)
    for i, (tag, chunk) in enumerate(segs):
        if tag:
            continue
        match = re.search(r"[A-Za-z]", chunk)
        if match:
            idx = match.start()
            segs[i] = (False, chunk[:idx] + chunk[idx].upper() + chunk[idx + 1 :])
            break
    return _join(segs)


def _lowercase_after_first(raw: str, allowed: set[str]) -> str:
    segs = _segments(raw)
    seen_first = False

    def _fix(chunk: str) -> str:
        nonlocal seen_first
        parts = re.split(r"(\s+)", chunk)
        out: list[str] = []
        for part in parts:
            if not part or re.fullmatch(r"\s+", part):
                out.append(part)
                continue
            if not seen_first and re.search(r"[A-Za-z]", part):
                seen_first = True
                out.append(part)
                continue
            core = re.sub(r"^[^A-Za-z]+|[^A-Za-z]+$", "", part)
            if core and core not in allowed:
                out.append(part.replace(core, core.lower()))
            else:
                out.append(part)
        return "".join(out)

    return _join([(tag, _fix(chunk) if not tag else chunk) for tag, chunk in segs])


def _fix_effect_tokens(effect: str | None) -> str:
    """Drop unknown Effect tokens, normalize known ones to canonical casing."""
    kept: list[str] = []
    for token in (effect or "").split():
        low = token.lower()
        if low == "lint:skip":
            kept.append("Lint:Skip")
        elif low.startswith("lint:skip:"):
            payload = token[len("lint:skip:") :]
            parts = [p for p in re.split(r"[,]+", payload) if p]
            if parts and all(normalize_code(p) is not None for p in parts):
                kept.append(f"Lint:Skip:{payload}")
        else:
            canonical = canonical_effect_token(token)
            if canonical is not None:
                kept.append(canonical)
        # Unknown tokens (incl. invalid Lint:Skip) are dropped.
    return " ".join(kept)


def _lint_issues(
    doc: ass.Document,
    *,
    disabled: set[str],
    allowed: set[str],
    max_line_length: int,
) -> tuple[list[LintIssue], int]:
    """Run the linter, folding discovered inline config back into state.

    Returns the issues plus the effective max line length (inline
    ``MaxLineLength`` may override the passed value).
    """
    linter = UtagoeLinter(
        doc,
        disabled_global=disabled,
        allowed_uppers_global=allowed,
        max_line_length=max_line_length,
    )
    errors, warnings = linter.lint()
    allowed.update(linter.allowed_uppers)
    return [*errors, *warnings], linter.max_line_length


def fix_document(
    doc: ass.Document,
    *,
    disabled_global: set[str] | None = None,
    allowed_uppers_global: set[str] | None = None,
    max_line_length: int = 80,
) -> FixStats:
    """Autofix flagged, fixable UGL- issues in place; return stats."""
    allowed = set(allowed_uppers_global or set())
    disabled = set(disabled_global or set())
    max_len = max_line_length

    all_issues, max_len = _lint_issues(
        doc, disabled=disabled, allowed=allowed, max_line_length=max_len
    )
    before = len(all_issues)
    changed: set[int] = set()

    for _ in range(_MAX_PASSES):
        issues, max_len = _lint_issues(
            doc, disabled=disabled, allowed=allowed, max_line_length=max_len
        )
        issues = [i for i in issues if i.line > 0]
        if not issues:
            break
        by_line: dict[int, set[str]] = {}
        contexts: dict[tuple[int, str], str] = {}
        for issue in issues:
            by_line.setdefault(issue.line, set()).add(issue.code)
            contexts[(issue.line, issue.code)] = issue.context
        events = dialogues(doc)
        progressed = False

        # Structural fixes first (order, duration, removal, style, effect).
        if any("UGL-701" in codes for codes in by_line.values()):
            ordered = sorted(events, key=lambda d: d.start)
            if [id(d) for d in ordered] != [id(d) for d in events]:
                slots = iter(ordered)
                doc.events = [
                    next(slots) if type(e).__name__ == "Dialogue" else e
                    for e in doc.events
                ]
                progressed = True
                continue  # ordinals shifted; re-lint next pass

        drop_ids: set[int] = set()
        for ordinal, codes in by_line.items():
            if ordinal < 1 or ordinal > len(events):
                continue
            event = events[ordinal - 1]
            if "UGL-702" in codes:
                with suppress(AttributeError, TypeError, ValueError):
                    start = event.start.total_seconds()
                    event.end = datetime.timedelta(
                        seconds=start + _ZERO_FALLBACK_SECONDS
                    )
                    changed.add(id(event))
                    progressed = True
            if "UGL-703" in codes and contexts.get((ordinal, "UGL-703")) == "":
                drop_ids.add(id(event))
            if "UGL-801" in codes:
                event.style = "Default"
                changed.add(id(event))
                progressed = True
            if (
                "UGL-803" in codes
                and (event.style or "").strip().lower() == "instrumental"
            ):
                event.style = "Default"
                changed.add(id(event))
                progressed = True
            if codes & {"UGL-802", "UGL-805"}:
                event.effect = _fix_effect_tokens(event.effect)
                changed.add(id(event))
                progressed = True
        if drop_ids:
            doc.events = [e for e in doc.events if id(e) not in drop_ids]
            changed.update(drop_ids)
            progressed = True
            continue  # ordinals shifted; re-lint next pass

        # Text fixes.
        events = dialogues(doc)
        for ordinal, codes in by_line.items():
            if ordinal < 1 or ordinal > len(events):
                continue
            event = events[ordinal - 1]
            old = event.text or ""
            new = fix_text_for_codes(old, codes, allowed)
            # Collapse fallout from deletions (501/502 leave gaps).
            if codes & {"UGL-501", "UGL-502"}:
                new = _map_text(new, lambda chunk: re.sub(r" {2,}", " ", chunk))
                new = new.strip(" ")
            if new != old:
                event.text = new
                changed.add(id(event))
                progressed = True
        if not progressed:
            break

    final_issues, _ = _lint_issues(
        doc, disabled=disabled, allowed=allowed, max_line_length=max_len
    )
    return FixStats(
        lines_changed=len(changed),
        issues_fixed=max(0, before - len(final_issues)),
        issues_remaining=len(final_issues),
        remaining_codes=tuple(sorted({i.code for i in final_issues})),
    )
