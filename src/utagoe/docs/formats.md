# formats

utagoe converts between twelve formats, every direction. conversions
that skip ASS still pass through an ASS document in memory, losing
exactly what an ASS round-trip would lose.

## what survives each hop

| thing             | ass                | ttml       | lyricsfile | kra        | yrc       | qrc         | krc       | elrc        | lrc  | vtt           | srt | plaintext |
| ----------------- | ------------------ | ---------- | ---------- | ---------- | --------- | ----------- | --------- | ----------- | ---- | ------------- | --- | --------- |
| line timing       | yes                | yes        | yes        | yes        | yes       | yes         | yes       | yes         | yes  | yes           | yes | no        |
| word timing       | yes                | `span`s    | `words`    | boundaries | `(s,d,0)` | `text(s,d)` | `<o,d,0>` | inline tags | no   | word cues     | no  | no        |
| sections          | yes                | song parts | no         | no         | no        | no          | no        | no          | no   | NOTEs         | no  | no        |
| performers        | Actor              | agents     | no         | no         | no        | no          | no        | no          | no   | voice + NOTEs | no  | no        |
| background vocals | `Apple:Background` | `x-bg`     | no         | no         | no        | no          | no        | no          | no   | NOTEs         | no  | no        |
| furigana          | `\|` syntax        | no         | no         | no         | no        | no          | no        | no          | no   | `<ruby>`      | no  | no        |
| title / language  | yes                | yes        | yes        | tags       | tags      | tags        | tags      | tags        | tags | title only    | no  | no        |
| artist / album    | yes                | no         | yes        | no         | tags      | tags        | tags      | tags        | tags | no            | no  | no        |

## things to know

### fidelity warnings

converting between rich and simple formats warns on stderr and carries on
either way: what got dropped going down, what's missing coming up.

### TTML quirks

TTML's `xml:lang` comes from `Language` (`english` becomes `en`, and so
on). missing or unfamiliar values become `und`. `body dur`
and Lyricsfile's `duration_ms` resolve as `--dur`, then the input file,
then a music-file prompt.

a TTML paragraph with no agent borrows the soloist when the file names
exactly one performer. with several performers, blanks stay blank.

an `Apple:Background` event overlapping or touching an earlier line by
the same performer is nested as a timed `x-bg` span in that line. the
parent paragraph's timing expands to contain the background vocal.

### Lyricsfile strictness

Lyricsfile parsing is strict about draft-1.0: bad versions, duplicate
keys, negative or backwards times, and instrumentals containing lines
all get rejected.

Lyricsfile's `offset_ms` shifts everything on the way in as a global
timing nudge. it's never written back out, since the draft calls it
unresolved.

### instrumental tracks and breaks

no lyrics means instrumental. going ASS → LRC/ELRC, an empty lyric set
comes out as just `[au:instrumental]` with every other metadata tag left
off. reading an LRC that carries `[au:instrumental]`, the tag doesn't
count as an author. the author comes from elsewhere or stays empty.

breaks survive where they fit. LRC/ELRC get bare `[mm:ss.xx]`
markers (empty lines, `Break` endings, and long silences — the
threshold is `auto_break_gap`, see [configuration](config.md)).
the last line always closes with one, so players know where it ends.
Lyricsfile `plain` and TXT get blank lines instead. everywhere else,
gaps stay implicit in line timing.

### KRA karaoke

KRA is ESLyric square-bracket karaoke: `[mm:ss.xxx]` word boundaries,
first stamp opens the line, a trailing stamp closes it. a bare
`[00:00.000]` just carries an in-between space and gets folded into the
previous word on import. export writes plain boundaries with no zero
stamps.

### YRC, QRC, and KRC word timing

YRC (NetEase) lines read `[start_ms,duration_ms]` with
`(start_ms,duration_ms,0)text` words in absolute time. QRC (QQ,
decrypted) keeps the same header but places the timing after the words:
`text(start_ms,duration_ms)`. KRC (Kugou) keeps the header with
`<offset_ms,duration_ms,0>text` words measured from the line start.

### encrypted QRC and KRC

KRC files usually arrive still scrambled (`krc1` blobs, XOR + zlib).
utagoe unscrambles them on import and always writes plain text
back out. QRC arrives scrambled too. that's API hex blobs, PC
`[offset:N]` files, and QMC-masked `.qm.qrc` caches. all three get
triple-DES unscrambled with nothing extra to install. QQ's XML wrapping
(`LyricContent="..."`, original `LyricType="1"` first) is removed
automatically.

### offsets and odd tags

`[offset:]` (milliseconds) in KRA/YRC/QRC/KRC nudges every timestamp on
import, just like LRC. KRC's `[language:]` holds base64 translations,
not a language name, so it's left alone for metadata.

### rounding, furigana, sidecars

ASS stores centiseconds, so millisecond values survive
approximately, never exactly.

furigana round-trips through ASS and WebVTT only (see
[karaoke](karaoke.md)).

sidecar import (see [cli](cli.md)) also accepts `.ttml`/`.xml`, skipping
files it can't read with a warning.
