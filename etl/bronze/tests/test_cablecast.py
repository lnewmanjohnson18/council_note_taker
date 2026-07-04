import datetime as dt

from council_notes.cablecast.site import build_url, parse_show_tiles, parse_title_date
from council_notes.cablecast.transcripts import parse_transcript_text, parse_vtt

GALLERY_HTML = """
<li><a data-testid="gallery-tile-link" href="/show/5984">
  <img src="thumb.jpg"/>
  <h3 class="font-bold">Champaign City Council - 6/16/26</h3></a></li>
<li><a data-testid="gallery-tile-link" href="/show/5983">
  <h3>Champaign City Council - 6/9/26</h3></a></li>
<li><a href="/show/5983"><h3>Champaign City Council - 6/9/26</h3></a></li>
"""

TRANSCRIPT_TEXT = """00:00:15,760\tS1:
Good afternoon. I will call the meeting to order.

00:00:24,120\tMay we have a roll call, please? S2:
Barkstall here. Cole, here.

01:02:03,500\tS1:
Motion carries.
"""


def test_parse_show_tiles_dedupes_and_dates():
    shows = parse_show_tiles(GALLERY_HTML)
    assert [(s.show_id, s.date) for s in shows] == [
        (5984, dt.date(2026, 6, 16)),
        (5983, dt.date(2026, 6, 9)),
    ]
    assert shows[0].title == "Champaign City Council - 6/16/26"


def test_parse_title_date_handles_missing():
    assert parse_title_date("Study Session") is None
    assert parse_title_date("Council - 13/45/26") is None  # not a real date


VTT_TEXT = """WEBVTT

NOTE this block should be ignored

00:00:17.667 --> 00:00:20.667
Good evening and welcome to the
Champaign City council meeting

cue-42
00:00:20.667 --> 00:00:25.567
for August <i>20th</i>, 2024.
"""


def test_parse_vtt():
    segments = parse_vtt(VTT_TEXT)
    assert len(segments) == 2
    assert segments[0].text == "Good evening and welcome to the Champaign City council meeting"
    assert segments[0].start == 17.667
    assert abs(segments[0].duration - 3.0) < 1e-9
    assert segments[1].text == "for August 20th, 2024."


def test_build_url():
    assert build_url("https://x.tv/", "/gallery/16", site=5, page=2, offset=50) == (
        "https://x.tv/gallery/16?page=2&offset=50&site=5"
    )
    assert build_url("https://x.tv", "/show/9") == "https://x.tv/show/9"


def test_parse_transcript_text():
    segments = parse_transcript_text(TRANSCRIPT_TEXT)
    assert len(segments) == 3
    assert segments[0].text == "S1: Good afternoon. I will call the meeting to order."
    assert segments[0].start == 15.76
    assert segments[0].duration == 24.12 - 15.76
    assert segments[1].text == "May we have a roll call, please? S2: Barkstall here. Cole, here."
    assert segments[2].start == 3723.5
    assert segments[2].duration == 0.0
