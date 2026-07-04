"""Integration tests for the silver-layer utils — same conventions as
test_db_utils: they need the compose Postgres and roll back all writes."""

import psycopg
import pytest

from council_db import (
    connect,
    find_sections_by_tag,
    get_or_create_tag,
    get_summary,
    get_tags,
    insert_summary,
    insert_transcript,
    normalize_tag,
    unsummarized_meeting_ids,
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


@pytest.fixture
def meeting_id(conn):
    return insert_transcript(
        "Testville", "IL", "2026-06-16", "[00:00:00] roll call...", conn=conn
    )


def test_get_tags_includes_seed_tags(conn):
    names = [t.name for t in get_tags(conn=conn)]
    assert "affordable housing" in names
    assert "public transportation" in names
    assert names == sorted(names)


def test_get_or_create_tag(conn):
    before = len(get_tags(conn=conn))
    tag = get_or_create_tag("  Noise  Ordinances ", conn=conn)
    assert tag.name == "noise ordinances"
    assert len(get_tags(conn=conn)) == before + 1
    again = get_or_create_tag("noise ordinances", conn=conn)
    assert again.id == tag.id
    assert len(get_tags(conn=conn)) == before + 1


def test_normalize_tag_rejects_bad_names():
    with pytest.raises(ValueError):
        normalize_tag("three word tag")
    with pytest.raises(ValueError):
        normalize_tag("")


def test_insert_and_get_summary(conn, meeting_id):
    sections = [
        {"subject": "Bus route 5 expansion", "body": "Council debated...", "tag": "public transportation"},
        {"subject": "Winter shelter funding", "body": "Approved 6-1...", "tag": "homelessness"},
    ]
    insert_summary(meeting_id, "Overall summary.", sections, model="test-model", conn=conn)
    summary = get_summary(meeting_id, conn=conn)
    assert summary.summary == "Overall summary."
    assert summary.model == "test-model"
    assert [s.position for s in summary.sections] == [1, 2]
    assert summary.sections[0].tag == "public transportation"
    assert summary.sections[1].subject == "Winter shelter funding"


def test_insert_summary_creates_unknown_tags(conn, meeting_id):
    insert_summary(
        meeting_id,
        "s",
        [{"subject": "Chicken permits", "body": "b", "tag": "Urban Agriculture"}],
        conn=conn,
    )
    assert "urban agriculture" in [t.name for t in get_tags(conn=conn)]


def test_resummarize_replaces(conn, meeting_id):
    insert_summary(meeting_id, "first", [{"subject": "a", "body": "b", "tag": "zoning"}], conn=conn)
    insert_summary(meeting_id, "second", [], conn=conn)
    summary = get_summary(meeting_id, conn=conn)
    assert summary.summary == "second"
    assert summary.sections == []


def test_find_sections_by_tag(conn, meeting_id):
    insert_summary(
        meeting_id,
        "s",
        [{"subject": "Body cameras", "body": "b", "tag": "policing"}],
        conn=conn,
    )
    sections = find_sections_by_tag("policing", conn=conn)
    assert any(s.subject == "Body cameras" for s in sections)


def test_unsummarized_meeting_ids(conn, meeting_id):
    assert meeting_id in unsummarized_meeting_ids(conn=conn)
    insert_summary(meeting_id, "s", [], conn=conn)
    assert meeting_id not in unsummarized_meeting_ids(conn=conn)


def test_get_summary_absent(conn, meeting_id):
    assert get_summary(meeting_id, conn=conn) is None
