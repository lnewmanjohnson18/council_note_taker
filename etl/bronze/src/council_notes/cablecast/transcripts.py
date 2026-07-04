"""Transcript extraction for Cablecast VODs.

Two artifact types, tried in order:

1. **Published transcript sidecar** (newer shows)::

       https://<site>/vod/<showid>-<slug>/transcript.<lang>.txt

   Blank-line-separated blocks of ``HH:MM:SS,mmm\\ttext`` with inline
   ``S<n>:`` speaker-change tags, which we keep — they are gold for the
   summarization stage. Advertised in the show page's ``vodTranscripts``
   loader data.

2. **Player caption track** (archived shows)::

       https://<site>/vod/<showid>-<slug>/captions.<lang>.vtt

   A single WebVTT file (the same track the HLS player offers). Not
   advertised anywhere — we derive the URL from the show's VOD directory
   and probe it. No speaker tags, but clean punctuated broadcast captions.
"""

from __future__ import annotations

import re
import urllib.error

from ..models import CaptionSegment, Transcript
from .site import build_url, fetch_html, parse_title_date

_TRANSCRIPT_URL_RE = re.compile(
    r'https://[^"\\\s]+/vod/(\d+)-[^"\\\s]*/transcript\.([a-z]{2})\.txt'
)
_OG_TITLE_RE = re.compile(r'<meta property="og:title" content="([^"]*)"')
_OG_SITE_RE = re.compile(r'<meta property="og:site_name" content="([^"]*)"')
_HTML_TITLE_RE = re.compile(r"<title>([^<]+)</title>")
# show pages lack og:site_name; the station name is in the embedded loader data
_SITE_NAME_RE = re.compile(r'"pageShortDescription":"([^"]*)"')
_BLOCK_START_RE = re.compile(r"^(\d{2,3}):(\d{2}):(\d{2}),(\d{3})\t?(.*)$")
_VTT_TIMING_RE = re.compile(
    r"^(\d{2,3}):(\d{2}):(\d{2})\.(\d{3})\s+-->\s+(\d{2,3}):(\d{2}):(\d{2})\.(\d{3})"
)
_VTT_TAG_RE = re.compile(r"</?[^>]+>")


class NoTranscriptError(Exception):
    """The show has no published transcript in the requested language."""


def fetch_show_transcript(
    base_url: str, show_id: int, language: str = "en", site: int | None = None
) -> Transcript:
    """Fetch and parse the best available transcript artifact for one show."""
    base = base_url.rstrip("/")
    html = fetch_html(build_url(base, f"/show/{show_id}", site=site))

    # The page also embeds URLs for related shows, so keep only URLs whose
    # VOD directory starts with this show's id.
    transcript_urls = {
        lang: url
        for url, (vod_show_id, lang) in (
            (m.group(0), (int(m.group(1)), m.group(2)))
            for m in _TRANSCRIPT_URL_RE.finditer(html)
        )
        if vod_show_id == show_id
    }

    if language in transcript_urls:
        raw = fetch_html(transcript_urls[language])
        segments = parse_transcript_text(raw)
        backend = "cablecast-transcript"
        artifact_url = transcript_urls[language]
    else:
        raw, artifact_url = _fetch_captions_vtt(base, html, show_id, language)
        segments = parse_vtt(raw)
        backend = "cablecast-vtt"

    title_match = _OG_TITLE_RE.search(html) or _HTML_TITLE_RE.search(html)
    site_match = _OG_SITE_RE.search(html) or _SITE_NAME_RE.search(html)
    title = title_match.group(1).strip() if title_match else None
    date = parse_title_date(title) if title else None

    return Transcript(
        video_id=str(show_id),
        segments=segments,
        source="captions-provided",
        language=language,
        title=title,
        channel=site_match.group(1).strip() if site_match else None,
        metadata={
            "backend": backend,
            "site": base,
            "transcript_url": artifact_url,
            "meeting_date": date.isoformat() if date else None,
        },
    )


def _fetch_captions_vtt(
    base: str, html: str, show_id: int, language: str
) -> tuple[str, str]:
    """Fetch the caption track, deriving its URL from the show's VOD directory.

    Newer VODs name the track ``captions.<lang>.vtt``; older ones have a
    single unsuffixed ``captions.vtt`` (English). Try both.
    """
    match = re.search(rf'/vod/({show_id}-[^"\\/\s]+)/', html)
    if not match:
        raise NoTranscriptError(
            f"Show {show_id} has no transcript sidecar and no VOD directory "
            "was found on its page (video may not be published)"
        )
    vod_dir = match.group(1)
    candidates = [f"{base}/vod/{vod_dir}/captions.{language}.vtt"]
    if language == "en":
        candidates.append(f"{base}/vod/{vod_dir}/captions.vtt")

    last_code = None
    for url in candidates:
        try:
            return fetch_html(url), url
        except urllib.error.HTTPError as exc:
            last_code = exc.code
    raise NoTranscriptError(
        f"Show {show_id} has no transcript sidecar and no caption track "
        f"(tried {len(candidates)} URL forms, last HTTP {last_code})"
    )


def parse_transcript_text(raw: str) -> list[CaptionSegment]:
    """Parse Cablecast's timestamped transcript blocks into segments."""
    blocks: list[tuple[float, list[str]]] = []
    for block in re.split(r"\n\s*\n", raw.strip()):
        lines = block.strip().splitlines()
        if not lines:
            continue
        match = _BLOCK_START_RE.match(lines[0])
        if not match:
            # continuation of the previous block separated by a stray blank
            if blocks:
                blocks[-1][1].extend(line.strip() for line in lines)
            continue
        h, m, s, ms, rest = match.groups()
        start = int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0
        parts = [rest.strip()] if rest.strip() else []
        parts.extend(line.strip() for line in lines[1:])
        blocks.append((start, parts))

    segments: list[CaptionSegment] = []
    for i, (start, parts) in enumerate(blocks):
        text = " ".join(p for p in parts if p)
        if not text:
            continue
        next_start = blocks[i + 1][0] if i + 1 < len(blocks) else start
        segments.append(
            CaptionSegment(text=text, start=start, duration=max(next_start - start, 0.0))
        )
    return segments


def parse_vtt(raw: str) -> list[CaptionSegment]:
    """Parse a WebVTT caption file into segments."""
    segments: list[CaptionSegment] = []
    for block in re.split(r"\n\s*\n", raw.strip()):
        lines = [line.strip() for line in block.strip().splitlines()]
        if not lines:
            continue
        # optional cue identifier line before the timing line
        timing_idx = next(
            (i for i, line in enumerate(lines[:2]) if _VTT_TIMING_RE.match(line)), None
        )
        if timing_idx is None:
            continue  # WEBVTT header, NOTE/STYLE blocks
        match = _VTT_TIMING_RE.match(lines[timing_idx])
        h1, m1, s1, ms1, h2, m2, s2, ms2 = (int(g) for g in match.groups())
        start = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000.0
        end = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000.0
        text = _VTT_TAG_RE.sub("", " ".join(lines[timing_idx + 1 :])).strip()
        if text:
            segments.append(
                CaptionSegment(text=text, start=start, duration=max(end - start, 0.0))
            )
    return segments
