# db

Containerized Postgres that stores meeting transcripts, plus `council_db`, the Python package the rest of the application uses to talk to it. Everything database-related runs in Docker — no local Postgres install.

## Running the database

```sh
cd db
docker compose up -d          # start (initializes schema on first run)
docker compose down           # stop, keep data
docker compose down -v        # stop and wipe data (re-runs init/ next start)
```

Connect with psql inside the container:

```sh
docker compose exec postgres psql -U council -d council_notes
```

Or from the host: `postgresql://council:council@localhost:5432/council_notes`

Defaults (db `council_notes`, user/password `council`, port `5432`) can be overridden with `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_PORT`, e.g. via a `db/.env` file.

## Seeding sample data

After starting the container, populate `meetings` from the transcripts bundled
in `etl/bronze/source_data/`:

```sh
council-db-init            # requires: pip install -e .\db
```

It parses each transcript file, derives the council from the folder name
(`champaign_il` → `Champaign, IL`) and the meeting date from the filename's
`YYYY-MM-DD` prefix (falling back to a `date:` header field), and inserts it.
Re-running is safe — a meeting already present for the same council and date is
skipped, and files with no determinable date (e.g. the Arlington sample) are
reported and skipped. Point it elsewhere with `--source-dir DIR`. Only needs
the `council_db` package (psycopg) — not the bronze ETL's yt-dlp/Whisper stack.

## Schema

`init/` holds numbered SQL scripts that the official Postgres image runs, in order, when the data volume is first created. They do NOT re-run on an existing volume — after changing the schema, either add a new numbered script and `docker compose down -v`, or apply the change manually.

### meetings

| column        | type        | notes                                              |
|---------------|-------------|----------------------------------------------------|
| id            | bigint      | identity primary key                               |
| council_name  | text        | municipality, e.g. `Champaign` (no commas, non-empty) |
| council_state | char(2)     | USPS digraph, e.g. `IL` (CHECK-enforced uppercase) |
| meeting_date  | date        |                                                    |
| transcript    | text        | full cleaned transcript                            |
| created_at    | timestamptz | defaults to `now()`                                |

Indexed on `(council_state, council_name, meeting_date)`. Not unique — a council can hold multiple sessions in a day.

### Silver layer (02_silver.sql)

- **tags** — shared topic list; `name` is unique, CHECK-enforced to 1-2 lowercase words (e.g. `affordable housing`). Seeded with 16 starter tags.
- **summaries** — one row per meeting (`meeting_id` unique, FK cascade); `summary` text plus `model` provenance.
- **sections** — a summary's subjects in order (`summary_id` + `position` unique); `subject` heading, `body`, and a `tag_id` FK. Indexed by tag for tag search.

`02_silver.sql` is idempotent (`IF NOT EXISTS` / `ON CONFLICT`), so it can be applied to an existing database with `docker compose exec -T postgres psql -U council -d council_notes -f - < init/02_silver.sql` — no volume reset needed.

### council_requests (03_council_requests.sql)

Councils users have asked us to collect — the work queue for the future
automated meeting finder. Same `council_name`/`council_state` shape and CHECKs
as `meetings`, plus `created_at`; unique on `(council_state, council_name)` so
a council is only queued once. Idempotent script, applied the same way as
`02_silver.sql`.

## council_db (Python access utilities)

Installable package (`pip install -e .\db[dev]` from the repo root) used by the ETL, analysis app, and frontend:

```python
from council_db import (
    insert_transcript, find_transcripts, get_meeting, get_stats, split_council,
    add_council_request, list_council_requests,
    get_tags, get_or_create_tag, insert_summary, get_summary,
    find_sections_by_tag, unsummarized_meeting_ids,
)

meeting_id = insert_transcript("Champaign", "IL", "2026-06-16", transcript_text)

meetings = find_transcripts("Champaign", "IL")                      # all, oldest first
meetings = find_transcripts("Champaign", "IL", on="2026-06-16")     # single date
meetings = find_transcripts("Champaign", "IL", since="2026-01-01", until="2026-06-30")
listing  = find_transcripts("Champaign", "IL", include_transcript=False)  # metadata only

meeting = get_meeting(meeting_id)   # one meeting by id, None if absent
meeting = get_meeting(meeting_id, include_transcript=False)

stats = get_stats()   # totals + per-council meeting counts and date ranges

split_council("Champaign, IL")  # -> ("Champaign", "IL"), for legacy combined labels

# meeting-finder request queue
request, created = add_council_request("Springfield", "IL")  # idempotent
queue = list_council_requests()                              # oldest first

# silver layer
tags = get_tags()                              # all current tags, alphabetical
tag = get_or_create_tag("noise ordinances")    # normalized; created if new
summary_id = insert_summary(meeting_id, "Overall...", [
    {"subject": "Bus route 5", "body": "...", "tag": "public transportation"},
], model="claude-opus-4-8")                    # replaces any prior summary
summary = get_summary(meeting_id)              # .summary, .sections (ordered, tag names inlined)
sections = find_sections_by_tag("policing")    # across all meetings, newest first
ids = unsummarized_meeting_ids()               # work queue for the summarizer
```

The connection comes from the `COUNCIL_DB_DSN` env var, falling back to the docker-compose defaults. Every function also takes `conn=` to run inside a caller-managed transaction (no commit); without it, each call opens its own connection and commits.

Tests in `tests/` are integration tests: they run against the compose container (skipped if it isn't up) and roll back everything they insert. Run with `..\.venv\Scripts\python -m pytest` from `db/`.
