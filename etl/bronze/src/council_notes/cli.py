"""Command-line entry point.

Usage:
    council-notes transcript <youtube-url> [--out FILE] [--no-timestamps]
                  [--lang en] [--asr-fallback] [--paragraph-seconds 60]
    council-notes cablecast <site-url> [--match "city council"] [--count 3]
                  [--gallery-id N] [--out-dir DIR] [--lang en]
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
from pathlib import Path

from .clean import to_text
from .models import Transcript


def _render(transcript: Transcript, paragraph_seconds: float, timestamps: bool) -> str:
    text = to_text(
        transcript.segments,
        paragraph_seconds=paragraph_seconds,
        timestamps=timestamps,
    )
    meeting_date = transcript.metadata.get("meeting_date")
    date_part = f" | date: {meeting_date}" if meeting_date else ""
    header = (
        f"# {transcript.title or transcript.video_id}\n"
        f"# channel: {transcript.channel or 'unknown'} | source: {transcript.source}"
        f" | language: {transcript.language}{date_part}"
        f" | duration: {transcript.duration / 60:.0f} min\n\n"
    )
    return header + text + "\n"


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _add_render_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--no-timestamps", action="store_true",
                        help="Omit [HH:MM:SS] paragraph markers")
    parser.add_argument("--paragraph-seconds", type=float, default=60.0,
                        help="Target paragraph length in seconds of speech")


def _run_youtube(args: argparse.Namespace) -> int:
    from .youtube import NoCaptionsError, get_transcript

    languages = tuple(args.languages) if args.languages else ("en",)
    try:
        transcript = get_transcript(
            args.url,
            languages=languages,
            asr_fallback=args.asr_fallback,
            work_dir=args.work_dir,
        )
    except NoCaptionsError as exc:
        print(f"error: {exc}\nhint: retry with --asr-fallback", file=sys.stderr)
        return 1

    output = _render(transcript, args.paragraph_seconds, not args.no_timestamps)
    if args.out:
        args.out.write_text(output, encoding="utf-8")
        print(f"Wrote {len(transcript.segments)} segments to {args.out}")
    else:
        print(output)
    return 0


def _run_cablecast(args: argparse.Namespace) -> int:
    import datetime as dt
    import time

    from .cablecast import NoTranscriptError, find_recent_meetings, get_transcript

    since = dt.date.fromisoformat(args.since) if args.since else None
    shows = find_recent_meetings(
        args.site_url,
        match=args.match,
        count=args.count if args.count > 0 else None,
        gallery_id=args.gallery_id,
        site=args.site,
        since=since,
    )
    if not shows:
        print(f"error: no shows matching {args.match!r} found on {args.site_url}",
              file=sys.stderr)
        return 1

    args.out_dir.mkdir(parents=True, exist_ok=True)
    failures = 0
    for i, show in enumerate(shows):
        date_part = show.date.isoformat() if show.date else "undated"
        out_path = args.out_dir / f"{date_part}_{_slugify(show.title)}_{show.show_id}.txt"
        if out_path.exists():
            print(f"[{i + 1}/{len(shows)}] exists, skipping: {out_path.name}")
            continue
        try:
            transcript = get_transcript(
                args.site_url, show.show_id, language=args.lang, site=args.site
            )
        except NoTranscriptError as exc:
            print(f"[{i + 1}/{len(shows)}] no transcript for show {show.show_id} "
                  f"({show.title}): {exc}", file=sys.stderr)
            failures += 1
            continue

        output = _render(transcript, args.paragraph_seconds, not args.no_timestamps)
        out_path.write_text(output, encoding="utf-8")
        print(f"[{i + 1}/{len(shows)}] wrote {len(transcript.segments)} segments "
              f"to {out_path}")
        time.sleep(args.delay)

    print(f"done: {len(shows) - failures}/{len(shows)} transcripts")
    return 1 if failures == len(shows) else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="council-notes")
    sub = parser.add_subparsers(dest="command", required=True)

    t = sub.add_parser("transcript", help="Extract a transcript from a YouTube video")
    t.add_argument("url", help="YouTube URL or video id")
    t.add_argument("--out", type=Path, help="Write to file instead of stdout")
    t.add_argument("--lang", action="append", dest="languages",
                   help="Preferred caption language (repeatable, default: en)")
    t.add_argument("--asr-fallback", action="store_true",
                   help="If no captions exist, download audio and run Whisper")
    t.add_argument("--work-dir", type=Path, default=Path("work"),
                   help="Scratch directory for ASR audio downloads")
    _add_render_args(t)
    t.set_defaults(run=_run_youtube)

    c = sub.add_parser(
        "cablecast",
        help="Find recent meetings on a Cablecast site and extract their transcripts",
    )
    c.add_argument("site_url", help="Cablecast site, e.g. https://<org>.cablecast.tv")
    c.add_argument("--match", default="city council",
                   help="Case-insensitive text the show title must contain")
    c.add_argument("--count", type=int, default=3,
                   help="How many recent meetings to extract (0 = all)")
    c.add_argument("--gallery-id", type=int,
                   help="Gallery id to search (default: auto-detect by name)")
    c.add_argument("--site", type=int,
                   help="Site number on multi-site Cablecast installs (?site=N)")
    c.add_argument("--since", help="Skip meetings dated before this ISO date")
    c.add_argument("--delay", type=float, default=0.5,
                   help="Seconds to pause between meetings (politeness)")
    c.add_argument("--lang", default="en", help="Transcript language code")
    c.add_argument("--out-dir", type=Path, default=Path("."),
                   help="Directory for one transcript file per meeting")
    _add_render_args(c)
    c.set_defaults(run=_run_cablecast)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
