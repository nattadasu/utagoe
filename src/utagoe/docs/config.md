# configuration

`utagoe.toml` is optional. life goes on fine without it. when you do have
one, utagoe finds it by walking up from wherever you run the command. or
you can pass one directly with `--config`.

```toml
[general]
root = { linux = "/music", windows = "D:/music", darwin = "/Users/you/Music" }
ass_dir = "ass"
auto_break_gap = "3s"

[lint]
disabled_rules = ["UGL-101"]
allowed_uppers = ["NASA"]
max_line_length = 80
```

## smart paths

when your music lives inside `root`, `init` mirrors its location under
`ass_dir` so your lyrics end up neatly arranged without you thinking
about it:

```sh
# root = /music, song at /music/jpop/artist/song.flac
utagoe init /music/jpop/artist/song.flac
# → ./ass/jpop/artist/song.ass
```

if the song is anywhere else, the `.ass` is simply written next to where you ran
the command.

the `[lint]` corner holds `disabled_rules` (canonical `UGL-XXX`, and the old
`MX` nicknames still work), `allowed_uppers` (words in exactly that
capitalization that `UGL-102` should leave alone), and `max_line_length`
(80 unless you say otherwise. a per-file `UTAGOE:CONFIG` `MaxLineLength`
inside the ASS itself wins over this). the whole rulebook is at
[lint](lint.md).

back in `[general]`, `auto_break_gap` sets how much silence counts
as a break when converting to LRC/ELRC, Lyricsfile, and TXT (`3s`
unless you say otherwise. `3000`, `3000ms`, `300cs` all work, `off`
turns automatic marks off while forced and trailing ones stay. a
per-file `AutoBreakGap` in the ASS wins).
