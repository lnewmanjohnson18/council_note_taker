"""Utilities for the other parts of the application (ETL, analysis, frontend)
to read and write the meetings database.

Connection handling: every function takes an optional ``conn``. When one is
passed, the function runs inside the caller's transaction and does NOT commit
— the caller decides when to. When omitted, the function opens a short-lived
connection from ``COUNCIL_DB_DSN`` (or the docker-compose default) and commits
before returning, so one-shot calls just work:

    from council_db import insert_transcript
    insert_transcript("Champaign", "IL", "2026-06-16", text)
"""

from __future__ import annotations

import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime

import psycopg
from psycopg import Connection
from psycopg.rows import dict_row

# Matches the docker-compose defaults in db/docker-compose.yml
DEFAULT_DSN = "postgresql://council:council@localhost:5432/council_notes"

_STATE_RE = re.compile(r"^[A-Z]{2}$")
_COUNCIL_RE = re.compile(r"^\s*([^,]+?)\s*,\s*([A-Za-z]{2})\s*$")


@dataclass
class Meeting:
    id: int
    council_name: str
    council_state: str
    meeting_date: date
    transcript: str | None  # None when fetched with include_transcript=False
    created_at: datetime


@dataclass
class CouncilRequest:
    id: int
    council_name: str
    council_state: str
    created_at: datetime


@dataclass
class CouncilStats:
    council_name: str
    council_state: str
    meeting_count: int
    first_meeting: date
    last_meeting: date


@dataclass
class DatabaseStats:
    total_meetings: int
    total_councils: int
    earliest_meeting: date | None
    latest_meeting: date | None
    by_council: list[CouncilStats]


def connect(dsn: str | None = None) -> Connection:
    """Open a connection: explicit dsn > COUNCIL_DB_DSN env var > compose default."""
    return psycopg.connect(dsn or os.environ.get("COUNCIL_DB_DSN", DEFAULT_DSN))


@contextmanager
def _get_conn(conn: Connection | None):
    if conn is not None:
        yield conn
    else:
        # connection context manager commits on clean exit, rolls back on error
        with connect() as own:
            yield own


def split_council(council: str) -> tuple[str, str]:
    """Split a combined '<municipality>, <ST>' label into (name, state).

    Bridges the transcript-file headers, which still use the combined form.
    """
    match = _COUNCIL_RE.match(council)
    if not match:
        raise ValueError(
            f"Expected '<municipality>, <state digraph>' form, got {council!r}"
        )
    return match.group(1), match.group(2).upper()


def _normalize(council_name: str, council_state: str) -> tuple[str, str]:
    name = council_name.strip()
    state = council_state.strip().upper()
    if not name or "," in name:
        raise ValueError(
            f"council_name must be a bare municipality name, got {council_name!r}"
        )
    if not _STATE_RE.match(state):
        raise ValueError(f"council_state must be a 2-letter digraph, got {council_state!r}")
    return name, state


def _as_date(value: date | str) -> date:
    return date.fromisoformat(value) if isinstance(value, str) else value


def insert_transcript(
    council_name: str,
    council_state: str,
    meeting_date: date | str,
    transcript: str,
    *,
    conn: Connection | None = None,
) -> int:
    """Insert a meeting transcript; returns the new meeting id."""
    name, state = _normalize(council_name, council_state)
    if not transcript.strip():
        raise ValueError("transcript is empty")
    with _get_conn(conn) as c:
        row = c.execute(
            """
            INSERT INTO meetings (council_name, council_state, meeting_date, transcript)
            VALUES (%s, %s, %s, %s)
            RETURNING id
            """,
            (name, state, _as_date(meeting_date), transcript),
        ).fetchone()
    return row[0]


def find_transcripts(
    council_name: str,
    council_state: str,
    *,
    on: date | str | None = None,
    since: date | str | None = None,
    until: date | str | None = None,
    include_transcript: bool = True,
    conn: Connection | None = None,
) -> list[Meeting]:
    """Fetch a municipality's meetings, oldest first.

    ``on`` selects a single date; ``since``/``until`` bound an inclusive range.
    ``include_transcript=False`` returns metadata only (transcript=None) —
    transcripts run to hours of text, so skip them when listing.
    """
    name, state = _normalize(council_name, council_state)
    transcript_col = "transcript" if include_transcript else "NULL AS transcript"
    where = ["council_name = %s", "council_state = %s"]
    params: list = [name, state]
    if on is not None:
        where.append("meeting_date = %s")
        params.append(_as_date(on))
    if since is not None:
        where.append("meeting_date >= %s")
        params.append(_as_date(since))
    if until is not None:
        where.append("meeting_date <= %s")
        params.append(_as_date(until))

    query = f"""
        SELECT id, council_name, council_state, {transcript_col},
               meeting_date, created_at
        FROM meetings
        WHERE {" AND ".join(where)}
        ORDER BY meeting_date, id
    """
    with _get_conn(conn) as c:
        rows = c.cursor(row_factory=dict_row).execute(query, params).fetchall()
    return [Meeting(**row) for row in rows]


def add_council_request(
    council_name: str,
    council_state: str,
    *,
    conn: Connection | None = None,
) -> tuple[CouncilRequest, bool]:
    """Queue a council for the automated meeting finder.

    Idempotent: returns ``(request, True)`` when newly queued, or the existing
    row and ``False`` when that council was already requested.
    """
    name, state = _normalize(council_name, council_state)
    with _get_conn(conn) as c:
        cur = c.cursor(row_factory=dict_row)
        row = cur.execute(
            """
            INSERT INTO council_requests (council_name, council_state)
            VALUES (%s, %s)
            ON CONFLICT (council_state, council_name) DO NOTHING
            RETURNING id, council_name, council_state, created_at
            """,
            (name, state),
        ).fetchone()
        created = row is not None
        if row is None:
            row = cur.execute(
                """
                SELECT id, council_name, council_state, created_at
                FROM council_requests
                WHERE council_state = %s AND council_name = %s
                """,
                (state, name),
            ).fetchone()
    return CouncilRequest(**row), created


def list_council_requests(*, conn: Connection | None = None) -> list[CouncilRequest]:
    """All queued councils, oldest first — the meeting finder's work queue."""
    with _get_conn(conn) as c:
        rows = (
            c.cursor(row_factory=dict_row)
            .execute(
                """
                SELECT id, council_name, council_state, created_at
                FROM council_requests
                ORDER BY created_at, id
                """
            )
            .fetchall()
        )
    return [CouncilRequest(**row) for row in rows]


def get_meeting(
    meeting_id: int,
    *,
    include_transcript: bool = True,
    conn: Connection | None = None,
) -> Meeting | None:
    """Fetch a single meeting by id; None when it doesn't exist."""
    transcript_col = "transcript" if include_transcript else "NULL AS transcript"
    with _get_conn(conn) as c:
        row = (
            c.cursor(row_factory=dict_row)
            .execute(
                f"""
                SELECT id, council_name, council_state, {transcript_col},
                       meeting_date, created_at
                FROM meetings
                WHERE id = %s
                """,
                (meeting_id,),
            )
            .fetchone()
        )
    return Meeting(**row) if row else None


def get_stats(*, conn: Connection | None = None) -> DatabaseStats:
    """Summarize what meetings the database currently holds."""
    with _get_conn(conn) as c:
        cur = c.cursor(row_factory=dict_row)
        rows = cur.execute(
            """
            SELECT council_name, council_state,
                   count(*) AS meeting_count,
                   min(meeting_date) AS first_meeting,
                   max(meeting_date) AS last_meeting
            FROM meetings
            GROUP BY council_name, council_state
            ORDER BY council_state, council_name
            """
        ).fetchall()

    by_council = [CouncilStats(**row) for row in rows]
    return DatabaseStats(
        total_meetings=sum(s.meeting_count for s in by_council),
        total_councils=len(by_council),
        earliest_meeting=min((s.first_meeting for s in by_council), default=None),
        latest_meeting=max((s.last_meeting for s in by_council), default=None),
        by_council=by_council,
    )
