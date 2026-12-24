# karaoke

a syllable is a bit of text with a start time and a duration. in ASS
that's a `{\k}` tag followed by its text, and utagoe turns those chunks
into word timing for every other format. this page also covers japanese
ruby text.

## basic syllables

`{\k20}` means "what comes after me lasts 20 centiseconds" (`{\k100}` is
one second). a line just alternates tags and text:

```
{\k20}Hel{\k20}lo {\k160}world
```

`Hel` for 0.20s, `lo ` for 0.20s, `world` for 1.60s. words start at the
line start and chain back to back. out in the wild you'll also meet
`{\K}`, `{\kf}`, and `{\ko}`. for timing they're all the same "this
long".

two things to keep in mind when converting:

- spaces live _inside_ words (`lo ` keeps its trailing space), so joining
  the words gives you the exact line back.
- the last word has no tag after it to box it in, so it runs to the line
  end. that's what keeps line ends steady across round-trips.

## furigana (ruby text)

japanese lyrics pair kanji with a small reading floating above (like html
`<ruby>`). most formats have nowhere to put ruby, so utagoe leaves the
readings behind on export there. the main text keeps its full timing, and
readings left behind can't come back on import. ASS and WebVTT keep them.

a pipe glues a reading onto the syllable before it:

```
{\k5}明日|あした
```

main text `明日`, reading `あした`, 0.05s. plain ASCII `|` (U+007C) and
fullwidth `｜` (U+FF5C, the kind japanese IMEs type) both count.

### repeat syllables

one kanji can stretch across several reading parts, each with its own
timing. `#` as the main text means "this highlight stretches the
_previous_ syllable a little further":

```
{\k5}明日|あ{\k10}#|し{\k5}#|た
```

one word `明日` lasting 0.05 + 0.10 + 0.05 = 0.20s, its reading lighting
up in three pieces (`あ`, `し`, `た`). on export it melts into one 0.20s
span. fullwidth `＃` (U+FF03) works too.

### layout controls

readings next to each other melt into one centered block unless you pry
them apart. put one of these first in the reading, right after the pipe:

- `!`: break here, don't melt into the previous reading.
- `<`: a break that may drift left past the main text edge to stay
  centered.

both have fullwidth twins (`！` U+FF01, `＜` U+FF1C). they disappear along
with the readings on export and only matter to ASS renderers.

## cheat sheet

| char | codepoints     | where                         | meaning                                                |
| ---- | -------------- | ----------------------------- | ------------------------------------------------------ |
| `\|` | U+007C, U+FF5C | between main text and reading | glues furigana onto the syllable                       |
| `#`  | U+0023, U+FF03 | instead of main text          | stretches the previous syllable with another highlight |
| `!`  | U+0021, U+FF01 | first char of the reading     | break, don't melt into the previous reading            |
| `<`  | U+003C, U+FF1C | first char of the reading     | break, may drift left of the main text                 |

## per direction

- **ASS → anything**: main text with chained timing, repeats melted down,
  controls dropped. formats without ruby lose the readings. WebVTT writes
  `<ruby>main<rt>reading</rt></ruby>`.
- **anything → ASS**: syllables become plain `{\k}` tags, or
  `main|reading` when the source had ruby (ASS, WebVTT word cues). plain
  lines pass through untouched. a `|` there is just a pipe.
- a repeat with no previous syllable (a malformed file) gets skipped, but
  its time still passes so nothing after it slips out of sync.
