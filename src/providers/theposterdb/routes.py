"""ThePosterDB: search, a title's posters, sets, and saving into the asset folder.

Every screen is server-rendered. htmx swaps regions and pushes the URL, so
the address bar always carries the full state: term, section, title, every
filter, the page number and any target folder. A refresh or a shared link
restores exactly what was on screen.

All routes sit under this provider's prefix (/tpdb); templates are in
templates/theposterdb/.
"""
import logging
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from src import progress
from src import target as target_mod
from src.assetmon import activity
from src.cache import BytesCache, TTLCache
from src.downloader import DownloadError, download_poster
from src.http_utils import download_headers
from src.naming import build_folder_name, poster_stem
from src.web import (folder_format_for, is_htmx, render, resolve_target, settings,
                     target_ctx, toast)

from . import scraper

logger = logging.getLogger("assetory.theposterdb")

PROVIDER_ID = "tpdb"
router = APIRouter(prefix="/tpdb")
page_cache = TTLCache(ttl_seconds=settings.cache_ttl_seconds)
thumb_cache = BytesCache()

# Thumbnails are proxied rather than hotlinked. The CDN serves them happily
# to the container, but a browser on a different egress path can be blocked
# by Cloudflare, which leaves the grid full of broken images. Only this exact
# host is ever fetched, so the endpoint cannot be used as an open proxy.
THUMB_HOST = "images.theposterdb.com"


async def _page(request: Request, full: str, partial: str, ctx: dict):
    """render() with what every ThePosterDB page needs: which source the
    masthead shows as active, and the categories it can search."""
    return await render(request, full, partial,
                        {"provider_id": PROVIDER_ID, "sections": scraper.SECTIONS, **ctx})


async def _fetch_cached(request: Request, url: str) -> str:
    cached = page_cache.get(url)
    if cached is not None:
        logger.debug("Cache hit: %s", url)
        return cached
    html = await scraper.fetch(request.app.state.http, url)
    page_cache.set(url, html)
    return html



@router.get("/search", response_class=HTMLResponse)
async def search(
    request: Request,
    term: str = Query("", max_length=200),
    section: str = Query(""),
    year: str = Query("", max_length=4),
    into: str = Query("", max_length=255),
    lib: str = Query("", max_length=255),
):
    section = (section or settings.default_section).lower()
    term = term.strip()

    ctx = {
        "term": term,
        "section": section,
        "year": year,
        **target_ctx(into, lib, year, term, section),
        "results": [],
        "error": None,
    }

    if not term:
        # Nothing to search: back to the libraries. htmx needs a full redirect,
        # since the home page is not a fragment it can swap in.
        if is_htmx(request):
            return Response(status_code=204, headers={"HX-Redirect": "/"})
        return RedirectResponse("/", status_code=303)

    try:
        url = scraper.search_url(term, section)
        html = await _fetch_cached(request, url)
        ctx["results"] = scraper.parse_search(html, section)
    except scraper.ScraperError as exc:
        logger.warning("Search failed for %r in %s: %s", term, section, exc)
        ctx["error"] = str(exc)

    return await _page(request, "theposterdb/search.html", "theposterdb/partials/search_results.html", ctx)


@router.get("/title/{poster_id}", response_class=HTMLResponse)
async def title_posters(
    request: Request,
    poster_id: str,
    term: str = Query(""),
    section: str = Query(""),
    page: int = Query(1, ge=1, le=200),
    into: str = Query("", max_length=255),
    lib: str = Query("", max_length=255),
    year: str = Query("", max_length=4),
):
    """A title's poster grid. Unrecognised query params pass straight through
    to ThePosterDB as filters, so a new filter appearing on the site needs no
    change here."""
    if not poster_id.isdigit():
        return toast(request, "error", "Bad request", "That title id is not valid.", status=400)

    reserved = {"term", "section", "page", "subfolder", "into", "lib", "year"}
    active = {k: v for k, v in request.query_params.items() if k not in reserved and v}
    if not active:
        active = dict(settings.default_filters)

    ctx = {
        "term": term,
        "section": (section or settings.default_section).lower(),
        "active_filters": active,
        **target_ctx(into, lib, year, term, (section or settings.default_section).lower()),
        "error": None,
        "poster_page": None,
    }

    try:
        url = scraper.poster_page_url(poster_id, active, page)
        html = await _fetch_cached(request, url)
        ctx["poster_page"] = scraper.parse_poster_page(html, poster_id, page)
    except scraper.ScraperError as exc:
        logger.warning("Poster page %s failed: %s", poster_id, exc)
        ctx["error"] = str(exc)

    return await _page(request, "theposterdb/title.html", "theposterdb/partials/poster_grid.html", ctx)


@router.get("/set/{set_id}", response_class=HTMLResponse)
async def poster_set(
    request: Request,
    set_id: str,
    term: str = Query(""),
    section: str = Query(""),
    from_title: str = Query(""),
    into: str = Query("", max_length=255),
    lib: str = Query("", max_length=255),
    year: str = Query("", max_length=4),
):
    """A set: its posters, plus any linked sets, each downloadable whole."""
    if not set_id.isdigit():
        return toast(request, "error", "Bad request", "That set id is not valid.", status=400)

    ctx = {
        "term": term,
        "section": (section or settings.default_section).lower(),
        "from_title": from_title,
        **target_ctx(into, lib, year, term, (section or settings.default_section).lower()),
        "error": None,
        "set_page": None,
    }

    try:
        html = await _fetch_cached(request, scraper.set_url(set_id))
        ctx["set_page"] = scraper.parse_set_page(html, set_id)
    except scraper.ScraperError as exc:
        logger.warning("Set page %s failed: %s", set_id, exc)
        ctx["error"] = str(exc)

    return await _page(request, "theposterdb/set.html", "theposterdb/partials/set_view.html", ctx)


@router.post("/download", response_class=HTMLResponse)
async def download(
    request: Request,
    poster_id: str = Form(...),
    title: str = Form(...),
    year: str = Form(""),
    season: str = Form(""),
    subfolder: str = Form(""),
    folder_name: str = Form(""),
    lib: str = Form(""),
    section: str = Form(""),
):
    if not poster_id.isdigit():
        return toast(request, "error", "Bad request", "That poster id is not valid.", status=400)

    # A missing-poster target names its own library; it wins over whatever
    # the destination dropdown happens to hold.
    subfolder, target_folder, err = resolve_target(subfolder, folder_name, lib)
    if err:
        return err(request)

    if not subfolder:
        return toast(request, "error", "Pick a destination",
                      "Choose a folder under the asset folder before downloading.", status=400)

    if not settings.asset_folder.is_dir():
        return toast(request, "error", "Asset folder not mounted",
                      f"Mount a folder at {settings.asset_folder} and restart the container.",
                      status=500)

    resolved = target_folder or build_folder_name(folder_format_for(year), title, year)
    if not resolved:
        return toast(request, "error", "Cannot name the folder",
                      "Edit the folder name and try again.", status=400)

    season_num = int(season) if season.isdigit() else None
    stem = poster_stem(season_num)

    try:
        with progress.track(f"Saving {stem} for {resolved}", total=1):
            result = await download_poster(
                request.app.state.http,
                url=scraper.DOWNLOAD_URL_TEMPLATE.format(poster_id=poster_id),
                asset_root=settings.asset_folder,
                subfolder=subfolder,
                folder_name=resolved,
                stem=stem,
            )
    except DownloadError as exc:
        logger.warning("Download of poster %s failed: %s", poster_id, exc)
        return toast(request, "error", "Download failed", str(exc), status=502)

    verb = "Replaced" if result.replaced else "Saved"
    activity.record("poster", f"{verb} {result.path.name} from ThePosterDB",
                    [f"{subfolder}/{resolved}/{result.path.name}"], trigger=f"poster {poster_id}")
    size = f"{result.bytes_written / 1_048_576:.1f} MB"
    return toast(
        request, "success", f"{verb} {stem}.{result.path.suffix.lstrip('.')}",
        f"{subfolder}/{resolved} · {size}",
    )


@router.post("/download-set", response_class=HTMLResponse)
async def download_set(
    request: Request,
    set_id: str = Form(...),
    subfolder: str = Form(""),
    section: str = Form(""),
    skip_cover: str = Form(""),
    folder_name: str = Form(""),
    lib: str = Form(""),
    term: str = Form(""),
    year: str = Form(""),
):
    """Save a set, optionally without its headline poster.

    Skipping the cover is for topping up a library that already has its
    collection art or show cover and only wants the members — the individual
    films in a collection, or the season posters of a show.

    The site offers a zip at /set/download/<id>, but each poster is fetched
    individually instead: the card metadata already gives an exact title,
    year and season per poster, so naming stays identical to a single save
    and one failure does not lose the rest.
    """
    if not set_id.isdigit():
        return toast(request, "error", "Bad request", "That set id is not valid.", status=400)
    subfolder, target_folder, err = resolve_target(subfolder, folder_name, lib)
    if err:
        return err(request)
    if not subfolder:
        return toast(request, "error", "Pick a destination",
                      "Choose a folder under the asset folder before downloading.", status=400)
    if not settings.asset_folder.is_dir():
        return toast(request, "error", "Asset folder not mounted",
                      f"Mount a folder at {settings.asset_folder} and restart the container.",
                      status=500)

    try:
        html = await _fetch_cached(request, scraper.set_url(set_id))
        page = scraper.parse_set_page(html, set_id)
    except scraper.ScraperError as exc:
        return toast(request, "error", "Could not read the set", str(exc), status=502)

    group = next((g for g in page.groups if g.set_id == set_id), None)
    if not group or not group.posters:
        return toast(request, "error", "Nothing to save",
                      "That set has no posters on it.", status=404)

    skipping = skip_cover == "1"
    wanted = group.members if skipping else group.posters
    if not wanted:
        return toast(request, "error", "Nothing left to save",
                      "That set is only its cover poster.", status=400)

    # Which posters fill the target folder is decided by the same rule the
    # set page uses to label its Save buttons (src/target.py).
    single_title = len({p.title for p in wanted}) == 1
    tgt = target_mod.make_target(target_folder, lib or subfolder, year, term, section.lower())
    cover_id = group.cover.poster_id if group.cover else None

    def folder_for(poster) -> str:
        if target_folder and target_mod.applies(poster, group.posters, cover_id, tgt):
            return target_folder
        return build_folder_name(folder_format_for(poster.year), poster.title, poster.year)

    saved, failed, saved_paths = 0, [], []
    with progress.track(f"Saving {len(wanted)} poster{'s' if len(wanted) != 1 else ''} from a set",
                        total=len(wanted)) as job:
        for poster in wanted:
            progress.update(job, step=poster.display)
            resolved = folder_for(poster)
            if not resolved:
                failed.append(poster.display)
                progress.advance(job)
                continue
            try:
                res = await download_poster(
                    request.app.state.http,
                    url=poster.download_url,
                    asset_root=settings.asset_folder,
                    subfolder=subfolder,
                    folder_name=resolved,
                    stem=poster_stem(poster.season),
                )
                saved += 1
                saved_paths.append(f"{subfolder}/{resolved}/{res.path.name}"
                                   + (" (replaced)" if res.replaced else ""))
            except DownloadError as exc:
                logger.warning("Set %s: poster %s failed: %s", set_id, poster.poster_id, exc)
                failed.append(poster.display)
            progress.advance(job)

    # A collection's posters each land in their own folder, so name the
    # destination rather than implying one folder took everything.
    where = f"{subfolder}/{folder_for(wanted[0])}" if single_title else subfolder
    suffix = ", cover skipped" if skipping else ""
    if saved:
        activity.record("poster", f"Saved {saved} poster{'s' if saved != 1 else ''} from a ThePosterDB set{suffix}",
                        saved_paths, trigger=f"set {set_id}")
    if failed:
        activity.record("poster", f"{len(failed)} poster{'s' if len(failed) != 1 else ''} from a set failed to save",
                        failed, trigger=f"set {set_id}", level="error")

    if failed and not saved:
        return toast(request, "error", "Set failed",
                      f"None of the {len(failed)} posters saved.", status=502)
    if failed:
        return toast(request, "error", f"Saved {saved} of {saved + len(failed)}",
                      f"{where} · failed: {', '.join(failed[:3])}")
    return toast(request, "success",
                  f"Saved {saved} poster{'s' if saved != 1 else ''}{suffix}", where)


@router.get("/thumb")
async def thumb(request: Request, u: str = Query(..., max_length=500)):
    """Fetch one poster thumbnail through the container and cache it."""
    parsed = urlparse(u)
    if parsed.scheme != "https" or parsed.netloc != THUMB_HOST:
        return Response(status_code=400, content=b"")

    cached = thumb_cache.get(u)
    if cached is not None:
        data, content_type = cached
        return Response(
            content=data,
            media_type=content_type,
            headers={"Cache-Control": "public, max-age=86400", "X-Thumb-Cache": "hit",
                     "X-Content-Type-Options": "nosniff"},
        )

    try:
        resp = await request.app.state.http.get(
            u, headers=download_headers(), follow_redirects=True, timeout=20
        )
    except httpx.RequestError as exc:
        logger.warning("Thumbnail fetch failed for %s: %s", u, exc)
        return Response(status_code=502, content=b"")

    if resp.status_code != 200 or not resp.content:
        logger.warning("Thumbnail %s returned HTTP %d", u, resp.status_code)
        return Response(status_code=resp.status_code if resp.status_code >= 400 else 502, content=b"")

    if resp.url.host != THUMB_HOST:
        logger.warning("Thumbnail %s redirected off-host to %s", u, resp.url.host)
        return Response(status_code=502, content=b"")
    content_type = resp.headers.get("content-type", "image/webp").split(";")[0].strip()
    if not content_type.startswith("image/"):
        return Response(status_code=502, content=b"")
    thumb_cache.set(u, resp.content, content_type)
    return Response(
        content=resp.content,
        media_type=content_type,
        headers={"Cache-Control": "public, max-age=86400", "X-Thumb-Cache": "miss",
                 "X-Content-Type-Options": "nosniff"},
    )
