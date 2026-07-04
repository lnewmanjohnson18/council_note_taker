"""Cleanup of raw caption segments into readable transcript text.

Auto-generated captions have predictable defects we fix here:

- noise annotations: ``[Music]``, ``[Applause]``, ``>>`` speaker arrows
- HTML entities left in the text (``&amp;#39;`` etc.)
- rolling-window duplication: some caption formats re-send the previous
  line as the first line of the next event
- no sentence punctuation — we deliberately do NOT try to fix that here;
  restoring punctuation reliably needs a language model, and the
  summarization stage handles unpunctuated text fine.
"""

from __future__ import annotations

import html
import re

from .models import CaptionSegment

# [Music], [Applause], (inaudible), etc. — with or without surrounding text
_NOISE_RE = re.compile(r"[\[(](?:[^\])]{0,40})[\])]")
_NOISE_WORDS = {
    "music", "applause", "laughter", "inaudible", "silence",
    "background noise", "gavel", "no audio", "indistinct",
    "cheering", "cheers", "cheers and applause", "coughing", "chatter",
}
_SPEAKER_ARROW_RE = re.compile(r"^\s*>>\s*")
_WHITESPACE_RE = re.compile(r"\s+")


def _strip_noise(text: str) -> str:
    def replace(match: re.Match) -> str:
        inner = match.group(0)[1:-1].strip().lower()
        return "" if inner in _NOISE_WORDS else match.group(0)

    text = html.unescape(text)
    text = _NOISE_RE.sub(replace, text)
    text = _SPEAKER_ARROW_RE.sub("", text)
    return _WHITESPACE_RE.sub(" ", text).strip()


def clean_segments(segments: list[CaptionSegment]) -> list[CaptionSegment]:
    """Strip noise and drop empty/duplicated segments, preserving timing."""
    cleaned: list[CaptionSegment] = []
    for seg in segments:
        text = _strip_noise(seg.text)
        if not text:
            continue
        if cleaned:
            prev = cleaned[-1]
            if text == prev.text:
                continue  # exact re-send of the previous line
            if text.startswith(prev.text + " "):
                # rolling window: this event repeats the previous line and
                # appends new words — keep only the new words
                text = text[len(prev.text) :].strip()
        cleaned.append(CaptionSegment(text=text, start=seg.start, duration=seg.duration))
    return cleaned


def _format_timestamp(seconds: float) -> str:
    total = int(seconds)
    h, remainder = divmod(total, 3600)
    m, s = divmod(remainder, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def to_text(
    segments: list[CaptionSegment],
    paragraph_seconds: float = 60.0,
    timestamps: bool = True,
) -> str:
    """Join cleaned segments into paragraphs of roughly ``paragraph_seconds``.

    Timestamped paragraphs keep the output navigable (a council meeting runs
    hours) and give the summarizer anchors to cite.
    """
    if not segments:
        return ""

    paragraphs: list[str] = []
    current: list[str] = []
    paragraph_start = segments[0].start

    for seg in segments:
        if current and seg.start - paragraph_start >= paragraph_seconds:
            paragraphs.append(_render_paragraph(current, paragraph_start, timestamps))
            current = []
            paragraph_start = seg.start
        current.append(seg.text)

    paragraphs.append(_render_paragraph(current, paragraph_start, timestamps))
    return "\n\n".join(paragraphs)


def _render_paragraph(parts: list[str], start: float, timestamps: bool) -> str:
    body = " ".join(parts)
    return f"[{_format_timestamp(start)}] {body}" if timestamps else body
