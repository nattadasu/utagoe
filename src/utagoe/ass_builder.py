"""ASS file generation on the ``python-ass`` backend."""

from __future__ import annotations

import datetime
from io import StringIO
from typing import NamedTuple, TypedDict

import ass
from ass.section import ScriptInfoSection

from utagoe import __version__
from utagoe.ass_meta import BREAK_TOKEN, META_ACTOR, META_FIELDS
from utagoe.lyrics.karaoke import karaoke_text
from utagoe.lyrics.models import LyricLine, Metadata
from utagoe.styles import ALL_SECTION_STYLES, DEFAULT_STYLE_NAME, SectionStyle

PROJECT_URL = "https://github.com/nattadasu/utagoe"


class BaseStyle(TypedDict):
    """Shared formatting for every style in an initialized ASS file."""

    fontname: str
    fontsize: float
    bold: bool
    italic: bool
    underline: bool
    strike_out: bool
    scale_x: float
    scale_y: float
    spacing: float
    angle: float
    border_style: int
    outline: float
    shadow: float
    alignment: int
    margin_l: int
    margin_r: int
    margin_v: int
    encoding: int
    primary_color: object
    secondary_color: object
    outline_color: object
    back_color: object


class InstrumentalGap(NamedTuple):
    """Empty span marking an instrumental break."""

    start: float
    end: float


class LineTiming(NamedTuple):
    """End time for a lyric line plus its optional instrumental gap."""

    end_time: float
    gap: InstrumentalGap | None


BASE_STYLE: BaseStyle = {
    "fontname": "Arial",
    "fontsize": 32.0,
    "bold": False,
    "italic": False,
    "underline": False,
    "strike_out": False,
    "scale_x": 100.0,
    "scale_y": 100.0,
    "spacing": 0.0,
    "angle": 0.0,
    "border_style": 1,
    "outline": 2.0,
    "shadow": 2.0,
    "alignment": 5,
    "margin_l": 10,
    "margin_r": 10,
    "margin_v": 10,
    "encoding": 1,
    "primary_color": ass.data.Color(r=255, g=255, b=255, a=0),
    "secondary_color": ass.data.Color(r=0, g=0, b=255, a=0),
    "outline_color": ass.data.Color(r=0, g=0, b=0, a=0),
    "back_color": ass.data.Color(r=0, g=0, b=0, a=0),
}

ScriptInfo = TypedDict(
    "ScriptInfo",
    {
        "ScriptType": str,
        "WrapStyle": str,
        "ScaledBorderAndShadow": str,
        "PlayResX": str,
        "PlayResY": str,
        "YCbCr Matrix": str,
    },
)

SCRIPT_INFO: ScriptInfo = {
    "ScriptType": "v4.00+",
    "WrapStyle": "0",
    "ScaledBorderAndShadow": "yes",
    "PlayResX": "640",
    "PlayResY": "360",
    "YCbCr Matrix": "None",
}


def make_style(name: str) -> ass.Style:
    style = ass.Style()
    style.name = name
    for key, value in BASE_STYLE.items():
        setattr(style, key, value)
    return style


def new_dialogue(
    start: float,
    end: float,
    style: str,
    text: str,
    effect: str = "",
    actor: str = "",
) -> ass.Dialogue:
    dialogue = ass.Dialogue()
    dialogue.start = datetime.timedelta(seconds=start)
    dialogue.end = datetime.timedelta(seconds=end)
    dialogue.style = style
    dialogue.name = actor
    dialogue.effect = effect
    dialogue.text = text
    return dialogue


def add_comment(doc: ass.Document, key: str, value: str | None) -> None:
    comment = ass.Comment()
    comment.start = datetime.timedelta(seconds=0)
    comment.end = datetime.timedelta(seconds=0.09)
    comment.style = DEFAULT_STYLE_NAME
    comment.name = META_ACTOR
    comment.effect = key
    comment.text = value or ""
    doc.events.append(comment)


def _resolve_timing(
    lyric: LyricLine, next_start: float, breaks: list[float]
) -> LineTiming:
    """Return end time plus optional instrumental gap for a lyric line."""
    if lyric.syllables and lyric.syllables[-1].duration > 0:
        return LineTiming(lyric.syllables[-1].end_time, None)
    if lyric.end_time is not None:
        return LineTiming(lyric.end_time, None)

    relevant = [t for t in breaks if lyric.start_time < t <= next_start]
    end_time = min(relevant) if relevant else next_start
    if lyric.syllables:
        # Last word runs to the end of the line.
        last = lyric.syllables[-1]
        last.duration = max(0.0, end_time - last.start_time)
    if not relevant:
        return LineTiming(end_time, None)
    if next_start - end_time >= 1.0:
        return LineTiming(end_time, InstrumentalGap(end_time, next_start))
    lyric.effect = lyric.effect or BREAK_TOKEN
    return LineTiming(end_time, None)


def create_document(
    audio_path: str,
    duration: float,
    metadata: Metadata,
    *,
    keyframes_file: str | None = None,
) -> ass.Document:
    """Create an ASS document with script info, styles, and metadata.

    ``keyframes_file`` records an Aegisub ``Keyframes File`` garbage
    entry (a filename next to the ASS is enough) so later commands can
    find the beat grid without being told.
    """
    doc = ass.Document()

    doc.info["Title"] = metadata.title or "Default Aegisub file"
    for key, value in SCRIPT_INFO.items():
        doc.info[key] = value

    garbage = ScriptInfoSection("Aegisub Project Garbage")
    garbage["Audio File"] = audio_path
    garbage["Video File"] = f"?dummy:100.000000:{int(duration * 100)}:1280:720:0:0:0:"
    if keyframes_file:
        garbage["Keyframes File"] = keyframes_file
    for key, value in (
        ("Video AR Value", "1.777778"),
        ("Video Zoom Percent", "0.500000"),
        ("Scroll Position", "0"),
        ("Active Line", "0"),
        ("Video Position", "0"),
    ):
        garbage[key] = value

    styles_section = doc.sections.pop("V4+ Styles")
    events_section = doc.sections.pop("Events")
    doc.sections["Aegisub Project Garbage"] = garbage
    doc.sections["V4+ Styles"] = styles_section
    doc.sections["Events"] = events_section

    for name in (DEFAULT_STYLE_NAME, *(s.value for s in ALL_SECTION_STYLES)):
        doc.styles.append(make_style(name))

    for key, field in META_FIELDS:
        if key == "Tool":
            continue  # tool credit lives in the [Script Info] header only
        add_comment(doc, key, getattr(metadata, field, ""))

    return doc


def build_document(
    metadata: Metadata,
    lines: list[LyricLine],
    audio_path: str,
    duration: float,
    empty_timestamps: list[float] | None = None,
) -> ass.Document:
    """Build an ASS document from lyric lines.

    When ``empty_timestamps`` are supplied (or line ends are unknown),
    timing is resolved against the next line and break markers so gaps
    survive conversion.
    """
    doc = create_document(audio_path, duration, metadata)
    breaks = empty_timestamps or []
    for i, line in enumerate(lines):
        next_start = lines[i + 1].start_time if i < len(lines) - 1 else duration
        timing = _resolve_timing(line, next_start, breaks)
        doc.events.append(
            new_dialogue(
                line.start_time,
                max(timing.end_time, line.start_time),
                line.style,
                karaoke_text(line.text, line.syllables),
                line.effect,
                line.actor,
            )
        )
        if timing.gap is not None:
            doc.events.append(
                new_dialogue(
                    timing.gap.start,
                    timing.gap.end,
                    SectionStyle.INSTRUMENTAL.value,
                    "",
                )
            )
    return doc


def dump_document(doc: ass.Document) -> str:
    """Dump a document to ASS text, injecting the generator credit."""
    buffer = StringIO()
    doc.dump_file(buffer)
    content = buffer.getvalue()
    # python-ass cannot emit `;` comments: inject the generator credit
    # right after the section header (parsers skip `;` lines, so this
    # round-trips safely).
    credit = f"; Script generated by utagoe {__version__}\n; {PROJECT_URL}\n"
    return content.replace("[Script Info]\n", f"[Script Info]\n{credit}", 1)


def generate_ass_content(
    audio_path: str,
    duration: float,
    lyrics: list[LyricLine],
    metadata: Metadata,
    empty_timestamps: list[float] | None = None,
    *,
    keyframes_file: str | None = None,
) -> str:
    """Generate ASS content with ``Default`` + section styles."""
    breaks = empty_timestamps or []
    doc = create_document(audio_path, duration, metadata, keyframes_file=keyframes_file)

    if not lyrics:
        doc.events.append(new_dialogue(0, 5, DEFAULT_STYLE_NAME, "Replace with lyrics"))
    else:
        for i, lyric in enumerate(lyrics):
            next_start = lyrics[i + 1].start_time if i < len(lyrics) - 1 else duration
            timing = _resolve_timing(lyric, next_start, breaks)
            doc.events.append(
                new_dialogue(
                    lyric.start_time,
                    max(timing.end_time, lyric.start_time),
                    lyric.style,
                    karaoke_text(lyric.text, lyric.syllables),
                    lyric.effect,
                    lyric.actor,
                )
            )
            if timing.gap is not None:
                doc.events.append(
                    new_dialogue(
                        timing.gap.start,
                        timing.gap.end,
                        SectionStyle.INSTRUMENTAL.value,
                        "",
                    )
                )

    return dump_document(doc)
