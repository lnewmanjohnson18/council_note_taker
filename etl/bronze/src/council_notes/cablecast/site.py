"""Discovery on Cablecast community-TV sites (<org>.cablecast.tv).

These sites are server-rendered React apps, but all the data we need is in
the HTML: the homepage nav links to gallery pages (curated show lists like
"City Council Meetings"), and each gallery renders tiles linking to
``/show/<id>`` with the show title in an ``<h3>``.

One Cablecast install can host several *sites* selected by a ``?site=N``
query param (Champaign: site 1 is current meetings, site 5 is the pre-2026
archive). Galleries paginate with ``?page=N&page_size=50&offset=...``.

No official public API is exposed on these hosts (``/CablecastAPI/...``
falls through to the app shell), so we parse the rendered HTML with
deliberately loose regexes anchored on stable attributes.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass

logger = logging.getLogger(__name__)

_USER_AGENT = "council-notes/0.1 (civic transcript research)"
_PAGE_SIZE = 50

_GALLERY_LINK_RE = re.compile(
    r'<a[^>]+href="/gallery/(\d+)[^"]*"[^>]*>(.*?)</a>', re.DOTALL
)
_SHOW_TILE_RE = re.compile(
    r'href="/show/(\d+)[^"]*"[^>]*>.*?<h3[^>]*>([^<]+)</h3>', re.DOTALL
)
_TITLE_DATE_RE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{2,4})")
_TAG_RE = re.compile(r"<[^>]+>")


def build_url(base_url: str, path: str, site: int | None = None, **params) -> str:
    query = {k: v for k, v in params.items() if v is not None}
    if site is not None:
        query["site"] = site
    url = base_url.rstrip("/") + path
    return url + ("?" + urllib.parse.urlencode(query) if query else "")


def fetch_html(url: str, timeout: float = 60.0) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


@dataclass
class ShowRef:
    """A show tile as listed in a gallery."""

    show_id: int
    title: str
    date: dt.date | None


def parse_title_date(title: str) -> dt.date | None:
    """Pull a M/D/YY date out of a show title like 'City Council - 6/16/26'."""
    match = _TITLE_DATE_RE.search(title)
    if not match:
        return None
    month, day, year = (int(g) for g in match.groups())
    if year < 100:
        year += 2000
    try:
        return dt.date(year, month, day)
    except ValueError:
        return None


def find_galleries(base_url: str, site: int | None = None) -> dict[int, str]:
    """Map gallery id -> gallery name from the site homepage nav."""
    html = fetch_html(build_url(base_url, "/", site=site))
    galleries: dict[int, str] = {}
    for gallery_id, inner in _GALLERY_LINK_RE.findall(html):
        name = _TAG_RE.sub("", inner).strip()
        if name:
            galleries.setdefault(int(gallery_id), name)
    return galleries


def list_gallery_shows(
    base_url: str,
    gallery_id: int,
    site: int | None = None,
    max_pages: int = 100,
    page_delay: float = 0.2,
) -> list[ShowRef]:
    """Parse show tiles across all pages of a gallery, in page order."""
    shows: list[ShowRef] = []
    seen: set[int] = set()
    for page in range(1, max_pages + 1):
        url = build_url(
            base_url,
            f"/gallery/{gallery_id}",
            site=site,
            page=page if page > 1 else None,
            page_size=_PAGE_SIZE if page > 1 else None,
            offset=(page - 1) * _PAGE_SIZE if page > 1 else None,
        )
        tiles = [t for t in parse_show_tiles(fetch_html(url)) if t.show_id not in seen]
        if not tiles:
            break
        seen.update(t.show_id for t in tiles)
        shows.extend(tiles)
        logger.info("gallery %s page %d: %d shows (total %d)",
                    gallery_id, page, len(tiles), len(shows))
        if len(tiles) < _PAGE_SIZE:
            break
        time.sleep(page_delay)
    return shows


def parse_show_tiles(html: str) -> list[ShowRef]:
    shows: list[ShowRef] = []
    seen: set[int] = set()
    for show_id, title in _SHOW_TILE_RE.findall(html):
        show_id = int(show_id)
        if show_id in seen:
            continue
        seen.add(show_id)
        title = title.strip()
        shows.append(ShowRef(show_id=show_id, title=title, date=parse_title_date(title)))
    return shows


def find_recent_meetings(
    base_url: str,
    match: str = "city council",
    count: int | None = 3,
    gallery_id: int | None = None,
    site: int | None = None,
    since: dt.date | None = None,
) -> list[ShowRef]:
    """Find the most recent shows whose title matches ``match``.

    ``count=None`` returns every match; ``since`` drops shows dated earlier
    (undated shows are kept — better to over-fetch than silently miss one).
    If ``gallery_id`` is not given, picks the gallery whose *name* matches
    first (e.g. "City Council Meetings"), falling back to scanning every
    gallery when none does.
    """
    needle = match.lower()

    if gallery_id is not None:
        gallery_ids = [gallery_id]
    else:
        galleries = find_galleries(base_url, site=site)
        gallery_ids = [g for g, name in galleries.items() if needle in name.lower()]
        if not gallery_ids:
            gallery_ids = sorted(galleries)
        logger.info("Searching galleries %s on %s", gallery_ids, base_url)

    shows: dict[int, ShowRef] = {}
    for gid in gallery_ids:
        for show in list_gallery_shows(base_url, gid, site=site):
            if needle not in show.title.lower():
                continue
            if since and show.date and show.date < since:
                continue
            shows.setdefault(show.show_id, show)

    # Most recent first: by title date when present, show id as tiebreaker
    # (ids are assigned chronologically).
    ordered = sorted(
        shows.values(),
        key=lambda s: (s.date or dt.date.min, s.show_id),
        reverse=True,
    )
    return ordered[:count] if count is not None else ordered
