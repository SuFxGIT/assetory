"""Scrapers for ThePosterDB search results and poster grids.

Two pages matter:

* ``/search?term=<term>&section=<section>`` — a flat list of titles. The
  ``section`` value MUST be lowercase; ``section=Shows`` 302s to the homepage
  while ``section=shows`` returns results.
* ``/posters/<id>?<filters>`` — a grid of posters for one title, plus the
  filter dropdowns. Those dropdowns are per-title (a show with two seasons
  only offers those two), so they are parsed off the page rather than
  hardcoded.
"""
import asyncio
import logging
import re
from dataclasses import dataclass, field
from urllib.parse import urlencode

import httpx
from bs4 import BeautifulSoup

from src.http_utils import BASE_URL, MAX_RETRIES, backoff_seconds, page_headers

logger = logging.getLogger(__name__)

DOWNLOAD_URL_TEMPLATE = BASE_URL + "/api/assets/{poster_id}/download?performed_by=none"
# The set download serves a zip. Like the single-poster endpoint, the page
# hides this link when logged out but the URL itself works anonymously.
SET_DOWNLOAD_URL_TEMPLATE = BASE_URL + "/set/download/{set_id}"
SET_URL_TEMPLATE = BASE_URL + "/set/{set_id}"

SECTIONS = ("movies", "shows", "collections")

# "Fallout (2024)" / "Fallout (2024) - Season 1" / "Some Title"
_TITLE_RE = re.compile(r"^(.+?)\s*\((\d{4}|N/A)\)(?:\s*-\s*Season\s+(\d+))?\s*$")
_POSTER_ID_RE = re.compile(r"/posters/(\d+)")
_COLLECTION_SUFFIX_RE = re.compile(r"\s+Collection$", re.IGNORECASE)

# Filter dropdowns parsed off a poster page, in the order they should render.
FILTER_NAMES = ("textless", "language", "season", "sort", "variation")


class ScraperError(Exception):
    """A page could not be fetched or made sense of."""


@dataclass(frozen=True)
class SearchResult:
    """One title from a search results page."""
    poster_id: str
    title: str
    year: str

    @property
    def display(self) -> str:
        return f"{self.title} ({self.year})" if self.year else self.title


@dataclass(frozen=True)
class Poster:
    """One poster tile in a title's grid."""
    poster_id: str
    title: str
    year: str
    season: int | None
    uploader: str
    thumb_url: str
    poster_type: str
    set_id: str = ""
    set_count: int = 0
    has_linked_sets: bool = False

    @property
    def in_set(self) -> bool:
        return bool(self.set_id) and self.set_count > 1

    @property
    def download_url(self) -> str:
        return DOWNLOAD_URL_TEMPLATE.format(poster_id=self.poster_id)

    @property
    def display(self) -> str:
        base = f"{self.title} ({self.year})" if self.year else self.title
        return f"{base} — Season {self.season}" if self.season is not None else base

    @property
    def alt_text(self) -> str:
        return f"{self.display}, uploaded by {self.uploader}" if self.uploader else self.display


@dataclass(frozen=True)
class PosterSet:
    """One group of posters that download together as a zip."""
    set_id: str
    title: str
    posters: list[Poster]

    @property
    def count(self) -> int:
        return len(self.posters)

    @property
    def cover(self) -> Poster | None:
        """The set's headline poster, if it has one.

        Two shapes, identified two ways. A collection set marks its headline
        art with poster_type "collection" while its members are "movie". A
        show set types everything "show", and the cover is the one without a
        season. A set of loose posters has no headline at all.
        """
        for poster in self.posters:
            if poster.poster_type == "collection":
                return poster
        if any(poster.season is not None for poster in self.posters):
            for poster in self.posters:
                if poster.season is None:
                    return poster
        return None

    @property
    def members(self) -> list[Poster]:
        """Everything except the headline poster."""
        cover = self.cover
        if cover is None:
            return list(self.posters)
        return [p for p in self.posters if p.poster_id != cover.poster_id]

    @property
    def can_skip_cover(self) -> bool:
        """True when skipping the headline poster still leaves something."""
        return self.cover is not None and len(self.members) > 0

    @property
    def download_url(self) -> str:
        return SET_DOWNLOAD_URL_TEMPLATE.format(set_id=self.set_id)


@dataclass(frozen=True)
class SetPage:
    """A set page: the requested set first, then any linked sets below it."""
    set_id: str
    title: str
    uploader: str
    groups: list[PosterSet]

    @property
    def primary(self) -> PosterSet | None:
        return self.groups[0] if self.groups else None

    @property
    def additional(self) -> list[PosterSet]:
        return self.groups[1:]

    @property
    def total_posters(self) -> int:
        return sum(g.count for g in self.groups)


@dataclass(frozen=True)
class FilterOption:
    value: str
    label: str
    selected: bool


@dataclass(frozen=True)
class PosterPage:
    """A parsed poster grid: the tiles, the filter state, and pagination."""
    poster_id: str
    title: str
    posters: list[Poster]
    filters: dict[str, list[FilterOption]] = field(default_factory=dict)
    page: int = 1
    has_next: bool = False
    has_prev: bool = False


# ── fetching ──────────────────────────────────────────────────────────────────

async def fetch(client: httpx.AsyncClient, url: str) -> str:
    """GET a page, retrying on 429 and transient 5xx with exponential backoff."""
    for attempt in range(MAX_RETRIES):
        try:
            resp = await client.get(url, headers=page_headers(), follow_redirects=True, timeout=30)
        except httpx.RequestError as exc:
            if attempt < MAX_RETRIES - 1:
                wait = backoff_seconds(attempt)
                logger.warning("Network error for %s — waiting %ds (attempt %d/%d): %s",
                               url, wait, attempt + 1, MAX_RETRIES, exc)
                await asyncio.sleep(wait)
                continue
            raise ScraperError(f"Could not reach ThePosterDB after {MAX_RETRIES} attempts: {exc}") from exc

        if resp.status_code == 200:
            return resp.text

        if resp.status_code in (429, 500, 502, 503, 504):
            if attempt < MAX_RETRIES - 1:
                wait = backoff_seconds(attempt)
                logger.warning("HTTP %d for %s — waiting %ds (attempt %d/%d)",
                               resp.status_code, url, wait, attempt + 1, MAX_RETRIES)
                await asyncio.sleep(wait)
                continue
            raise ScraperError(f"ThePosterDB returned HTTP {resp.status_code} after {MAX_RETRIES} attempts")

        raise ScraperError(f"ThePosterDB returned HTTP {resp.status_code} for {url}")

    raise ScraperError(f"Could not fetch {url} after {MAX_RETRIES} attempts")


def search_url(term: str, section: str, page: int = 1) -> str:
    """Build a search URL. Section is lowercased — the site 302s on anything else."""
    section = section.lower()
    if section not in SECTIONS:
        raise ScraperError(f"Unknown section {section!r}. Expected one of: {', '.join(SECTIONS)}")
    params = {"term": term, "section": section}
    if page > 1:
        params["page"] = page
    return f"{BASE_URL}/search?{urlencode(params)}"


def set_url(set_id: str) -> str:
    return SET_URL_TEMPLATE.format(set_id=set_id)


def set_download_url(set_id: str) -> str:
    return SET_DOWNLOAD_URL_TEMPLATE.format(set_id=set_id)


def poster_page_url(poster_id: str, filters: dict[str, str], page: int = 1) -> str:
    """Build a poster grid URL carrying the active filters."""
    params = {k: v for k, v in filters.items() if v}
    if page > 1:
        params["page"] = page
    query = urlencode(params)
    return f"{BASE_URL}/posters/{poster_id}" + (f"?{query}" if query else "")


# ── parsing ───────────────────────────────────────────────────────────────────

def _text(node) -> str:
    return re.sub(r"\s+", " ", node.get_text(strip=True)) if node else ""


def parse_search(html: str, section: str = "") -> list[SearchResult]:
    """Parse a search results page into a flat list of titles."""
    soup = BeautifulSoup(html, "html.parser")
    results: list[SearchResult] = []
    seen: set[str] = set()

    for link in soup.select("a.btn-dark-lighter[href]"):
        match = _POSTER_ID_RE.search(link["href"])
        if not match:
            continue
        poster_id = match.group(1)
        if poster_id in seen:
            continue

        strong = link.find("strong")
        if not strong:
            continue
        title = _text(strong)

        # The year trails the <strong> as a bare "(2024)" or "(N/A)".
        tail = link.get_text(" ", strip=True)[len(title):]
        year_match = re.search(r"\((\d{4}|N/A)\)", tail)
        year = year_match.group(1) if year_match else ""
        if year == "N/A":
            year = ""

        if section == "collections":
            title = _COLLECTION_SUFFIX_RE.sub("", title).strip()

        seen.add(poster_id)
        results.append(SearchResult(poster_id=poster_id, title=title, year=year))

    return results


def _parse_thumb(overlay) -> str:
    """Pull the CDN thumbnail out of the <picture> beside the overlay.

    The URL is public (no referer or cookie needed), but browsers are still
    proxied through /thumb: Cloudflare blocks some of them from the CDN.
    """
    wrapper = overlay.parent
    if not wrapper:
        return ""
    picture = wrapper.find("picture")
    if not picture:
        return ""
    for source in picture.find_all("source"):
        srcset = source.get("srcset", "").strip()
        if srcset and source.get("type") == "image/webp":
            return srcset.split()[0]
    for source in picture.find_all("source"):
        srcset = source.get("srcset", "").strip()
        if srcset:
            return srcset.split()[0]
    img = picture.find("img")
    src = img.get("src", "") if img else ""
    return src if src.startswith("http") else ""


def _parse_card(overlay) -> Poster | None:
    poster_id = overlay.get("data-poster-id")
    if not poster_id:
        return None

    raw = _text(overlay.find("p", class_="text-break"))
    if not raw:
        return None

    match = _TITLE_RE.match(raw)
    if match:
        title = match.group(1).strip()
        year = "" if match.group(2) == "N/A" else match.group(2)
        season = int(match.group(3)) if match.group(3) else None
    else:
        title, year, season = raw.strip(), "", None

    uploader_link = overlay.select_one("p.uploaded-by a")
    uploader = _text(uploader_link)

    # The badge that reads "Posters in Set" carries both the set id (in its
    # href) and how many posters the set holds (as its text).
    set_badge = overlay.select_one("a.set_poster_count")
    set_id = ""
    set_count = 0
    if set_badge:
        set_id = set_badge.get("href", "").rstrip("/").rsplit("/", 1)[-1]
        if not set_id.isdigit():
            set_id = ""
        count_text = _text(set_badge)
        set_count = int(count_text) if count_text.isdigit() else 0

    return Poster(
        poster_id=str(poster_id),
        title=title,
        year=year,
        season=season,
        uploader=uploader,
        thumb_url=_parse_thumb(overlay),
        poster_type=overlay.get("data-poster-type", ""),
        set_id=set_id,
        set_count=set_count,
        has_linked_sets=overlay.select_one("a.poster_link_more") is not None,
    )


def parse_filters(soup: BeautifulSoup) -> dict[str, list[FilterOption]]:
    """Read the filter dropdowns off the page.

    Season, language and variation are per-title, so whatever the page offers
    is the authoritative option list.
    """
    filters: dict[str, list[FilterOption]] = {}
    for name in FILTER_NAMES:
        select = soup.find("select", attrs={"name": name})
        if not select:
            continue
        options = [
            FilterOption(
                value=opt.get("value", ""),
                label=_text(opt),
                selected=opt.has_attr("selected"),
            )
            for opt in select.find_all("option")
        ]
        if options:
            filters[name] = options
    return filters


def _parse_pagination(soup: BeautifulSoup) -> tuple[bool, bool]:
    """Return (has_prev, has_next) from the pagination nav."""
    nav = soup.select_one("ul.pagination")
    if not nav:
        return False, False
    has_next = bool(nav.select_one('a[rel="next"]'))
    if not has_next:
        has_next = any("Next" in _text(a) for a in nav.select("a.page-link"))
    has_prev = any(
        "Previous" in _text(a) or _text(a) == "‹"
        for a in nav.select("a.page-link")
    )
    return has_prev, has_next


def _page_title(soup: BeautifulSoup) -> str:
    """Best-effort display title for a poster page.

    The page carries two <title> elements plus an og:title, in two different
    shapes — "Fallout (2024) | The Poster Database (TPDb)" and
    "Fallout (2024) Posters | TPDb". Dropping everything from the last pipe
    onward, then a trailing "Posters", normalises both.
    """
    raw = ""
    og = soup.find("meta", attrs={"property": "og:title"})
    if og and og.get("content"):
        raw = og["content"]
    elif soup.title:
        raw = _text(soup.title)

    if not raw:
        return ""

    head = raw.rsplit("|", 1)[0] if "|" in raw else raw
    head = re.sub(r"\s+Posters\s*$", "", head.strip())
    return re.sub(r"\s+", " ", head).strip()


def parse_poster_page(html: str, poster_id: str, page: int = 1) -> PosterPage:
    """Parse a title's poster grid, filter dropdowns and pagination."""
    soup = BeautifulSoup(html, "html.parser")

    posters = [p for p in (_parse_card(c) for c in soup.select("div.overlay[data-poster-id]")) if p]

    title = _page_title(soup)
    if not title and posters:
        title = posters[0].display

    has_prev, has_next = _parse_pagination(soup)

    return PosterPage(
        poster_id=poster_id,
        title=title,
        posters=posters,
        filters=parse_filters(soup),
        page=page,
        has_next=has_next,
        has_prev=has_prev or page > 1,
    )


_SET_BY_RE = re.compile(r"\s+Set\s+By\s+(.+)$", re.IGNORECASE)


def parse_set_page(html: str, set_id: str) -> SetPage:
    """Parse a set page into its poster groups.

    A set page shows the requested set and, below it, any linked "Additional
    Set" for the same title. Each card carries its own set id, so grouping by
    that is more reliable than reading the separator headings.
    """
    soup = BeautifulSoup(html, "html.parser")

    raw = _page_title(soup)          # "Fallout (2024) Set By fwlolx"
    uploader = ""
    title = raw
    match = _SET_BY_RE.search(raw)
    if match:
        uploader = match.group(1).strip()
        title = _SET_BY_RE.sub("", raw).strip()

    grouped: dict[str, list[Poster]] = {}
    for card in soup.select("div.overlay[data-poster-id]"):
        poster = _parse_card(card)
        if poster:
            grouped.setdefault(poster.set_id or set_id, []).append(poster)

    if not uploader:
        for posters in grouped.values():
            if posters and posters[0].uploader:
                uploader = posters[0].uploader
                break

    # The requested set leads; linked sets follow in page order.
    ordered = sorted(grouped, key=lambda sid: (sid != set_id,))
    groups = [
        PosterSet(
            set_id=sid,
            title=(title if sid == set_id else (posters[0].display if posters else title)),
            posters=posters,
        )
        for sid in ordered
        for posters in [grouped[sid]]
    ]

    return SetPage(set_id=set_id, title=title, uploader=uploader, groups=groups)
