"""Typer CLI entrypoint for utagoe."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Mapping
from enum import Enum
from importlib import resources
from pathlib import Path
from typing import Annotated

import ass
import typer
from rich.console import Console
from rich.markdown import Markdown

from utagoe import __version__
from utagoe.ass_builder import build_document, dump_document, generate_ass_content
from utagoe.ass_meta import (
    parse_garbage_duration,
    read_garbage_keyframes,
    read_metadata,
)
from utagoe.audio import format_length, get_audio_duration, read_audio_tags
from utagoe.beats import (
    ANALYSIS_SR,
    DUMMY_FPS,
    MAX_BPM,
    MIN_BPM,
    BeatGrid,
    DecodeError,
    decode_mono,
    detect_offset,
    format_keyframe_frames,
    format_keyframes,
    guess_bpm,
    parse_keyframes_v1,
    parse_shift_seconds,
    read_embedded_bpm,
    resolve_beat_grid,
    shift_keyframes,
)
from utagoe.config import UtagoeConfig, load_config
from utagoe.fidelity import fidelity_warnings
from utagoe.lint.codes import CODES, normalize_code
from utagoe.lint.linter import LintIssue, UtagoeLinter
from utagoe.lint.report import build_json, print_codes, print_human
from utagoe.lyrics import (
    LyricLine,
    Metadata,
    import_sidecar_lyrics,
    parser_for_filename,
)
from utagoe.lyrics.kra import KraConverter
from utagoe.lyrics.krc import KrcConverter
from utagoe.lyrics.lrc import LrcConverter
from utagoe.lyrics.lyricsfile import LyricsfileConverter
from utagoe.lyrics.qrc import QrcConverter
from utagoe.lyrics.srt import SrtConverter
from utagoe.lyrics.ttml import TtmlConverter
from utagoe.lyrics.txt import TxtConverter
from utagoe.lyrics.vtt import VttConverter
from utagoe.lyrics.yrc import YrcConverter
from utagoe.utils.acoustid import (
    META_ACTOR,
    META_EFFECT,
    _copy_to_clipboard,
    apply_to_ass,
    fingerprint,
    fingerprint_and_copy,
    read_embedded_acoustid,
)
from utagoe.utils.compact import compact_lrc
from utagoe.utils.fix import fix_document
from utagoe.utils.minify import minify_ass
from utagoe.utils.snap import snap_document

app = typer.Typer(
    name="utagoe",
    help="Initialize and convert ASS lyric subs with TTML, Lyricsfile, WebVTT, SRT, KRA, YRC, QRC, KRC, (E)LRC, and plain text.",
    no_args_is_help=True,
)
util_app = typer.Typer(
    name="util",
    help="Small lyric file utilities (compact LRC, minify ASS).",
    no_args_is_help=True,
)
app.add_typer(util_app, name="util")


class LyricFormat(str, Enum):
    """Every format the CLI can read and/or write."""

    ASS = "ass"
    TTML = "ttml"
    LYRICSFILE = "lyricsfile"
    VTT = "vtt"
    SRT = "srt"
    KRA = "kra"
    YRC = "yrc"
    QRC = "qrc"
    KRC = "krc"
    ELRC = "elrc"
    LRC = "lrc"
    PLAINTEXT = "plaintext"


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"utagoe {__version__}")
        raise typer.Exit()


@app.callback()
def _root(
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        help="Show version and exit.",
        is_eager=True,
        callback=_version_callback,
    ),
) -> None:
    _ = version


def _resolve_output(music_file: Path, cfg: UtagoeConfig, output: Path | None) -> Path:
    if output is not None:
        return output
    if cfg.library_root is not None:
        library = cfg.library_root.resolve()
        if music_file.is_relative_to(library):
            out_file = cfg.ass_dir / music_file.relative_to(library).with_suffix(".ass")
            typer.echo("Smart path detection: music is inside the library root.")
            typer.echo(f"Targeting: {out_file}")
            return out_file
    return Path.cwd() / music_file.with_suffix(".ass").name


def _write_output(out_file: Path, content: str, force: bool) -> None:
    out_file.parent.mkdir(parents=True, exist_ok=True)
    if out_file.exists() and not force:
        typer.echo(
            f"Error: {out_file.name} already exists (use --force to overwrite).",
            err=True,
        )
        raise typer.Exit(code=1)
    out_file.write_text(content, encoding="utf-8")
    typer.echo(f"Created {out_file}")


@app.command()
def init(
    music_path: Path = typer.Argument(..., help="Path to the music file."),
    output: Path | None = typer.Option(
        None, "--output", "-o", help="Output ASS file path."
    ),
    no_lyrics: bool = typer.Option(
        False, "--no-lyrics", help="Do not import sidecar lyric files."
    ),
    config: Path | None = typer.Option(
        None, "--config", help="Explicit path to utagoe.toml (autoresolved by default)."
    ),
    force: bool = typer.Option(
        False, "--force", "-f", help="Allow overwriting the output file."
    ),
    keyframes: bool = typer.Option(
        False,
        "--keyframes",
        help="Write a beat-grid keyframes file for Aegisub beat jumping.",
    ),
    bpm: float | None = typer.Option(
        None,
        "--bpm",
        help="Song tempo in BPM for --keyframes (implies --keyframes).",
    ),
    key_offset: str = typer.Option(
        "0",
        "--key-offset",
        help="Nudge the keyframe grid ('120', '-30ms', '0.12s'); "
        "milliseconds by default, negative lands earlier.",
    ),
    acoustid: bool = typer.Option(
        False,
        "--acoustid",
        help="Compute AcoustID fingerprint and embed it in the ASS file.",
    ),
) -> None:
    """Initialize an ASS lyric file from a music file."""
    cfg = load_config(config)
    if cfg.uses_config_file:
        typer.echo(f"Using config: {cfg.config_path}")

    music_file = music_path.resolve()
    if not music_file.exists():
        typer.echo(f"Error: file {music_file} not found.", err=True)
        raise typer.Exit(code=1)
    if bpm is not None and not MIN_BPM <= bpm <= MAX_BPM:
        typer.echo(
            f"Error: --bpm {bpm} out of range ({MIN_BPM:.0f}-{MAX_BPM:.0f}).",
            err=True,
        )
        raise typer.Exit(code=1)
    try:
        key_nudge = parse_shift_seconds(key_offset)
    except ValueError as exc:
        typer.echo(f"Error: {exc}.", err=True)
        raise typer.Exit(code=1)

    typer.echo(f"Analyzing {music_file.name}...")
    duration = get_audio_duration(music_file)
    typer.echo(f"Duration: {duration:.2f}s")

    out_file = _resolve_output(music_file, cfg, output)

    want_keyframes = keyframes or bpm is not None
    kf_file = (
        out_file.with_name(f"{out_file.stem}.keyframes.txt") if want_keyframes else None
    )
    if kf_file is not None and kf_file.exists() and not force:
        typer.echo(
            f"Error: {kf_file.name} already exists (use --force to overwrite).",
            err=True,
        )
        raise typer.Exit(code=1)

    metadata = Metadata()
    lyrics: list[LyricLine] = []
    empty_timestamps: list[float] = []
    if not no_lyrics:
        metadata, lyrics, empty_timestamps, sidecar = import_sidecar_lyrics(
            music_file, Path.cwd()
        )
        if sidecar is not None:
            typer.echo(f"Found lyric file: {sidecar.name}")
    metadata.merge_audio_tags(read_audio_tags(music_file))
    if not metadata.length:
        metadata.length = format_length(duration)

    grid = (
        _resolve_beat_grid(music_file, duration, bpm, key_nudge)
        if want_keyframes
        else None
    )

    _write_output(
        out_file,
        generate_ass_content(
            str(music_file),
            duration,
            lyrics,
            metadata,
            empty_timestamps,
            keyframes_file=(
                kf_file.name if grid is not None and kf_file is not None else None
            ),
        ),
        force,
    )
    if grid is not None and kf_file is not None:
        _write_output(kf_file, format_keyframes(grid), force)
        typer.echo(
            f"In Aegisub, open {kf_file.name} via Video > Open keyframes; "
            "the keyframe keys then jump between beats.",
        )
    if acoustid:
        try:
            fp = read_embedded_acoustid(music_file) or fingerprint(music_file)
            apply_to_ass(out_file, fp)
        except (RuntimeError, FileNotFoundError) as exc:
            typer.echo(f"Warning: skipping AcoustID fingerprint: {exc}.", err=True)
        else:
            typer.echo(
                f"Wrote fingerprint to {out_file.name} "
                f"(Comment Actor={META_ACTOR}, Effect={META_EFFECT})."
            )


def _format_bpm(bpm: float) -> str:
    """Render BPM without a decimal point unless it actually has one."""
    return str(int(bpm)) if bpm.is_integer() else str(bpm)


def _resolve_beat_grid(
    music_file: Path, duration: float, bpm_flag: float | None, key_offset: float = 0.0
) -> BeatGrid | None:
    """Resolve BPM (flag, audio tag, guess) plus song-start offset.

    The offset only anchors the beat grid; lyric timestamps are never
    shifted. Returns ``None`` (with a warning) when no BPM can be
    found, so ``init`` still produces the ASS file.
    """
    if duration <= 0:
        typer.echo("Warning: skipping keyframes: unknown duration.", err=True)
        return None

    bpm = bpm_flag
    source = "--bpm"
    samples: list[float] | None = None
    sample_rate = ANALYSIS_SR
    if bpm is None:
        bpm = read_embedded_bpm(music_file)
        if bpm is not None:
            source = "tag"
    if bpm is None:
        try:
            samples, sample_rate = decode_mono(music_file, duration)
        except DecodeError as exc:
            typer.echo(
                f"Warning: skipping keyframes: {exc} (install ffmpeg or pass --bpm).",
                err=True,
            )
            return None
        try:
            guess = guess_bpm(samples, sample_rate)
        except DecodeError as exc:
            typer.echo(f"Warning: skipping keyframes: {exc}.", err=True)
            return None
        bpm, confidence = guess.bpm, guess.confidence
        source = "guessed"
        shown = _format_bpm(bpm)
        if confidence < 0.3:
            extra = ""
            if guess.candidates:
                listed = ", ".join(_format_bpm(item) for item in guess.candidates)
                extra = f"; also plausible: {listed} BPM"
            typer.echo(
                f"Tempo: around {shown} BPM (guessed from the audio, "
                f"low confidence - verify by ear or set --bpm{extra})",
            )
        else:
            typer.echo(f"Tempo: around {shown} BPM (guessed from the audio)")
    elif source == "--bpm":
        typer.echo(f"Tempo: {_format_bpm(bpm)} BPM (from --bpm)")
    else:
        typer.echo(f"Tempo: {_format_bpm(bpm)} BPM (from audio tags)")

    offset = 0.0
    if samples is None:
        try:
            samples, sample_rate = decode_mono(music_file, duration)
        except DecodeError as exc:
            typer.echo(
                f"Warning: offset detection unavailable: {exc} (grid starts at 0.00s).",
                err=True,
            )
            samples = None
    if samples is not None:
        offset = detect_offset(samples, sample_rate)
    if key_offset:
        typer.echo(f"Song starts at {offset:.2f}s (lyrics unchanged)")
    else:
        typer.echo(
            f"Song starts at {offset:.2f}s: beat grid starts here, lyrics unchanged"
        )

    try:
        grid = resolve_beat_grid(
            duration=duration, bpm=bpm, offset=offset + key_offset, source=source
        )
    except ValueError as exc:
        typer.echo(f"Warning: skipping keyframes: {exc}.", err=True)
        return None
    if key_offset:
        typer.echo(
            f"Beat grid: {grid.frames} keyframes from {grid.offset:.2f}s "
            f"(--key-offset {key_offset:+.2f}s), one per beat"
        )
    else:
        typer.echo(f"Beat grid: {grid.frames} keyframes, one per beat")
    return grid


_CONVERT_TARGETS: dict[LyricFormat, str] = {
    LyricFormat.ASS: ".ass",
    LyricFormat.TTML: ".ttml",
    LyricFormat.LYRICSFILE: ".lyricsfile.yaml",
    LyricFormat.VTT: ".vtt",
    LyricFormat.SRT: ".srt",
    LyricFormat.KRA: ".kra",
    LyricFormat.YRC: ".yrc",
    LyricFormat.QRC: ".qrc",
    LyricFormat.KRC: ".krc",
    LyricFormat.ELRC: ".elrc",
    LyricFormat.LRC: ".lrc",
    LyricFormat.PLAINTEXT: ".txt",
}
# fmt: off
_INPUT_SUFFIXES = (
    ".ass", ".ttml", ".xml", ".lyricsfile.yaml", ".yaml", ".yml",
    ".vtt",  ".srt", ".kra",             ".yrc",  ".qrc", ".krc",
    ".elrc", ".lrc", ".txt",
)
# fmt: on


def _source_name(filename: str) -> LyricFormat:
    """Recognize the input format for messages."""
    name = filename.lower()
    if name.endswith(".ass"):
        return LyricFormat.ASS
    if name.endswith((".ttml", ".xml")):
        return LyricFormat.TTML
    if name.endswith((".lyricsfile.yaml", ".yaml", ".yml")):
        return LyricFormat.LYRICSFILE
    if name.endswith(".vtt"):
        return LyricFormat.VTT
    if name.endswith(".srt"):
        return LyricFormat.SRT
    if name.endswith(".kra"):
        return LyricFormat.KRA
    if name.endswith(".yrc"):
        return LyricFormat.YRC
    if name.endswith(".qrc"):
        return LyricFormat.QRC
    if name.endswith(".krc"):
        return LyricFormat.KRC
    if name.endswith(".elrc"):
        return LyricFormat.ELRC
    if name.endswith(".lrc"):
        return LyricFormat.LRC
    return LyricFormat.PLAINTEXT


def _output_path(in_file: Path, output: Path | None, target: LyricFormat) -> Path:
    if output is not None:
        return output
    stem = in_file.name
    for suffix in _INPUT_SUFFIXES:
        if stem.lower().endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    return in_file.with_name(stem + _CONVERT_TARGETS[target])


def _load_ass_doc(
    in_file: Path, target: LyricFormat, audio: Path | None
) -> tuple[ass.Document, Metadata, float | None, str]:
    """Load any supported input into ASS, metadata, known duration, and audio path."""
    probed_path = ""
    probed_duration: float | None = None
    if audio is not None:
        audio_file = audio.resolve()
        if not audio_file.exists():
            typer.echo(f"Error: file {audio_file} not found.", err=True)
            raise typer.Exit(code=1)
        probed_path, probed_duration = str(audio_file), get_audio_duration(audio_file)

    if in_file.name.lower().endswith(".ass"):
        with open(in_file, encoding="utf-8-sig") as f:
            doc = ass.parse(f)
        # Try to pick up music path from Script Info Audio File, else from Aegisub garbage
        script_audio = getattr(doc.info, "audio_file", None) or ""
        garbage = doc.sections.get("Aegisub Project Garbage")
        if not script_audio and isinstance(garbage, Mapping):
            # Garbage may store the path under "Audio File"
            script_audio = str(garbage.get("Audio File", ""))
        # If a path was found inside the ASS, use it as the default music path for duration probing
        script_path = ""
        if script_audio:
            # Resolve relative to the ASS file location
            audio_path_candidate = Path(script_audio)
            if not audio_path_candidate.is_absolute():
                audio_path_candidate = (in_file.parent / audio_path_candidate).resolve()
            if audio_path_candidate.exists():
                script_path = str(audio_path_candidate)
        # Explicit --audio wins over the dummy length for duration probing.
        file_duration = probed_duration or parse_garbage_duration(garbage)
        return doc, read_metadata(doc), file_duration, probed_path or script_path

    lowered = in_file.name.lower()
    try:
        if lowered.endswith((".ttml", ".xml")):
            text = in_file.read_text(encoding="utf-8-sig")
            parsed, file_duration = TtmlConverter().parse_ttml(text)
        elif lowered.endswith((".lyricsfile.yaml", ".yaml", ".yml")):
            text = in_file.read_text(encoding="utf-8-sig")
            parsed, file_duration = LyricsfileConverter().parse_lyricsfile(text)
        else:
            parser = parser_for_filename(in_file.name)
            if parser is None:
                raise ValueError(f"unsupported input format: {in_file.suffix}")
            # Parsers read their own files: some inputs (encrypted QRC/KRC)
            # are binary and must not be decoded as UTF-8 text first.
            parsed = parser.parse_file(in_file)
            file_duration = None
    except (ValueError, TypeError, UnicodeError) as exc:
        typer.echo(f"Error: {exc}.", err=True)
        raise typer.Exit(code=1)
    duration = probed_duration or file_duration or 0.0
    if not duration and parsed.lyrics:
        duration = max(
            line.end_time if line.end_time is not None else line.start_time
            for line in parsed.lyrics
        )
    return (
        build_document(
            parsed.metadata, parsed.lyrics, probed_path, duration, parsed.breaks
        ),
        parsed.metadata,
        probed_duration or file_duration,
        probed_path,
    )


def _prompt_music_path() -> str:
    """Ask for a music file (empty to skip); never prompts without a TTY."""
    if not sys.stdin.isatty():
        return ""
    answer = typer.prompt("Path to the music file (empty to skip)", default="")
    return str(answer)


def _resolve_song_duration(
    target: LyricFormat,
    dur: float | None,
    file_duration: float | None,
    music_path: str,
) -> float | None:
    """Pick output duration: flag, file metadata, then an optional probe."""
    if target not in (LyricFormat.TTML, LyricFormat.LYRICSFILE):
        return None
    if dur is not None:
        return dur
    if file_duration is not None:
        return file_duration
    music_path = music_path.strip()
    if not music_path:
        return None
    music_file = Path(music_path)
    if not music_file.exists():
        typer.echo(f"Error: file {music_file} not found.", err=True)
        raise typer.Exit(code=1)
    return get_audio_duration(music_file)


@app.command()
def convert(
    input_path: Annotated[
        Path, typer.Argument(..., help="Input lyric file to convert.")
    ],
    to: Annotated[
        LyricFormat, typer.Option(..., "--to", help="Lyrics format to write.")
    ],
    output: Path | None = typer.Option(
        None, "--output", "-o", help="Output file path."
    ),
    audio: Path | None = typer.Option(
        None,
        "--audio",
        help="Music file to reference (ASS output) and probe for duration.",
    ),
    dur: float | None = typer.Option(
        None,
        "--dur",
        help="Song duration in seconds (TTML dur, Lyricsfile duration_ms).",
    ),
    lang: str | None = typer.Option(
        None, "--lang", help="Override xml:lang (TTML output)."
    ),
    config: Path | None = typer.Option(
        None, "--config", help="Explicit path to utagoe.toml (autoresolved by default)."
    ),
    force: bool = typer.Option(
        False, "--force", "-f", help="Allow overwriting the output file."
    ),
) -> None:
    """Convert lyric files among ASS, TTML, Lyricsfile, subtitles, karaoke, and LRC."""
    cfg = load_config(config)
    if cfg.uses_config_file:
        typer.echo(f"Using config: {cfg.config_path}")

    in_file = input_path.resolve()
    if not in_file.exists():
        typer.echo(f"Error: file {in_file} not found.", err=True)
        raise typer.Exit(code=1)

    in_name = in_file.name.lower()
    target = to
    if in_name.endswith(_CONVERT_TARGETS[target]):
        typer.echo(
            f"Error: input is already in {target.value.upper()} format.", err=True
        )
        raise typer.Exit(code=1)
    if not in_name.endswith(_INPUT_SUFFIXES):
        typer.echo(f"Error: unsupported input format: {in_file.suffix}.", err=True)
        raise typer.Exit(code=1)

    out_file = _output_path(in_file, output, target)
    doc, metadata, file_duration, doc_audio_path = _load_ass_doc(in_file, target, audio)
    for warning in fidelity_warnings(
        doc, _source_name(in_file.name).value, target.value
    ):
        typer.echo(f"Warning: {warning}", err=True)

    # Only ask for a music file when the target needs a duration and
    # nothing (flag, --audio probe, file metadata) provided one yet.
    needs_probe = (
        target in (LyricFormat.TTML, LyricFormat.LYRICSFILE)
        and dur is None
        and file_duration is None
    )
    music_path = (_prompt_music_path() or doc_audio_path) if needs_probe else ""

    song_duration = _resolve_song_duration(target, dur, file_duration, music_path)

    renderers: dict[LyricFormat, Callable[[], str]] = {
        LyricFormat.ASS: lambda: dump_document(doc),
        LyricFormat.TTML: lambda: TtmlConverter(
            duration=song_duration, lang=lang
        ).ass_to_ttml(doc, metadata),
        LyricFormat.LYRICSFILE: lambda: LyricsfileConverter().ass_to_lyricsfile(
            doc, metadata, duration=song_duration, auto_break_gap=cfg.auto_break_gap
        ),
        LyricFormat.VTT: lambda: VttConverter().ass_to_vtt(doc, metadata),
        LyricFormat.SRT: lambda: SrtConverter().ass_to_srt(doc, metadata),
        LyricFormat.KRA: lambda: KraConverter().ass_to_kra(doc, metadata),
        LyricFormat.YRC: lambda: YrcConverter().ass_to_yrc(doc, metadata),
        LyricFormat.QRC: lambda: QrcConverter().ass_to_qrc(doc, metadata),
        LyricFormat.KRC: lambda: KrcConverter().ass_to_krc(doc, metadata),
        LyricFormat.ELRC: lambda: LrcConverter(enhanced=True).ass_to_lrc(
            doc, metadata, auto_break_gap=cfg.auto_break_gap
        ),
        LyricFormat.LRC: lambda: LrcConverter().ass_to_lrc(
            doc, metadata, auto_break_gap=cfg.auto_break_gap
        ),
        LyricFormat.PLAINTEXT: lambda: TxtConverter().ass_to_txt(
            doc, metadata, auto_break_gap=cfg.auto_break_gap
        ),
    }
    content = renderers[target]()

    _write_output(out_file, content, force)


@util_app.command("lrc-compact")
def lrc_compact(
    input_path: Path = typer.Argument(..., help="Input lyric file (.lrc or .elrc)."),
    output: Path | None = typer.Option(
        None, "--output", "-o", help="Output file path."
    ),
    force: bool = typer.Option(
        False, "--force", "-f", help="Allow overwriting the output file."
    ),
) -> None:
    """Strip enhanced word timing so plain-LRC-only players can read the file."""
    in_file = input_path.resolve()
    if not in_file.exists():
        typer.echo(f"Error: file {in_file} not found.", err=True)
        raise typer.Exit(code=1)
    if in_file.suffix.lower() not in (".lrc", ".elrc"):
        typer.echo(f"Error: unsupported input format: {in_file.suffix}.", err=True)
        raise typer.Exit(code=1)

    if output is not None:
        out_file = output
    elif in_file.suffix.lower() == ".elrc":
        out_file = in_file.with_suffix(".lrc")
    else:
        out_file = in_file.with_name(f"{in_file.stem}.compact.lrc")

    content = in_file.read_text(encoding="utf-8-sig")
    compacted, stats = compact_lrc(content)
    _write_output(out_file, compacted, force)
    typer.echo(f"Removed {stats.tags_removed} word timestamp(s).")


@util_app.command("keyframe-offset")
def keyframe_offset(
    input_path: Path = typer.Argument(..., help="Keyframes file to shift."),
    by: str = typer.Option(
        ...,
        "--by",
        help="Shift amount in milliseconds ('120', '-50ms') or seconds ('0.12s').",
    ),
    fps: float = typer.Option(
        DUMMY_FPS, "--fps", help="Video frame rate the keyframes refer to."
    ),
    output: Path | None = typer.Option(
        None, "--output", "-o", help="Output file path."
    ),
    force: bool = typer.Option(
        False, "--force", "-f", help="Allow overwriting the output file."
    ),
) -> None:
    """Nudge every keyframe earlier or later to line the beat grid up."""
    in_file = input_path.resolve()
    if not in_file.exists():
        typer.echo(f"Error: file {in_file} not found.", err=True)
        raise typer.Exit(code=1)
    try:
        frames = parse_keyframes_v1(in_file.read_text(encoding="utf-8-sig"))
    except (ValueError, UnicodeError) as exc:
        typer.echo(f"Error: {exc}.", err=True)
        raise typer.Exit(code=1)
    try:
        seconds = parse_shift_seconds(by)
    except ValueError as exc:
        typer.echo(f"Error: {exc}.", err=True)
        raise typer.Exit(code=1)

    out_file = (
        output
        if output is not None
        else in_file.with_name(f"{in_file.stem}.shifted.txt")
    )
    try:
        shifted, dropped = shift_keyframes(frames, seconds, fps)
    except ValueError as exc:
        typer.echo(f"Error: {exc}.", err=True)
        raise typer.Exit(code=1)
    _write_output(out_file, format_keyframe_frames(shifted), force)

    step = round(seconds * fps)
    report = (
        f"Shifted {len(shifted)} keyframe(s) by {seconds:+.3f}s "
        f"({step:+d} frames at {fps:g}fps)."
    )
    if dropped:
        report += f" Dropped {dropped} keyframe(s) below frame zero."
    if not shifted:
        report += " Nothing left to jump to - check the sign of --by."
    typer.echo(report)


def _resolve_keyframes_file(
    doc: ass.Document, ass_file: Path, explicit: Path | None
) -> Path:
    """Find the keyframes file for an ASS file.

    Explicit ``--keyframes`` wins, then the ``Keyframes File`` Aegisub
    garbage entry (absolute, or relative to the ASS file), then a
    ``<stem>.keyframes.txt`` sidecar next to the ASS. Exits when nothing
    turns up a readable file.
    """
    if explicit is not None:
        candidate = explicit.resolve()
        if not candidate.exists():
            typer.echo(f"Error: file {candidate} not found.", err=True)
            raise typer.Exit(code=1)
        return candidate
    garbage = doc.sections.get("Aegisub Project Garbage")
    stored = read_garbage_keyframes(garbage if isinstance(garbage, Mapping) else None)
    if stored:
        candidate = Path(stored)
        if not candidate.is_absolute():
            candidate = (ass_file.parent / candidate).resolve()
        if candidate.exists():
            typer.echo(f"Keyframes: {candidate.name} (Aegisub garbage).")
            return candidate
    sidecar = ass_file.with_name(f"{ass_file.stem}.keyframes.txt")
    if sidecar.exists():
        typer.echo(f"Keyframes: {sidecar.name} (sidecar).")
        return sidecar
    typer.echo(
        f"Error: no keyframes for {ass_file.name} "
        f"(add {sidecar.name} next to it, set Keyframes File in Aegisub "
        "garbage, or pass --keyframes PATH).",
        err=True,
    )
    raise typer.Exit(code=1)


@util_app.command("keyframe-snap")
def keyframe_snap(
    input_path: Path = typer.Argument(..., help="ASS file to snap (.ass)."),
    keyframes: Path | None = typer.Option(
        None,
        "--keyframes",
        help="Keyframes file marking the beats (autodiscovered otherwise).",
    ),
    fps: float = typer.Option(
        DUMMY_FPS, "--fps", help="Video frame rate the keyframes refer to."
    ),
    max_drift: float = typer.Option(
        100.0,
        "--max-drift",
        help="Snap limit in milliseconds (farther lines stay put).",
    ),
    output: Path | None = typer.Option(
        None, "--output", "-o", help="Output file path."
    ),
    force: bool = typer.Option(
        False, "--force", "-f", help="Allow overwriting the output file."
    ),
) -> None:
    """Snap line boundaries to the nearest keyframe (metadata untouched)."""
    in_file = input_path.resolve()
    if not in_file.exists():
        typer.echo(f"Error: file {in_file} not found.", err=True)
        raise typer.Exit(code=1)
    if in_file.suffix.lower() != ".ass":
        typer.echo(f"Error: unsupported input format: {in_file.suffix}.", err=True)
        raise typer.Exit(code=1)

    with open(in_file, encoding="utf-8-sig") as f:
        doc = ass.parse(f)
    kf_file = _resolve_keyframes_file(doc, in_file, keyframes)
    try:
        frames = parse_keyframes_v1(kf_file.read_text(encoding="utf-8-sig"))
    except (ValueError, UnicodeError) as exc:
        typer.echo(f"Error: {exc}.", err=True)
        raise typer.Exit(code=1)
    if not frames:
        typer.echo(f"Error: {kf_file.name} holds no keyframes.", err=True)
        raise typer.Exit(code=1)
    if fps <= 0:
        typer.echo(f"Error: --fps must be positive, got {fps:g}.", err=True)
        raise typer.Exit(code=1)
    if max_drift < 0:
        typer.echo(
            f"Error: --max-drift must not be negative, got {max_drift:g}.", err=True
        )
        raise typer.Exit(code=1)

    stats = snap_document(doc, [frame / fps for frame in frames], max_drift / 1000.0)

    out_file = (
        output
        if output is not None
        else in_file.with_name(f"{in_file.stem}.snapped.ass")
    )
    _write_output(out_file, dump_document(doc), force)
    if stats.lines_changed:
        typer.echo(
            f"Snapped {stats.starts_snapped} start(s) and {stats.ends_snapped} "
            f"end(s) across {stats.lines_changed} line(s) "
            f"(max drift {max_drift:g}ms)."
        )
    else:
        typer.echo(
            f"Nothing snapped: every line is already on a keyframe or "
            f"farther than {max_drift:g}ms away."
        )


@util_app.command("ass-minify")
def ass_minify(
    input_path: Path = typer.Argument(..., help="Input lyric file (.ass)."),
    output: Path | None = typer.Option(
        None, "--output", "-o", help="Output file path."
    ),
    force: bool = typer.Option(
        False, "--force", "-f", help="Allow overwriting the output file."
    ),
) -> None:
    """Slim an ASS file: drop stray comments, override blocks, unused styles, junk."""
    in_file = input_path.resolve()
    if not in_file.exists():
        typer.echo(f"Error: file {in_file} not found.", err=True)
        raise typer.Exit(code=1)
    if in_file.suffix.lower() != ".ass":
        typer.echo(f"Error: unsupported input format: {in_file.suffix}.", err=True)
        raise typer.Exit(code=1)

    out_file = (
        output if output is not None else in_file.with_name(f"{in_file.stem}.min.ass")
    )

    with open(in_file, encoding="utf-8-sig") as f:
        doc = ass.parse(f)
    stats = minify_ass(doc)
    _write_output(out_file, dump_document(doc), force)

    parts = [
        f"{stats.overrides_removed} override block(s)",
        f"{stats.styles_removed} style(s)",
        f"{stats.comments_removed} comment(s)",
    ]
    if stats.garbage_removed:
        parts.append("junk data")
    typer.echo(f"Removed {', '.join(parts)}.")


@util_app.command("acoustid")
def acoustid(
    audio_path: Path = typer.Argument(..., help="Audio file to fingerprint."),
    ass_path: Path | None = typer.Option(
        None,
        "--ass",
        help="ASS file to store the fingerprint in (Comment with "
        "Actor==UTAGOE:META, Effect==AccoustIDFingerprint).",
    ),
    check: bool = typer.Option(
        False,
        "--check",
        help="Verify embedded AcoustID fingerprint tag against the computed fingerprint.",
    ),
) -> None:
    """Compute an AcoustID fingerprint and copy it to the clipboard.

    Requires ``fpcalc`` or ``chromaprint`` on PATH. Pass ``--ass`` to write
    the fingerprint into the matching ASS metadata comment line.
    """
    in_file = audio_path.resolve()
    if not in_file.exists():
        typer.echo(f"Error: file {in_file} not found.", err=True)
        raise typer.Exit(code=1)

    try:
        if check:
            fp = fingerprint(in_file)
            existing_fp = read_embedded_acoustid(in_file)
            if existing_fp and existing_fp != fp:
                typer.echo(
                    "Warning: embedded AcoustID fingerprint does not match "
                    "computed fingerprint.",
                    err=True,
                )
            else:
                _copy_to_clipboard(fp)
        else:
            fp = fingerprint_and_copy(in_file)
    except (RuntimeError, FileNotFoundError) as exc:
        typer.echo(f"Error: {exc}.", err=True)
        raise typer.Exit(code=1)

    typer.echo(fp)

    if ass_path is not None:
        ass_file = ass_path.resolve()
        if not ass_file.exists():
            typer.echo(f"Error: file {ass_file} not found.", err=True)
            raise typer.Exit(code=1)
        try:
            apply_to_ass(ass_file, fp)
        except Exception as exc:  # noqa: BLE001
            typer.echo(f"Error: failed to write fingerprint to ASS: {exc}.", err=True)
            raise typer.Exit(code=1)
        typer.echo(
            f"Wrote fingerprint to {ass_file.name} "
            f"(Comment Actor={META_ACTOR}, Effect={META_EFFECT})."
        )


def _collect_lint_targets(paths: list[Path] | None, cfg: UtagoeConfig) -> list[Path]:
    """Resolve lint inputs to ASS files (exits on missing input)."""
    if not paths:
        if not cfg.ass_dir.is_dir():
            typer.echo(f"Error: directory '{cfg.ass_dir}' not found.", err=True)
            raise typer.Exit(code=1)
        return sorted(cfg.ass_dir.rglob("*.ass"))
    checked: list[Path] = []
    for candidate in paths:
        if not candidate.exists():
            typer.echo(f"Error: file {candidate} not found.", err=True)
            raise typer.Exit(code=1)
        if candidate.is_dir():
            checked.extend(sorted(candidate.rglob("*.ass")))
        elif candidate.suffix.lower() == ".ass":
            checked.append(candidate)
        else:
            typer.echo(
                f"Error: unsupported input format: {candidate.suffix}.", err=True
            )
            raise typer.Exit(code=1)
    return checked


def _lint_docs(
    checked: list[Path], *, disabled: set[str], cfg: UtagoeConfig
) -> tuple[
    dict[str, tuple[list[LintIssue], list[LintIssue]]], dict[str, ass.Document | None]
]:
    """Parse and lint every file; unparseable files surface as UGL-000."""

    results: dict[str, tuple[list[LintIssue], list[LintIssue]]] = {}
    docs: dict[str, ass.Document | None] = {}
    for ass_file in checked:
        try:
            with open(ass_file, encoding="utf-8-sig") as handle:
                doc = ass.parse(handle)
        except Exception:  # noqa: BLE001 - any parse failure surfaces as UGL-000
            doc = None
        docs[str(ass_file)] = doc
        linter = UtagoeLinter(
            doc,
            disabled_global=disabled,
            allowed_uppers_global=cfg.allowed_uppers,
            max_line_length=cfg.max_line_length,
        )
        results[str(ass_file)] = linter.lint()
    return results, docs


def _apply_lint_fixes(
    checked: list[Path],
    docs: dict[str, ass.Document | None],
    results: dict[str, tuple[list[LintIssue], list[LintIssue]]],
    *,
    disabled: set[str],
    cfg: UtagoeConfig,
    dry_run: bool,
) -> None:
    """Autofix parsed docs (writing back unless dry run) and re-lint them."""

    fixed_total = lines_total = files_total = 0
    for ass_file in checked:
        doc = docs[str(ass_file)]
        if doc is None:
            continue
        stats = fix_document(
            doc,
            disabled_global=disabled,
            allowed_uppers_global=set(cfg.allowed_uppers),
            max_line_length=cfg.max_line_length,
        )
        if stats.lines_changed:
            files_total += 1
            fixed_total += stats.issues_fixed
            lines_total += stats.lines_changed
            if not dry_run:
                ass_file.write_text(dump_document(doc), encoding="utf-8")
        linter = UtagoeLinter(
            doc,
            disabled_global=disabled,
            allowed_uppers_global=set(cfg.allowed_uppers),
            max_line_length=cfg.max_line_length,
        )
        results[str(ass_file)] = linter.lint()
    verb = "Would fix" if dry_run else "Fixed"
    tail = " (dry run, nothing written)" if dry_run else ""
    typer.echo(
        f"{verb} {fixed_total} issue(s) across {lines_total} line(s) "
        f"in {files_total} file(s){tail}."
    )


@app.command()
def lint(
    paths: Annotated[
        list[Path] | None,
        typer.Argument(help="ASS files or directories to lint (default: ass_dir)."),
    ] = None,
    config: Path | None = typer.Option(
        None, "--config", help="Explicit path to utagoe.toml (autoresolved by default)."
    ),
    disable: Annotated[
        list[str] | None,
        typer.Option("--disable", help="Disable specific lint rules (e.g. UGL-101)."),
    ] = None,
    list_codes: bool = typer.Option(
        False, "--list-codes", help="List all lint codes and exit."
    ),
    json_output: bool = typer.Option(
        False, "--json", help="Output results in JSON format."
    ),
    fix: bool = typer.Option(
        False, "--fix", help="Autofix fixable issues, rewriting files in place."
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Preview what --fix would change (writes nothing)."
    ),
) -> None:
    """Lint ASS lyric files (UGL- codes)."""

    if list_codes:
        print_codes()
        raise typer.Exit(code=0)

    cfg = load_config(config)
    disabled: set[str] = set(cfg.disabled_rules)
    disable_all = False
    for raw in disable or []:
        code = normalize_code(raw)
        if code is None:
            typer.echo(f"Warning: unknown lint code: {raw}", err=True)
            continue
        if code == "*":
            disable_all = True
        else:
            disabled.add(code)
    if disable_all:
        disabled = set(CODES)

    checked = _collect_lint_targets(paths, cfg)

    if not checked:
        if not json_output:
            typer.echo("No ASS files found.")
        else:
            typer.echo(json.dumps(build_json([], {})))
        raise typer.Exit(code=0)

    results, docs = _lint_docs(checked, disabled=disabled, cfg=cfg)

    if fix or dry_run:
        _apply_lint_fixes(
            checked, docs, results, disabled=disabled, cfg=cfg, dry_run=dry_run
        )

    if json_output:
        typer.echo(json.dumps(build_json(checked, results)))
        raise typer.Exit(code=1 if any(e for e, _ in results.values()) else 0)

    ordered: list[tuple[Path, list[LintIssue], list[LintIssue]]] = []
    for path in checked:
        errors, warnings = results[str(path)]
        if errors or warnings:
            ordered.append((path, errors, warnings))
    total_errors, _ = print_human(ordered, len(checked), disabled)
    raise typer.Exit(code=1 if total_errors > 0 else 0)


@app.command()
def manual(
    topic: str | None = typer.Argument(None, help="Documentation topic to show."),
) -> None:
    """Show utagoe documentation rendered with Rich."""

    console = Console()
    docs_pkg = "utagoe.docs"

    # Importance order
    importance = [
        "getting-started",
        "index",
        "formats",
        "metadata",
        "cli",
        "config",
        "lint",
        "karaoke",
        "ass-conventions",
        "development",
    ]

    # The docs front page lives at `docs/README.md` so GitHub renders it,
    # but it keeps its historic `index` topic name in the CLI.
    def _shown(stem: str) -> str:
        return "index" if stem == "README" else stem

    def _stem(filename: str) -> str:
        # `Traversable` only offers `.name`, so derive stem/suffix from it
        # instead of `pathlib` attributes (works inside zips too).
        return filename.removesuffix(".md")

    if topic:
        if topic.lower().removesuffix(".md") == "index":
            topic = "README.md"
        name = topic if topic.endswith(".md") else f"{topic}.md"
        # try exact, then lowercase
        try:
            text = resources.read_text(docs_pkg, name)
        except FileNotFoundError:
            try:
                text = resources.read_text(docs_pkg, name.lower())
            except FileNotFoundError:
                console.print(f"[red]Doc not found: {name}[/red]")
                raise typer.Exit(code=1)
        console.print(Markdown(text))
    else:
        console.print("[bold cyan]Utagoe documentation[/bold cyan]\n")
        files = sorted(
            resources.files(docs_pkg).iterdir(),
            key=lambda p: (
                importance.index(_shown(_stem(p.name)))
                if _shown(_stem(p.name)) in importance
                else len(importance),
                _stem(p.name),
            ),
        )
        for p in files:
            if p.is_file() and p.name.endswith(".md"):
                console.print(f" • {_shown(_stem(p.name))}")
        console.print(
            "\nUse [bold]utagoe manual <topic>[/bold] to view a file, e.g. [bold]utagoe manual getting-started[/bold]"
        )


def main() -> None:
    app()
