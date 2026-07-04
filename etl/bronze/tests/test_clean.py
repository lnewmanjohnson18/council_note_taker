from council_notes.clean import clean_segments, to_text
from council_notes.models import CaptionSegment


def seg(text, start=0.0, duration=2.0):
    return CaptionSegment(text=text, start=start, duration=duration)


def test_strips_noise_annotations():
    segments = [seg("[Music]"), seg("[Applause] good evening everyone")]
    cleaned = clean_segments(segments)
    assert [s.text for s in cleaned] == ["good evening everyone"]


def test_keeps_meaningful_brackets():
    cleaned = clean_segments([seg("item [4b] is approved")])
    assert cleaned[0].text == "item [4b] is approved"


def test_strips_speaker_arrows_and_entities():
    cleaned = clean_segments([seg(">> MAYOR: the motion&#39;s carried")])
    assert cleaned[0].text == "MAYOR: the motion's carried"


def test_drops_exact_consecutive_duplicates():
    cleaned = clean_segments([seg("roll call", 0), seg("roll call", 1), seg("aye", 2)])
    assert [s.text for s in cleaned] == ["roll call", "aye"]


def test_trims_rolling_window_overlap():
    cleaned = clean_segments(
        [seg("the meeting will", 0), seg("the meeting will come to order", 2)]
    )
    assert [s.text for s in cleaned] == ["the meeting will", "come to order"]


def test_to_text_paragraphs_and_timestamps():
    segments = [seg("first minute", 0), seg("second minute", 65), seg("more", 70)]
    text = to_text(segments, paragraph_seconds=60)
    assert text == "[00:00:00] first minute\n\n[00:01:05] second minute more"


def test_to_text_no_timestamps():
    assert to_text([seg("hello", 0)], timestamps=False) == "hello"


def test_to_text_empty():
    assert to_text([]) == ""
