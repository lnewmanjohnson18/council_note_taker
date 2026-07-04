"""Silver layer: Claude-generated meeting summaries, sections, and tags."""

from .summarizer import DEFAULT_MODEL, generate_summary, summarize_meeting

__all__ = ["DEFAULT_MODEL", "generate_summary", "summarize_meeting"]
