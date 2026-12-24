"""Bidirectional ASS <-> Apple Music TTML converter.

Apple profile (restricted TTML 1.0 + extensions) supported here:

- ``body``/``div``/``p``/``span`` structure, ``itunes:song-part`` sections
- line (``p``) and word (``span``) timing, ``ttm:agent`` performers
- ``ttm:role="x-bg"`` background vocals, ``Instrumental`` sections
- UTF-8 without BOM, ``xml:lang`` required, no ``<br>``

ASS conventions used: section styles (``Default`` = Verse), ``Actor`` for
the agent, space-separated ``Effect`` tokens (``Break``,
``Apple:Background``),
``UTAGOE:META`` comments, ``{\\k}`` karaoke tags. Karaoke furigana
(``main|furigana``, ``#`` repeats) is filtered on export: other formats
have no ruby support, and it cannot be reconstructed on import.

Agent mapping: performer names become slug ids (``ryan-gosling``,
``-2``/``-3`` on collision); declarations default to ``type="person"``.
When exactly one performer exists, unattributed lines inherit them
(solo default), in both directions.
"""

from __future__ import annotations

import re
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import replace
from typing import NamedTuple
from xml.sax.saxutils import escape

import ass

from utagoe.ass_meta import (
    BG_TOKEN,
    canonical_effect_token,
    dialogues,
    effect_tokens,
)
from utagoe.lyrics.karaoke import _REPEAT_MARKS, Word, parse_karaoke
from utagoe.lyrics.models import (
    LyricLine,
    Metadata,
    ParsedLyrics,
    Syllable,
    language_code,
)
from utagoe.lyrics.parser import LyricsParser
from utagoe.styles import (
    DEFAULT_STYLE_NAME,
    SectionStyle,
    resolve_style,
)

TTML_NS = "http://www.w3.org/ns/ttml"
TTS_NS = "http://www.w3.org/ns/ttml#styling"
TTM_NS = "http://www.w3.org/ns/ttml#metadata"
ITUNES_NS = "http://itunes.apple.com/lyric-ttml-extensions"

BG_ROLE = "x-bg"

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_BCP47_RE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")


class TtmlPart(NamedTuple):
    """One flattened chunk inside a ``p`` (word or loose text)."""

    text: str
    begin: float | None
    end: float | None
    agent: str | None
    bg: bool


class TtmlBackground(NamedTuple):
    start: float
    end: float
    plain: str
    words: list[Word]


class TtmlExportLine(NamedTuple):
    start: float
    end: float
    style: str
    agent_id: str | None
    background: bool
    plain: str
    words: list[Word]


def format_time(seconds: float) -> str:
    """Format seconds as SMIL ``mm:ss.mmm``."""
    total_ms = max(0, round(seconds * 1000))
    minutes, rem = divmod(total_ms, 60000)
    secs, millis = divmod(rem, 1000)
    return f"{minutes:02d}:{secs:02d}.{millis:03d}"


def parse_time(value: str | None) -> float | None:
    """Parse SMIL ``mm:ss.mmm`` (or ``hh:mm:ss``); ``None`` when invalid.

    Bare seconds (``"17.097"``) are also accepted: lrc.red-style TTML
    omits the minutes part below one minute. A trailing SMIL ``s``/``ms``
    unit (``"14.903s"``, as emitted by lrc.red) is stripped first.
    Split from the right so ``mm:ss`` is never misread as ``hh:mm``.
    """
    if not value:
        return None
    text = value.strip()
    low = text.lower()
    scale = 1.0
    if low.endswith("ms"):
        text = text[:-2]
        scale = 0.001
    elif low.endswith("s"):
        text = text[:-1]
    parts = text.split(":")
    if len(parts) > 3:
        return None
    try:
        *head, secs = parts
        seconds = float(secs)
        minutes = int(head.pop()) if head else 0
        hours = int(head.pop()) if head else 0
        if head or seconds < 0 or minutes < 0 or hours < 0:
            return None
    except ValueError:
        return None
    return (hours * 3600 + minutes * 60 + seconds) * scale


def to_lang_tag(value: str | None) -> str:
    """Map a freeform language name to BCP47 (``und`` when unknown)."""
    if not value:
        return "und"
    if code := language_code(value):
        return code
    text = value.strip()
    if _BCP47_RE.match(text):
        return text
    return "und"


def slugify(name: str) -> str:
    """Slugify a performer name into a human-readable identifier."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return _SLUG_RE.sub("-", ascii_name.strip().lower()).strip("-") or "vocalist"


def assign_agent_ids(actors: list[str]) -> dict[str, str]:
    """Map performer names to unique slug ids (``-2``, ``-3`` on collision)."""
    ids: dict[str, str] = {}
    used: set[str] = set()
    for actor in actors:
        if actor in ids:
            continue
        base = slugify(actor)
        candidate, n = base, 2
        while candidate in used:
            candidate, n = f"{base}-{n}", n + 1
        ids[actor] = candidate
        used.add(candidate)
    return ids


def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _attr(element: ET.Element, local: str) -> str | None:
    for key, value in element.attrib.items():
        if _localname(key) == local:
            return value
    return None


def _child(element: ET.Element, local: str) -> ET.Element | None:
    for child in element:
        if _localname(child.tag) == local:
            return child
    return None


def _children(element: ET.Element, local: str) -> list[ET.Element]:
    return [child for child in element if _localname(child.tag) == local]


def _section_part(style: str | None) -> str:
    """Map an ASS style to its TTML song part (``Default`` = Verse)."""
    return str(resolve_style(style).value)


def _style_for_part(part: str | None) -> str:
    """Map a song part to an ASS style (bare Verse stays ``Default``)."""
    if not part:
        return DEFAULT_STYLE_NAME
    section = resolve_style(part)
    if section is SectionStyle.VERSE:
        return DEFAULT_STYLE_NAME
    return str(section.value)


def _clean_text_node(text: str) -> str | None:
    """Clean a TTML text node; ``None`` when it is pure pretty-print indent.

    Real spacing (word separators) is preserved; only newline indentation
    is dropped, and mid-text line wraps become a single space.
    """
    if not text.strip():
        return None if ("\n" in text or "\r" in text) else text
    text = re.sub(r"\A\s*[\r\n]\s*", "", text)
    text = re.sub(r"\s*[\r\n]\s*\Z", "", text)
    return re.sub(r"\s*[\r\n]\s*", " ", text)


def _flatten(element: ET.Element, bg: bool, out: list[TtmlPart]) -> None:
    """Flatten a ``p`` (or wrapper span) into ordered word/text chunks."""
    if element.text and (cleaned := _clean_text_node(element.text)):
        out.append(TtmlPart(cleaned, None, None, None, bg))
    for child in element:
        tag = _localname(child.tag)
        if tag == "br":
            out.append(TtmlPart(" ", None, None, None, bg))
        elif tag == "span":
            child_bg = bg or _attr(child, "role") == BG_ROLE
            begin = parse_time(_attr(child, "begin"))
            end = parse_time(_attr(child, "end"))
            nested = any(_localname(c.tag) == "span" for c in child)
            if begin is not None and end is not None and not nested:
                inner = _clean_text_node(_inner_text(child)) or ""
                if inner.strip():
                    out.append(
                        TtmlPart(inner, begin, end, _attr(child, "agent"), child_bg)
                    )
            else:
                _flatten(child, child_bg, out)
        else:
            _flatten(child, bg, out)
        if child.tail and (tail := _clean_text_node(child.tail)):
            out.append(TtmlPart(tail, None, None, None, bg))


def _inner_text(element: ET.Element) -> str:
    return "".join(element.itertext())


def _syllable(word: TtmlPart) -> Syllable:
    begin = word.begin if word.begin is not None else 0.0
    end = word.end if word.end is not None else begin
    return Syllable(word.text, begin, max(0.0, end - begin))


def _syllables_with_separators(run: list[TtmlPart]) -> list[Syllable]:
    """Build syllables, gluing following whitespace separators to each word.

    Inter-word spaces live in untimed tail chunks, which karaoke_text()
    never sees; without gluing it drops every space and plain-text recovery
    comes out concatenated (``Разбудименя``). Repeat marks keep their bare
    form so parse_karaoke() still recognizes them.
    """
    out: list[Syllable] = []
    idx = 0
    parts = list(run)
    while idx < len(parts):
        part = parts[idx]
        idx += 1
        if part.begin is None or part.end is None:
            continue
        sep = ""
        if part.text.strip() not in _REPEAT_MARKS:
            while idx < len(parts):
                chunk = parts[idx]
                if chunk.begin is not None or chunk.end is not None:
                    break
                if chunk.text.strip():
                    break
                sep += chunk.text
                idx += 1
        base = _syllable(part)
        out.append(replace(base, text=part.text + sep) if sep else base)
    return out


def _run_bounds(words: list[TtmlPart], start: float, end: float) -> tuple[float, float]:
    first = words[0].begin if words[0].begin is not None else start
    last = words[-1].end if words[-1].end is not None else end
    return first, last


def _assemble(
    parts: list[TtmlPart],
    start: float,
    end: float,
    agent: str,
    style: str,
) -> list[LyricLine]:
    """Group flattened chunks into lines, splitting background runs apart."""
    timed = [p for p in parts if p.begin is not None and p.end is not None]
    if not timed:
        text = "".join(p.text for p in parts)
        bg = bool(parts) and all(p.bg for p in parts)
        return [LyricLine(start, text, end, style, agent, [], BG_TOKEN if bg else "")]

    runs: list[list[TtmlPart]] = [[]]
    for part in parts:
        if (
            part.begin is not None
            and runs[-1]
            and any(w.begin is not None and w.bg != part.bg for w in runs[-1])
        ):
            runs.append([])
        runs[-1].append(part)

    lines: list[LyricLine] = []
    for run in runs:
        words = [p for p in run if p.begin is not None and p.end is not None]
        if not words:
            continue
        first, last = _run_bounds(words, start, end)
        lines.append(
            LyricLine(
                start_time=first,
                text="".join(p.text for p in run),
                end_time=last,
                style=style,
                actor=agent,
                syllables=_syllables_with_separators(run),
                effect=BG_TOKEN if all(w.bg for w in words) else "",
            )
        )
    if len(lines) == 1:
        lines = [replace(lines[0], start_time=start, end_time=end)]
    if lines:
        return lines
    text = "".join(p.text for p in parts)
    return [LyricLine(start, text, end, style, agent, [], "")]


def _span(word: Word) -> str:
    return (
        f'<span begin="{format_time(word.start)}" end="{format_time(word.end)}">'
        f"{escape(word.text)}</span>"
    )


def _ttml_paragraph(
    start: float,
    end: float,
    agent_id: str | None,
    background: bool,
    plain: str,
    words: list[Word],
    background_parts: list[TtmlBackground] | None = None,
) -> str:
    attrs = f'begin="{format_time(start)}" end="{format_time(end)}"'
    if agent_id:
        attrs += f' ttm:agent="{agent_id}"'
    body = "".join(_span(word) for word in words) if words else escape(plain)
    if background:
        body = _background_span(TtmlBackground(start, end, plain, words))
    elif background_parts:
        before = "".join(
            _background_span(part) for part in background_parts if part.start < start
        )
        after = "".join(
            _background_span(part) for part in background_parts if part.start >= start
        )
        body = before + body + after
    return f"<p {attrs}>{body}</p>"


def _background_span(part: TtmlBackground) -> str:
    body = (
        "".join(_span(word) for word in part.words)
        if part.words
        else escape(part.plain)
    )
    if not part.words:
        body = (
            f'<span begin="{format_time(part.start)}" end="{format_time(part.end)}">'
            f"{body}</span>"
        )
    return f'<span ttm:role="{BG_ROLE}">{body}</span>'


class TtmlConverter:
    """Bidirectional ASS <-> Apple Music TTML converter."""

    def __init__(
        self, *, duration: float | None = None, lang: str | None = None
    ) -> None:
        self.duration = duration
        self.lang = lang

    def ass_to_ttml(self, doc: ass.Document, metadata: Metadata) -> str:
        """Convert an ASS document to Apple Music TTML."""
        events = dialogues(doc)

        actors = [
            actor
            for actor in dict.fromkeys((d.name or "").strip() for d in events)
            if actor
        ]
        agent_ids = assign_agent_ids(actors)
        solo = actors[0] if len(actors) == 1 else ""

        agents = "".join(
            f'<ttm:agent type="person" xml:id="{aid}">'
            f'<ttm:name type="full">{escape(name)}</ttm:name></ttm:agent>'
            for name, aid in agent_ids.items()
        )
        head = (
            f"<head><metadata><ttm:title>{escape(metadata.title)}</ttm:title>"
            f"{agents}</metadata></head>"
        )

        blocks: list[str] = []
        current_part: str | None = None
        current_lines: list[str] = []
        current_span: list[float] | None = None

        def flush() -> None:
            if current_part is None or current_span is None:
                return
            begin, end = current_span[0], current_span[1]
            if not current_lines:
                blocks.append(
                    f'<div begin="{format_time(begin)}" end="{format_time(end)}" '
                    f'itunes:song-part="{current_part}" />'
                )
            else:
                lines = "\n".join(current_lines)
                blocks.append(
                    f'<div begin="{format_time(begin)}" end="{format_time(end)}" '
                    f'itunes:song-part="{current_part}">\n{lines}\n</div>'
                )

        export_lines: list[TtmlExportLine] = []
        for dialogue in events:
            start = dialogue.start.total_seconds()
            end = dialogue.end.total_seconds()
            part = _section_part(dialogue.style)
            plain, words = parse_karaoke(dialogue.text or "", start)
            actor = (dialogue.name or "").strip() or solo
            tokens = effect_tokens(dialogue.effect)
            background = any(
                canonical_effect_token(token) == BG_TOKEN for token in tokens
            )
            export_lines.append(
                TtmlExportLine(
                    start, end, part, agent_ids.get(actor), background, plain, words
                )
            )

        bounds = {
            index: (
                min(line.start, *(word.start for word in line.words)),
                max(line.end, *(word.end for word in line.words)),
            )
            if line.words
            else (line.start, line.end)
            for index, line in enumerate(export_lines)
        }
        background_parts: dict[int, list[TtmlBackground]] = {}
        attached_backgrounds: set[int] = set()
        for index, line in enumerate(export_lines):
            if not line.background or not line.plain and not line.words:
                continue
            bg_start, bg_end = bounds[index]
            candidates = [
                candidate
                for candidate in range(index)
                if not export_lines[candidate].background
                and (export_lines[candidate].plain or export_lines[candidate].words)
                and export_lines[candidate].style == line.style
                and export_lines[candidate].agent_id == line.agent_id
                and bg_start <= bounds[candidate][1]
                and bounds[candidate][0] <= bg_end
            ]
            if not candidates:
                continue
            parent = max(candidates, key=lambda candidate: bounds[candidate][0])
            parent_start, parent_end = bounds[parent]
            bounds[parent] = (min(parent_start, bg_start), max(parent_end, bg_end))
            background_parts.setdefault(parent, []).append(
                TtmlBackground(bg_start, bg_end, line.plain, line.words)
            )
            attached_backgrounds.add(index)

        for index, line in enumerate(export_lines):
            if index in attached_backgrounds:
                continue
            start, end = bounds[index]
            part = line.style
            if part != current_part:
                flush()
                current_part, current_lines, current_span = part, [], [start, end]
            elif current_span is not None:
                current_span[0] = min(current_span[0], start)
                current_span[1] = max(current_span[1], end)

            if not line.plain and not line.words:
                continue  # instrumental divider: timing only, no <p>
            current_lines.append(
                _ttml_paragraph(
                    start,
                    end,
                    line.agent_id,
                    line.background,
                    line.plain,
                    line.words,
                    background_parts.get(index),
                )
            )
        flush()

        body_attrs = (
            f' dur="{format_time(self.duration)}"' if self.duration is not None else ""
        )
        body = "\n".join(blocks)
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<tt xmlns="{TTML_NS}" xmlns:tts="{TTS_NS}" '
            f'xmlns:itunes="{ITUNES_NS}" xmlns:ttm="{TTM_NS}" '
            f'xml:lang="{self.lang or to_lang_tag(metadata.language)}">\n'
            f"{head}\n"
            f"<body{body_attrs}>\n{body}\n</body>\n</tt>\n"
        )

    def parse_ttml(self, content: str) -> tuple[ParsedLyrics, float | None]:
        """Parse Apple Music TTML into lyrics plus body duration."""
        try:
            root = ET.fromstring(content)
        except ET.ParseError as exc:
            raise ValueError(f"invalid TTML: {exc}") from exc

        metadata = Metadata(language=_attr(root, "lang") or "")
        agents: dict[str, str] = {}
        head = _child(root, "head")
        meta = _child(head, "metadata") if head is not None else None
        if meta is not None:
            if (title_el := _child(meta, "title")) is not None and title_el.text:
                metadata.title = title_el.text.strip()
            for element in _children(meta, "agent"):
                agent_id = _attr(element, "id")
                name_el = _child(element, "name")
                if agent_id:
                    agents[agent_id] = (
                        (name_el.text or "").strip() if name_el is not None else ""
                    )

        body = _child(root, "body")
        duration = parse_time(_attr(body, "dur")) if body is not None else None
        divs = _children(body, "div") if body is not None else []

        names = list(dict.fromkeys(name for name in agents.values() if name))
        solo = names[0] if len(names) == 1 else ""

        lines: list[LyricLine] = []
        for div in divs:
            style = _style_for_part(_attr(div, "song-part"))
            div_begin = parse_time(_attr(div, "begin"))
            div_end = parse_time(_attr(div, "end"))
            paragraphs = _children(div, "p")
            if not paragraphs:
                if div_begin is not None and div_end is not None:
                    lines.append(LyricLine(div_begin, "", div_end, style))
                continue

            cursor = div_begin or 0.0
            for i, para in enumerate(paragraphs):
                following = paragraphs[i + 1] if i + 1 < len(paragraphs) else None
                next_begin = (
                    parse_time(_attr(following, "begin"))
                    if following is not None
                    else None
                )
                start = parse_time(_attr(para, "begin"))
                if start is None:
                    start = cursor
                end = (
                    parse_time(_attr(para, "end"))
                    or next_begin
                    or div_end
                    or duration
                    or start
                )
                cursor = end

                agent_id = _attr(para, "agent")
                parts: list[TtmlPart] = []
                _flatten(para, False, parts)
                p_agent = agents.get(agent_id, "") if agent_id else ""
                s_agent = next((p.agent for p in parts if p.agent), None) or ""
                agent = p_agent or agents.get(s_agent, s_agent) or solo
                lines.extend(_assemble(parts, start, end, agent, style))

        return ParsedLyrics(metadata, lines, []), duration


class TtmlParser(LyricsParser):
    """Parser for ``.ttml``/``.xml`` sidecar files (duration dropped for init)."""

    suffixes = (".ttml", ".xml")

    def parse_text(self, content: str) -> ParsedLyrics:
        """Parse TTML content (body duration is not needed for init)."""
        parsed, _ = TtmlConverter().parse_ttml(content)
        return parsed
