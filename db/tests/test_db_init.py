"""Tests for the source_data seed loader.

Parsing tests run offline against the bundled sample files. The load test is
an integration test (needs the container up) and rolls back its writes.
"""

from datetime import date

import psycopg
import pytest

from council_db import connect, find_transcripts, load_source_data
from council_db.db_init import (
    council_from_folder,
    default_source_dir,
    parse_transcript_file,
)

SOURCE_DIR = default_source_dir()
pytestmark = pytest.mark.skipif(
    not SOURCE_DIR.is_dir(), reason=f"sample data not found at {SOURCE_DIR}"
)


@pytest.fixture
def conn():
    try:
        connection = connect()
    except psycopg.OperationalError:
        pytest.skip("meetings database is not running (cd db && docker compose up -d)")
    yield connection
    connection.rollback()
    connection.close()


def test_council_from_folder():
    assert council_from_folder("champaign_il") == ("Champaign", "IL")
    assert council_from_folder("fort_worth_tx") == ("Fort Worth", "TX")
    assert council_from_folder("arlington_county_va") == ("Arlington County", "VA")
    with pytest.raises(ValueError):
        council_from_folder("nostate")


def test_parse_dated_champaign_file():
    path = next((SOURCE_DIR / "champaign_il").glob("2023-01-10_*.txt"))
    parsed = parse_transcript_file(path)
    assert parsed.council_name == "Champaign"
    assert parsed.council_state == "IL"
    assert parsed.meeting_date == date(2023, 1, 10)
    assert not parsed.transcript.startswith("#")  # header stripped
    assert parsed.transcript.startswith("[00:")     # body kept, timestamps intact


def test_parse_undated_file_returns_none():
    # Arlington's sample has no date in filename or header
    path = next((SOURCE_DIR / "arlington_county_va").glob("*.txt"))
    assert parse_transcript_file(path) is None


def test_load_into_clean_db(conn):
    # Clear the sample councils *within the rolled-back transaction* so the
    # insert path is exercised regardless of what's already committed.
    conn.execute(
        "DELETE FROM meetings WHERE (council_name, council_state) IN "
        "(('Champaign', 'IL'), ('Fort Worth', 'TX'))"
    )
    counts = load_source_data(SOURCE_DIR, conn=conn)
    assert counts["inserted"] >= 1
    # Arlington has no date in filename or header -> counted, never loaded
    assert counts["no_date"] >= 1
    assert counts["failed"] == 0

    loaded = find_transcripts("Champaign", "IL", include_transcript=False, conn=conn)
    assert len(loaded) >= 1
    assert loaded[0].transcript is None  # metadata-only fetch


def test_load_is_idempotent(conn):
    # Holds regardless of pre-existing rows: after one load, a second is a no-op.
    first = load_source_data(SOURCE_DIR, conn=conn)
    second = load_source_data(SOURCE_DIR, conn=conn)
    assert second["inserted"] == 0
    assert second["skipped"] == first["inserted"] + first["skipped"]
