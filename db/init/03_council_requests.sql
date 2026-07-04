-- Councils users have asked us to start collecting: the work queue for the
-- future automated meeting finder. Idempotent, like 02_silver.sql, so it can
-- be applied to an existing database without a volume reset:
--   docker compose exec -T postgres psql -U council -d council_notes -f - < init/03_council_requests.sql

CREATE TABLE IF NOT EXISTS council_requests (
    id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- same shape as meetings.council_name / council_state
    council_name   TEXT NOT NULL CHECK (council_name <> '' AND council_name !~ ','),
    council_state  CHAR(2) NOT NULL CHECK (council_state ~ '^[A-Z]{2}$'),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- a council only needs requesting once, however many users ask
    UNIQUE (council_state, council_name)
);
