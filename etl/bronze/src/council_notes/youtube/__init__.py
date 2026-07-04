"""YouTube-hosted council meeting transcript extraction."""

from __future__ import annotations

import logging
from pathlib import Path

from .captions import NoCaptionsError, extract_video_id, fetch_captions
from ..clean import clean_segments, to_text
from ..models import CaptionSegment, Transcript

logger = logging.getLogger(__name__)

__all__ = [
    "CaptionSegment",
    "NoCaptionsError",
    "Transcript",
    "clean_segments",
    "extract_video_id",
    "fetch_captions",
    "get_transcript",
    "to_text",
]


def get_transcript(
    url_or_id: str,
    languages: tuple[str, ...] = ("en",),
    asr_fallback: bool = False,
    work_dir: Path | None = None,
) -> Transcript:
    """Get a cleaned transcript: captions first, optionally ASR as fallback."""
    try:
        transcript = fetch_captions(url_or_id, languages=languages)
    except NoCaptionsError:
        if not asr_fallback:
            raise
        logger.info("No captions for %s; falling back to ASR", url_or_id)
        from .asr import transcribe

        transcript = transcribe(url_or_id, work_dir or Path("work"))

    transcript.segments = clean_segments(transcript.segments)
    return transcript
