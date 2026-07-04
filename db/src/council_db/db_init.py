"""Seed the database from the sample transcripts in ``etl/bronze/source_data``.

For a user who just cloned the repo and started the container: run
``council-db-init`` to load every bundled transcript into the ``meetings``
table. Re-running is safe — a meeting already present for the same council and
date is skipped, so it never duplicates rows.

Only depends on ``council_db`` (psycopg), not on the bronze ETL package, so
seeding doesn't require installing yt-dlp / faster-whisper.

Source layout expected:

    source_data/<municipality>_<state>/<YYYY-MM-DD>_<slug>.txt

- The folder name gives the council: the last ``_``-separated token is the
  USPS state digraph, the rest is the municipality (``champaign_il`` ->
  ``Champaign, IL``; ``fort_worth_tx`` -> ``Fort Worth, TX``).
- Each file starts with two ``#`` comment lines (title, then a
  ``key: value | ...`` metadata line), a blank line, then the transcript body.
- The meeting date comes from the filename's ``YYYY-MM-DD`` prefix, falling
  back to a ``date:`` field in the header. Files with neither are skipped.
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .db_utils import _get_conn, find_transcripts, insert_transcript

logger = logging.getLogger(__name__)

_FILENAME_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_HEADER_DATE_RE = re.compile(r"date:\s*(\d{4}-\d{2}-\d{2})")
_STATE_RE = re.compile(r"^[A-Za-z]{2}$")


def default_source_dir() -> Path:
    """The bundled sample transcripts, relative to this file in the repo.

    Works with an editable install (``pip install -e .\\db``), where this
    module still lives inside the checked-out tree.
    """
    # db/src/council_db/db_init.py -> parents[3] is the repo root
    return Path(__file__).resolve().parents[3] / "etl" / "bronze" / "source_data"


@dataclass
class ParsedTranscript:
    council_name: str
    council_state: str
    meeting_date: date
    transcript: str


def council_from_folder(folder_name: str) -> tuple[str, str]:
    """'champaign_il' -> ('Champaign', 'IL'); 'fort_worth_tx' -> ('Fort Worth', 'TX')."""
    parts = folder_name.split("_")
    if len(parts) < 2 or not _STATE_RE.match(parts[-1]):
        raise ValueError(
            f"folder {folder_name!r} is not '<municipality>_<state digraph>'"
        )
    state = parts[-1].upper()
    name = " ".join(parts[:-1]).replace("-", " ").title()
    return name, state


def _extract_date(filename: str, header: str) -> date | None:
    match = _FILENAME_DATE_RE.search(filename) or _HEADER_DATE_RE.search(header)
    if not match:
        return None
    try:
        return date.fromisoformat(match.group(1))
    except ValueError:
        return None


def parse_transcript_file(path: Path) -> ParsedTranscript | None:
    """Parse one bronze transcript file; None if it lacks a usable date."""
    council_name, council_state = council_from_folder(path.parent.name)

    lines = path.read_text(encoding="utf-8").splitlines()
    header_lines: list[str] = []
    body_start = 0
    for i, line in enumerate(lines):
        if line.startswith("#"):
            header_lines.append(line)
        elif line.strip() == "" and header_lines:
            body_start = i + 1  # skip the blank line separating header from body
            break
        else:
            body_start = i  # no blank separator; body starts at first non-# line
            break

    meeting_date = _extract_date(path.name, "\n".join(header_lines))
    if meeting_date is None:
        return None

    transcript = "\n".join(lines[body_start:]).strip()
    if not transcript:
        return None

    return ParsedTranscript(council_name, council_state, meeting_date, transcript)


def load_source_data(source_dir: Path, *, conn=None) -> dict[str, int]:
    """Load every transcript under ``source_dir`` into ``meetings``.

    Skips files already present (same council + date) and files with no
    determinable date. Returns counts: inserted / skipped / no_date / failed.
    """
    counts = {"inserted": 0, "skipped": 0, "no_date": 0, "failed": 0}
    files = sorted(source_dir.rglob("*.txt"))
    if not files:
        logger.warning("No .txt transcripts found under %s", source_dir)
        return counts

    with _get_conn(conn) as c:
        for path in files:
            rel = path.relative_to(source_dir)
            try:
                parsed = parse_transcript_file(path)
            except ValueError as exc:
                logger.warning("skip %s: %s", rel, exc)
                counts["failed"] += 1
                continue

            if parsed is None:
                logger.warning("skip %s: no meeting date in filename or header", rel)
                counts["no_date"] += 1
                continue

            existing = find_transcripts(
                parsed.council_name, parsed.council_state,
                on=parsed.meeting_date, include_transcript=False, conn=c,
            )
            if existing:
                logger.info("skip %s: already loaded", rel)
                counts["skipped"] += 1
                continue

            insert_transcript(
                parsed.council_name, parsed.council_state,
                parsed.meeting_date, parsed.transcript, conn=c,
            )
            logger.info(
                "loaded %s -> %s, %s (%s)",
                rel, parsed.council_name, parsed.council_state, parsed.meeting_date,
            )
            counts["inserted"] += 1

    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="council-db-init",
        description="Seed the meetings table from bundled sample transcripts.",
    )
    parser.add_argument(
        "--source-dir", type=Path, default=default_source_dir(),
        help="Directory of transcript files (default: etl/bronze/source_data)",
    )
    parser.add_argument("--quiet", action="store_true", help="Only print the summary")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.WARNING if args.quiet else logging.INFO,
        format="%(levelname)s %(message)s",
    )

    if not args.source_dir.is_dir():
        print(f"error: source directory not found: {args.source_dir}", file=sys.stderr)
        print("hint: pass --source-dir, or run from a repo checkout", file=sys.stderr)
        return 1

    try:
        counts = load_source_data(args.source_dir)
    except Exception as exc:  # connection refused, etc.
        print(f"error: {exc}", file=sys.stderr)
        print("hint: is the database running? (cd db && docker compose up -d)",
              file=sys.stderr)
        return 1

    print(
        f"Done: {counts['inserted']} inserted, {counts['skipped']} already present, "
        f"{counts['no_date']} skipped (no date), {counts['failed']} failed."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
