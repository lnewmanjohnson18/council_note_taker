"""Data types shared by the caption and ASR extraction paths."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CaptionSegment:
    """One timed span of transcript text."""

    text: str
    start: float  # seconds from start of video
    duration: float  # seconds

    @property
    def end(self) -> float:
        return self.start + self.duration


@dataclass
class Transcript:
    video_id: str
    segments: list[CaptionSegment]
    source: str  # "captions-manual" | "captions-auto" | "asr"
    language: str = "en"
    title: str | None = None
    channel: str | None = None
    metadata: dict = field(default_factory=dict)

    @property
    def duration(self) -> float:
        return self.segments[-1].end if self.segments else 0.0
