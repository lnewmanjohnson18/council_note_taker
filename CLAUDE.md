# council_note_taker

Gatherer and summarizer for US city council meetings. The end goal is a three-part system:

1. **ETL pipeline** — automatically finds city council recordings (video, minutes, transcripts), ingests them into full-text transcripts, and stores them in a database.
2. **Analysis app** — generates summaries of those transcripts and populates content tags in the database.
3. **Front end** — lets users search the database of summaries by content and tag.

Each part of the system lives in its own top-level folder: `etl/`, `db/`, and `frontend/`. The ETL uses a **medallion structure**, one subfolder per layer:

- `etl/bronze/` — raw transcript extraction (YouTube + Cablecast)
- `etl/silver/` — Claude-generated summaries, subject sections, and topic tags
- `etl/gold/` — placeholder, not yet defined; will hold presentation/aggregate-ready data

## Current state

The bronze layer is a Python project rooted at `etl/bronze/`: the package is `council_notes` (src layout, Python >= 3.11), installable with `pip install -e .\etl\bronze[asr,dev]`. It exposes one CLI with two subcommands:

```
council-notes transcript <youtube-url> [--out FILE] [--lang en] [--no-timestamps]
              [--paragraph-seconds 60] [--asr-fallback] [--work-dir work]
council-notes cablecast <site-url> [--match "city council"] [--count 3]
              [--gallery-id N] [--site N] [--since YYYY-MM-DD] [--delay 0.5]
              [--out-dir DIR] [--lang en]
```

`cablecast` discovers the N most recent matching meetings on a site (`--count 0` = all, `--since` for a date floor) and writes one transcript file per meeting, skipping files that already exist (bulk runs are resumable). `--site` selects a sub-site on multi-site installs — e.g. Champaign's pre-2026 archive is `--site 5 --gallery-id 16` on the same host.

Output is a cleaned, timestamped plain-text transcript with a metadata header (title, channel, source, language, duration). There is no cross-municipality scraper/discovery yet.

The silver layer (`etl/silver/`, package `council_silver`, see `etl/silver/README.md`) summarizes bronze transcripts with Claude. `council-summarize <ids...>` or `council-summarize --all [--limit N]` pulls each transcript from `meetings`, makes one streaming Messages API call (`claude-opus-4-8`, adaptive thinking, structured-output JSON schema), and stores the result via `council_db.insert_summary()`: an overall summary plus per-subject sections, each carrying one tag. The prompt includes the current tag list; the agent prefers existing tags and may create new ones (normalized to 1-2 lowercase words). Re-running replaces a meeting's summary. Requires `ANTHROPIC_API_KEY` (or an `ant auth login` profile); its unit tests fake the client and run offline.

The database is a containerized Postgres under `db/` (see `db/README.md`): `docker compose up -d` from `db/` starts it, `init/*.sql` scripts create the schema on first run against an empty volume (`02_silver.sql` is idempotent and can also be applied live with `psql -f` — no volume reset). Bronze table: `meetings` (`council_name` e.g. `Champaign`, `council_state` USPS digraph e.g. `IL` — both CHECK-enforced — plus `meeting_date`, `transcript`). Silver tables: `tags` (unique 1-2-word lowercase names, seeded with 16 starter topics), `summaries` (one per meeting, FK cascade), `sections` (ordered per summary, each with a `tag_id`). All database work is container-based — no local Postgres install.

`db/` also holds `council_db`, the installable Python package (`pip install -e .\db[dev]`) the other components use to access the database. Bronze utils: `insert_transcript()`, `find_transcripts()` (per-municipality, with date filters and a metadata-only mode), `get_meeting()`, `get_stats()`, `split_council()`, plus `add_council_request()`/`list_council_requests()` over the `council_requests` table (`03_council_requests.sql`, idempotent) — user-requested councils queued for the future meeting finder, fed by the frontend's "Don't see yours?" form. Silver utils (`silver_utils.py`): `get_tags()`, `get_or_create_tag()`, `insert_summary()` (replaces on re-run, resolves/creates tags), `get_summary()`, `find_sections_by_tag()`, `unsummarized_meeting_ids()`. Connection resolution: explicit `conn=` kwarg (caller-managed transaction, no commit) > `COUNCIL_DB_DSN` env var > docker-compose defaults. Its tests are integration tests against the running container (auto-skipped when it's down) and roll themselves back.

Seeding: `council-db-init` (console script from `db_init.py`, needs only `council_db`/psycopg — not bronze's yt-dlp stack) populates `meetings` from `etl/bronze/source_data/`. It derives council from the folder name (`champaign_il` → `Champaign, IL`) and date from the filename's `YYYY-MM-DD` prefix (falling back to a `date:` header field), parses the `#`-comment header off each transcript, and inserts the body. Idempotent — skips meetings already present for the same council+date, and skips files with no determinable date. This is the first bronze→DB ingestion path; the general finder-driven ingestion is still to come.

The frontend is a containerized FastAPI app under `frontend/` (see `frontend/README.md`): a JSON API over `council_db` plus a no-build-step static UI (vanilla HTML/JS/CSS) for picking a state, filtering municipalities, browsing a council's meetings, and reading full transcripts. Its image is built from the repo root so it can install the sibling `db/` package, and its compose stack joins the db stack's network (`council-notes-db_default`, db hostname `postgres`) — start `db/` first, then `docker compose up -d --build` from `frontend/`, then open http://localhost:8001. Tag search is already in the API shape (`/api/tags`, `tag=` param returning 501) and shown disabled in the UI until the analysis stage populates tags. Its tests follow the db package's convention: integration tests against the running container, auto-skipped when it's down.

## Structure

```
etl/
  bronze/
    pyproject.toml
    src/council_notes/
      cli.py            argparse entry point (console script: council-notes)
      models.py         CaptionSegment and Transcript dataclasses (shared by all sources)
      clean.py          segment cleanup + paragraph rendering (to_text), source-agnostic
      youtube/
        captions.py     Approach 1: rip existing YouTube captions
        asr.py          Approach 2: download audio + Whisper (fallback)
      cablecast/
        site.py         gallery/show discovery on a Cablecast site (HTML parsing)
        transcripts.py  published transcript sidecar fetch + parse (speaker-diarized)
    tests/              pytest unit tests for clean.py and both sources' parsing
    source_data/        curated sample transcripts, one subfolder per municipality
  silver/
    pyproject.toml
    src/council_silver/
      summarizer.py     Claude call (streaming, structured output) + storage
      cli.py            console script: council-summarize
    tests/              unit tests with a faked Anthropic client (run offline)
    README.md
  gold/                 placeholder (README only)
db/
  docker-compose.yml    Postgres 18 (alpine) with named volume + healthcheck
  init/                 numbered SQL schema scripts, run once on first startup
                        (01 bronze: meetings; 02 silver: tags/summaries/sections, idempotent)
  pyproject.toml
  src/council_db/
    db_utils.py         bronze access: insert_transcript / find_transcripts / get_stats / ...
    silver_utils.py     silver access: get_tags / insert_summary / find_sections_by_tag / ...
    db_init.py          council-db-init console script: seed meetings from source_data
  tests/                integration tests (need the container up; roll back their writes)
  README.md             usage, connection info, schema and API reference
frontend/
  docker-compose.yml    frontend service; joins the db stack's docker network
  Dockerfile            built from repo root context (installs db/ + frontend/)
  pyproject.toml
  src/council_frontend/
    app.py              FastAPI app: JSON API + serves the static UI
    static/             index.html / app.js / style.css — the search UI, no build step
  tests/                API integration tests (need the db container up; clean up after)
  README.md             run instructions and API reference
```

### Transcript extraction design

`youtube.get_transcript()` (in `youtube/__init__.py`) is the high-level entry: captions first, ASR only as an opt-in fallback, then `clean_segments()` on whatever came back.

- **Captions** (`captions.py`) tries two backends in order: `youtube-transcript-api` (fast, but YouTube blocks it from cloud IPs) and `yt-dlp` (slower full-page extraction, resilient, also yields title/channel). Manual captions are preferred over auto-generated; language matching falls back to prefix match (`en` matches `en-US`, `en-orig`).
- **ASR** (`asr.py`) downloads the audio-only m4a stream via yt-dlp and transcribes with `faster-whisper` (decodes via PyAV — no system ffmpeg needed). It is an optional extra (`[asr]`) because the model download is large and most council channels have auto-captions. Tries GPU, falls back to CPU on CUDA runtime errors.
- **Cleanup** (`clean.py`) strips noise annotations (`[Music]`, `[Applause]`), `>>` speaker arrows, HTML entities, and rolling-window duplication, then joins segments into `[HH:MM:SS]`-stamped paragraphs (~60s each). It deliberately does not restore punctuation — the future summarization stage handles unpunctuated text.

- **Cablecast** (`cablecast/`) needs no ASR. Two artifact types, tried in order: (1) machine-generated, speaker-diarized transcript sidecars (`/vod/<id>-<slug>/transcript.<lang>.txt`, blocks of `HH:MM:SS,mmm<TAB>text` with inline `S<n>:` speaker tags, which we keep) — newer shows only; (2) the player's WebVTT caption track — exists for many archived shows too, unadvertised; the URL is derived from the show's VOD directory and probed, trying `captions.<lang>.vtt` (newer encodes) then unsuffixed `captions.vtt` (older encodes). Oldest VODs (Champaign: most of 2015–2019) are single-rendition HLS with no caption track and no embedded CEA-608 — those need the ASR path. Discovery parses gallery pages (`/gallery/<id>`, e.g. "City Council Meetings") for `/show/<id>` tiles, following `?page=N&page_size=50&offset=` pagination; multi-site installs are handled via `?site=N` on every route. There is no usable public JSON API on these hosts. `cablecast.get_transcript(base_url, show_id, site=None)` is the high-level entry; `Transcript.metadata["backend"]` records `cablecast-transcript` vs `cablecast-vtt`.

`Transcript.source` records provenance: `captions-manual` | `captions-auto` | `captions-provided` (station-published transcript) | `asr`.

## Technologies in place

- **yt-dlp** — video metadata, caption tracks, audio download
- **youtube-transcript-api** — lightweight caption fetch (primary, with yt-dlp fallback)
- **faster-whisper** (optional `[asr]` extra) — ASR when a video has no captions
- **pytest** — tests; run with `python -m pytest`
- setuptools build backend, stdlib elsewhere (argparse, dataclasses, urllib, logging)
- **Postgres 18 in Docker Compose** (`db/`) — transcript storage; schema bootstrapped from `db/init/*.sql`
- **psycopg 3** — database driver used by the `council_db` access package
- **anthropic SDK** (`etl/silver/`) — Claude summarization: `claude-opus-4-8`, adaptive thinking, streaming, structured outputs (`output_config.format`)
- **FastAPI + uvicorn in Docker Compose** (`frontend/`) — search API and static UI (vanilla JS, no node/build step)

## Not yet built (planned)

- **Discovery/scraping**: finding council meeting recordings and minutes across US municipalities (Cablecast per-site discovery exists; YouTube still needs a hand-supplied URL; no cross-municipality index yet)
- **Ingestion into the DB**: `council-db-init` bulk-loads the bundled `source_data/` transcripts into `meetings`; the live bronze CLI still writes to files, so wiring `council-notes` to insert directly (and a finder-driven ingestion) is next
- **Gold layer**: definition TBD
- **Storage evolution**: full-text search; a real migration tool (init scripts only run on a fresh volume; `02_silver.sql` was written idempotently as a stopgap)
- **Front-end silver integration**: the frontend's tag filter and `/api/tags` still return 501/disabled — wire them to `council_db.get_tags()` / `find_sections_by_tag()`, and surface summaries alongside transcripts

When adding these, keep the source-specific extraction pattern established by `youtube/`: a per-source subpackage producing the shared `Transcript` model, so downstream stages stay source-agnostic.

## Conventions

- `*.txt` files at the repo root and in `etl/` are gitignored — they are stray transcript dumps from manual CLI runs. Curated samples belong in `etl/bronze/source_data/`.
- `work/` is the ASR scratch directory (gitignored).
- The venv lives at the repo root (`.venv/`) and serves the `etl/bronze/`, `etl/silver/`, `db/`, and `frontend/` projects; run each project's tests with `<repo-root>\.venv\Scripts\python -m pytest` from its folder. Install order matters only for `council-db`: install `db/` before `etl/silver/`.
- Heavy imports (`yt_dlp`, `faster_whisper`, `youtube_transcript_api`) are deferred to inside functions so the CLI stays fast and optional deps stay optional.
- LLM calls follow the claude-api skill defaults: `claude-opus-4-8`, `thinking={"type": "adaptive"}`, streaming for long inputs, structured outputs via `output_config.format`; check `stop_reason` (`refusal`, `max_tokens`) before parsing.
