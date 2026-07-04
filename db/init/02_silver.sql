-- Silver layer: summaries, per-subject sections, and the shared tag list.
-- Written idempotently (IF NOT EXISTS / ON CONFLICT) so it can be applied to
-- an existing database with `psql -f` as well as run by the image on a fresh
-- volume.

-- Curated list of large-scale topics. The summarizer prefers existing tags
-- and may append new ones when a section fits none.
CREATE TABLE IF NOT EXISTS tags (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- lowercase, one or two words, e.g. 'affordable housing'
    name        TEXT NOT NULL UNIQUE
                CHECK (name ~ '^[a-z0-9][a-z0-9./&''-]*( [a-z0-9./&''-]+)?$'),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- One summary per meeting (re-summarizing replaces it).
CREATE TABLE IF NOT EXISTS summaries (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    meeting_id  BIGINT NOT NULL UNIQUE REFERENCES meetings(id) ON DELETE CASCADE,
    summary     TEXT NOT NULL,
    model       TEXT,  -- provenance: which model generated it
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- A summary broken out by subject; each section carries one tag.
CREATE TABLE IF NOT EXISTS sections (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    summary_id  BIGINT NOT NULL REFERENCES summaries(id) ON DELETE CASCADE,
    position    INT NOT NULL,  -- order within the meeting
    subject     TEXT NOT NULL, -- short heading, e.g. 'Fare-free bus pilot'
    body        TEXT NOT NULL,
    tag_id      BIGINT NOT NULL REFERENCES tags(id),
    UNIQUE (summary_id, position)
);

CREATE INDEX IF NOT EXISTS sections_tag_idx ON sections (tag_id);
CREATE INDEX IF NOT EXISTS sections_summary_idx ON sections (summary_id);

-- Starter tag list (includes the canonical examples from the project brief).
INSERT INTO tags (name) VALUES
    ('public transportation'),
    ('homelessness'),
    ('affordable housing'),
    ('policing'),
    ('zoning'),
    ('city budget'),
    ('public works'),
    ('parks'),
    ('utilities'),
    ('economic development'),
    ('public health'),
    ('public safety'),
    ('education'),
    ('elections'),
    ('climate'),
    ('procedural')
ON CONFLICT (name) DO NOTHING;
