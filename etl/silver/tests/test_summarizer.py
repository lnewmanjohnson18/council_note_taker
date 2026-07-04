"""Unit tests for the summarizer — the Anthropic client is faked, so these run
without an API key or network access. Database round-trips are covered by the
db package's integration tests."""

import json
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from council_db import Meeting
from council_silver.summarizer import _build_user_prompt, _clean_tag, generate_summary

MEETING = Meeting(
    id=1,
    council_name="Champaign",
    council_state="IL",
    meeting_date=date(2026, 6, 16),
    transcript="[00:00:00] good evening welcome to the champaign city council...",
    created_at=datetime(2026, 7, 1),
)

RESULT = {
    "summary": "The council met and discussed things.",
    "sections": [
        {"subject": "Bus route 5", "body": "Expanded.", "tag": "Public  Transportation"},
    ],
}


def fake_client(result=RESULT, stop_reason="end_turn"):
    """A stand-in for anthropic.Anthropic supporting messages.stream(...)."""
    response = SimpleNamespace(
        stop_reason=stop_reason,
        content=[SimpleNamespace(type="text", text=json.dumps(result))],
        usage=SimpleNamespace(output_tokens=123),
    )
    stream_cm = MagicMock()
    stream_cm.__enter__.return_value.get_final_message.return_value = response
    client = MagicMock()
    client.messages.stream.return_value = stream_cm
    return client


def test_generate_summary_parses_and_cleans_tags():
    client = fake_client()
    result = generate_summary(MEETING, ["policing", "zoning"], client=client)
    assert result["summary"] == "The council met and discussed things."
    assert result["sections"][0]["tag"] == "public transportation"


def test_request_shape():
    client = fake_client()
    generate_summary(MEETING, ["policing"], client=client)
    kwargs = client.messages.stream.call_args.kwargs
    assert kwargs["model"] == "claude-opus-4-8"
    assert kwargs["thinking"] == {"type": "adaptive"}
    assert kwargs["output_config"]["format"]["type"] == "json_schema"
    prompt = kwargs["messages"][0]["content"]
    assert "policing" in prompt
    assert "Champaign, IL" in prompt
    assert MEETING.transcript in prompt


def test_refusal_raises():
    client = fake_client(stop_reason="refusal")
    with pytest.raises(RuntimeError, match="declined"):
        generate_summary(MEETING, [], client=client)


def test_truncation_raises():
    client = fake_client(stop_reason="max_tokens")
    with pytest.raises(RuntimeError, match="truncated"):
        generate_summary(MEETING, [], client=client)


def test_clean_tag():
    assert _clean_tag("Affordable   Housing") == "affordable housing"
    assert _clean_tag("very long tag name") == "very long"


def test_prompt_lists_tags_and_metadata():
    prompt = _build_user_prompt(MEETING, ["homelessness", "parks"])
    assert prompt.startswith("Existing tags:\nhomelessness, parks")
    assert "2026-06-16" in prompt
