# getting started

you'll need Python 3.10 or newer. [`uv`](https://docs.astral.sh/uv/) is the
easiest way in, `pip` works too. to measure song lengths utagoe tries
`mutagen` first, then `mediainfo` or `ffprobe` if you've got them.

for `utagoe util acoustid`, `fpcalc` (from `chromaprint`) is required on `PATH`:

- **Arch Linux**: `sudo pacman -S chromaprint`
- **Debian / Ubuntu**: `sudo apt install libchromaprint-tools`
- **Fedora**: `sudo dnf install chromaprint-tools`
- **openSUSE**: `sudo zypper install chromaprint-fpcalc`
- **Alpine Linux**: `apk add --no-cache chromaprint`
- **macOS (Homebrew)**: `brew install chromaprint`
- **Windows**: `winget install --id AcoustID.Chromaprint --exact` (or `scoop install chromaprint` / `choco install fpcalc`)

for `utagoe util acoustid`, `fpcalc` (from `chromaprint`) is required on `PATH`:

- **Arch Linux**: `sudo pacman -S chromaprint`
- **Debian / Ubuntu**: `sudo apt install libchromaprint-tools`
- **Fedora**: `sudo dnf install chromaprint-tools`
- **openSUSE**: `sudo zypper install chromaprint-fpcalc`
- **Alpine Linux**: `apk add --no-cache chromaprint`
- **macOS (Homebrew)**: `brew install chromaprint`
- **Windows**: `winget install --id AcoustID.Chromaprint --exact` (or `scoop install chromaprint` / `choco install fpcalc`)

## install

```sh
git clone https://github.com/nattadasu/utagoe
cd utagoe
uv sync
```

or:

```sh
pip install .
```

make sure it runs:

```sh
uv run utagoe --version
```

## first conversion

```sh
# song.flac  song.lrc
uv run utagoe init song.flac
# analyzing song.flac...
# duration: 215.40s
# found lyric file: song.lrc
# created song.ass
```

that gave you a `song.ass` with the lyrics loaded and the song's tags
filled out. open it in [Aegisub](https://www.aegisub.org/), get the timing
feeling right, then send it back out to the world:

```sh
uv run utagoe convert song.ass --to ttml --dur 215.4   # Apple Music
uv run utagoe convert song.ass --to lyricsfile        # LRCLIB
uv run utagoe convert song.ass --to srt               # plain subtitles
```

everything runs start to finish without stopping to ask questions, so it
fits easily into scripts. and it won't clobber files that already
exist. pass `--force` when you really mean it.

## instrumental tracks

have a song with no words in it? tell `init` not to search for lyrics:

```sh
utagoe init song.flac --no-lyrics
```

utagoe treats missing lyrics as instrumental. going to LRC/ELRC, an
instrumental comes out as just `[au:instrumental]` with no other metadata
tags. coming back the other way, an LRC carrying `[au:instrumental]` reads
fine too.

next: [cli](cli.md) for every flag, or [ASS conventions](ass-conventions.md)
if you're curious what's actually inside these files.
