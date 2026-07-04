"""Cablecast-hosted (community TV) council meeting extraction."""

from __future__ import annotations

from ..clean import clean_segments
from ..models import Transcript
from .site import ShowRef, find_galleries, find_recent_meetings, list_gallery_shows
from .transcripts import NoTranscriptError, fetch_show_transcript

__all__ = [
    "NoTranscriptError",
    "ShowRef",
    "find_galleries",
    "find_recent_meetings",
    "get_transcript",
    "list_gallery_shows",
]


def get_transcript(
    base_url: str, show_id: int, language: str = "en", site: int | None = None
) -> Transcript:
    """Fetch the published transcript for one show, cleaned."""
    transcript = fetch_show_transcript(base_url, show_id, language=language, site=site)
    transcript.segments = clean_segments(transcript.segments)
    return transcript
