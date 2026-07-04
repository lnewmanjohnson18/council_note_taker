# council-notes

Automated transcript extraction (and, eventually, summarization) for city
council meetings. Current scope: YouTube-hosted meetings and Cablecast
community-TV sites (`<org>.cablecast.tv`).

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e .[dev]
# optional, only needed for videos with no captions at all:
.\.venv\Scripts\python -m pip install -e .[asr]
```

## Usage

```powershell
council-notes transcript "https://www.youtube.com/watch?v=<id>" --out meeting.txt
# no captions? regenerate them locally with Whisper:
council-notes transcript "<url>" --asr-fallback --out meeting.txt
# find the 3 most recent council meetings on a Cablecast site, one file each:
council-notes cablecast "https://champaign-cablecast.cablecast.tv" --out-dir source_data\champaign_il
# bulk-download a whole archive (Champaign's pre-2026 archive is site 5, gallery 16);
# already-downloaded files are skipped, so the run is resumable:
council-notes cablecast "https://champaign-cablecast.cablecast.tv" --site 5 --gallery-id 16 `
  --count 0 --since 2015-01-01 --out-dir source_data\champaign_il
```

Output is a header (title, channel, source, duration) followed by cleaned
transcript text in `[HH:MM:SS]`-stamped paragraphs (~60s each, tunable with
`--paragraph-seconds`), ready to feed to a summarizer.

Python API: `council_notes.youtube.get_transcript(url, asr_fallback=True)`
and `council_notes.cablecast.get_transcript(site_url, show_id)` both return
the shared `Transcript` model (timed segments + metadata);
`council_notes.clean.to_text()` renders it.

## How transcripts are obtained

### Cablecast sites (`council_notes/cablecast/`)

Cablecast publishes two transcript artifacts we can use, no ASR needed:

1. **Transcript sidecars** (newer shows): machine-generated, speaker-diarized
   plain-text files next to each VOD. Inline speaker tags (`S1:`, `S2:`) are
   kept in the output because they help the summarizer track who said what.
2. **Caption tracks** (archived shows): the player's WebVTT subtitle file.
   Not advertised in the page data — the URL is derived from the show's VOD
   directory and probed. Clean punctuated broadcast captions, no speaker tags.

Discovery parses the site's gallery pages (e.g. "City Council Meetings")
for show tiles, following pagination; multi-site installs (Champaign keeps
pre-2026 meetings on `?site=5` of the same host) are supported via `--site`.
These hosts expose no usable public JSON API.

### YouTube (`council_notes/youtube/`)

**Approach 1 — rip existing captions** (`youtube/captions.py`, the default).
Two backends, tried in order:

1. `youtube-transcript-api` — hits YouTube's timedtext endpoint directly.
   Fast (a couple of seconds even for a 4-hour meeting), but YouTube
   sometimes IP-blocks it, especially from datacenter IPs.
2. `yt-dlp` — full page extraction, much more resilient. Used automatically
   when backend 1 fails for any reason other than "captions don't exist".

Manually-uploaded captions are preferred over auto-generated when both
exist. Cleaning (`clean.py`, shared by all sources) strips
`[Music]`/`[Applause]`-style annotations, `>>` speaker arrows, HTML
entities, and rolling-window duplicate lines.

**Approach 2 — regenerate captions with ASR** (`youtube/asr.py`, opt-in via
`--asr-fallback`). yt-dlp downloads the audio-only stream (m4a, no ffmpeg
needed), then faster-whisper transcribes it (PyAV decodes the audio, so no
system ffmpeg needed there either). Tries GPU first, falls back to CPU when
the CUDA runtime is missing. Expect roughly real-time or slower on CPU for
long meetings — this is why captions are the primary path.

## Verified against real meetings

- Fort Worth City Council, 2026-01-13 (2h51m): 3,901 clean segments, both
  caption backends agree.
- Arlington County Board Regular Meeting (4h9m): 6,065 segments, correct
  title/channel metadata.
- ASR path smoke-tested end-to-end (download → Whisper `base.en` → segments).
- Champaign, IL (Cablecast/CGTV): 3 most recent council meetings discovered
  and transcribed via published sidecar transcripts, with speaker labels.
- Champaign, IL archive (site 5): all 436 council meetings from 2015-01-06
  through 2025-12-16 extracted from WebVTT caption tracks.

Sample extracted transcripts are kept in `source_data/<municipality>/`.

Known caveat: municipal channels often pad streams with pre/post-roll promo
videos (PSAs, department profiles). Those appear in the transcript; trimming
to the actual proceedings is a job for the summarization stage (or a future
agenda-alignment step).

## Tests

```powershell
.\.venv\Scripts\python -m pytest
```
