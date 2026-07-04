import pytest

from council_notes.youtube.captions import _parse_json3, extract_video_id


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=120s",
        "https://youtu.be/dQw4w9WgXcQ",
        "https://youtu.be/dQw4w9WgXcQ?si=abc123",
        "https://www.youtube.com/live/dQw4w9WgXcQ",
        "https://www.youtube.com/embed/dQw4w9WgXcQ",
        "https://www.youtube.com/shorts/dQw4w9WgXcQ",
        "dQw4w9WgXcQ",
    ],
)
def test_extract_video_id(url):
    assert extract_video_id(url) == "dQw4w9WgXcQ"


def test_extract_video_id_rejects_garbage():
    with pytest.raises(ValueError):
        extract_video_id("https://example.com/not-youtube")


def test_parse_json3_skips_textless_events():
    raw = b"""{
        "events": [
            {"tStartMs": 0, "dDurationMs": 1000},
            {"tStartMs": 1000, "dDurationMs": 2000,
             "segs": [{"utf8": "call to"}, {"utf8": " order"}]},
            {"tStartMs": 3000, "dDurationMs": 1000, "segs": [{"utf8": "\\n"}]}
        ]
    }"""
    segments = _parse_json3(raw)
    assert len(segments) == 1
    assert segments[0].text == "call to order"
    assert segments[0].start == 1.0
    assert segments[0].duration == 2.0
