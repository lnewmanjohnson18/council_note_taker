# silver layer — summarization & tagging

Takes raw transcripts from the bronze layer (`meetings` table), spins up a
Claude agent per meeting, and stores the result in the silver tables:

- **summaries** — one overall meeting summary per meeting (replaced on re-run)
- **sections** — the summary broken out by subject, in meeting order, each
  carrying exactly one tag
- **tags** — the shared list of large-scale topics; the agent strongly prefers
  existing tags and may create a new one when nothing fits

## Usage

Requires the db container running and Anthropic credentials
(`ANTHROPIC_API_KEY`, or an `ant auth login` profile).

```sh
council-summarize 42 43            # specific meeting ids
council-summarize --all            # every meeting without a summary
council-summarize --all --limit 5  # dip a toe first
```

Install (from repo root, db package first): `pip install -e .\db -e .\etl\silver[dev]`

## How it works

`summarizer.generate_summary()` makes one streaming Messages API call per
meeting — model `claude-opus-4-8`, adaptive thinking, and a structured-output
JSON schema (`output_config.format`) so the response is guaranteed parseable
`{summary, sections: [{subject, body, tag}]}`. The prompt includes the current
tag list from the database and the full timestamped transcript; council
meetings run to hours of text, hence streaming. Tags are normalized (lowercase,
max two words) before storage; unknown tags are created via
`council_db.get_or_create_tag`.

`stop_reason` is checked before parsing: `refusal` and `max_tokens` raise
instead of storing garbage. Re-summarizing a meeting replaces its previous
summary and sections (`insert_summary` is idempotent per meeting).

Tests fake the Anthropic client, so `python -m pytest` runs offline with no
API key.
