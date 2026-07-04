"""Integration tests for the frontend API — require the db container to be up.

Like the council_db tests, these skip when the database is unreachable. They
insert their own fixture rows and delete them afterwards (the API opens its
own connections, so a rollback-only fixture can't isolate it).
"""

import psycopg
import pytest
from fastapi.testclient import TestClient

import council_db
from council_frontend.app import app

MARKER = "__frontend_test__"


@pytest.fixture(scope="module")
def client():
    try:
        conn = council_db.connect()
    except psycopg.OperationalError:
        pytest.skip("meetings database is not running (cd db && docker compose up -d)")
    ids = [
        council_db.insert_transcript("Testville", "ZZ", d, f"{MARKER} meeting of {d}")
        for d in ("2026-01-05", "2026-02-02")
    ]
    with TestClient(app) as c:
        yield c
    conn.execute("DELETE FROM meetings WHERE id = ANY(%s)", (ids,))
    conn.execute(
        "DELETE FROM council_requests WHERE council_state = 'ZZ'"
    )
    conn.commit()
    conn.close()


def test_states_includes_fixture_state(client):
    states = client.get("/api/states").json()
    zz = next(s for s in states if s["state"] == "ZZ")
    assert zz["meetings"] >= 2


def test_council_search_filters_by_name(client):
    hits = client.get("/api/councils", params={"state": "ZZ", "q": "testv"}).json()
    assert any(c["name"] == "Testville" for c in hits)
    misses = client.get("/api/councils", params={"state": "ZZ", "q": "nope"}).json()
    assert all(c["name"] != "Testville" for c in misses)


def test_meetings_listing_and_detail(client):
    listing = client.get(
        "/api/meetings", params={"state": "ZZ", "name": "Testville"}
    ).json()
    assert [m["meeting_date"] for m in listing] == sorted(
        m["meeting_date"] for m in listing
    )
    assert all("transcript" not in m for m in listing)

    detail = client.get(f"/api/meetings/{listing[0]['id']}").json()
    assert detail["council_name"] == "Testville"
    assert MARKER in detail["transcript"]


def test_meeting_not_found(client):
    assert client.get("/api/meetings/999999999").status_code == 404


def test_tag_search_is_explicitly_unavailable(client):
    resp = client.get(
        "/api/meetings", params={"state": "ZZ", "name": "Testville", "tag": "zoning"}
    )
    assert resp.status_code == 501
    assert client.get("/api/tags").json() == {"available": False, "tags": []}


def test_council_request_lifecycle(client):
    first = client.post(
        "/api/council-requests", json={"name": "Requestville", "state": "zz"}
    ).json()
    assert first == {"status": "queued", "name": "Requestville", "state": "ZZ"}

    repeat = client.post(
        "/api/council-requests", json={"name": "Requestville", "state": "ZZ"}
    ).json()
    assert repeat["status"] == "already_requested"

    have = client.post(
        "/api/council-requests", json={"name": "Testville", "state": "ZZ"}
    ).json()
    assert have["status"] == "already_have_meetings"
    assert have["meeting_count"] >= 2

    bad = client.post(
        "/api/council-requests", json={"name": "Oops, ZZ", "state": "ZZ"}
    )
    assert bad.status_code == 422


def test_index_serves_ui(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "Council Notes" in resp.text
