"""Silver-layer access: summaries, sections, and the shared tag list.

Same connection contract as db_utils: pass ``conn=`` to join the caller's
transaction (no commit), omit it for a one-shot autocommitting call.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from psycopg import Connection
from psycopg.rows import dict_row

from .db_utils import _get_conn

# lowercase, one or two words — mirrors the CHECK constraint on tags.name
_TAG_RE = re.compile(r"^[a-z0-9][a-z0-9./&'-]*( [a-z0-9./&'-]+)?$")


@dataclass
class Tag:
    id: int
    name: str
    created_at: datetime


@dataclass
class Section:
    id: int
    summary_id: int
    position: int
    subject: str
    body: str
    tag_id: int
    tag: str  # denormalized tag name, filled on fetch


@dataclass
class Summary:
    id: int
    meeting_id: int
    summary: str
    model: str | None
    created_at: datetime
    sections: list[Section]


def normalize_tag(name: str) -> str:
    """Lowercase and collapse whitespace; raise if not a 1-2 word tag."""
    normalized = " ".join(name.lower().split())
    if not _TAG_RE.match(normalized):
        raise ValueError(
            f"tag must be one or two lowercase words, got {name!r}"
        )
    return normalized


def get_tags(*, conn: Connection | None = None) -> list[Tag]:
    """All current tags, alphabetical."""
    with _get_conn(conn) as c:
        rows = (
            c.cursor(row_factory=dict_row)
            .execute("SELECT id, name, created_at FROM tags ORDER BY name")
            .fetchall()
        )
    return [Tag(**row) for row in rows]


def get_or_create_tag(name: str, *, conn: Connection | None = None) -> Tag:
    """Return the existing tag with this (normalized) name, creating it if new."""
    normalized = normalize_tag(name)
    with _get_conn(conn) as c:
        cur = c.cursor(row_factory=dict_row)
        # upsert-then-select: DO NOTHING returns no row when the tag exists
        cur.execute(
            "INSERT INTO tags (name) VALUES (%s) ON CONFLICT (name) DO NOTHING",
            (normalized,),
        )
        row = cur.execute(
            "SELECT id, name, created_at FROM tags WHERE name = %s", (normalized,)
        ).fetchone()
    return Tag(**row)


def insert_summary(
    meeting_id: int,
    summary: str,
    sections: list[dict],
    *,
    model: str | None = None,
    conn: Connection | None = None,
) -> int:
    """Store a meeting summary and its subject sections; returns the summary id.

    ``sections`` is an ordered list of ``{"subject": str, "body": str,
    "tag": str}`` dicts; tags are resolved with get_or_create_tag. An existing
    summary for the meeting (and its sections, via cascade) is replaced —
    re-summarizing is idempotent.
    """
    if not summary.strip():
        raise ValueError("summary is empty")
    with _get_conn(conn) as c:
        c.execute("DELETE FROM summaries WHERE meeting_id = %s", (meeting_id,))
        row = c.execute(
            """
            INSERT INTO summaries (meeting_id, summary, model)
            VALUES (%s, %s, %s)
            RETURNING id
            """,
            (meeting_id, summary, model),
        ).fetchone()
        summary_id = row[0]
        for position, section in enumerate(sections, start=1):
            tag = get_or_create_tag(section["tag"], conn=c)
            c.execute(
                """
                INSERT INTO sections (summary_id, position, subject, body, tag_id)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (summary_id, position, section["subject"], section["body"], tag.id),
            )
    return summary_id


def get_summary(
    meeting_id: int, *, conn: Connection | None = None
) -> Summary | None:
    """Fetch a meeting's summary with its sections in order; None if absent."""
    with _get_conn(conn) as c:
        cur = c.cursor(row_factory=dict_row)
        row = cur.execute(
            """
            SELECT id, meeting_id, summary, model, created_at
            FROM summaries WHERE meeting_id = %s
            """,
            (meeting_id,),
        ).fetchone()
        if row is None:
            return None
        section_rows = cur.execute(
            """
            SELECT s.id, s.summary_id, s.position, s.subject, s.body,
                   s.tag_id, t.name AS tag
            FROM sections s JOIN tags t ON t.id = s.tag_id
            WHERE s.summary_id = %s
            ORDER BY s.position
            """,
            (row["id"],),
        ).fetchall()
    return Summary(**row, sections=[Section(**s) for s in section_rows])


def find_sections_by_tag(
    tag: str, *, conn: Connection | None = None
) -> list[Section]:
    """All sections carrying a tag, newest meeting first."""
    normalized = normalize_tag(tag)
    with _get_conn(conn) as c:
        rows = (
            c.cursor(row_factory=dict_row)
            .execute(
                """
                SELECT s.id, s.summary_id, s.position, s.subject, s.body,
                       s.tag_id, t.name AS tag
                FROM sections s
                JOIN tags t ON t.id = s.tag_id
                JOIN summaries su ON su.id = s.summary_id
                JOIN meetings m ON m.id = su.meeting_id
                WHERE t.name = %s
                ORDER BY m.meeting_date DESC, s.position
                """,
                (normalized,),
            )
            .fetchall()
        )
    return [Section(**row) for row in rows]


def unsummarized_meeting_ids(*, conn: Connection | None = None) -> list[int]:
    """Ids of meetings that have a transcript but no summary yet."""
    with _get_conn(conn) as c:
        rows = c.execute(
            """
            SELECT m.id FROM meetings m
            LEFT JOIN summaries s ON s.meeting_id = m.id
            WHERE s.id IS NULL
            ORDER BY m.id
            """
        ).fetchall()
    return [r[0] for r in rows]
