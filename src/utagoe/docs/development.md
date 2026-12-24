# development

## setup

```sh
uv sync
task qa   # lint + typecheck + test. keep it green.
```

## everyday commands

```sh
task test        # pytest
task test-cov    # same, with a coverage report
task lint        # ruff check + import order
task format      # ruff format
task typecheck   # mypy --strict
task clean       # sweep away caches and coverage leftovers
```

the quality bar is simple: `ruff check` clean, `mypy --strict` clean on
`src/`, tests green. the codebase likes small typed pieces. dataclasses
and `NamedTuple`s describe shapes, `TypedDict` covers fixed dicts, and
plain functions win over classes that don't earn their keep.

`docs/` is the source of truth for documentation. `src/utagoe/docs/` holds
byte-identical copies so `utagoe manual` works from an installed package.
plain copies, not symlinks (symlinks break Windows checkouts and survive
packaging only when the backend feels like it). copy edited pages over and
`test_docs_sync` will tell you if you forgot.

## layout

```
src/utagoe/
  cli.py            # typer commands (init, convert, ...)
  ass_builder.py    # building ASS documents
  ass_meta.py       # UTAGOE:META conventions, script headers
  audio.py          # measuring lengths, reading audio tags
  config.py         # finding and loading utagoe.toml
  lint/             # UGL- lyric linting (codes, linter, report)
  styles.py         # section styles
  utils/
    compact.py      # ELRC down to plain LRC
    fix.py          # the autofix behind lint --fix
    minify.py       # slimming ASS down
  lyrics/
    models.py       # Syllable, LyricLine, Metadata, ParsedLyrics
    karaoke.py      # {\k} parsing/serialization, furigana filtering
    kra.py          # KraParser (ESLyric karaoke)
    yrc.py          # YrcParser (NetEase)
    qrc.py          # QrcParser (QQ, encrypted files included)
    qrc_crypto.py   # QQ triple-DES + QMC unmasking, stdlib only
    krc.py          # KrcParser (Kugou, encrypted files included)
    lrc.py          # LrcParser
    txt.py          # TxtParser
    ttml.py         # TtmlConverter (Apple Music TTML)
    lyricsfile.py   # LyricsfileConverter + LyricsfileParser
    parser.py       # LyricsParser base class
tests/              # pytest suite, CLI runs included
```

## adding a format

1. add a `SomethingParser(LyricsParser)` with its `suffixes` under
   `lyrics/`, and register it in `_SIDECAR_PARSERS` if `init` should pick
   it up on its own.
2. for the full two-way trip, add a converter too: one method turning an
   ASS document into text, one parsing text back into `ParsedLyrics`.
   reuse `LyricLine`. don't invent a new shape.
3. teach `convert` the new suffixes (`_INPUT_SUFFIXES`, `_CONVERT_TARGETS`).
4. add tests shaped like the existing format tests, then run `task qa`.
