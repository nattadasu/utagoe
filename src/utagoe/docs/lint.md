# lint

`utagoe lint` proofreads ASS lyric files. think of it as a second pair of
eyes that never gets tired. it reads every lyric line and checks the
spelling-style details humans always miss (a doubled space here, a
lowercase start there), plus the structural stuff (lines out of order,
karaoke timing that doesn't add up, a missing title). the rulebook builds
on `lint_lyrics.py` from
[lyrics-collection](https://github.com/nattadasu/lyrics-collection), a
curated collection of timed ASS lyrics kept by
[nattadasu](https://github.com/nattadasu). that script follows the
Musixmatch contribution guidelines (its `MX…` labels are renamed here to
`UGL-…`). utagoe adds timing, karaoke, and house-convention checks of its
own.

a typical session goes like this. you run `lint`, read what it found, fix
the real mistakes, suppress the deliberate ones (a stylized lowercase
chorus, say), and run it again until it's quiet. `--fix` handles the
mechanical half for you.

## features

- short codes for every rule (`UGL-101`, …), easy to look up and skip
- colored terminal output, quiet when there's nothing to say
- `--json` for scripts and CI
- skips for a line, a file, or everything
- `max_line_length` and `allowed_uppers` in `utagoe.toml`
- `lint --fix` rewrites whatever it safely can

## usage

```sh
# lint ass_dir from utagoe.toml (./ass when there's none)
utagoe lint

# lint just these files or folders
utagoe lint song.ass ass/

# machine-readable output for automation
utagoe lint --json

# leave these rules out
utagoe lint --disable UGL-101 UGL-202

# switch everything off (same as "all")
utagoe lint --disable "*"

# show every error code
utagoe lint --list-codes

# fix in place, or just peek at what would happen
utagoe lint --fix
utagoe lint --dry-run
```

anything error-level exits `1`, warnings-only or clean exits `0`. line
numbers count Dialogue events from 1 in file order (Comment lines don't
count). `0` means file-level (`UGL-311`, `UGL-804`).

## how to read the output

a run with problems looks like this:

```sh
utagoe lint demo.ass
# Linting 1 ASS file(s)...
#
# 📄 demo.ass
#
# Line 1 @ 00:01.00
#   ✗ UGL-101: hello world,
#          > First letter must be capitalized
#   ✗ UGL-201: hello world,
#          > Don't end lines with commas
# Line 2 @ 00:04.00
#   ✗ UGL-102: I LOVE you
#          > Don't use all caps for emphasis
```

each file gets a header with its path. under it, findings are grouped by
line. `Line 1 @ 00:01.00` is the first Dialogue event, starting one
second in. that timestamp is there so you can jump straight to the moment
in Aegisub. every finding shows its code, the line with the offending bit
highlighted, and a one-line explanation of what the rule wants.

at the end comes a summary table (files checked, files with issues,
errors, warnings) and a verdict. clean files are skipped silently in the
listing but still counted. all green ends with `All files passed
linting!`. any error ends with `Linting failed with errors` and exit `1`.
warnings alone end with `Linting passed with warnings` and exit `0`, so a
warning never breaks your scripts by itself.

## errors versus warnings

not every finding carries the same weight. errors are things that are
almost certainly wrong. a lowercase line start, a doubled space, lines out
of chronological order. warnings are matters of taste or context where the
linter can't be sure. an ellipsis written as three dots, a very long line,
a missing title. only errors fail the run.

the full warning list, so you know what you can leave for later: `UGL-304`
(ellipsis), `UGL-305` (multiline events), `UGL-307` (long lines),
`UGL-403` (arabic vowels), `UGL-601` (speech comma), and the whole
`UGL-801`–`805` project-convention family. everything else is an error.

## what the categories check

- **parse errors (`UGL-000`).** the file wouldn't parse at all. nothing
  else can run until this is fixed, so start here.
- **capitalization (`UGL-101`–`103`).** lyric lines start with a capital,
  without shouting in all caps or capitalizing every word. scripts without
  case (arabic, chinese, japanese, …) skip these checks entirely, and
  brand names like `iPhone` keep their lowercase start.
- **punctuation (`UGL-201`–`205`).** sung lines don't end with commas or
  periods, punctuation comes in ones, and spacing around it is exactly
  one space after, none before.
- **formatting and breaks (`UGL-301`–`312`).** the mechanical layer.
  single spaces, no stray spaces at the edges, straight quotes, real
  ellipsis characters, one lyric per event, karaoke tags in the bare
  `{\kN}` shape with durations that add up to the event length, one mode
  per file (karaoke or plain, not mixed), and well-formed ruby markup.
- **content and style (`UGL-401`–`405`).** what the words say. no square
  brackets, no asterisk censoring (a hyphen when the audio itself is
  bleeped), light arabic vowels, numbers above ten written as digits, and
  repetitions written out instead of `(x3)`.
- **non-vocal content (`UGL-501`–`502`).** sung lyrics only. structure
  labels like `(Verse - John)` and sound-effect notes like `*dial tone*`
  belong in section styles and comments, not in the sung text.
- **direct speech (`UGL-601`–`602`).** quoted speech reads naturally. a
  comma leads into the quote, and the quote itself starts capitalized.
- **timing and structure (`UGL-701`–`705`).** events run in chronological
  order, every event lasts longer than zero, and no line is empty or left
  holding the `Replace with lyrics` placeholder. lines that crawl (5 CPS
  or less) get a nudge past 10 seconds, and past 30 they read as an
  unmarked instrumental. overlapping lines are
  fine on purpose (ASS, TTML, and Lyricsfile all allow them), so no rule
  complains. converting to SRT or VTT clips the earlier end time to the
  next start and warns you.
- **project conventions (`UGL-801`–`805`, all warnings).** utagoe house
  style. known section styles, known Effect tokens in canonical casing,
  empty `Instrumental` lines, and a file with a title.

## configuration

the linter listens to the `[lint]` corner of `utagoe.toml`:

```toml
[lint]
disabled_rules = ["UGL-101"] # rules off everywhere
allowed_uppers = ["NASA"]    # exact-case words exempt from UGL-102
max_line_length = 80         # lines longer than this get a nudge
```

codes don't care about case. `UGL101` (no hyphen) and the old `MX101`
both work as nicknames and get normalized to `UGL-101`.

## error codes reference

### quick reference

| category            | codes       | examples                             |
| ------------------- | ----------- | ------------------------------------ |
| parse errors        | UGL-000     | file parsing issues                  |
| capitalization      | UGL-101–103 | first letter, all caps               |
| punctuation         | UGL-201–205 | commas, periods, spacing             |
| formatting & breaks | UGL-301–312 | spaces, quotes, karaoke              |
| content & style     | UGL-401–405 | brackets, numbers                    |
| non-vocal content   | UGL-501–502 | structure labels, sfx                |
| direct speech       | UGL-601–602 | comma before quotes                  |
| timing & structure  | UGL-701–705 | order, duration, empties, slow lines |
| project conventions | UGL-801–805 | styles, effects, title               |

### UGL-000: parse error

the ASS file wouldn't parse. make sure it's a genuine ASS subtitle file.

### UGL-1XX: capitalization

| code    | slug            | rule                              | bad example         | good example        |
| ------- | --------------- | --------------------------------- | ------------------- | ------------------- |
| UGL-101 | `first-capital` | first letter must be capitalized  | `the world`         | `The world`         |
| UGL-102 | `all-caps`      | no all caps for emphasis (strict) | `I LOVE you`        | `I love you`        |
| UGL-103 | `title-case`    | no title case                     | `Every Single Word` | `Every single word` |

note

- scripts without uppercase/lowercase (arabic, chinese, japanese, …) skip
  these checks entirely.
- brand names like `iPhone`, `iPad`, `eBay` are allowed their lowercase
  start.

### UGL-2XX: punctuation

| code    | slug                       | rule                                    | bad example     | good example            |
| ------- | -------------------------- | --------------------------------------- | --------------- | ----------------------- |
| UGL-201 | `trailing-comma`           | no trailing commas (incl. japanese 、)  | `I love you,`   | `I love you`            |
| UGL-202 | `trailing-period`          | no trailing periods (acronyms excepted) | `I love you.`   | `I love you` / `U.S.A.` |
| UGL-203 | `multiple-punctuation`     | no doubled punctuation (`...` excepted) | `What??`        | `What?`                 |
| UGL-204 | `space-before-punctuation` | no space before punctuation             | `Hello , world` | `Hello, world`          |
| UGL-205 | `space-after-punctuation`  | space after punctuation                 | `Hello,world`   | `Hello, world`          |

### UGL-3XX: formatting & line breaks

| code    | slug               | rule                                                | bad example               | good example         |
| ------- | ------------------ | --------------------------------------------------- | ------------------------- | -------------------- |
| UGL-301 | `double-space`     | single spaces only                                  | `Hello··world`            | `Hello world`        |
| UGL-302 | `edge-space`       | no leading/trailing spaces                          | `·Hello·`                 | `Hello`              |
| UGL-303 | `smart-quotes`     | straight `"` (U+0022), not curly `“”` (U+201C/201D) | `“Hello”`                 | `"Hello"`            |
| UGL-304 | `ellipsis`         | unicode ellipsis instead of three dots (warning)    | `Fading...`               | `Fading…`            |
| UGL-305 | `multiline`        | avoid `\N` or `\n` (warning)                        | `Line one\NLine two`      | separate events      |
| UGL-306 | `karaoke-tag`      | bare `{\kN}` karaoke only, no other overrides       | `{\i1}Hello` / `{\K20}Hi` | `Hello` / `{\k20}Hi` |
| UGL-307 | `line-length`      | line length exceeds maximum (warning)               | _length > 80 chars_       | _shorter lines_      |
| UGL-310 | `karaoke-duration` | karaoke durations must sum to event duration        | `{\k20}` on a 2s event    | durations ≈ event    |
| UGL-311 | `mixed-karaoke`    | one file, one mode: karaoke or plain                | mixed lines               | unify the file       |
| UGL-312 | `bad-ruby`         | well-formed ruby (`main\|reading`, `#` repeats)     | `明日\|` (empty reading)  | `明日\|あした`       |

notes

- UGL-306 only wants karaoke timing tags, and only the plain `{\kN}`
  shape: `{\K}`, `{\kf}`, `{\ko}`, `{\kt}` get flagged. normalize them
  to `{\kN}` by hand (or let `lint --fix` do it).
- UGL-310 gives you ±0.06s of slack for centisecond rounding.
- UGL-307 measures against `max_line_length` (`utagoe.toml`, though a
  per-file `UTAGOE:CONFIG` `MaxLineLength` wins).

### UGL-4XX: content & style

| code    | slug            | rule                                                | bad example        | good example     |
| ------- | --------------- | --------------------------------------------------- | ------------------ | ---------------- |
| UGL-401 | `brackets`      | no square brackets                                  | `[Verse] Hello`    | `Hello`          |
| UGL-402 | `censoring`     | no asterisk censoring (hyphen if audio is censored) | `F***`             | `Fuck` or `F-`   |
| UGL-403 | `arabic-vowels` | minimal arabic harakah (warning)                    | _excessive vowels_ | _minimal vowels_ |
| UGL-404 | `number-words`  | 11+ as digits (1–10 can be words)                   | `twenty dollars`   | `20 dollars`     |
| UGL-405 | `multiplier`    | no multipliers, transcribe fully                    | `La (x3)`          | `La la la`       |

note: UGL-403 pipes up when harakah pass 15% of arabic characters
(needs at least 5 arabic chars to say anything).

### UGL-5XX: non-vocal content

| code    | slug              | rule                | bad example         | good example  |
| ------- | ----------------- | ------------------- | ------------------- | ------------- |
| UGL-501 | `structure-label` | no structure labels | `(Verse - John)`    | remove labels |
| UGL-502 | `sound-effect`    | no sound effects    | `*dial tone* Hello` | `Hello`       |

### UGL-6XX: direct speech

| code    | slug             | rule                          | bad example     | good example     |
| ------- | ---------------- | ----------------------------- | --------------- | ---------------- |
| UGL-601 | `speech-comma`   | comma before quotes (warning) | `She said "hi"` | `She said, "Hi"` |
| UGL-602 | `speech-capital` | capitalize quoted text        | `"hello world"` | `"Hello world"`  |

### UGL-7XX: timing & structure

| code    | slug                    | rule                                    | bad example            | good example            |
| ------- | ----------------------- | --------------------------------------- | ---------------------- | ----------------------- |
| UGL-701 | `out-of-order`          | events in chronological order           | starts going backwards | sort by start           |
| UGL-702 | `zero-duration`         | duration must be positive               | end ≤ start            | extend the end          |
| UGL-703 | `empty-lyric`           | no empties, no leftover placeholder     | `Replace with lyrics`  | write the lyrics        |
| UGL-704 | `slow-line`             | ≤5 CPS past 10s is suspicious (warning) | short line, long event | split it or add `Break` |
| UGL-705 | `unmarked-instrumental` | ≤5 CPS past 30s is a gap (error)        | short line, huge event | mark it `Instrumental`  |

suppress either with `Lint:Skip:UGL-704` (or `:UGL-705`) on the line
when a slow line is genuinely meant that way.

note: overlapping lines are perfectly fine in ASS/TTML/Lyricsfile, so no
rule complains about them. `convert` to SRT/VTT clips earlier end times
to the next start (the later cue wins) and warns you.

### UGL-8XX: project conventions (warnings)

| code    | slug                | rule                            | bad example  | good example                              |
| ------- | ------------------- | ------------------------------- | ------------ | ----------------------------------------- |
| UGL-801 | `unknown-style`     | known section style             | style `Nope` | `Default Verse Chorus … Instrumental`     |
| UGL-802 | `unknown-effect`    | known Effect token              | `FROBNICATE` | `Break`, `Apple:Background`, `Lint:Skip…` |
| UGL-803 | `instrumental-text` | `Instrumental` lines stay empty | text on gap  | empty line, or a lyric style              |
| UGL-804 | `missing-title`     | file has a Title                | no title     | `UTAGOE:META` Title or `[Script Info]`    |
| UGL-805 | `effect-casing`     | canonical Effect casing         | `break`      | `Break` (`APPLE:BG` → `Apple:Background`) |

tokens in old casing still work. `UGL-805` just asks for the canonical
spelling.

## rule suppression

sometimes a line needs to break a rule on purpose. a stylized all-caps
shout, a lowercase intro that matches the recording, a line that must stay
long. suppression tells the linter "i meant that". three levels exist, and
the nearest instruction wins: a skip on the line beats a file-wide toggle,
which beats the global config.

as a rule of thumb, suppress as close to the exception as you can. a
one-off odd line gets a line skip. a whole file with its own conventions
(say, a track that's entirely lowercase) gets a file toggle at the top.
only project-wide house choices belong in `utagoe.toml` or `--disable`.

### line-level suppression

use the `Effect` field on ASS Dialogue lines (it gets along fine with
`Break`/`Apple:Background`):

```
# suppress all rules on this line
Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,Lint:Skip,the world is mine

# suppress specific rules (space-separated)
Dialogue: 0,0:00:03.00,0:00:05.00,Default,,0,0,0,Lint:Skip:UGL-101,iPhone is great
Dialogue: 0,0:00:05.00,0:00:07.00,Default,,0,0,0,Break Lint:Skip:UGL-101 Lint:Skip:UGL-202,shh
```

### file-wide suppression

use Comment lines with the actor `UTAGOE:CONFIG` and the effect
`Lint:Disable(s)` / `Lint:Enable(s)`. the text holds space-separated
codes or slugs (empty text means all rules). toggles work top to bottom
in event order:

```
# disable specific rules
Comment: 0,0:00:00.00,0:00:00.01,Default,UTAGOE:CONFIG,0,0,0,Lint:Disable,UGL-101 trailing-comma

# disable all rules (empty text)
Comment: 0,0:00:00.00,0:00:00.01,Default,UTAGOE:CONFIG,0,0,0,Lint:Disable,

# re-enable (empty text = everything)
Comment: 0,0:00:08.00,0:00:08.01,Default,UTAGOE:CONFIG,0,0,0,Lint:Enable,
```

**example:**

```
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Comment: 0,0:00:00.00,0:00:00.01,Default,UTAGOE:CONFIG,0,0,0,Lint:Disable,UGL-101 UGL-202
Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,the world is mine.
Comment: 0,0:00:05.00,0:00:05.01,Default,UTAGOE:CONFIG,0,0,0,Lint:Enable,UGL-101
Dialogue: 0,0:00:06.00,0:00:08.00,Default,,0,0,0,,The world is mine.
Comment: 0,0:00:08.00,0:00:08.01,Default,UTAGOE:CONFIG,0,0,0,Lint:Enable,
Dialogue: 0,0:00:09.00,0:00:11.00,Default,,0,0,0,,The world is mine
```

1. lines after the first Comment may use lowercase and periods
2. after the second Comment, capitals are back on but periods still pass
3. after the third Comment, every rule applies again

### global suppression

switch rules off for all files, from the command line or the config:

```sh
utagoe lint --disable UGL-101 UGL-202
```

```toml
[lint]
disabled_rules = ["UGL-101"]
```

### UGL-102 allowlist

any fully-uppercase word (2+ letters, punctuation stripped) gets flagged
unless it's listed. the list is the union of `utagoe.toml`
`allowed_uppers` and per-file inline config (exact case, please):

```
Comment: 0,0:00:00.00,0:00:00.01,Default,UTAGOE:CONFIG,0,0,0,Lint:AllowedUppers,NASA ADHD
```

the per-line escape hatch stays open too:
`Effect="Lint:Skip:UGL-102"`.

### per-file overrides

```
Comment: 0,0:00:00.00,0:00:00.01,Default,UTAGOE:CONFIG,0,0,0,MaxLineLength,42
```

`ass-minify` keeps `UTAGOE:CONFIG` comments, so these survive the trip.

## autofix

`utagoe lint --fix` rewrites fixable issues in place. `--dry-run` shows
you without touching anything:

```sh
utagoe lint song.ass --fix
utagoe lint --dry-run
```

the usual loop is `lint`, then `--fix`, then `lint` again to see what
still needs your eyes. after fixing, utagoe reports how many issues it
fixed across how many lines and files, then re-lints so the output you
see is the new state of the files.

it respects suppression. skipped or disabled rules are left alone. text
edits never mangle `{...}` blocks: karaoke variants melt down to bare
`{\kN}`, other blocks get dropped.

fixed for you: `UGL-101`–`103`, `201`–`205`, `301`–`304`, `306`, `401`,
`404`, `501`, `502`, `601`, `602`, `701` (sorting), `702` (end becomes
start + 1s), `703` empty lines (dropped), `801` (back to `Default`),
`802` (unknown tokens dropped), `803` (back to `Default`), `805`
(canonical casing).

still wants a human: `UGL-305` (split the events), `307` (reword it),
`310` (retime the karaoke), `311` (unmix the file), `312` (fix the ruby),
`402` (decensor), `403` (harakah), `405` (write out the repeats), `703`
placeholder (write the actual lyrics), `804` (give it a title). the
command reports both counts when it's done.

## JSON output

`--json` gives you machine-readable output. clean files are left out of
the `files` list entirely, so an empty list means everything passed. each
issue carries its line number, code, level, message, the offending
snippet (`context`), the whole line (`full_line`), and the event start
time in seconds (`start_time`, handy for jumping to the moment in audio
tooling).

```json
{
  "summary": {
    "files_checked": 1,
    "files_with_issues": 1,
    "total_errors": 2,
    "total_warnings": 1
  },
  "files": [
    {
      "path": "example.ass",
      "errors": [
        {
          "line": 1,
          "code": "UGL-101",
          "message": "First letter must be capitalized",
          "level": "error",
          "context": "h",
          "full_line": "hello world",
          "start_time": 1.0
        }
      ],
      "warnings": []
    }
  ]
}
```

in CI, the exit code does the talking. warnings pass, errors fail:

```sh
utagoe lint ass/ --json > lint.json
# exit 1 here means an error-level issue showed up somewhere
```

## notes

- errors fail the lint (exit 1). warnings wave through.
- the nearest suppression wins: line, then file, then global.
- rule codes don't care about case (`UGL-101` = `ugl101` = `MX101`).
- `UGL-311` and `UGL-804` are file-level (reported on line `0`).
