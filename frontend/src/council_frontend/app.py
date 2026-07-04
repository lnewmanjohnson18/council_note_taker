"""FastAPI app: JSON API over the meetings database plus the static search UI.

All database access goes through the ``council_db`` package; the connection is
whatever ``COUNCIL_DB_DSN`` points at (in the container, the compose Postgres).

Tag search is part of the API surface already (``/api/tags``, the ``tag``
query param) but returns "not available" until the analysis stage populates a
tags table — the UI shows the filter greyed out with a coming-soon note.
"""

from __future__ import annotations

from pathlib import Path

import psycopg
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import council_db

app = FastAPI(title="Council Notes", version="0.1.0")

_STATIC_DIR = Path(__file__).parent / "static"


def _guard_db(exc: psycopg.OperationalError) -> HTTPException:
    return HTTPException(
        status_code=503,
        detail="The meetings database is unreachable. Is the db container up?",
    )


@app.get("/api/stats")
def stats() -> dict:
    """Whole-database summary: totals plus one row per council."""
    try:
        s = council_db.get_stats()
    except psycopg.OperationalError as exc:
        raise _guard_db(exc)
    return {
        "total_meetings": s.total_meetings,
        "total_councils": s.total_councils,
        "earliest_meeting": s.earliest_meeting,
        "latest_meeting": s.latest_meeting,
    }


@app.get("/api/states")
def states() -> list[dict]:
    """States that have at least one meeting, with counts, for the state picker."""
    try:
        s = council_db.get_stats()
    except psycopg.OperationalError as exc:
        raise _guard_db(exc)
    by_state: dict[str, dict] = {}
    for c in s.by_council:
        entry = by_state.setdefault(
            c.council_state, {"state": c.council_state, "councils": 0, "meetings": 0}
        )
        entry["councils"] += 1
        entry["meetings"] += c.meeting_count
    return sorted(by_state.values(), key=lambda e: e["state"])


@app.get("/api/councils")
def councils(
    state: str = Query(..., min_length=2, max_length=2),
    q: str = Query("", description="Case-insensitive municipality name filter"),
) -> list[dict]:
    """Municipalities in a state (optionally name-filtered), with meeting counts."""
    try:
        s = council_db.get_stats()
    except psycopg.OperationalError as exc:
        raise _guard_db(exc)
    needle = q.strip().lower()
    return [
        {
            "name": c.council_name,
            "state": c.council_state,
            "meeting_count": c.meeting_count,
            "first_meeting": c.first_meeting,
            "last_meeting": c.last_meeting,
        }
        for c in s.by_council
        if c.council_state == state.upper()
        and (not needle or needle in c.council_name.lower())
    ]


@app.get("/api/meetings")
def meetings(
    state: str = Query(..., min_length=2, max_length=2),
    name: str = Query(..., min_length=1),
    tag: str | None = Query(None, description="Reserved: tag filtering"),
) -> list[dict]:
    """Meeting listing (metadata only) for one municipality, oldest first."""
    if tag is not None:
        raise HTTPException(
            status_code=501,
            detail="Tag search is not available yet — tags arrive with the analysis stage.",
        )
    try:
        found = council_db.find_transcripts(name, state, include_transcript=False)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except psycopg.OperationalError as exc:
        raise _guard_db(exc)
    return [
        {
            "id": m.id,
            "council_name": m.council_name,
            "council_state": m.council_state,
            "meeting_date": m.meeting_date,
            "created_at": m.created_at,
        }
        for m in found
    ]


@app.get("/api/meetings/{meeting_id}")
def meeting_detail(meeting_id: int) -> dict:
    """One meeting including its full transcript."""
    try:
        m = council_db.get_meeting(meeting_id)
    except psycopg.OperationalError as exc:
        raise _guard_db(exc)
    if m is None:
        raise HTTPException(status_code=404, detail=f"No meeting with id {meeting_id}")
    return {
        "id": m.id,
        "council_name": m.council_name,
        "council_state": m.council_state,
        "meeting_date": m.meeting_date,
        "created_at": m.created_at,
        "transcript": m.transcript,
    }


class CouncilRequestIn(BaseModel):
    name: str
    state: str


@app.post("/api/council-requests")
def request_council(body: CouncilRequestIn) -> dict:
    """Queue a council for the automated meeting finder (which isn't built yet).

    status: "queued" (new request) | "already_requested" | "already_have_meetings".
    """
    try:
        existing = council_db.find_transcripts(
            body.name, body.state, include_transcript=False
        )
        if existing:
            return {
                "status": "already_have_meetings",
                "name": existing[0].council_name,
                "state": existing[0].council_state,
                "meeting_count": len(existing),
            }
        request, created = council_db.add_council_request(body.name, body.state)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except psycopg.OperationalError as exc:
        raise _guard_db(exc)
    return {
        "status": "queued" if created else "already_requested",
        "name": request.council_name,
        "state": request.council_state,
    }


@app.get("/api/tags")
def tags() -> dict:
    """Tag vocabulary. Empty and unavailable until the analysis stage exists."""
    return {"available": False, "tags": []}


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(_STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")
