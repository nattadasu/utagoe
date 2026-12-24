# utagoe

a command-line toolkit for creating and convert to multiple lyric formats .

it's the successor to [ass-to-lrc](https://github.com/nattadasu/ass-to-lrc),
with a wider scope: scaffolding projects, converting more formats, and linting
your work.

utagoe is also to be planned to support project initialization and make your
lyric repository public and accessible

## install

needs Python 3.10+. [`uv`](https://docs.astral.sh/uv/) is the easiest way:

```sh
git clone https://github.com/nattadasu/utagoe
cd utagoe
uv sync
uv run utagoe --version
```

or:

```sh
pip install .
utagoe --version
```

`mutagen` (for song length) comes along automatically; `mediainfo` or
`ffprobe` are used as fallbacks.

## your first lyrics in 5 minutes

given `song.flac` and a lyric file next to it (`song.lrc`, `.qrc`, `.ttml`,
etc.):

```sh
uv run utagoe init song.flac
# Analyzing song.flac...
# Duration: 215.40s
# Found lyric file: song.lrc
# Created song.ass
```

`init` reads the song's tags, loads the first readable sidecar, and writes
`song.ass` to time in [Aegisub](https://www.aegisub.org/). Then export to
whatever your player supports:

```sh
uv run utagoe convert song.ass --to ttml --dur 215.4   # Apple Music
uv run utagoe convert song.ass --to lyricsfile          # LRCLIB
uv run utagoe convert song.ass --to lrc                 # classic players
uv run utagoe convert song.ass --to qrc                 # QQ word timing
```

It never asks questions (good for scripts) and never overwrites unless you pass
`--force` (`-f`). No lyrics on the track? `uv run utagoe init song.flac
--no-lyrics`.

## commands

| command | what it does |
|---------|--------------|
| `utagoe init MUSIC` | start a new ASS file from a song + sidecar lyrics |
| `utagoe convert IN --to FMT` | convert between any two formats |
| `utagoe util` | helpers: `lrc-compact`, `ass-minify`, `keyframe-offset`, `keyframe-snap`, `acoustid` |
| `utagoe lint` | proofread ASS files (`--fix` to auto-fix, `--list-codes` for rules) |
| `utagoe manual` | read the docs offline |

### `utagoe util acoustid [AUDIO]`: AcoustID fingerprint

get an AcoustID fingerprint for an audio file:

```sh
utagoe util acoustid song.flac
```

utagoe requires `fpcalc` or `chromaprint` on `PATH` (for example, via your OS
package manager: `chromaprint` on Arch/Fedora/Homebrew or `libchromaprint-tools`
on Debian/Ubuntu).

the fingerprint is printed to stdout and copied to your clipboard.

to store it in an ASS file, pass `--ass`:

```sh
utagoe util acoustid song.flac --ass song.ass
```

this finds (or creates) the line in `song.ass` where `Comment == True`,
`Effect == AccoustIDFingerprint`, and `Actor == UTAGOE:META`, and writes the
fingerprint into its `Text` field.

formats: `ass`, `ttml`, `lyricsfile`, `vtt`, `srt`, `kra`, `yrc`, `qrc`,
`krc`, `elrc`, `lrc`, `plaintext`. Encrypted QRC/QRC and KRC files decrypt
automatically (pure Python, nothing extra to install).

use `-o, --output` to pick where to write, `--audio` to name the music file,
`--dur` for song length in seconds, and `--lang` to override TTML's language.

## when things go wrong

- `Error: ... not found.` — check the path; utagoe never invents inputs.
- `Error: ... already exists (use --force to overwrite).` — rerun with `-f`.
- `Error: unsupported input format: ...` — that extension isn't lyrics to utagoe.
- `Warning: ...` — something was skipped or may lose fidelity; processing continues.

errors read like `error: invalid lyricsfile: lines[0].start_ms must not be
negative.` — what broke and where, nothing more.

## docs

longer guides in [`docs/`](docs/):

- [getting started](docs/getting-started.md) — install to first export
- [cli reference](docs/cli.md) — every command and flag
- [ASS conventions](docs/ass-conventions.md) — what's inside working files
- [karaoke](docs/karaoke.md) — syllables, word timing, furigana
- [configuration](docs/config.md) — `utagoe.toml` and library layout
- [lint](docs/lint.md) — the `UGL-` rulebook
- [metadata](docs/metadata.md) — how title/artist/album travel between formats
- [formats](docs/formats.md) — all 12 formats, fidelity, encryption notes
- [development](docs/development.md) — tests, style, releases

## development

```sh
task qa   # lint + typecheck + test
```

license: [MIT](LICENSE).
