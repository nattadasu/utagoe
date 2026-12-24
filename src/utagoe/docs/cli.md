# cli reference

## `utagoe init MUSIC_PATH`

starts an ASS lyric file from a music file.

```sh
utagoe init song.flac [-o out.ass] [--no-lyrics] [--config utagoe.toml] [-f]
         [--keyframes] [--bpm 174] [--key-offset 120]
```

- `MUSIC_PATH` (the one thing you must give): any audio `mutagen` can read
  (flac, mp3, m4a, …).
- `-o, --output`: where the `.ass` goes. default is the same name next to
  the music. when the music is inside your library root it gets
  mirrored under `ass_dir` instead (see [configuration](config.md)).
- `--no-lyrics`: skip the sidecar search. you get a `replace with lyrics`
  placeholder to fill in yourself.
- `--config`: use this config file instead of the one utagoe would find
  on its own.
- `-f, --force`: it's okay to overwrite what's already there.
- `--keyframes`: also write `song.keyframes.txt`, a beat-grid keyframes
  file for Aegisub. every keyframe lands on a beat
  (`offset + k * 60000/BPM`), so jumping between keyframes jumps between
  beats while you time karaoke. load it with `Video > Open keyframes...`
  after opening the dummy video.
- `--bpm`: the song tempo for `--keyframes` (implies `--keyframes`).
  without it, `init` reads the audio tags first (`TBPM`/`TXXX:BPM`,
  `tmpo`, `BPM`/`TEMPO`, …) and falls back to guessing from the
  audio itself, which needs `ffmpeg`. shaky guesses say so out loud
  and name the nearest rival readings, so you can pick one with
  `--bpm`. songs with tempo changes get a single constant grid from
  the dominant tempo.
- `--key-offset`: nudge the grid on top of the detected song start,
  in milliseconds by default (`--key-offset -30`, `--key-offset 0.12s`).
  same as shifting the file afterwards with `util keyframe-offset`,
  but in one step.

`--keyframes` also detects the song start (first audible sound) and
anchors the grid there, ignoring leading silence or encoder padding.
the offset only positions the keyframes: lyric timestamps are never
shifted, it is just reported (`Song starts at 0.18s`) so the grid
matches the real downbeat.

left to itself, `init` uses the first readable sidecar next to
the music: `.ttml`/`.xml`, `.lyricsfile.yaml`, `.vtt`, `.srt`, `.kra`,
`.yrc`, `.qrc`, `.krc`, `.elrc`, `.lrc`, then `.txt`. files it can't read
get skipped with a warning, the song's own tags fill in title, artist, and
album, and the generator version gets stamped into the header.

## `utagoe convert INPUT --to FORMAT`

turns lyrics from one format into another. that's ASS, TTML, Lyricsfile,
WebVTT, SRT, KRA, YRC, QRC, KRC, ELRC, LRC, and plain text, any direction.
`--to` is required (`ass`, `ttml`, `lyricsfile`, `vtt`, `srt`, `kra`,
`yrc`, `qrc`, `krc`, `elrc`, `lrc`, `plaintext`). conversions that skip ASS
still pass through it quietly inside, losing nothing extra.

```sh
utagoe convert song.ass --to ttml --dur 215.4
utagoe convert song.ass --to lyricsfile [-o out.lyricsfile.yaml]
utagoe convert song.ass --to srt
utagoe convert song.ttml --to ass --audio song.flac
utagoe convert song.ttml --to lyricsfile
utagoe convert song.srt --to vtt
utagoe convert song.lrc --to ass
```

- `-o, --output`: where to write. default: same name with the target
  extension (`.lyricsfile.yaml`, `.txt` for plaintext, …).
- `--audio`: a music file to mention inside ASS output. it is always
  measured for its real length, which counts as the song duration
  when `--dur` is missing.
- `--dur`: song length in seconds. it lands in TTML's `body dur` and
  Lyricsfile's `duration_ms`.
- `--lang`: override the `xml:lang` on TTML output.
- `--config`: explicit path to `utagoe.toml` (autoresolved by default).
  carries `auto_break_gap` for break markers.
- `-f, --force`: it's okay to overwrite.

### song duration

TTML and Lyricsfile want to know how long the song is. utagoe looks in
this order: your `--dur` first, then `--audio` measured for its real
length, then whatever the input file already says (ASS dummy length,
TTML `dur`, Lyricsfile `duration_ms`). if all three come up empty and
you're sitting at a terminal, it asks you for a music file to measure.
leave it blank to skip. scripts and pipes never get asked, and neither
do conversions that already know the length.

### fidelity warnings

going between rich and simple formats can't keep everything, so utagoe
tells you on stderr and carries on. it warns both directions:

```sh
utagoe convert song.ass --to plaintext
# Warning: converting ass to plaintext may lose timing, word timing, performers, ...

utagoe convert plain.txt --to ttml
# Warning: converting plaintext to ttml: no timing info, everything starts at 0:00
```

## `utagoe util`

little helpers for files that are already in their final format:

- `lrc-compact INPUT`: scrubs enhanced word timing (`<mm:ss.xx>`) out for
  players that only read plain LRC. `.elrc` becomes `.lrc`, `.lrc` becomes
  `song.compact.lrc`. line stamps, headers, everything else stays
  byte-identical.
- `ass-minify INPUT.ass`: slims an ASS down for handing over. drops
  `Comment` events that aren't metadata (`UTAGOE:META`) or inline config
  (`UTAGOE:CONFIG`), strips `{...}` blocks with no karaoke timing in them
  (`{\k}` stays), removes styles nobody uses, deletes Aegisub garbage,
  embedded `[Fonts]`/`[Graphics]` sections, and stray `!` headers. timing,
  text, and metadata are untouched. writes `song.min.ass`.
- `keyframe-offset INPUT --by 120`: nudges every keyframe in a
  keyframes file earlier or later. bare numbers read as milliseconds
  (`--by -50` works too); append `s` for seconds (`--by 0.12s`).
  `--fps` says which video rate the frames refer to (100 by default).
  keyframes that fall below zero are dropped. writes
  `song.keyframes.shifted.txt`. handy when the detected song start
  isn't quite the downbeat: shift the file instead of regenerating
  it.
- `keyframe-snap INPUT.ass --keyframes song.keyframes.txt`: pulls
  line boundaries onto the nearest keyframe, so hand-timed lines land
  on beats. start and end snap independently, only within `--max-drift`
  milliseconds (100 by default); farther lines stay put, and lines
  never collapse. metadata and config comments (`UTAGOE:META`,
  `UTAGOE:CONFIG`) are untouched. writes `song.snapped.ass`.
  `--keyframes` can be omitted: snap looks up the `Keyframes File`
  Aegisub garbage entry first (which `init --keyframes` writes for
  you), then a `song.keyframes.txt` sidecar next to the ASS.

both take `-o/--output` and `-f/--force`, and tell you what they took out.
note: a minified ASS has lost its dummy length, so converting it to
TTML/Lyricsfile later falls back to `--dur` or the music prompt.

```sh
utagoe util lrc-compact song.elrc
# Created song.lrc
# Removed 34 word timestamp(s).

utagoe util ass-minify song.ass
# Created song.min.ass
# Removed 12 override block(s), 9 style(s), 2 comment(s), junk data.

utagoe util keyframe-offset song.keyframes.txt --by 120
# Created song.keyframes.shifted.txt
# Shifted 412 keyframe(s) by +0.120s (+12 frames at 100fps).

utagoe util keyframe-snap song.ass --keyframes song.keyframes.txt
# Created song.snapped.ass
# Snapped 10 start(s) and 11 end(s) across 12 line(s) (max drift 100ms).
```

## `utagoe lint [PATHS...]`

proofreads ASS lyric files against the `UGL-` rulebook (see
[lint](lint.md)).

```sh
utagoe lint [song.ass] [ass/] [--config utagoe.toml] [--disable UGL-101 UGL-202] [--list-codes] [--json] [--fix] [--dry-run]
```

- no args: lints `ass_dir` from your config (or `./ass` when there's none),
  going through subfolders too.
- args: `.ass` files, or folders (which get searched for `*.ass`
  recursively).
- `--config`: use this config file instead of the auto-found one.
- `--disable`: extra rules to switch off, on top of the config.
- `--list-codes`: print the whole code table and stop.
- `--json`: results as machine-readable `{summary, files}` on stdout
  (after fixing, when combined with `--fix`).
- `--fix`: fix what can be fixed safely, rewriting files in place. plays
  nicely with suppressions.
- `--dry-run`: show what `--fix` would do, without writing anything.

exit codes: `0` when clean or warnings-only, `1` when any error-level
`UGL-` issue fires. line numbers are Dialogue ordinals (`0` means
file-level).

## exit codes

- `0`: done, file written. `utagoe lint` also says `0` when clean or
  warnings-only.
- `1`: missing input, unknown format, bad file contents, or the output
  already exists (rerun with `--force`). `utagoe lint` says `1` when any
  error-level `UGL-` issue fires.

errors read like `error: invalid lyricsfile: lines[0].start_ms must not be
negative.` that's what broke and where, nothing more.
