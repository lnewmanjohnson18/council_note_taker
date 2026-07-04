"""Command-line entry point.

Usage:
    council-summarize <meeting-id> [<meeting-id> ...]   summarize specific meetings
    council-summarize --all                             summarize every unsummarized meeting
    council-summarize --all --limit 5                   ... at most 5 of them
"""

from __future__ import annotations

import argparse
import logging
import sys

from council_db import unsummarized_meeting_ids

from .summarizer import DEFAULT_MODEL, summarize_meeting


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="council-summarize")
    parser.add_argument("meeting_ids", nargs="*", type=int,
                        help="Meeting ids to summarize")
    parser.add_argument("--all", action="store_true",
                        help="Summarize every meeting without a summary")
    parser.add_argument("--limit", type=int,
                        help="With --all: stop after N meetings")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.all == bool(args.meeting_ids):
        parser.error("give meeting ids or --all (not both)")

    ids = args.meeting_ids or unsummarized_meeting_ids()
    if args.limit:
        ids = ids[: args.limit]
    if not ids:
        print("Nothing to summarize.")
        return 0

    failures = 0
    for i, meeting_id in enumerate(ids, start=1):
        print(f"[{i}/{len(ids)}] summarizing meeting {meeting_id}...")
        try:
            summary_id = summarize_meeting(meeting_id, model=args.model)
            print(f"  -> stored summary {summary_id}")
        except Exception as exc:
            failures += 1
            print(f"  !! failed: {exc}", file=sys.stderr)

    if failures:
        print(f"{failures}/{len(ids)} meetings failed", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
