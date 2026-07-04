"""Integration tests — require the docker-compose Postgres to be running.

Each test runs inside a transaction that is rolled back, so the database is
left exactly as it was found.
"""

from datetime import date

import psycopg
import pytest

from council_db import (
    add_council_request,
    connect,
    find_transcripts,
    get_meeting,
    get_stats,
    insert_transcript,
    list_council_requests,
    split_council,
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


def test_insert_and_find_roundtrip(conn):
    meeting_id = insert_transcript(
        "Champaign", "IL", "2026-06-16", "[00:00:00] roll call...", conn=conn
    )
    found = find_transcripts("Champaign", "IL", on="2026-06-16", conn=conn)
    ids = [m.id for m in found]
    assert meeting_id in ids
    meeting = next(m for m in found if m.id == meeting_id)
    assert meeting.transcript == "[00:00:00] roll call..."
    assert meeting.meeting_date == date(2026, 6, 16)
    assert meeting.council_state == "IL"


def test_state_is_normalized_to_uppercase(conn):
    meeting_id = insert_transcript("Urbana", "il", "2026-06-01", "text", conn=conn)
    [meeting] = [
        m for m in find_transcripts("Urbana", "IL", conn=conn) if m.id == meeting_id
    ]
    assert meeting.council_state == "IL"


def test_find_date_range_and_ordering(conn):
    for day in ("2026-03-02", "2026-01-05", "2026-02-02"):
        insert_transcript("Rantoul", "IL", day, f"meeting of {day}", conn=conn)
    found = find_transcripts("Rantoul", "IL", since="2026-01-06", until="2026-03-01", conn=conn)
    assert [m.meeting_date for m in found] == [date(2026, 2, 2)]
    all_found = find_transcripts("Rantoul", "IL", conn=conn)
    dates = [m.meeting_date for m in all_found]
    assert dates == sorted(dates)


def test_find_without_transcript_body(conn):
    insert_transcript("Savoy", "IL", "2026-05-04", "a very long transcript", conn=conn)
    [meeting] = find_transcripts("Savoy", "IL", include_transcript=False, conn=conn)
    assert meeting.transcript is None
    assert meeting.meeting_date == date(2026, 5, 4)


def test_get_meeting(conn):
    meeting_id = insert_transcript(
        "Decatur", "IL", "2026-05-18", "[00:00:00] call to order", conn=conn
    )
    meeting = get_meeting(meeting_id, conn=conn)
    assert meeting is not None
    assert meeting.council_name == "Decatur"
    assert meeting.transcript == "[00:00:00] call to order"
    meta_only = get_meeting(meeting_id, include_transcript=False, conn=conn)
    assert meta_only.transcript is None
    assert get_meeting(-1, conn=conn) is None


def test_stats(conn):
    before = get_stats(conn=conn)
    insert_transcript("Mahomet", "IL", "2026-04-07", "x", conn=conn)
    insert_transcript("Mahomet", "IL", "2026-04-21", "y", conn=conn)
    insert_transcript("Madison", "WI", "2026-04-14", "z", conn=conn)
    stats = get_stats(conn=conn)
    assert stats.total_meetings == before.total_meetings + 3
    mahomet = next(
        s for s in stats.by_council
        if (s.council_name, s.council_state) == ("Mahomet", "IL")
    )
    assert mahomet.meeting_count == 2
    assert mahomet.first_meeting == date(2026, 4, 7)
    assert mahomet.last_meeting == date(2026, 4, 21)
    assert stats.earliest_meeting <= date(2026, 4, 7)
    assert stats.latest_meeting >= date(2026, 4, 21)


def test_council_request_queue_and_dedupe(conn):
    request, created = add_council_request("Tuscola", "il", conn=conn)
    assert created
    assert (request.council_name, request.council_state) == ("Tuscola", "IL")
    again, created_again = add_council_request("Tuscola", "IL", conn=conn)
    assert not created_again
    assert again.id == request.id
    queued = list_council_requests(conn=conn)
    assert [r.id for r in queued if r.id == request.id] == [request.id]
    with pytest.raises(ValueError):
        add_council_request("Tuscola, IL", "IL", conn=conn)


def test_rejects_bad_input(conn):
    with pytest.raises(ValueError):
        insert_transcript("Champaign, IL", "IL", "2026-06-16", "x", conn=conn)
    with pytest.raises(ValueError):
        insert_transcript("Champaign", "Illinois", "2026-06-16", "x", conn=conn)
    with pytest.raises(ValueError):
        insert_transcript("Champaign", "IL", "2026-06-16", "   ", conn=conn)


def test_split_council():
    assert split_council("Champaign, IL") == ("Champaign", "IL")
    assert split_council("  St. Louis ,  mo ") == ("St. Louis", "MO")
    with pytest.raises(ValueError):
        split_council("Champaign Illinois")
