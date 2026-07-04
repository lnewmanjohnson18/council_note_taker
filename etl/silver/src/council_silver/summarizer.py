"""Generate a meeting summary with tagged subject sections using Claude.

Flow per meeting: pull the transcript from the bronze layer (meetings table),
pull the current tag list, ask Claude for a structured summary, then store the
result in the silver tables (summaries / sections, creating new tags as
needed). Structured outputs (output_config.format) guarantee parseable JSON,
so no retry-on-bad-JSON logic is needed.
"""

from __future__ import annotations

import json
import logging

import anthropic
from council_db import Meeting, get_meeting, get_tags, insert_summary

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-opus-4-8"

# Constrains the response to exactly the shape insert_summary() consumes.
_OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {
            "type": "string",
            "description": "3-6 paragraph overall summary of the meeting",
        },
        "sections": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "subject": {
                        "type": "string",
                        "description": "Short heading for this agenda subject",
                    },
                    "body": {
                        "type": "string",
                        "description": "Summary of the discussion, positions, and any votes/outcomes",
                    },
                    "tag": {
                        "type": "string",
                        "description": "One- or two-word lowercase topic tag",
                    },
                },
                "required": ["subject", "body", "tag"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["summary", "sections"],
    "additionalProperties": False,
}

_SYSTEM_PROMPT = """\
You summarize city council meeting transcripts for a public searchable archive.
Transcripts are machine-generated: they may lack punctuation, contain
mis-transcribed names, and include [HH:MM:SS] paragraph timestamps.

Produce:
1. An overall summary of the meeting: the major items considered, decisions
   made, votes taken, and notable public comment. Plain prose, no markdown.
2. A list of sections, one per distinct subject discussed, in the order they
   occurred. Skip pure procedure (roll call, pledge, adjournment) unless
   something notable happened there. For each section give a short subject
   heading, a summary of the discussion and outcome (cite [HH:MM:SS]
   timestamps from the transcript where useful), and exactly one topic tag.

Tagging rules: each tag is a broad, large-scale topic in one or two lowercase
words. STRONGLY prefer a tag from the existing list you are given — only
invent a new tag when no existing tag fits, and make it general enough to
apply to other cities' meetings (e.g. "affordable housing", not "elm street
rezoning")."""


def _build_user_prompt(meeting: Meeting, tag_names: list[str]) -> str:
    return (
        f"Existing tags:\n{', '.join(tag_names)}\n\n"
        f"Meeting: {meeting.council_name}, {meeting.council_state} city council, "
        f"{meeting.meeting_date.isoformat()}\n\n"
        f"Transcript:\n{meeting.transcript}"
    )


def _clean_tag(tag: str) -> str:
    """Best-effort coercion to the 1-2 word lowercase form the db enforces."""
    return " ".join(tag.lower().split()[:2])


def generate_summary(
    meeting: Meeting,
    tag_names: list[str],
    *,
    model: str = DEFAULT_MODEL,
    client: anthropic.Anthropic | None = None,
) -> dict:
    """Run the Claude agent over one transcript; returns {summary, sections}.

    Pure LLM step — no database writes. Streams the request (council
    transcripts run to hours of text) and parses the schema-constrained JSON.
    """
    client = client or anthropic.Anthropic()
    with client.messages.stream(
        model=model,
        max_tokens=32000,
        thinking={"type": "adaptive"},
        system=_SYSTEM_PROMPT,
        output_config={"format": {"type": "json_schema", "schema": _OUTPUT_SCHEMA}},
        messages=[{"role": "user", "content": _build_user_prompt(meeting, tag_names)}],
    ) as stream:
        response = stream.get_final_message()

    if response.stop_reason == "refusal":
        raise RuntimeError(f"Model declined to summarize meeting {meeting.id}")
    if response.stop_reason == "max_tokens":
        raise RuntimeError(f"Summary truncated for meeting {meeting.id}; raise max_tokens")

    text = next(b.text for b in response.content if b.type == "text")
    result = json.loads(text)
    for section in result["sections"]:
        section["tag"] = _clean_tag(section["tag"])
    logger.info(
        "Summarized meeting %s: %d sections, %d output tokens",
        meeting.id, len(result["sections"]), response.usage.output_tokens,
    )
    return result


def summarize_meeting(
    meeting_id: int,
    *,
    model: str = DEFAULT_MODEL,
    client: anthropic.Anthropic | None = None,
) -> int:
    """Summarize one bronze-layer meeting and store the result; returns summary id."""
    meeting = get_meeting(meeting_id)
    if meeting is None:
        raise ValueError(f"No meeting with id {meeting_id}")
    tag_names = [t.name for t in get_tags()]
    result = generate_summary(meeting, tag_names, model=model, client=client)
    return insert_summary(meeting_id, result["summary"], result["sections"], model=model)
