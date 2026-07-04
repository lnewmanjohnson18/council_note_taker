"""Approach 1: rip existing closed captions from a YouTube video.

Two independent backends, tried in order:

1. ``youtube-transcript-api`` â€” hits YouTube's internal timedtext endpoint
   directly. Fast and lightweight, but YouTube sometimes blocks the
   unauthenticated requests it makes (IP blocks on cloud hosts, consent
   walls, etc.).
2. ``yt-dlp`` â€” full page extraction, much more resilient to blocking.
   Slower (one full metadata extraction per video) but also returns the
   video title/channel, which we want for the summary header anyway.

Manually-uploaded captions are preferred over auto-generated ones when a
video has both, since municipalities occasionally post corrected captions.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.parse
import urllib.request

from ..models import CaptionSegment, Transcript

logger = logging.getLogger(__name__)

_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_PATH_ID_RE = re.compile(r"/(?:embed|shorts|live|v)/([A-Za-z0-9_-]{11})")
_SHORTLINK_ID_RE = re.compile(r"^/([A-Za-z0-9_-]{11})$")  # youtu.be/<id>


def extract_video_id(url_or_id: str) -> str:
    """Return the 11-character video id from any common YouTube URL form."""
    candidate = url_or_id.strip()
    if _VIDEO_ID_RE.match(candidate):
        return candidate

    parsed = urllib.parse.urlparse(candidate)
    query = urllib.parse.parse_qs(parsed.query)
    if "v" in query and _VIDEO_ID_RE.match(query["v"][0]):
        return query["v"][0]

    match = _PATH_ID_RE.search(parsed.path)
    if match:
        return match.group(1)

    if parsed.hostname and parsed.hostname.endswith("youtu.be"):
        match = _SHORTLINK_ID_RE.match(parsed.path)
        if match:
            return match.group(1)

    raise ValueError(f"Could not extract a YouTube video id from {url_or_id!r}")


class NoCaptionsError(Exception):
    """The video has no captions in any acceptable language."""


def fetch_captions(url_or_id: str, languages: tuple[str, ...] = ("en",)) -> Transcript:
    """Fetch caption segments for a video, trying both backends."""
    video_id = extract_video_id(url_or_id)

    try:
        return _fetch_via_transcript_api(video_id, languages)
    except NoCaptionsError:
        raise
    except Exception as exc:  # blocked request, parse change, etc. â€” try yt-dlp
        logger.warning(
            "youtube-transcript-api failed for %s (%s); falling back to yt-dlp",
            video_id,
            exc,
        )

    return _fetch_via_ytdlp(video_id, languages)


def _fetch_via_transcript_api(
    video_id: str, languages: tuple[str, ...]
) -> Transcript:
    from youtube_transcript_api import (
        NoTranscriptFound,
        TranscriptsDisabled,
        YouTubeTranscriptApi,
    )

    api = YouTubeTranscriptApi()
    try:
        transcript_list = api.list(video_id)
    except TranscriptsDisabled as exc:
        raise NoCaptionsError(f"Captions are disabled for video {video_id}") from exc

    transcript = None
    is_generated = False
    try:
        transcript = transcript_list.find_manually_created_transcript(list(languages))
    except NoTranscriptFound:
        try:
            transcript = transcript_list.find_generated_transcript(list(languages))
            is_generated = True
        except NoTranscriptFound as exc:
            raise NoCaptionsError(
                f"No captions in languages {languages} for video {video_id}"
            ) from exc

    fetched = transcript.fetch()
    segments = [
        CaptionSegment(text=s.text, start=s.start, duration=s.duration)
        for s in fetched
    ]
    title, channel = _fetch_oembed_metadata(video_id)
    return Transcript(
        video_id=video_id,
        segments=segments,
        source="captions-auto" if is_generated else "captions-manual",
        language=transcript.language_code,
        title=title,
        channel=channel,
        metadata={"backend": "youtube-transcript-api"},
    )


def _fetch_oembed_metadata(video_id: str) -> tuple[str | None, str | None]:
    """Fetch title/channel via the keyless oEmbed endpoint (best-effort)."""
    url = (
        "https://www.youtube.com/oembed?format=json&url="
        + urllib.parse.quote(f"https://www.youtube.com/watch?v={video_id}")
    )
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            data = json.load(resp)
        return data.get("title"), data.get("author_name")
    except Exception as exc:
        logger.debug("oEmbed metadata lookup failed for %s: %s", video_id, exc)
        return None, None


def _fetch_via_ytdlp(video_id: str, languages: tuple[str, ...]) -> Transcript:
    import yt_dlp

    opts = {"quiet": True, "no_warnings": True, "skip_download": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(
            f"https://www.youtube.com/watch?v={video_id}", download=False
        )

        manual = info.get("subtitles") or {}
        auto = info.get("automatic_captions") or {}

        track, is_generated, lang = _pick_track(manual, auto, languages)
        if track is None:
            raise NoCaptionsError(
                f"No captions in languages {languages} for video {video_id}"
            )

        json3 = next((f for f in track if f.get("ext") == "json3"), None)
        if json3 is None:
            raise NoCaptionsError(
                f"Captions exist for {video_id} but no json3 format is offered"
            )

        raw = ydl.urlopen(json3["url"]).read()

    segments = _parse_json3(raw)
    return Transcript(
        video_id=video_id,
        segments=segments,
        source="captions-auto" if is_generated else "captions-manual",
        language=lang,
        title=info.get("title"),
        channel=info.get("channel") or info.get("uploader"),
        metadata={"backend": "yt-dlp"},
    )


def _pick_track(
    manual: dict, auto: dict, languages: tuple[str, ...]
) -> tuple[list | None, bool, str]:
    """Pick the best caption track: manual before auto, requested language order.

    Auto-caption language keys include region/variant suffixes ("en-orig",
    "en-US"), so fall back to prefix matching when there is no exact hit.
    """
    for tracks, generated in ((manual, False), (auto, True)):
        for lang in languages:
            if lang in tracks:
                return tracks[lang], generated, lang
            for key in tracks:
                if key.split("-")[0] == lang:
                    return tracks[key], generated, key
    return None, False, ""


def _parse_json3(raw: bytes) -> list[CaptionSegment]:
    """Parse YouTube's json3 timedtext format into segments."""
    data = json.loads(raw)
    segments: list[CaptionSegment] = []
    for event in data.get("events", []):
        segs = event.get("segs")
        if not segs:
            continue  # window-definition events carry no text
        text = "".join(s.get("utf8", "") for s in segs).strip()
        if not text:
            continue
        segments.append(
            CaptionSegment(
                text=text,
                start=event.get("tStartMs", 0) / 1000.0,
                duration=event.get("dDurationMs", 0) / 1000.0,
            )
        )
    return segments
