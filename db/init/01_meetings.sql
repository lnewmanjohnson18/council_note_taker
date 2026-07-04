-- Initial schema. Scripts in this directory run in filename order, and only
-- when the data volume is empty (first `docker compose up`). Schema changes
-- after that need a new numbered migration script plus a volume reset, until
-- a real migration tool is adopted.

CREATE TABLE meetings (
    id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- municipality name, e.g. 'Champaign' (no state suffix)
    council_name   TEXT NOT NULL CHECK (council_name <> '' AND council_name !~ ','),
    -- USPS state digraph, e.g. 'IL'
    council_state  CHAR(2) NOT NULL CHECK (council_state ~ '^[A-Z]{2}$'),
    meeting_date   DATE NOT NULL,
    transcript     TEXT NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX meetings_council_idx ON meetings (council_state, council_name, meeting_date);
